#!/usr/bin/env python3
"""
One-time idempotent migration script:
- Scans artifacts table for rows with a non-empty `content` column and no storage_backend
- Uploads content to S3 using ArtifactStore.put(job_id, stage_name, artifact_type, content_bytes)
- Updates the artifacts row with storage_backend, storage_uri, content_hash, size_bytes
- Leaves original `content` column intact (not used by pipeline anymore)

Usage:
  python3 migrate_artifacts_to_s3.py [--dry-run] [--limit N]

Notes:
- Safe to re-run. Skips rows that already have storage_backend set.
- Per-artifact transactional updates.
- Requires AWS credentials in environment (or S3-compatible endpoint configured in boto3).
"""
import argparse
import json
import sys
import hashlib
import traceback
from sqlalchemy import inspect, text
from app.db import engine, SessionLocal
from app.db import Artifact as ArtifactORM
from app.storage.artifact_store import ArtifactStore

store = ArtifactStore()


def has_content_column():
    insp = inspect(engine)
    cols = [c['name'] for c in insp.get_columns('artifacts')]
    return 'content' in cols


def fetch_candidates(limit: int = None):
    # select rows where content exists and storage_backend is null or empty
    sql = """
    SELECT id, job_id, stage_name, artifact_type, content
    FROM artifacts
    WHERE content IS NOT NULL AND content != '' AND (storage_backend IS NULL OR storage_backend = '')
    ORDER BY created_at ASC
    """
    if limit:
        sql = sql + f" LIMIT {int(limit)}"
    with engine.connect() as conn:
        rows = conn.execute(text(sql)).fetchall()
    return rows


def fetch_s3_rows(limit: int = None):
    sql = """
    SELECT id, job_id, stage_name, artifact_type, storage_backend, storage_uri, content_hash, size_bytes
    FROM artifacts
    WHERE storage_backend = 's3'
    ORDER BY created_at ASC
    """
    if limit:
        sql = sql + f" LIMIT {int(limit)}"
    with engine.connect() as conn:
        rows = conn.execute(text(sql)).fetchall()
    return rows


def to_bytes(val):
    if val is None:
        return None
    if isinstance(val, (bytes, bytearray)):
        return bytes(val)
    if isinstance(val, str):
        return val.encode('utf-8')
    # attempt to JSON-serialize
    try:
        return json.dumps(val).encode('utf-8')
    except Exception:
        # as fallback, use repr
        return repr(val).encode('utf-8')


def migrate_one(row, dry_run: bool = False):
    artifact_id = row['id']
    job_id = row['job_id']
    stage_name = row['stage_name']
    artifact_type = row['artifact_type']
    content_val = row['content']

    content_bytes = to_bytes(content_val)
    if not content_bytes or len(content_bytes) == 0:
        print(f"[SKIP] artifact {artifact_id} (empty content)")
        return {'id': artifact_id, 'status': 'skipped', 'reason': 'empty'}

    content_hash = hashlib.sha256(content_bytes).hexdigest()
    size_bytes = len(content_bytes)

    # idempotent check: if object already present on S3 for this job/stage/type and hash, skip upload and update DB
    try:
        existing = store.exists_by_hash(job_id, stage_name, artifact_type, content_hash)
    except Exception as e:
        existing = None

    if dry_run:
        print(f"[DRY] would migrate artifact id={artifact_id} job={job_id} stage={stage_name} type={artifact_type} hash={content_hash} size={size_bytes} existing={'yes' if existing else 'no'})")
        return {'id': artifact_id, 'status': 'dry', 'content_hash': content_hash, 'size_bytes': size_bytes, 'existing': bool(existing)}

    if existing:
        storage_uri = existing
        res = {'artifact_id': content_hash, 'storage_uri': storage_uri, 'content_hash': content_hash, 'size_bytes': size_bytes}
        print(f"[SKIP-UPLOAD] artifact {artifact_id} already in store at {storage_uri}")
    else:
        # upload
        try:
            res = store.put(job_id, stage_name, artifact_type, content_bytes)
            print(f"[UPLOAD] uploaded artifact {artifact_id} -> {res['storage_uri']}")
        except Exception as e:
            print(f"[ERROR] upload failed for artifact {artifact_id} (job={job_id}): {e}")
            traceback.print_exc()
            return {'id': artifact_id, 'status': 'error', 'error': str(e)}

    # update DB row transactionally
    session = SessionLocal()
    try:
        with session.begin():
            # fetch fresh row
            obj = session.query(ArtifactORM).filter_by(id=artifact_id).with_for_update(read=False).one_or_none()
            if not obj:
                # row disappeared or model mismatch; fall back to update via SQL
                upd_sql = text("UPDATE artifacts SET storage_backend = :sb, storage_uri=:su, content_hash=:ch, size_bytes=:sz WHERE id = :id")
                engine.execute(upd_sql, {'sb': 's3', 'su': res['storage_uri'], 'ch': res['content_hash'], 'sz': res['size_bytes'], 'id': artifact_id})
            else:
                # only update if not already migrated
                if getattr(obj, 'storage_backend', None) in (None, ''):
                    obj.storage_backend = 's3'
                    obj.storage_uri = res['storage_uri']
                    obj.content_hash = res['content_hash']
                    obj.size_bytes = res['size_bytes']
                    session.add(obj)
                else:
                    print(f"[NOTE] artifact {artifact_id} already has storage_backend={obj.storage_backend}; skipping DB update")
        session.commit()
        return {'id': artifact_id, 'status': 'migrated', 'storage_uri': res['storage_uri'], 'content_hash': res['content_hash'], 'size_bytes': res['size_bytes']}
    except Exception as e:
        session.rollback()
        print(f"[ERROR] DB update failed for artifact {artifact_id}: {e}")
        traceback.print_exc()
        return {'id': artifact_id, 'status': 'error', 'error': str(e)}
    finally:
        session.close()


