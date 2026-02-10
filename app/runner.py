from app.db import SessionLocal, Job, JobStage, JobStatus
from app.services.ingest import BookIngestionService
from app.services.summarizer import SummarizerService
from app.db import Artifact
from app.storage.artifact_store import ArtifactStore
import time
import json

STAGE_ORDER = ['INGESTION','CHUNKING','CHUNK_SUMMARY','CHAPTER_SUMMARY','BOOK_SUMMARY','ACTION_EXTRACTION']

class JobRunner:
    def __init__(self):
        self.db = SessionLocal()
        self.ingest = BookIngestionService()
        self.summarizer = SummarizerService()
        self.store = ArtifactStore()

    def _parse_artifact_type_from_uri(self, storage_uri: str) -> str:
        # storage_uri format: s3://{bucket}/{prefix}{job_id}/{stage_name}/{artifact_type}/{content_hash}
        parts = storage_uri.split('://', 1)[-1].split('/', 1)[-1].split('/')
        # parts = [prefix, job_id, stage_name, artifact_type, content_hash]
        if len(parts) >= 5:
            return parts[3]
        return ''

    def _parse_artifact_index_from_type(self, artifact_type: str) -> int:
        # artifact_type like 'chapter_3'
        if '_' in artifact_type:
            try:
                return int(artifact_type.split('_')[1])
            except Exception:
                return 0
        return 0

    def run_job(self, book_id: str):
        session = self.db
        job = session.query(Job).filter_by(book_id=book_id).first()
        if not job:
            raise ValueError('job not found')
        job_id = job.id
        # find stages
        for stage_name in STAGE_ORDER:
            stage = session.query(JobStage).filter_by(job_id=job_id, stage_name=stage_name).first()
            if stage.status == JobStatus.SUCCESS:
                continue
            # mark running
            stage.status = JobStatus.RUNNING
            session.commit()
            try:
                if stage_name == 'INGESTION':
                    self.ingest.process_book(book_id)
                elif stage_name == 'CHUNKING':
                    # chunking already performed in ingest (detector persisted chapters)
                    pass
                elif stage_name == 'CHUNK_SUMMARY':
                    arts = session.query(Artifact).filter(Artifact.job_id==job_id).filter(Artifact.artifact_type.like('chapter_%')).all()
                    for art in arts:
                        chapter_index = self._parse_artifact_index_from_type(art.artifact_type)
                        # pass chapter content_hash and index to summarizer
                        self.summarizer.summarize_chunks(job_id, art.content_hash, chapter_index)
                elif stage_name == 'CHAPTER_SUMMARY':
                    arts = session.query(Artifact).filter(Artifact.job_id==job_id).filter(Artifact.artifact_type.like('chapter_%')).all()
                    for art in arts:
                        chapter_index = self._parse_artifact_index_from_type(art.artifact_type)
                        # fetch chunk summary artifacts for this chapter by matching storage_uri pattern
                        chunk_arts = session.query(Artifact).filter(Artifact.job_id==job_id).filter(Artifact.artifact_type=='chunk_summary').filter(Artifact.storage_uri.like(f"%/chunk_{chapter_index}_%")) .all()
                        chunk_summaries = []
                        for ca in chunk_arts:
                            artifact_type = self._parse_artifact_type_from_uri(ca.storage_uri)
                            ch_bytes = self.store.get(job_id, 'chunk_summaries', artifact_type, ca.content_hash)
                            if ch_bytes:
                                chunk_summaries.append(json.loads(ch_bytes.decode('utf-8')))
                        from app.models.summaries import ChunkSummary as CS
                        cs_objs = [CS(id='x', chunk_index=i, key_idea=c.get('key_idea',''), supporting_arguments=c.get('supporting_arguments',[]), examples=c.get('examples',[]), actionable_insight=c.get('actionable_insight')) for i,c in enumerate(chunk_summaries)]
                        self.summarizer.synthesize_chapter(job_id, art.content_hash, chapter_index, cs_objs)
                elif stage_name == 'BOOK_SUMMARY':
                    chap_arts = session.query(Artifact).filter_by(job_id=job_id, artifact_type='chapter_summary').all()
                    chap_objs = []
                    from app.models.summaries import ChapterSynthesis as CSyn
                    for ca in chap_arts:
                        artifact_type = self._parse_artifact_type_from_uri(ca.storage_uri)
                        ch_bytes = self.store.get(job_id, 'chapter_summaries', artifact_type, ca.content_hash)
                        parsed = json.loads(ch_bytes.decode('utf-8')) if ch_bytes else {}
                        # attempt to extract chapter index
                        # artifact_type expected 'chapter_{index}'
                        chapter_index = self._parse_artifact_index_from_type(artifact_type)
                        chap_objs.append(CSyn(id='x', chapter_index=chapter_index, chapter_key_idea=parsed.get('chapter_key_idea',''), key_insights=parsed.get('key_insights',[]), merged_examples=parsed.get('merged_examples',[]), actions=parsed.get('actions',[])))
                    self.summarizer.distill_book(job_id, chap_objs)
                elif stage_name == 'ACTION_EXTRACTION':
                    chap_arts = session.query(Artifact).filter_by(job_id=job_id, artifact_type='chapter_summary').all()
                    chap_objs = []
                    from app.models.summaries import ChapterSynthesis as CSyn
                    for ca in chap_arts:
                        artifact_type = self._parse_artifact_type_from_uri(ca.storage_uri)
                        ch_bytes = self.store.get(job_id, 'chapter_summaries', artifact_type, ca.content_hash)
                        parsed = json.loads(ch_bytes.decode('utf-8')) if ch_bytes else {}
                        chapter_index = self._parse_artifact_index_from_type(artifact_type)
                        chap_objs.append(CSyn(id='x', chapter_index=chapter_index, chapter_key_idea=parsed.get('chapter_key_idea',''), key_insights=parsed.get('key_insights',[]), merged_examples=parsed.get('merged_examples',[]), actions=parsed.get('actions',[])))
                    self.summarizer.extract_actions(job_id, chap_objs)
                # mark stage success
                stage.status = JobStatus.SUCCESS
                session.commit()
            except Exception as e:
                stage.status = JobStatus.FAILED
                stage.last_error = str(e)
                stage.retry_count = (stage.retry_count or 0) + 1
                session.commit()
                # do not abort entire job runner; allow resume later
                continue
        # mark job complete if all stages succeeded
        stages = session.query(JobStage).filter_by(job_id=job_id).all()
        if all(s.status == JobStatus.SUCCESS for s in stages):
            job.status = JobStatus.SUCCESS
            session.commit()


if __name__ == '__main__':
    jr = JobRunner()
    import sys
    if len(sys.argv) < 2:
        print('usage: runner.py <book_id>')
        sys.exit(1)
    jr.run_job(sys.argv[1])
