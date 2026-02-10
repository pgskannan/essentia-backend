from pydantic import BaseModel
from typing import List, Optional

class ChunkSummary(BaseModel):
    id: str
    chunk_index: int
    key_idea: str
    supporting_arguments: List[str]
    examples: List[str]
    actionable_insight: Optional[str]

class ChapterSynthesis(BaseModel):
    id: str
    chapter_index: int
    chapter_key_idea: str
    key_insights: List[dict]
    merged_examples: List[str]
    actions: List[str]

class BookDistillation(BaseModel):
    id: str
    core_thesis: str
    key_ideas: List[dict]
    patterns_and_contradictions: List[str]
    suggested_actions_summary: List[str]

class ActionExtraction(BaseModel):
    id: str
    habits: List[str]
    frameworks: List[str]
    steps: List[str]
    warnings: List[str]
