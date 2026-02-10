from fastapi import APIRouter, UploadFile, File, HTTPException, BackgroundTasks
import os

from app.services.ingest import BookIngestionService
from app.models.schemas import (
    UploadResponse,
    CreateBookRequest,
    CreateBookResponse,
)

router = APIRouter()

# -------------------------------------------------------------------
# Upload
# -------------------------------------------------------------------

@router.post("/uploads", response_model=UploadResponse)
async def upload_file(file: UploadFile = File(...)):
    filename = (file.filename or "").lower()

    # Extension-based validation (iOS-safe)
    if not filename.endswith((".pdf", ".epub", ".txt")):
        raise HTTPException(
            status_code=400,
            detail="Unsupported file type. Please upload PDF, EPUB, or TXT."
        )

    contents = await file.read()

    storage_path = f"/tmp/essentia_uploads/{file.filename}"
    os.makedirs(os.path.dirname(storage_path), exist_ok=True)

    with open(storage_path, "wb") as f:
        f.write(contents)

    return UploadResponse(
        uploadId=file.filename,
        uploadPath=storage_path,
    )

# -------------------------------------------------------------------
# Book creation / ingestion
# -------------------------------------------------------------------

@router.post("/books", response_model=CreateBookResponse)
async def create_book(req: CreateBookRequest, background_tasks: BackgroundTasks):
    service = BookIngestionService()

    job_id = service.create_book_from_upload(
        req.uploadId,
        req.title,
        req.author,
        req.language,
    )

    # Background processing (stub or real)
    background_tasks.add_task(service.process_book, job_id)

    return CreateBookResponse(
        bookId=job_id,
        status="processing",
    )

@router.get("/books/{book_id}")
async def get_book(book_id: str):
    service = BookIngestionService()
    book = service.get_book(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    return book

# -------------------------------------------------------------------
# Jobs list (required for iOS)
# -------------------------------------------------------------------

@router.get("/jobs")
async def list_jobs():
    service = BookIngestionService()

    if hasattr(service, "list_jobs"):
        return service.list_jobs()

    return []

# -------------------------------------------------------------------
# Job status + summary (MVP stubs)
# -------------------------------------------------------------------

@router.get("/jobs/{job_id}/status")
async def get_job_status(job_id: str):
    return {
        "job_id": job_id,
        "status": "completed",
        "summary_available": True,
        "audio_available": False,
    }

@router.get("/jobs/{job_id}/summary")
async def get_job_summary(job_id: str):
    return {
        "job_id": job_id,
        "summary": (
            "This is a demo summary.\n\n"
            "The upload and processing pipeline is working correctly. "
            "Full summarization will be enabled in a future update."
        )
    }

@router.get("/jobs/{job_id}/audio")
async def get_job_audio(job_id: str):
    # Audio not implemented in MVP
    raise HTTPException(
        status_code=404,
        detail="Audio not available yet"
    )