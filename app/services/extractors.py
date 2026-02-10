from typing import Dict, Any
import os

class BaseExtractor:
    def extract(self, path: str) -> Dict[str, Any]:
        raise NotImplementedError()

class TxtExtractor(BaseExtractor):
    def extract(self, path: str) -> Dict[str, Any]:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()
        return {"text": text, "metadata": {"source": path}}

    def stream_extract(self, path: str):
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            buf = []
            for line in f:
                buf.append(line)
                if line.strip() == "":
                    yield "".join(buf)
                    buf = []
            if buf:
                yield "".join(buf)

class EpubExtractor(BaseExtractor):
    def extract(self, path: str):
        try:
            from ebooklib import epub
        except Exception as e:
            raise RuntimeError("ebooklib is required to extract EPUB files")
        book = epub.read_epub(path)
        items = []
        for item in book.get_items():
            if item.get_type() == 9:  # DOCUMENT
                try:
                    content = item.get_content().decode("utf-8")
                except Exception:
                    content = item.get_content().decode(errors="ignore")
                items.append(content)
        # naive concatenation
        text = "\n\n".join(items)
        return {"text": text, "metadata": {"source": path}}

    def stream_extract(self, path: str):
        try:
            from ebooklib import epub
        except Exception as e:
            raise RuntimeError("ebooklib is required to extract EPUB files")
        book = epub.read_epub(path)
        for item in book.get_items():
            if item.get_type() == 9:
                try:
                    content = item.get_content().decode("utf-8")
                except Exception:
                    content = item.get_content().decode(errors="ignore")
                yield content

class PdfExtractor(BaseExtractor):
    def extract(self, path: str):
        try:
            from pdfminer.high_level import extract_text
        except Exception:
            raise RuntimeError("pdfminer.six is required to extract PDF files")
        text = extract_text(path)
        return {"text": text, "metadata": {"source": path}}

    def stream_extract(self, path: str):
        try:
            from pdfminer.high_level import extract_text_to_fp
            from pdfminer.layout import LAParams
        except Exception:
            raise RuntimeError("pdfminer.six is required to extract PDF files")
        from io import StringIO
        laparams = LAParams()
        with open(path, 'rb') as fh:
            # pdfminer doesn't provide a simple page iterator in high-level API, so using a page-by-page approach is more involved.
            # Use a workaround: extract by page by setting page_numbers in loop
            from pdfminer.pdfpage import PDFPage
            from pdfminer.pdfinterp import PDFResourceManager
            from pdfminer.converter import TextConverter
            for page_number, page in enumerate(PDFPage.get_pages(fh)):
                fh.seek(0)
                rsrcmgr = PDFResourceManager()
                retstr = StringIO()
                device = TextConverter(rsrcmgr, retstr, laparams=laparams)
                extract_text_to_fp(fh, retstr, laparams=laparams, page_numbers=[page_number])
                page_text = retstr.getvalue()
                device.close()
                retstr.close()
                yield page_text

class ExtractorFactory:
    @staticmethod
    def for_path(path: str) -> BaseExtractor:
        _, ext = os.path.splitext(path.lower())
        if ext in (".txt",):
            return TxtExtractor()
        if ext in (".epub",):
            return EpubExtractor()
        if ext in (".pdf",):
            return PdfExtractor()
        raise RuntimeError("Unsupported file type")
