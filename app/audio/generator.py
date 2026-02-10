import hashlib
from typing import List, Dict, Any, Optional
from app.storage.artifact_store import ArtifactStore
import re
import textwrap

# AudioScriptGenerator creates a spoken-friendly script and splits it into sections.
# The implementation here is deterministic and rule-based (temperature=0 style).
# For production you can replace this with an LLM-based generator that follows the same rules.

class AudioScriptGenerator:
    """Generates a listenable audio script from book and chapter summaries and actions.

    Output format:
    {
      'script_text': <full_script_text>,
      'sections': [
        {'index': 0, 'title': 'Introduction', 'text': '...', 'section_id': '<hash>', 'part_index': 0, 'part_count': 1},
        {'index': 1, 'title': 'Chapter 1', 'text': '...', 'section_id': '<hash>', 'part_index': 0, 'part_count': 2},
        {'index': 2, 'title': 'Chapter 1', 'text': '...', 'section_id': '<hash>', 'part_index': 1, 'part_count': 2},
        ...
      ]
    }
    """

    @staticmethod
    def _short_sentences(text: str, max_words: int = 14) -> List[str]:
        # Very simple sentence splitter that attempts to keep sentences short.
        words = text.replace('\n', ' ').split()
        if not words:
            return []
        parts = []
        cur = []
        for w in words:
            cur.append(w)
            if len(cur) >= max_words:
                parts.append(' '.join(cur) + '.')
                cur = []
        if cur:
            parts.append(' '.join(cur) + '.')
        return parts

    @staticmethod
    def _make_section_text(sentences: List[str]) -> str:
        # Join sentences using spoken-style pauses (period + space) - no bullets or headings.
        return ' '.join(sentences)

    @staticmethod
    def _hash_section(text: str, voice: Optional[str], rate: Optional[float]) -> str:
        h = hashlib.sha256()
        h.update(text.encode('utf-8'))
        if voice:
            h.update(voice.encode('utf-8'))
        if rate is not None:
            h.update(str(rate).encode('utf-8'))
        return h.hexdigest()

    @staticmethod
    def _split_text_into_paragraphs(text: str) -> List[str]:
        # Split on double newlines or single newlines when appropriate
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        if not paras:
            return [text.strip()]
        return paras

    @staticmethod
    def _split_paragraph_into_sentences(paragraph: str) -> List[str]:
        # Conservative sentence splitter using punctuation followed by whitespace
        sentences = re.split(r'(?<=[.!?])\s+', paragraph.strip())
        # Filter empty
        return [s.strip() for s in sentences if s.strip()]

    @classmethod
    def _split_section_into_parts(cls, text: str, max_chars: int = 2500) -> List[str]:
        text = text.strip()
        if not text:
            return ['']
        if len(text) <= max_chars:
            return [text]

        parts: List[str] = []
        # First try to split by paragraphs
        paras = cls._split_text_into_paragraphs(text)
        cur = ''
        for p in paras:
            if not cur:
                if len(p) <= max_chars:
                    cur = p
                else:
                    # Paragraph too large: split by sentences
                    sents = cls._split_paragraph_into_sentences(p)
                    buf = ''
                    for s in sents:
                        if not buf:
                            buf = s
                        elif len(buf) + 1 + len(s) <= max_chars:
                            buf = buf + ' ' + s
                        else:
                            parts.append(buf)
                            buf = s
                    if buf:
                        parts.append(buf)
                    cur = ''
            else:
                # try to append paragraph to cur
                if len(cur) + 2 + len(p) <= max_chars:
                    cur = cur + '\n\n' + p
                else:
                    parts.append(cur)
                    # start new current with p (may be large)
                    if len(p) <= max_chars:
                        cur = p
                    else:
                        sents = cls._split_paragraph_into_sentences(p)
                        buf = ''
                        for s in sents:
                            if not buf:
                                buf = s
                            elif len(buf) + 1 + len(s) <= max_chars:
                                buf = buf + ' ' + s
                            else:
                                parts.append(buf)
                                buf = s
                        if buf:
                            parts.append(buf)
                        cur = ''
        if cur:
            parts.append(cur)

        # As a final fallback, if any part is still > max_chars (due to no sentence breaks), chunk by words
        final_parts: List[str] = []
        for part in parts:
            if len(part) <= max_chars:
                final_parts.append(part)
                continue
            # break into word-wrapped chunks
            words = part.split()
            buf = []
            cur_len = 0
            for w in words:
                if cur_len + len(w) + (1 if cur_len else 0) <= max_chars:
                    buf.append(w)
                    cur_len += (len(w) + (1 if cur_len else 0))
                else:
                    final_parts.append(' '.join(buf))
                    buf = [w]
                    cur_len = len(w)
            if buf:
                final_parts.append(' '.join(buf))
        return final_parts

    @classmethod
    def generate(cls, book_summary: str, chapter_summaries: List[Dict[str, Any]], actions: List[str], title: Optional[str] = None, voice: Optional[str] = None, rate: Optional[float] = None, max_chunk_chars: int = 2500) -> Dict[str, Any]:
        sections = []
        idx = 0

        # Intro / signposting
        intro_lines = []
        if title:
            intro_lines.append(f"This is a concise audio summary of '{title}'.")
        if book_summary:
            intro_lines.append("First, a short distillation of the whole book.")
            intro_lines.extend(cls._short_sentences(book_summary, max_words=14))
        else:
            intro_lines.append("This audio summary highlights the main ideas.")

        intro_text = cls._make_section_text(intro_lines)
        sections.append({'index': idx, 'title': 'Introduction', 'text': intro_text})
        idx += 1

        # Chapter summaries
        if chapter_summaries:
            for i, cs in enumerate(chapter_summaries):
                if isinstance(cs, dict):
                    raw = cs.get('chapter_key_idea') or ' '.join([ki.get('idea','') for ki in cs.get('key_insights',[])])
                else:
                    raw = str(cs)
                lead = f"Next, the key ideas from chapter {i+1}."
                lines = [lead]
                lines.extend(cls._short_sentences(raw or '', max_words=12))
                text = cls._make_section_text(lines)
                sections.append({'index': idx, 'title': f'Chapter {i+1}', 'text': text})
                idx += 1

        # Actions / closing
        if actions:
            lead = "Finally, suggested actions and takeaways."
            act_lines = [lead]
            for a in actions:
                act_lines.extend(cls._short_sentences(a, max_words=12))
            act_text = cls._make_section_text(act_lines)
            sections.append({'index': idx, 'title': 'Actions', 'text': act_text})
            idx += 1

        # Build full script by concatenating sections with clear transitions
        full = []
        for s in sections:
            full.append(s['text'])
        script_text = '\n\n'.join(full)

        # Now split sections into audio-safe parts if necessary
        part_sections: List[Dict[str, Any]] = []
        global_index = 0
        for s in sections:
            parts = cls._split_section_into_parts(s['text'], max_chars=max_chunk_chars)
            part_count = len(parts)
            for pi, ptext in enumerate(parts):
                part_section_id = cls._hash_section(ptext + f"|part:{pi}", voice, rate)
                part_sections.append({
                    'index': global_index,
                    'title': s['title'],
                    'text': ptext,
                    'section_id': part_section_id,
                    'parent_index': s['index'],
                    'part_index': pi,
                    'part_count': part_count
                })
                global_index += 1

        return {'script_text': script_text, 'sections': part_sections}
