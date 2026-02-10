import os
import hashlib
import json
import boto3
from botocore.exceptions import ClientError
from typing import Optional

# Configuration via env
S3_BUCKET = os.environ.get('ESSENTIA_S3_BUCKET', 'essentia-artifacts')
S3_PREFIX = os.environ.get('ESSENTIA_S3_PREFIX', 'jobs/')
S3_REGION = os.environ.get('ESSENTIA_S3_REGION', None)

s3_client = boto3.client('s3', region_name=S3_REGION) if S3_REGION else boto3.client('s3')

class ArtifactStore:
    """S3-backed Artifact store abstraction. Stores artifacts under s3://{bucket}/{prefix}jobs/{job_id}/..."""

    def __init__(self, bucket: str = S3_BUCKET, prefix: str = S3_PREFIX):
        self.bucket = bucket
        self.prefix = prefix

    def _s3_key(self, job_id: str, stage_name: str, artifact_type: str, content_hash: str) -> str:
        # enforce layout: jobs/{job_id}/{stage_name}/{artifact_type}/{content_hash}
        return f"{self.prefix}{job_id}/{stage_name}/{artifact_type}/{content_hash}"

    def put(self, job_id: str, stage_name: str, artifact_type: str, content: bytes) -> dict:
        """Upload content (bytes) to S3. Returns dict with artifact_id and storage_uri and content_hash and size.

        - content: raw bytes (for JSON content, caller must encode)
        """
        # compute hash
        content_hash = hashlib.sha256(content).hexdigest()
        key = self._s3_key(job_id, stage_name, artifact_type, content_hash)
        try:
            s3_client.put_object(Bucket=self.bucket, Key=key, Body=content)
        except ClientError as e:
            raise
        storage_uri = f"s3://{self.bucket}/{key}"
        return {"artifact_id": content_hash, "storage_uri": storage_uri, "content_hash": content_hash, "size_bytes": len(content)}

    def get(self, job_id: str, stage_name: str, artifact_type: str, content_hash: str) -> bytes:
        key = self._s3_key(job_id, stage_name, artifact_type, content_hash)
        try:
            resp = s3_client.get_object(Bucket=self.bucket, Key=key)
            return resp['Body'].read()
        except ClientError as e:
            if e.response['Error']['Code'] == 'NoSuchKey':
                return None
            raise

    def exists_by_hash(self, job_id: str, stage_name: str, artifact_type: str, content_hash: str) -> Optional[str]:
        key = self._s3_key(job_id, stage_name, artifact_type, content_hash)
        try:
            s3_client.head_object(Bucket=self.bucket, Key=key)
            return f"s3://{self.bucket}/{key}"
        except ClientError as e:
            if e.response['Error']['Code'] == '404' or e.response['Error']['Code'] == 'NoSuchKey':
                return None
            raise

    def head_object(self, job_id: str, stage_name: str, artifact_type: str, content_hash: str) -> Optional[dict]:
        """Return head_object metadata for the S3 key or None if not found. Does not download content."""
        key = self._s3_key(job_id, stage_name, artifact_type, content_hash)
        try:
            resp = s3_client.head_object(Bucket=self.bucket, Key=key)
            # return subset of metadata
            return {'ContentLength': resp.get('ContentLength'), 'ETag': resp.get('ETag')}
        except ClientError as e:
            code = e.response['Error'].get('Code')
            if code in ('404', 'NoSuchKey', 'NotFound'):
                return None
            raise

    def get_stream(self, job_id: str, stage_name: str, artifact_type: str, content_hash: str, chunk_size: int = 65536):
        """Yield content bytes in chunks to avoid loading entire object into memory."""
        key = self._s3_key(job_id, stage_name, artifact_type, content_hash)
        try:
            resp = s3_client.get_object(Bucket=self.bucket, Key=key)
            body = resp['Body']
            while True:
                chunk = body.read(chunk_size)
                if not chunk:
                    break
                yield chunk
        except ClientError as e:
            code = e.response['Error'].get('Code')
            if code in ('404', 'NoSuchKey', 'NotFound'):
                return
            raise
