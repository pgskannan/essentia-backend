from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from app.db import SessionLocal, Artifact
from app.storage.artifact_store import ArtifactStore
from app.audio.tts import DummyTTSProvider, PollyTTSProvider, TTSProvider
from app.audio.generator import AudioScriptGenerator
import os
import json

store = ArtifactStore()


def _select_tts_provider() -> (TTSProvider, Optional[str], float):
    voice = os.environ.get('TTS_VOICE', None)
    try:
        rate = float(os.environ.get('TTS_RATE', '1.0'))
    except Exception:
        rate = 1.0
    if os.environ.get('TTS_PROVIDER', '').lower() == 'polly':
        region = os.environ.get('AWS_REGION') or None
        engine = os.environ.get('POLLY_ENGINE', 'neural')
        provider = PollyTTSProvider(region_name=region, voice=voice or 'Joanna', engine=engine)
    else:
        provider = DummyTTSProvider()
    return provider, voice, rate


def _extract_section_id_from_uri(uri: str) -> Optional[str]:
    # storage_uri includes a segment like .../audio/audio_section_{section_id}/{content_hash}
    try:
        parts = uri.split('/')
        # find segment starting with 'audio_section_'
        for p in parts:
            if p.startswith('audio_section_'):
                return p.replace('audio_section_', '')
    except Exception:
        return None
    return None


