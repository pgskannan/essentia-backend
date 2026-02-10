from pydantic import BaseModel
from typing import List, Optional, Any

class Section(BaseModel):
    id: str
    title: Optional[str]
    text: str

class Chapter(BaseModel):
    id: str
    title: Optional[str]
    sections: List[Section]

class ProcessedBook(BaseModel):
    id: str
    title: Optional[str]
    chapters: List[Chapter]

class UploadResponse(BaseModel):
    uploadId: str
    uploadPath: str

class CreateBookRequest(BaseModel):
    uploadId: str
    title: Optional[str]
    author: Optional[str]
    language: Optional[str]

class CreateBookResponse(BaseModel):
    bookId: str
    status: str
