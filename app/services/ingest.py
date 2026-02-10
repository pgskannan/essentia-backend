from typing import Optional, Dict, Any
import uuid
import json
import os
from sqlalchemy.orm import Session
from app.db import SessionLocal, Job, JobStage, Artifact, JobStatus
from app.services.extractors import ExtractorFactory
from app.services.cleaner import TextCleaner
from app.services.detector import ChapterDetector
from app.storage.artifact_store import ArtifactStore

STAGES = ["INGESTION", "CHUNKING", "CHUNK_SUMMARY", "CHAPTER_SUMMARY", "BOOK_SUMMARY", "ACTION_EXTRACTION", "AUDIO_SCRIPT", "AUDIO_RENDER"]

store = ArtifactStore()


def _create_job(session: Session, book_id: str, upload_id: str, title: Optional[str], author: Optional[str], language: Optional[str]):
    job_id = str(uuid.uuid4())
    job = Job(id=job_id, book_id=book_id, status=JobStatus.PENDING)
    session.add(job)
    session.commit()
    # create stages
    for s in STAGES:
        js = JobStage(job_id=job_id, stage_name=s, status=JobStatus.PENDING)
        session.add(js)
    session.commit()
    return job_id


def _update_stage(session: Session, job_id: str, stage_name: str, status: JobStatus, last_error: Optional[str] = None):
    stage = session.query(JobStage).filter_by(job_id=job_id, stage_name=stage_name).one()
    stage.status = status
    if last_error:
        stage.last_error = last_error
    if status == JobStatus.FAILED:
        stage.retry_count = (stage.retry_count or 0) + 1
    session.commit()


class BookIngestionService:
    def __init__(self):
        self.db = SessionLocal()

    def create_book_from_upload(self, upload_id: str, title: Optional[str], author: Optional[str], language: Optional[str]):
        # create book id and job
        book_id = str(uuid.uuid4())
        job_id = _create_job(self.db, book_id, upload_id, title, author, language)
        # store minimal metadata artifact (use ArtifactStore)
        meta_bytes = json.dumps({"upload_id": upload_id, "title": title, "author": author, "language": language}).encode('utf-8')
        res = store.put(job_id, 'ingestion', 'metadata', meta_bytes)
        # persist DB artifact pointer
        art = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='ingestion', artifact_type='metadata', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
        self.db.add(art)
        self.db.commit()
        return book_id

    def process_book(self, book_id: str):
        # find job
        session = self.db
        job = session.query(Job).filter_by(book_id=book_id).first()
        if not job:
            raise ValueError("job not found")
        job_id = job.id
        try:
            # INGESTION stage: extract incrementally and persist pages/chapters
            _update_stage(session, job_id, 'INGESTION', JobStatus.RUNNING)
            # determine upload path from metadata artifact
            meta = session.query(Artifact).filter_by(job_id=job_id, artifact_type='metadata').first()
            # download metadata from store
            meta_bytes = store.get(job_id, 'ingestion', 'metadata', meta.content_hash)
            meta_obj = json.loads(meta_bytes.decode('utf-8'))
            upload_path = meta_obj.get('upload_id')
            extractor = ExtractorFactory.for_path(upload_path)
            # stream extract and put each piece to store
            for idx, piece in enumerate(extractor.stream_extract(upload_path)):
                piece_bytes = piece.encode('utf-8')
                res = store.put(job_id, 'ingestion', 'extracted', piece_bytes)
                # persist artifact pointer
                art = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='ingestion', artifact_type='extracted', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                session.add(art)
                session.commit()
            _update_stage(session, job_id, 'INGESTION', JobStatus.SUCCESS)

            # CLEAN and DETECT CHAPTERS incrementally by reading artifacts
            _update_stage(session, job_id, 'CHUNKING', JobStatus.RUNNING)
            cleaner = TextCleaner()
            detector = ChapterDetector()
            # process extracted artifacts one by one
            extracted = session.query(Artifact).filter(Artifact.job_id==job_id).filter(Artifact.artifact_type=='extracted').order_by(Artifact.created_at).all()
            chapter_counter = 0
            for art in extracted:
                # download piece from store
                piece_bytes = store.get(job_id, 'ingestion', 'extracted', art.content_hash)
                if not piece_bytes or len(piece_bytes) == 0:
                    # mark failed artifact
                    art.stage_name = 'ingestion'
                    continue
                text = piece_bytes.decode('utf-8')
                cleaned = cleaner.clean_book({'text': text, 'metadata': {}})
                processed = detector.detect_chapters(cleaned)
                # persist chapters as artifacts (each chapter as its own object)
                for ci, ch in enumerate(processed.chapters):
                    ch_bytes = json.dumps({'title': ch.title, 'sections': [s.dict() for s in ch.sections]}).encode('utf-8')
                    # use chapter_counter as global chapter index for stable ordering
                    res = store.put(job_id, 'chunking', f'chapter_{chapter_counter}', ch_bytes)
                    art_ch = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='chunking', artifact_type=f'chapter_{chapter_counter}', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                    session.add(art_ch)
                    session.commit()
                    chapter_counter += 1
            _update_stage(session, job_id, 'CHUNKING', JobStatus.SUCCESS)

            job.status = JobStatus.SUCCESS
            session.commit()
        except Exception as e:
            _update_stage(session, job_id, 'INGESTION', JobStatus.FAILED, last_error=str(e))
            job.status = JobStatus.FAILED
            session.commit()

    def get_book(self, book_id: str) -> Optional[Dict[str, Any]]:
        session = self.db
        job = session.query(Job).filter_by(book_id=book_id).first()
        if not job:
            return None
        # assemble processed structure from chapter artifacts by downloading
        chapters = []
        arts = session.query(Artifact).filter(Artifact.job_id==job.id).filter(Artifact.artifact_type=='chapter').order_by(Artifact.created_at).all()
        for a in arts:
            ch_bytes = store.get(job.id, a.stage_name, a.artifact_type, a.content_hash)
            if ch_bytes:
                chapters.append(json.loads(ch_bytes.decode('utf-8')))
        return {"id": book_id, "title": None, "chapters": chapters, "status": job.status}
