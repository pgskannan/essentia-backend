CHUNK_SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "key_idea": {"type": "string"},
        "supporting_arguments": {"type": "array", "items": {"type": "string"}},
        "examples": {"type": "array", "items": {"type": "string"}},
        "actionable_insight": {"type": ["string", "null"]}
    },
    "required": ["key_idea"],
    "additionalProperties": False
}

CHAPTER_SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "chapter_key_idea": {"type": "string"},
        "key_insights": {"type": "array", "items": {"type": "object"}},
        "merged_examples": {"type": "array", "items": {"type": "string"}},
        "actions": {"type": "array", "items": {"type": "string"}}
    },
    "required": ["chapter_key_idea"],
    "additionalProperties": False
}

BOOK_SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "core_thesis": {"type": "string"},
        "key_ideas": {"type": "array", "items": {"type": "object"}},
        "patterns_and_contradictions": {"type": "array", "items": {"type": "string"}},
        "suggested_actions_summary": {"type": "array", "items": {"type": "string"}}
    },
    "required": ["core_thesis"],
    "additionalProperties": False
}

ACTION_EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "habits": {"type": "array", "items": {"type": "string"}},
        "frameworks": {"type": "array", "items": {"type": "string"}},
        "steps": {"type": "array", "items": {"type": "string"}},
        "warnings": {"type": "array", "items": {"type": "string"}}
    },
    "required": [],
    "additionalProperties": False
}
