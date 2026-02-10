#!/usr/bin/env python3
"""
Tiny CLI wrapper to enqueue a re-render of missing/failed audio parts for a job.

Usage:
  python3 re_render_audio.py <job_id> [--section-id SECTION_ID]

Notes:
- This script contains no business logic: it enqueues the existing Celery task `re_render_failed_audio_parts_task`.
- The optional --section-id is accepted for future use but currently ignored by the queued task.
- Ensure PYTHONPATH includes the `backend` package root (the script adds it automatically).
"""
import os
import sys
import argparse

# Add backend dir to path so imports work when run from repo root
script_dir = os.path.dirname(os.path.abspath(__file__))
backend_root = os.path.normpath(os.path.join(script_dir, '..'))
if backend_root not in sys.path:
    sys.path.insert(0, backend_root)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Enqueue re-render of missing/failed audio parts for a job')
    parser.add_argument('job_id', help='Job ID to re-render audio for')
    parser.add_argument('--section-id', dest='section_id', help='(Optional) section id to re-render — currently ignored (no business logic)')
    args = parser.parse_args(argv)

    job_id = args.job_id
    section_id = args.section_id

    # Import Celery task and enqueue
    try:
        from app.tasks import re_render_failed_audio_parts_task
    except Exception as e:
        print('ERROR: failed to import re_render task:', e)
        print('Ensure you run this script with the repository root as working dir, or set PYTHONPATH to include backend/ (e.g. PYTHONPATH=backend)')
        return 2

    if section_id:
        print(f'Note: --section-id provided ({section_id}) but currently ignored by task; enqueuing job-level re-render for job {job_id}.')

    try:
        res = re_render_failed_audio_parts_task.delay(job_id)
        print(f'Enqueued re-render task: id={res.id} for job_id={job_id}')
        print('Task is executing asynchronously; check your Celery worker logs for progress.')
        return 0
    except Exception as e:
        print('ERROR: failed to enqueue Celery task:', e)
        print('If you do not have a broker or want to run synchronously, you can call the helper directly:')
        print('  PYTHONPATH=backend python3 -c "from app.audio.re_render import re_render_failed_audio_parts; print(re_render_failed_audio_parts(\'{}\'))"'.format(job_id))
        return 3


if __name__ == '__main__':
    sys.exit(main())
