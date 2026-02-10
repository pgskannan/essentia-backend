import json
from jsonschema import validate, ValidationError
from app.validation.schemas import CHUNK_SUMMARY_SCHEMA, CHAPTER_SUMMARY_SCHEMA, BOOK_SUMMARY_SCHEMA, ACTION_EXTRACTION_SCHEMA

SCHEMA_MAP = {
    'chunk_summary': CHUNK_SUMMARY_SCHEMA,
    'chapter_summary': CHAPTER_SUMMARY_SCHEMA,
    'book_summary': BOOK_SUMMARY_SCHEMA,
    'action_extraction': ACTION_EXTRACTION_SCHEMA
}


def validate_response(kind: str, obj):
    schema = SCHEMA_MAP.get(kind)
    if not schema:
        raise ValueError('unknown schema kind')
    try:
        # if obj is string, try to parse
        if isinstance(obj, str):
            parsed = json.loads(obj)
        else:
            parsed = obj
        validate(instance=parsed, schema=schema)
        return parsed
    except (ValidationError, json.JSONDecodeError) as e:
        raise e
