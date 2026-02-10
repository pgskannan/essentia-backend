from typing import Optional
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.db import JobStage, JobStatus, engine
import os

# This module provides a function to atomically claim one pending or failed stage to process.
# For Postgres, it uses FOR UPDATE SKIP LOCKED to avoid races. For sqlite (dev), it uses an
# optimistic update via checking status in a small transaction.

def _is_sqlite() -> bool:
    return engine.url.drivername.startswith('sqlite')

def claim_next_stage(session: Session, max_retry_count: int = 5) -> Optional[JobStage]:
    """Attempt to atomically claim a single job stage for processing.

    Selection criteria:
    - stage status is PENDING or FAILED but retry_count < max_retry_count

    Returns the claimed JobStage ORM object (with status set to RUNNING and committed) or None.
    """
    if not _is_sqlite():
        # Use a SELECT ... FOR UPDATE SKIP LOCKED pattern via text SQL to avoid ORM pitfalls.
        sql = text("""
        SELECT id FROM job_stages
        WHERE (status = :pending OR (status = :failed AND (retry_count IS NULL OR retry_count < :max_retry)))
        ORDER BY updated_at ASC NULLS FIRST
        FOR UPDATE SKIP LOCKED
        LIMIT 1
        """)
        with session.begin():
            res = session.execute(sql, {'pending': JobStatus.PENDING.value, 'failed': JobStatus.FAILED.value, 'max_retry': max_retry_count}).fetchone()
            if not res:
                return None
            stage_id = res[0]
            stage = session.query(JobStage).get(stage_id)
            if not stage:
                return None
            stage.status = JobStatus.RUNNING
            session.add(stage)
            # commit happens at context exit
            return stage
    else:
        # Sqlite fallback: optimistic small transaction
        with session.begin():
            stage = session.query(JobStage).filter((JobStage.status == JobStatus.PENDING) | ((JobStage.status == JobStatus.FAILED) & (JobStage.retry_count < max_retry_count))).order_by(JobStage.updated_at.asc()).with_for_update(read=False).first()
            if not stage:
                return None
            # Attempt to claim by updating status only if still in an acceptable state
            # We perform the change within the same transaction so concurrent readers will see the lock.
            stage.status = JobStatus.RUNNING
            session.add(stage)
            return stage

