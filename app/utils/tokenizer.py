try:
    import tiktoken
    def estimate_tokens(text: str, model: str = 'gpt-4') -> int:
        try:
            enc = tiktoken.encoding_for_model(model)
        except Exception:
            enc = tiktoken.get_encoding('cl100k_base')
        return len(enc.encode(text))
except Exception:
    # fallback
    def estimate_tokens(text: str, model: str = 'default') -> int:
        return max(1, len(text) // 4)