def verify_one(row):
    artifact_id = row['id']
    job_id = row['job_id']
    stage_name = row['stage_name']
    artifact_type = row['artifact_type']
    expected_hash = row['content_hash']
    expected_size = row['size_bytes']

    # derive artifact_type used in store key (we stored artifact_type field directly)
    # call head_object
    head = store.head_object(job_id, stage_name, artifact_type, expected_hash)
    if head is None:
        print(f"[MISSING] artifact {artifact_id} not found in S3 at expected key for hash {expected_hash}")
        return {'id': artifact_id, 'status': 'missing'}
    s3_size = head.get('ContentLength')
    if s3_size != expected_size:
        print(f"[SIZE_MISMATCH] artifact {artifact_id} size mismatch stored={expected_size} s3={s3_size}")
        return {'id': artifact_id, 'status': 'size_mismatch', 'expected': expected_size, 'actual': s3_size}
    # if hashes available (we stored content_hash), stream and compute sha256 to verify
    h = hashlib.sha256()
    try:
        for chunk in store.get_stream(job_id, stage_name, artifact_type, expected_hash):
            h.update(chunk)
        actual_hash = h.hexdigest()
        if actual_hash != expected_hash:
            print(f"[HASH_MISMATCH] artifact {artifact_id} hash mismatch expected={expected_hash} actual={actual_hash}")
            return {'id': artifact_id, 'status': 'hash_mismatch', 'expected': expected_hash, 'actual': actual_hash}
    except Exception as e:
        print(f"[ERROR] while streaming artifact {artifact_id}: {e}")
        return {'id': artifact_id, 'status': 'error', 'error': str(e)}
    print(f"[OK] artifact {artifact_id} verified")
    return {'id': artifact_id, 'status': 'verified'}


def run(dry_run: bool = False, limit: int = None):
    if not has_content_column():
        print("No 'content' column detected in artifacts table. Nothing to migrate.")
        return
    rows = fetch_candidates(limit)
    total = len(rows)
    print(f"Found {total} artifact(s) to consider for migration")
    results = []
    for i, row in enumerate(rows, start=1):
        print(f"[{i}/{total}] processing artifact id={row['id']} job={row['job_id']} type={row['artifact_type']}")
        r = migrate_one(row, dry_run=dry_run)
        results.append(r)
    return results


def run_verify(limit: int = None):
    rows = fetch_s3_rows(limit)
    total = len(rows)
    print(f"Found {total} S3-backed artifact(s) to verify")
    results = []
    for i, row in enumerate(rows, start=1):
        print(f"[{i}/{total}] verifying artifact id={row['id']} job={row['job_id']} type={row['artifact_type']}")
        r = verify_one(row)
        results.append(r)
    # summarize
    from collections import Counter
    stats = Counter(r['status'] for r in results if 'status' in r)
    print('Verification summary:', dict(stats))
    # exit non-zero if any mismatches
    bad = sum(stats[s] for s in ('missing','size_mismatch','hash_mismatch','error'))
    if bad > 0:
        print(f"Verification completed: {bad} failed artifacts")
        sys.exit(2)
    else:
        print('Verification completed: all artifacts verified')
        sys.exit(0)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Migrate artifacts content column to S3 and update DB pointers')
    parser.add_argument('--dry-run', action='store_true', help='Do not upload or update DB, only report')
    parser.add_argument('--limit', type=int, default=None, help='Limit number of artifacts to inspect')
    parser.add_argument('--verify', action='store_true', help='Verify-only: check existing S3-backed artifacts for presence, size, and hash')
    args = parser.parse_args()
    if args.verify:
        run_verify(limit=args.limit)
    else:
        res = run(dry_run=args.dry_run, limit=args.limit)
        print('Migration run complete')
        # print summary
        from collections import Counter
        stats = Counter(r['status'] for r in res if 'status' in r)
        print('Summary:', dict(stats))
        sys.exit(0)
