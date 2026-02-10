from fastapi import FastAPI
from app.api.endpoints import router as api_router
from app.api.summarize_endpoints import router as summarize_router

app = FastAPI(title="Essentia Ingest Service", version="0.1.0")
app.include_router(api_router, prefix="/v1")
app.include_router(summarize_router, prefix="/v1")

@app.get("/health")
async def health():
    return {"status": "ok"}
