Essentia Backend - Sprint 1

Purpose
- Foundation for book ingestion, extraction and preprocessing.
- Supports EPUB, text-based PDF, and TXT files.

How to run (local dev)

1) Create a Python 3.11+ virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

2) Run the app

```bash
uvicorn app.main:app --reload
```

Project layout
- app/
  - main.py               # FastAPI entrypoint
  - api/
    - endpoints.py       # Upload & job endpoints
  - services/
    - ingest.py          # BookIngestionService orchestrator
    - extractors.py      # EPUB/PDF/TXT extractor implementations
    - cleaner.py         # TextCleaner (headers/footers/footnotes/page numbers)
    - detector.py        # Chapter/Section detector heuristics
  - models/
    - schemas.py         # Pydantic models for Book/Chapter/Section
  - utils/
    - chunker.py         # deterministic chunk prep helper

Design notes
- No AI calls in sprint 1.
- All heavy dependencies (pdfminer, ebooklib) are lazily imported with helpful errors.
- Storage: Local filesystem by default; S3 adapters can be added later.

Next steps
- Add persistence (Postgres migrations) and queue (Celery/RQ) in Sprint 2.
- Add tests and CI.
