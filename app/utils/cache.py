import hashlib
import json
import os
from typing import Optional

CACHE_DIR = os.environ.get("ESSENTIA_CACHE_DIR", "/tmp/essentia_cache")
os.makedirs(CACHE_DIR, exist_ok=True)


def _key_for(data: str, prompt_hash: str, model: str) -> str:
    h = hashlib.sha256((data + prompt_hash + model).encode('utf-8')).hexdigest()
    return os.path.join(CACHE_DIR, h + ".json")


def get_cached(data: str, prompt_hash: str, model: str) -> Optional[dict]:
    path = _key_for(data, prompt_hash, model)
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return None


def set_cached(data: str, prompt_hash: str, model: str, value: dict):
    path = _key_for(data, prompt_hash, model)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(value, f)
    return path


def prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode('utf-8')).hexdigest()
