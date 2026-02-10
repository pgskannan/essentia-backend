import re
from typing import Dict, Any, List
from app.models.schemas import Chapter, Section, ProcessedBook

class ChapterDetector:
    """Detect chapters and sections using headings, TOC patterns and heuristics.

    Heuristics:
    - Look for lines that are all-caps or Title Case and appear near start of line
    - Look for 'Chapter' followed by number/roman numerals
    - Use 'Chapter X' or numbering as strong indicator
    - Fallback: split by large headings (blank lines before/after and short line length)
    """

    _chapter_re = re.compile(r"^(chapter\s+\d+|chapter\s+[ivx]+)\.?:?\s*(.*)$", re.IGNORECASE)
    _heading_like = re.compile(r"^[A-Z0-9][A-Za-z0-9\s\-\:\,]{0,80}$")

    def detect_chapters(self, cleaned: Dict[str, Any]) -> ProcessedBook:
        text = cleaned.get("text", "")
        lines = text.split("\n")

        chapters: List[Chapter] = []
        current_title = None
        buffer_lines: List[str] = []
        chapter_index = 0

        def flush_chapter():
            nonlocal chapter_index, buffer_lines, current_title
            if not buffer_lines:
                return
            content = "\n".join(buffer_lines).strip()
            sections = self._detect_sections(content)
            title = current_title or f"Chapter {chapter_index+1}"
            chapters.append(Chapter(id=f"{chapter_index}", title=title, sections=sections))
            buffer_lines = []
            chapter_index += 1
            current_title = None

        for i, line in enumerate(lines):
            s = line.strip()
            if not s:
                buffer_lines.append(line)
                continue
            m = self._chapter_re.match(s)
            if m:
                # start new chapter
                flush_chapter()
                current_title = m.group(0).strip()
                continue
            # heading-like line heuristics
            if len(s) < 100 and self._heading_like.match(s) and s.upper() == s:
                # treat as heading
                flush_chapter()
                current_title = s
                continue
            buffer_lines.append(line)

        # flush final
        flush_chapter()

        book = ProcessedBook(id="book-1", title=cleaned.get("metadata", {}).get("title"), chapters=chapters)
        return book

    def _detect_sections(self, chapter_text: str) -> List[Section]:
        # naive split: sections separated by two or more blank lines or by subtitle-like short lines
        parts = re.split(r"\n\s*\n\s*\n", chapter_text)
        sections = []
        for i, p in enumerate(parts):
            text = p.strip()
            if not text:
                continue
            # first line as potential section title
            first_line = text.split("\n", 1)[0].strip()
            if len(first_line) < 120 and first_line.endswith(":"):
                title = first_line.rstrip(":")
                body = text.split("\n", 1)[1] if "\n" in text else ""
            else:
                title = None
                body = text
            sections.append(Section(id=f"{i}", title=title, text=body))
        return sections
