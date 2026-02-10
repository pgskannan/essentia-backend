from typing import Tuple
from sqlalchemy.orm import Session
from app.db import SessionLocal, JobStage, JobStatus, Artifact
from app.services.ingest import BookIngestionService
from app.services.summarizer import SummarizerService
from app.storage.artifact_store import ArtifactStore
import json
import os

# Audio imports
from app.audio.generator import AudioScriptGenerator
from app.audio.tts import DummyTTSProvider, TTSProvider, PollyTTSProvider

store = ArtifactStore()

class StageProcessor:
    """Process a single job stage. This class is stateless and safe to run in multiple workers.

    The caller must claim the stage (set status RUNNING) before invoking process.
    """

    @staticmethod
    def process(session: Session, job_stage: JobStage) -> Tuple[bool, str]:
        """Process the given job_stage.

        Returns (success: bool, message: str).
        Updates job_stage.status, retry_count, and last_error inside the provided session.
        The session should be scoped per-task (not shared between workers).
        """
        job_id = job_stage.job_id
        stage_name = job_stage.stage_name

        ingest = BookIngestionService()
        summarizer = SummarizerService()

        # Choose provider from environment; allow production Polly or Dummy for dev
        tts_provider: TTSProvider
        voice = os.environ.get('TTS_VOICE', None)
        try:
            rate = float(os.environ.get('TTS_RATE', '1.0'))
        except Exception:
            rate = 1.0
        if os.environ.get('TTS_PROVIDER', '').lower() == 'polly':
            # configure from env
            region = os.environ.get('AWS_REGION') or None
            engine = os.environ.get('POLLY_ENGINE', 'neural')
            tts_provider = PollyTTSProvider(region_name=region, voice=voice or 'Joanna', engine=engine)
        else:
            tts_provider = DummyTTSProvider()

        try:
            if stage_name == 'INGESTION':
                # BookIngestionService expects a book_id; jobs are keyed by book_id in ingest flows.
                # Lookup job to find book_id
                from app.db import Job
                job = session.query(Job).filter_by(id=job_id).first()
                if not job:
                    raise ValueError('Job not found')
                ingest.process_book(job.book_id)

            elif stage_name == 'CHUNKING':
                # chunking performed during ingestion
                pass

            elif stage_name == 'CHUNK_SUMMARY':
                arts = session.query(Artifact).filter(Artifact.job_id==job_id).filter(Artifact.artifact_type.like('chapter_%')).all()
                for art in arts:
                    chapter_index = StageProcessor._parse_artifact_index_from_type(art.artifact_type)
                    summarizer.summarize_chunks(job_id, art.content_hash, chapter_index)

            elif stage_name == 'CHAPTER_SUMMARY':
                arts = session.query(Artifact).filter(Artifact.job_id==job_id).filter(Artifact.artifact_type.like('chapter_%')).all()
                for art in arts:
                    chapter_index = StageProcessor._parse_artifact_index_from_type(art.artifact_type)
                    chunk_arts = session.query(Artifact).filter(Artifact.job_id==job_id).filter(Artifact.artifact_type=='chunk_summary').filter(Artifact.storage_uri.like(f"%/chunk_{chapter_index}_%")) .all()
                    chunk_summaries = []
                    for ca in chunk_arts:
                        artifact_type = StageProcessor._parse_artifact_type_from_uri(ca.storage_uri)
                        ch_bytes = store.get(job_id, 'chunk_summaries', artifact_type, ca.content_hash)
                        if ch_bytes:
                            chunk_summaries.append(json.loads(ch_bytes.decode('utf-8')))
                    from app.models.summaries import ChunkSummary as CS
                    cs_objs = [CS(id='x', chunk_index=i, key_idea=c.get('key_idea',''), supporting_arguments=c.get('supporting_arguments',[]), examples=c.get('examples',[]), actionable_insight=c.get('actionable_insight')) for i,c in enumerate(chunk_summaries)]
                    summarizer.synthesize_chapter(job_id, art.content_hash, chapter_index, cs_objs)

            elif stage_name == 'BOOK_SUMMARY':
                chap_arts = session.query(Artifact).filter_by(job_id=job_id, artifact_type='chapter_summary').all()
                chap_objs = []
                from app.models.summaries import ChapterSynthesis as CSyn
                for ca in chap_arts:
                    artifact_type = StageProcessor._parse_artifact_type_from_uri(ca.storage_uri)
                    ch_bytes = store.get(job_id, 'chapter_summaries', artifact_type, ca.content_hash)
                    parsed = json.loads(ch_bytes.decode('utf-8')) if ch_bytes else {}
                    chapter_index = StageProcessor._parse_artifact_index_from_type(artifact_type)
                    chap_objs.append(CSyn(id='x', chapter_index=chapter_index, chapter_key_idea=parsed.get('chapter_key_idea',''), key_insights=parsed.get('key_insights',[]), merged_examples=parsed.get('merged_examples',[]), actions=parsed.get('actions',[])))
                summarizer.distill_book(job_id, chap_objs)

            elif stage_name == 'ACTION_EXTRACTION':
                chap_arts = session.query(Artifact).filter_by(job_id=job_id, artifact_type='chapter_summary').all()
                chap_objs = []
                from app.models.summaries import ChapterSynthesis as CSyn
                for ca in chap_arts:
                    artifact_type = StageProcessor._parse_artifact_type_from_uri(ca.storage_uri)
                    ch_bytes = store.get(job_id, 'chapter_summaries', artifact_type, ca.content_hash)
                    parsed = json.loads(ch_bytes.decode('utf-8')) if ch_bytes else {}
                    chapter_index = StageProcessor._parse_artifact_index_from_type(artifact_type)
                    chap_objs.append(CSyn(id='x', chapter_index=chapter_index, chapter_key_idea=parsed.get('chapter_key_idea',''), key_insights=parsed.get('key_insights',[]), merged_examples=parsed.get('merged_examples',[]), actions=parsed.get('actions',[])))
                summarizer.extract_actions(job_id, chap_objs)

            elif stage_name == 'AUDIO_SCRIPT':
                # Build inputs: book summary, chapter summaries, actions
                # Book summary artifact: stage 'book_summary' artifact_type 'book_summary'
                book_summary_art = session.query(Artifact).filter_by(job_id=job_id, stage_name='BOOK_SUMMARY', artifact_type='book_summary').first()
                book_summary = ''
                if book_summary_art:
                    b_bytes = store.get(job_id, 'book_summaries', 'book_summary', book_summary_art.content_hash)
                    if b_bytes:
                        book_summary = b_bytes.decode('utf-8')
                # Chapter summaries: artifact_type 'chapter_summary' in stage 'CHAPTER_SUMMARY'
                chapter_arts = session.query(Artifact).filter_by(job_id=job_id, artifact_type='chapter_summary').order_by(Artifact.created_at).all()
                chapter_summaries = []
                for ca in chapter_arts:
                    artifact_type = StageProcessor._parse_artifact_type_from_uri(ca.storage_uri)
                    ch_bytes = store.get(job_id, 'chapter_summaries', artifact_type, ca.content_hash)
                    if ch_bytes:
                        chapter_summaries.append(json.loads(ch_bytes.decode('utf-8')))
                # Actions artifact: stored under ACTION_EXTRACTION stage as 'actions'
                actions_art = session.query(Artifact).filter_by(job_id=job_id, stage_name='ACTION_EXTRACTION', artifact_type='actions').first()
                actions = []
                if actions_art:
                    a_bytes = store.get(job_id, 'action_extraction', 'actions', actions_art.content_hash)
                    if a_bytes:
                        actions = json.loads(a_bytes.decode('utf-8'))
                # Generate audio script deterministically
                script = AudioScriptGenerator.generate(book_summary=book_summary, chapter_summaries=chapter_summaries, actions=actions, title=None, voice=None, rate=None)
                # Persist script as artifact: artifact_type 'audio_script'
                script_bytes = json.dumps(script).encode('utf-8')
                # check for existing by hash
                script_hash = __import__('hashlib').sha256(script_bytes).hexdigest()
                existing = store.exists_by_hash(job_id, 'audio', 'audio_script', script_hash)
                if not existing:
                    res = store.put(job_id, 'audio', 'audio_script', script_bytes)
                    art = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='AUDIO_SCRIPT', artifact_type='audio_script', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                    session.add(art)
                    session.commit()
                else:
                    # ensure DB has pointer if missing
                    art = Artifact(id=script_hash, job_id=job_id, stage_name='AUDIO_SCRIPT', artifact_type='audio_script', storage_backend='s3', storage_uri=existing, content_hash=script_hash, size_bytes=len(script_bytes))
                    session.add(art)
                    session.commit()

            elif stage_name == 'AUDIO_RENDER':
                # Load generated script artifact
                script_art = session.query(Artifact).filter_by(job_id=job_id, stage_name='AUDIO_SCRIPT', artifact_type='audio_script').first()
                if not script_art:
                    raise ValueError('Audio script not found; run AUDIO_SCRIPT first')
                script_bytes = store.get(job_id, 'audio', 'audio_script', script_art.content_hash)
                script = json.loads(script_bytes.decode('utf-8'))
                sections = script.get('sections', [])
                # render sections in batch using provider so we can capture durations and avoid re-rendering existing audio
                try:
                    rendered_sections = tts_provider.render_sections(sections, voice=voice, rate=rate)
                except Exception as e:
                    raise
                successes = []
                failures = []
                metadata_entries = []
                for r in rendered_sections:
                    sec_id = r.get('section_id')
                    audio_bytes = r.get('audio_bytes')
                    if not audio_bytes:
                        failures.append({'section_id': sec_id, 'error': r.get('error', 'no audio returned')})
                        continue
                    duration = r.get('duration_seconds')
                    index = r.get('index', 0)
                    # compute hash from audio bytes for idempotency
                    sec_hash = __import__('hashlib').sha256(audio_bytes).hexdigest()
                    existing = store.exists_by_hash(job_id, 'audio', f'audio_section_{sec_id}', sec_hash)
                    if existing:
                        # ensure DB pointer exists
                        art = Artifact(id=sec_hash, job_id=job_id, stage_name='AUDIO_RENDER', artifact_type='audio_section', storage_backend='s3', storage_uri=existing, content_hash=sec_hash, size_bytes=0)
                        session.add(art)
                        session.commit()
                        successes.append(sec_id)
                        metadata_entries.append({'section_id': sec_id, 'storage_uri': existing, 'content_hash': sec_hash, 'duration_seconds': duration, 'index': index})
                        continue
                    try:
                        res = store.put(job_id, 'audio', f'audio_section_{sec_id}', audio_bytes)
                        art = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='AUDIO_RENDER', artifact_type='audio_section', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                        session.add(art)
                        session.commit()
                        successes.append(sec_id)
                        metadata_entries.append({'section_id': sec_id, 'storage_uri': res['storage_uri'], 'content_hash': res['content_hash'], 'duration_seconds': duration, 'index': index})
                    except Exception as e:
                        failures.append({'section_id': sec_id, 'error': str(e)})
                        continue

                # Persist metadata artifact (list of sections with durations and order) so consumers can assemble final audio
                if metadata_entries:
                    meta_bytes = json.dumps({'sections': metadata_entries}).encode('utf-8')
                    meta_hash = __import__('hashlib').sha256(meta_bytes).hexdigest()
                    existing_meta = store.exists_by_hash(job_id, 'audio', 'audio_metadata', meta_hash)
                    if not existing_meta:
                        res = store.put(job_id, 'audio', 'audio_metadata', meta_bytes)
                        art = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='AUDIO_RENDER', artifact_type='audio_metadata', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                        session.add(art)
                        session.commit()
                    else:
                        art = Artifact(id=meta_hash, job_id=job_id, stage_name='AUDIO_RENDER', artifact_type='audio_metadata', storage_backend='s3', storage_uri=existing_meta, content_hash=meta_hash, size_bytes=len(meta_bytes))
                        session.add(art)
                        session.commit()

                any_success = len(successes) > 0
                if not any_success:
                    raise ValueError(f'All audio sections failed: {failures}')

            # Mark success
            job_stage.status = JobStatus.SUCCESS
            job_stage.last_error = None
            session.add(job_stage)
            session.commit()
            return True, 'success'

        except Exception as e:
            job_stage.status = JobStatus.FAILED
            job_stage.last_error = str(e)
            job_stage.retry_count = (job_stage.retry_count or 0) + 1
            session.add(job_stage)
            session.commit()
            return False, str(e)

    @staticmethod
    def _parse_artifact_type_from_uri(storage_uri: str) -> str:
        parts = storage_uri.split('://', 1)[-1].split('/', 1)[-1].split('/')
        if len(parts) >= 5:
            return parts[3]
        return ''

    @staticmethod
    def _parse_artifact_index_from_type(artifact_type: str) -> int:
        if '_' in artifact_type:
            try:
                return int(artifact_type.split('_')[1])
            except Exception:
                return 0
        return 0
