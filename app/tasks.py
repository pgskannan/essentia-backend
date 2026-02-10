from app.celery_app import celery_app
from app.job_queue import claim_next_stage
from app.worker import StageProcessor
from app.db import SessionLocal
from celery.utils.log import get_task_logger
import time

logger = get_task_logger(__name__)

# This task is responsible for claiming the next available stage and processing it.
# It uses acks_late (configured in celery_app) so tasks are acknowledged only after successful completion.

@celery_app.task(bind=True, max_retries=5, default_retry_delay=5)
def process_next_stage(self):
    session = SessionLocal()
    try:
        stage = claim_next_stage(session)
        if not stage:
            # Nothing to process, sleep a bit and exit normally. Worker should schedule this task periodically.
            logger.debug('No stage claimed; idle')
            return {'status': 'idle'}

        logger.info(f"Claimed stage id={stage.id} job={stage.job_id} stage={stage.stage_name}")

        success, msg = StageProcessor.process(session, stage)
        if not success:
            # Decide whether to retry the task via Celery's retry mechanism.
            # If stage.retry_count exceeded, don't retry further.
            retry_count = stage.retry_count or 0
            if retry_count < self.max_retries:
                backoff = min(60, 2 ** retry_count)
                logger.info(f"Stage failed, scheduling retry in {backoff}s: {msg}")
                raise self.retry(exc=Exception(msg), countdown=backoff)
            else:
                logger.error(f"Stage failed and max retries reached: {msg}")
                return {'status': 'failed', 'error': msg}

        logger.info(f"Stage processed successfully: id={stage.id}")
        return {'status': 'success'}

    except Exception as exc:
        # If Celery raised a Retry exception, re-raise it to let Celery manage retry/acks.
        if hasattr(self, 'request') and getattr(self.request, 'retries', 0) < self.max_retries:
            logger.exception('Task raised exception, will be retried by Celery')
            raise
        logger.exception('Task encountered exception')
        # Ensure session is closed
        return {'status': 'error', 'error': str(exc)}
    finally:
        session.close()


# Re-render failed audio parts task
@celery_app.task(bind=True, max_retries=3, default_retry_delay=10)
def re_render_failed_audio_parts_task(self, job_id: str):
    from app.audio.re_render import re_render_failed_audio_parts
    try:
        summary = re_render_failed_audio_parts(job_id)
        return summary
    except Exception as e:
        # allow Celery to retry on transient failures
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e, countdown=min(300, 2 ** self.request.retries * 10))
        raise