def re_render_failed_audio_parts(job_id: str) -> Dict[str, Any]:
    """Scan audio parts for a job, identify missing parts, re-render only those and persist them.

    Returns a summary dict with counts and details. Safe to run multiple times.
    """
    session: Session = SessionLocal()
    try:
        # find the generated script artifact
        script_art = session.query(Artifact).filter_by(job_id=job_id, stage_name='AUDIO_SCRIPT', artifact_type='audio_script').order_by(Artifact.created_at.desc()).first()
        if not script_art:
            return {'status': 'no_script', 'message': 'No audio script artifact found for job', 'job_id': job_id}

        script_bytes = store.get(job_id, 'audio', 'audio_script', script_art.content_hash)
        if not script_bytes:
            return {'status': 'no_script_content', 'message': 'Audio script artifact missing from store', 'job_id': job_id}

        script = json.loads(script_bytes.decode('utf-8'))
        sections = script.get('sections', [])
        if not sections:
            return {'status': 'no_sections', 'message': 'No sections in audio script', 'job_id': job_id}

        # Build a map section_id -> section_info
        script_map = {s['section_id']: s for s in sections}

        # Determine which sections are missing or have missing objects
        missing_sections: List[Dict[str, Any]] = []
        existing_art_map: Dict[str, Artifact] = {}

        # Query DB artifacts for audio_section entries
        db_audio_arts = session.query(Artifact).filter_by(job_id=job_id, artifact_type='audio_section').all()
        # Build map from section_id -> artifact where storage_uri contains audio_section_{section_id}
        for a in db_audio_arts:
            sec = _extract_section_id_from_uri(a.storage_uri or '')
            if sec:
                existing_art_map[sec] = a

        for s in sections:
            sec_id = s['section_id']
            art = existing_art_map.get(sec_id)
            need_render = False
            if not art:
                need_render = True
            else:
                # check S3 object existence using content_hash stored in DB if available
                if getattr(art, 'content_hash', None):
                    head = store.head_object(job_id, 'audio', f'audio_section_{sec_id}', art.content_hash)
                    if not head:
                        need_render = True
                else:
                    need_render = True
            if need_render:
                missing_sections.append({'section_id': sec_id, 'text': s.get('text', ''), 'index': s.get('index', 0), 'part_index': s.get('part_index', 0), 'part_count': s.get('part_count', 1)})

        if not missing_sections:
            return {'status': 'no_missing', 'message': 'All audio parts present', 'job_id': job_id, 'missing': 0}

        # Select TTS provider
        provider, voice, rate = _select_tts_provider()

        # Render missing sections via provider.render_sections for batch efficiency
        rendered = provider.render_sections(missing_sections, voice=voice, rate=rate)

        results = {'rendered': [], 'failed': []}
        # track durations for newly created parts
        new_durations: Dict[str, float] = {}

        for r in rendered:
            sec_id = r.get('section_id')
            audio_bytes = r.get('audio_bytes')
            duration = r.get('duration_seconds', 0.0)
            idx = r.get('index', 0)
            if not audio_bytes:
                results['failed'].append({'section_id': sec_id, 'error': r.get('error', 'no audio returned')})
                continue
            # idempotency: compute audio hash and check exists_by_hash
            sec_hash = __import__('hashlib').sha256(audio_bytes).hexdigest()
            existing = store.exists_by_hash(job_id, 'audio', f'audio_section_{sec_id}', sec_hash)
            if existing:
                # If DB pointer missing, create it
                # Check again if existing_art_map has it
                if sec_id not in existing_art_map:
                    art = Artifact(id=sec_hash, job_id=job_id, stage_name='AUDIO_RENDER', artifact_type='audio_section', storage_backend='s3', storage_uri=existing, content_hash=sec_hash, size_bytes=len(audio_bytes))
                    session.add(art)
                    session.commit()
                results['rendered'].append({'section_id': sec_id, 'storage_uri': existing, 'content_hash': sec_hash, 'duration_seconds': duration, 'index': idx})
                new_durations[sec_id] = duration
                continue
            # Upload the new audio bytes
            try:
                res = store.put(job_id, 'audio', f'audio_section_{sec_id}', audio_bytes)
                art = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='AUDIO_RENDER', artifact_type='audio_section', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                session.add(art)
                session.commit()
                results['rendered'].append({'section_id': sec_id, 'storage_uri': res['storage_uri'], 'content_hash': res['content_hash'], 'duration_seconds': duration, 'index': idx})
                new_durations[sec_id] = duration
            except Exception as e:
                results['failed'].append({'section_id': sec_id, 'error': str(e)})
                continue

        # After rendering, rebuild metadata by combining all present audio_section artifacts and using previous metadata durations where available
        # Load previous metadata if any
        prev_meta_art = session.query(Artifact).filter_by(job_id=job_id, stage_name='AUDIO_RENDER', artifact_type='audio_metadata').order_by(Artifact.created_at.desc()).first()
        prev_durations: Dict[str, float] = {}
        if prev_meta_art:
            try:
                prev_bytes = store.get(job_id, 'audio', 'audio_metadata', prev_meta_art.content_hash)
                if prev_bytes:
                    prev_meta = json.loads(prev_bytes.decode('utf-8'))
                    for p in prev_meta.get('sections', []):
                        prev_durations[p.get('section_id')] = p.get('duration_seconds', 0.0)
            except Exception:
                prev_durations = {}

        # enumerate existing audio_section artifacts and build final metadata entries
        audio_arts = session.query(Artifact).filter_by(job_id=job_id, artifact_type='audio_section').all()
        # map section_id -> artifact
        audio_map: Dict[str, Artifact] = {}
        for a in audio_arts:
            sec = _extract_section_id_from_uri(a.storage_uri or '')
            if sec:
                audio_map[sec] = a

        metadata_entries: List[Dict[str, Any]] = []
        # use script order to create ordered metadata
        for s in sections:
            sec_id = s['section_id']
            art = audio_map.get(sec_id)
            if not art:
                continue
            duration = new_durations.get(sec_id, prev_durations.get(sec_id, 0.0))
            # index mapping from script
            index = s.get('index', 0)
            metadata_entries.append({'section_id': sec_id, 'storage_uri': art.storage_uri, 'content_hash': art.content_hash, 'duration_seconds': duration, 'index': index, 'part_index': s.get('part_index', 0), 'part_count': s.get('part_count', 1)})

        # persist metadata if we have any entries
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
                # ensure DB pointer exists
                art = Artifact(id=meta_hash, job_id=job_id, stage_name='AUDIO_RENDER', artifact_type='audio_metadata', storage_backend='s3', storage_uri=existing_meta, content_hash=meta_hash, size_bytes=len(meta_bytes))
                session.add(art)
                session.commit()

        summary = {'status': 'done', 'rendered_count': len(results['rendered']), 'failed_count': len(results['failed']), 'details': results}
        return summary

    finally:
        session.close()
