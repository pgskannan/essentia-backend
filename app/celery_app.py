import os
from celery import Celery

# Use environment variables to configure broker and backend so deployers can choose Redis or RabbitMQ
BROKER_URL = os.environ.get('CELERY_BROKER_URL', 'redis://localhost:6379/0')
RESULT_BACKEND = os.environ.get('CELERY_RESULT_BACKEND', BROKER_URL)

celery_app = Celery('essentia', broker=BROKER_URL, backend=RESULT_BACKEND)

# Default task settings: acknowledge after successful execution (acks_late) and worker prefetch tuning
celery_app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=int(os.environ.get('CELERY_PREFETCH_MULTIPLIER', '1')),
    task_time_limit=int(os.environ.get('CELERY_TASK_TIME_LIMIT', '300')),
    task_soft_time_limit=int(os.environ.get('CELERY_TASK_SOFT_TIME_LIMIT', '240')),
)

# Import tasks to register them
# Tasks are defined in app.tasks
try:
    import app.tasks  # noqa: F401
except Exception:
    # Import errors will surface when running Celery; allow module import during test/static analysis
    pass
