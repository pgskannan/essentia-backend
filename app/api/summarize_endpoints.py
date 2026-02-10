from fastapi import APIRouter, BackgroundTasks, HTTPException
from app.services.summarizer import SummarizerService

router = APIRouter()


@router.post("/books/{book_id}/summarize")
async def summarize_book(book_id: str, background_tasks: BackgroundTasks):
    """
    Legacy/manual summarization trigger.

    NOTE:
    - The production pipeline already handles summarization asynchronously.
    - This endpoint is kept for backward compatibility and safety.
    - No in-memory state is used.
    """

    service = SummarizerService()

    # Schedule summarization safely in background
    background_tasks.add_task(_run_summarization, book_id, service)

    return {"job": "summarization_started"}


async def _run_summarization(book_id: str, service: SummarizerService):
    """
    Background summarization task.

    This function delegates all work to the SummarizerService,
    which is responsible for:
    - Fetching persisted artifacts
    - Writing summaries back to storage
    """

    try:
        # All state is handled inside the service (DB + artifacts)
        await service.run_full_summarization(book_id)

    except Exception as exc:
        # We intentionally swallow errors here to avoid crashing the server.
        # Failures are recorded at the job/stage level by the pipeline.
        print(f"[summarization] failed for book_id={book_id}: {exc}")