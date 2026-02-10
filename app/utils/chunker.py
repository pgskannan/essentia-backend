from typing import List

# Token estimation helper: naive word->token approx (4 chars ~ 1 token)

def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def chunk_text(text: str, target_tokens: int = 1500, overlap_tokens: int = 200) -> List[str]:
    """Deterministic chunking: splits text into chunks by paragraphs while keeping token budget.

    - Joins paragraphs until reaching target_tokens
    - Ensures overlap between chunks
    """
    paras = [p.strip() for p in text.split('\n\n') if p.strip()]
    chunks = []
    i = 0
    while i < len(paras):
        j = i
        cur = []
        cur_tokens = 0
        while j < len(paras):
            p = paras[j]
            t = estimate_tokens(p)
            if cur_tokens + t > target_tokens and cur:
                break
            cur.append(p)
            cur_tokens += t
            j += 1
        chunk_text = '\n\n'.join(cur)
        chunks.append(chunk_text)
        if j >= len(paras):
            break
        # overlap: move i to include overlap_tokens worth of text from end
        overlap_count = 0
        k = j - 1
        while k >= i and overlap_count < overlap_tokens:
            overlap_count += estimate_tokens(paras[k])
            k -= 1
        i = max(i + 1, k + 1)
    return chunks
