import re
from typing import Dict, Any

class TextCleaner:
    """Clean raw book text.

    Responsibilities:
    - Remove headers/footers/page numbers
    - Remove common footnote markers
    - Remove index/references sections heuristically
    - Normalize whitespace
    """

    _page_num_re = re.compile(r"^\s*\d+\s*$", re.MULTILINE)
    _footer_header_re = re.compile(r"^\s*[A-Za-z\-\_\|\s]{1,100}\s*$", re.MULTILINE)
    _footnote_marker_re = re.compile(r"\[\d+\]|\(\d+\)|\d+\.")

    def clean_book(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        text = raw.get("text", "")

        # Normalize line endings
        text = text.replace("\r\n", "\n").replace("\r", "\n")

        # Remove page numbers that occupy their own line
        text = self._page_num_re.sub("", text)

        # Remove common header/footer-like short lines (heuristic)
        lines = text.split("\n")
        cleaned_lines = []
        for i, line in enumerate(lines):
            stripped = line.strip()
            # heuristics: very short lines that are alphabetic may be headers/footers
            if len(stripped) <= 40 and (stripped.isalpha() or set(stripped).issubset(set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz -—_"))):
                # skip if neighboring lines are empty or numeric (likely page header/footer)
                prev_empty = (i == 0) or (not lines[i-1].strip())
                next_empty = (i == len(lines)-1) or (not lines[i+1].strip())
                if prev_empty or next_empty:
                    continue
            cleaned_lines.append(line)
        text = "\n".join(cleaned_lines)

        # Remove common footnote markers inline
        text = self._footnote_marker_re.sub("", text)

        # Remove 'Index' or 'References' sections: naive split
        lower = text.lower()
        for marker in ("index\n", "references\n", "bibliography\n", "acknowledgements\n"):
            idx = lower.find(marker)
            if idx != -1 and idx > 1000:  # only if occurs later in book
                text = text[:idx]
                break

        # Normalize multiple blank lines
        text = re.sub(r"\n{3,}", "\n\n", text)

        return {"text": text, "metadata": raw.get("metadata", {})}
