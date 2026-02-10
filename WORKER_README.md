Running Celery workers for Essentia

Overview
- This project uses Celery to run stateless workers that claim and process individual job stages.
- Claiming uses Postgres 'FOR UPDATE SKIP LOCKED' to ensure only one worker processes a stage at a time. Sqlite falls back to optimistic locking for local development.

Environment variables
- CELERY_BROKER_URL: broker URL (default redis://localhost:6379/0)
- CELERY_RESULT_BACKEND: result backend (defaults to CELERY_BROKER_URL)
- CELERY_PREFETCH_MULTIPLIER: worker prefetch multiplier (default 1)
- CELERY_TASK_TIME_LIMIT / CELERY_TASK_SOFT_TIME_LIMIT: task timeouts
- ESSENTIA_DB_URL: database URL (e.g. postgres://... )

Install
- pip install -r requirements.txt

Start broker (example with redis)
- docker run -p 6379:6379 -d redis:7

Start multiple workers (example)
- CELERY_BROKER_URL=redis://localhost:6379/0 celery -A app.celery_app.celery_app worker --concurrency=4 --loglevel=info

Scheduling the task
- The provided task is `process_next_stage`. It can be scheduled periodically using celery beat or an external scheduler.
- Example (ad-hoc): run the task in a loop from a supervisor process or use `celery beat`/`systemd` to enqueue it every few seconds.

Multi-worker execution flow (example)
1. Worker A and Worker B both attempt to run `process_next_stage`.
2. Each task opens a DB session and calls `claim_next_stage()`.
3. Postgres `FOR UPDATE SKIP LOCKED` ensures only one worker obtains the row; the other gets the next available or none.
4. The claiming worker sets the stage status to RUNNING and commits the transaction.
5. The worker runs StageProcessor.process which performs the stage's work and marks SUCCESS or FAILED.
6. If FAILED, the job stage's retry_count is incremented and Celery may retry the task with exponential backoff.
7. Because tasks use `acks_late=True`, if a worker process crashes mid-task the broker will requeue the task for another worker to pick up.

Notes on rate limits and backpressure
- Configure `CELERY_PREFETCH_MULTIPLIER=1` so each worker only fetches one unacknowledged task at a time.
- Use broker-side rate limits or implement custom throttling in StageProcessor when invoking external LLM/APIs.
- Celery `soft_time_limit` and `time_limit` prevent runaway tasks; tune them based on typical stage duration.

Troubleshooting
- If using sqlite locally, concurrency guarantees are weaker. Use Postgres in production for correct SKIP LOCKED semantics.
