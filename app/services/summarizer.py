import json
import hashlib
from typing import List, Dict, Any, Optional
from app.llm.client import ResilientLLMClient, DummyLLMClient
from app.utils.cache import get_cached, set_cached, prompt_hash
from app.prompt_templates import CHUNK_SUMMARY_PROMPT, CHAPTER_SYNTHESIS_PROMPT, BOOK_DISTILL_PROMPT, ACTION_EXTRACTION_PROMPT
from app.models.summaries import ChunkSummary, ChapterSynthesis, BookDistillation, ActionExtraction
from app.utils.chunker import chunk_text, estimate_tokens
from app.db import SessionLocal, Artifact, JobStage, JobStatus
from app.llm.validator import validate_response
from app.utils.tokenizer import estimate_tokens as tok_estimate
from app.storage.artifact_store import ArtifactStore

store = ArtifactStore()

MAX_CHUNK_RETRIES = 2
MAX_TOKENS_PER_CHUNK = 4000
MAX_TOKENS_RESPONSE = 1024

class SummarizerService:
    def __init__(self, llm_client=None, model_name: str = "default", cost_per_1k: float = 0.03):
        if llm_client is None:
            llm_client = DummyLLMClient()
        self.llm = ResilientLLMClient(llm_client)
        self.model_name = model_name
        self.cost_per_1k = cost_per_1k
        self._cost_estimate = 0.0
        self.db = SessionLocal()

    def _persist_chunk_summary(self, job_id: str, chapter_index: int, chunk_index: int, summary: dict):
        # upload to store and persist pointer
        content = json.dumps(summary).encode('utf-8')
        res = store.put(job_id, 'chunk_summaries', f'chunk_{chapter_index}_{chunk_index}', content)
        a = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='chunk_summary', artifact_type='chunk_summary', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
        self.db.add(a)
        self.db.commit()
        return a

    def _persist_failed_chunk(self, job_id: str, chapter_index: int, chunk_index: int, error: str):
        content = json.dumps({'error': error}).encode('utf-8')
        res = store.put(job_id, 'chunk_summaries', f'chunk_failed_{chapter_index}_{chunk_index}', content)
        a = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='chunk_summary', artifact_type='chunk_summary_failed', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
        self.db.add(a)
        self.db.commit()
        return a

    def _record_token_usage(self, job_id: str, stage: str, unit_key: str, prompt_tokens: int, resp_tokens: int):
        key = f'token_usage:{stage}:{unit_key}'
        content = json.dumps({'prompt_tokens': prompt_tokens, 'response_tokens': resp_tokens}).encode('utf-8')
        res = store.put(job_id, 'metrics', f'token_usage_{stage}_{unit_key}', content)
        a = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='metrics', artifact_type='token_usage', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
        self.db.add(a)
        self.db.commit()

    def summarize_chunks(self, job_id: str, chapter_content_hash: str, chapter_index: int, target_tokens: int = 3000, model: Optional[str] = None) -> List[ChunkSummary]:
        session = self.db
        # fetch chapter bytes from store
        chapter_bytes = store.get(job_id, 'chunking', f'chapter_{chapter_index}', chapter_content_hash)
        if not chapter_bytes:
            raise ValueError('chapter artifact not found in store')
        chapter_obj = json.loads(chapter_bytes.decode('utf-8'))
        sections = chapter_obj.get('sections', [])
        full_text = "\n\n".join([s.get('text','') for s in sections])
        chunks = chunk_text(full_text, target_tokens=target_tokens, overlap_tokens=400)
        results = []
        for idx, chunk in enumerate(chunks):
            ph = prompt_hash(CHUNK_SUMMARY_PROMPT)
            # deterministic cache key for chunk
            cache_key = hashlib.sha256((chunk + ph + (model or self.model_name)).encode('utf-8')).hexdigest()
            cached = get_cached(cache_key, ph, model or self.model_name)
            if cached:
                out = cached
                valid = True
            else:
                attempt = 0
                valid = False
                last_err = None
                while attempt <= MAX_CHUNK_RETRIES and not valid:
                    prompt = self._render_prompt(CHUNK_SUMMARY_PROMPT, chunk_text=chunk)
                    prompt_tokens = tok_estimate(prompt, model or self.model_name)
                    if prompt_tokens > MAX_TOKENS_PER_CHUNK:
                        last_err = f'prompt too large: {prompt_tokens} tokens'
                        break
                    resp = self.llm.call(prompt=prompt, max_tokens=MAX_TOKENS_RESPONSE, temperature=0.0)
                    resp_blob = resp.get('output') if isinstance(resp, dict) and 'output' in resp else resp
                    # estimate response tokens approximation
                    resp_tokens = tok_estimate(str(resp_blob), model or self.model_name)
                    self._record_token_usage(job_id, 'CHUNK_SUMMARY', f'{chapter_index}:{idx}', prompt_tokens, resp_tokens)
                    try:
                        parsed = validate_response('chunk_summary', resp_blob)
                        out = parsed
                        # persist cache and artifact
                        set_cached(cache_key, ph, model or self.model_name, out)
                        # persist via store
                        self._persist_chunk_summary(job_id, chapter_index, idx, out)
                        valid = True
                    except Exception as e:
                        last_err = str(e)
                        attempt += 1
                        time.sleep(1 * attempt)
                if not valid:
                    # persist a failed chunk artifact and continue
                    self._persist_failed_chunk(job_id, chapter_index, idx, last_err or 'validation_failed')
                    out = {"key_idea": "", "supporting_arguments": [], "examples": [], "actionable_insight": None}
            cs = ChunkSummary(
                id=hashlib.sha256(chunk.encode('utf-8')).hexdigest()[:16],
                chunk_index=idx,
                key_idea=out.get('key_idea', ''),
                supporting_arguments=out.get('supporting_arguments', []),
                examples=out.get('examples', []),
                actionable_insight=out.get('actionable_insight')
            )
            results.append(cs)
        return results

    def synthesize_chapter(self, job_id: str, chapter_content_hash: str, chapter_index: int, chunk_summaries: List[ChunkSummary], model: Optional[str] = None) -> ChapterSynthesis:
        session = self.db
        if model is None:
            model = self.model_name
        arr = [cs.dict() for cs in chunk_summaries]
        serialized = json.dumps(arr, sort_keys=True)
        ph = prompt_hash(CHAPTER_SYNTHESIS_PROMPT)
        cache_key = hashlib.sha256((serialized + ph + model).encode()).hexdigest()
        cached = get_cached(cache_key, ph, model)
        if cached:
            parsed = cached
        else:
            prompt = self._render_prompt(CHAPTER_SYNTHESIS_PROMPT) + "\n" + serialized
            resp = self.llm.call(prompt=prompt, max_tokens=800, temperature=0.0)
            resp_blob = resp.get('output') if isinstance(resp, dict) and 'output' in resp else resp
            try:
                parsed = validate_response('chapter_summary', resp_blob)
                set_cached(cache_key, ph, model, parsed)
                # persist chapter summary to store and DB
                content = json.dumps(parsed).encode('utf-8')
                res = store.put(job_id, 'chapter_summaries', f'chapter_{chapter_index}', content)
                a = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='chapter_summaries', artifact_type='chapter_summary', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                session.add(a)
                session.commit()
            except Exception as e:
                content = json.dumps({'error': str(e)}).encode('utf-8')
                res = store.put(job_id, 'chapter_summaries', f'chapter_failed_{chapter_index}', content)
                a = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='chapter_summaries', artifact_type='chapter_summary_failed', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                session.add(a)
                session.commit()
                parsed = {"chapter_key_idea": "", "key_insights": [], "merged_examples": [], "actions": []}
        cs = ChapterSynthesis(
            id=hashlib.sha256(serialized.encode('utf-8')).hexdigest()[:16],
            chapter_index=chapter_index,
            chapter_key_idea=parsed.get('chapter_key_idea',''),
            key_insights=parsed.get('key_insights',[]),
            merged_examples=parsed.get('merged_examples',[]),
            actions=parsed.get('actions',[])
        )
        return cs

    def distill_book(self, job_id: str, chapter_syntheses: List[ChapterSynthesis], model: Optional[str] = None) -> BookDistillation:
        session = self.db
        if model is None:
            model = self.model_name
        arr = [c.dict() for c in chapter_syntheses]
        serialized = json.dumps(arr, sort_keys=True)
        ph = prompt_hash(BOOK_DISTILL_PROMPT)
        cache_key = hashlib.sha256((serialized + ph + model).encode()).hexdigest()
        cached = get_cached(cache_key, ph, model)
        if cached:
            parsed = cached
        else:
            prompt = self._render_prompt(BOOK_DISTILL_PROMPT) + "\n" + serialized
            resp = self.llm.call(prompt=prompt, max_tokens=1000, temperature=0.0)
            resp_blob = resp.get('output') if isinstance(resp, dict) and 'output' in resp else resp
            try:
                parsed = validate_response('book_summary', resp_blob)
                set_cached(cache_key, ph, model, parsed)
                content = json.dumps(parsed).encode('utf-8')
                res = store.put(job_id, 'book', 'book_summary', content)
                a = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='book', artifact_type='book_summary', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                session.add(a)
                session.commit()
            except Exception as e:
                content = json.dumps({'error': str(e)}).encode('utf-8')
                res = store.put(job_id, 'book', 'book_summary_failed', content)
                a = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='book', artifact_type='book_summary_failed', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                session.add(a)
                session.commit()
                parsed = {"core_thesis": "", "key_ideas": [], "patterns_and_contradictions": [], "suggested_actions_summary": []}
        bd = BookDistillation(
            id=hashlib.sha256(serialized.encode('utf-8')).hexdigest()[:16],
            core_thesis=parsed.get('core_thesis',''),
            key_ideas=parsed.get('key_ideas',[]),
            patterns_and_contradictions=parsed.get('patterns_and_contradictions',[]),
            suggested_actions_summary=parsed.get('suggested_actions_summary',[])
        )
        return bd

    def extract_actions(self, job_id: str, chapter_syntheses: List[ChapterSynthesis], model: Optional[str] = None) -> ActionExtraction:
        session = self.db
        if model is None:
            model = self.model_name
        arr = [c.dict() for c in chapter_syntheses]
        serialized = json.dumps(arr, sort_keys=True)
        ph = prompt_hash(ACTION_EXTRACTION_PROMPT)
        cache_key = hashlib.sha256((serialized + ph + model).encode()).hexdigest()
        cached = get_cached(cache_key, ph, model)
        if cached:
            parsed = cached
        else:
            prompt = self._render_prompt(ACTION_EXTRACTION_PROMPT) + "\n" + serialized
            resp = self.llm.call(prompt=prompt, max_tokens=1000, temperature=0.0)
            resp_blob = resp.get('output') if isinstance(resp, dict) and 'output' in resp else resp
            try:
                parsed = validate_response('action_extraction', resp_blob)
                set_cached(cache_key, ph, model, parsed)
                content = json.dumps(parsed).encode('utf-8')
                res = store.put(job_id, 'book', 'action_extraction', content)
                a = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='book', artifact_type='action_extraction', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                session.add(a)
                session.commit()
            except Exception as e:
                content = json.dumps({'error': str(e)}).encode('utf-8')
                res = store.put(job_id, 'book', 'action_extraction_failed', content)
                a = Artifact(id=res['artifact_id'], job_id=job_id, stage_name='book', artifact_type='action_extraction_failed', storage_backend='s3', storage_uri=res['storage_uri'], content_hash=res['content_hash'], size_bytes=res['size_bytes'])
                session.add(a)
                session.commit()
                parsed = {"habits": [], "frameworks": [], "steps": [], "warnings": []}
        ae = ActionExtraction(
            id=hashlib.sha256(serialized.encode('utf-8')).hexdigest()[:16],
            habits=parsed.get('habits',[]),
            frameworks=parsed.get('frameworks',[]),
            steps=parsed.get('steps',[]),
            warnings=parsed.get('warnings',[])
        )
        return ae
