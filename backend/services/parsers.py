"""Text extraction from PDF, DOCX, and images with OCR fallback via Datalab."""
import os
import io
import logging
import tempfile
import requests
from pathlib import Path
from typing import List, Dict, Optional

logger = logging.getLogger("pactpilot.parsers")


def extract_text_from_pdf(file_bytes: bytes) -> List[Dict]:
    """Extract text from a PDF. Returns list of {page: int, text: str}."""
    import pypdf
    pages = []
    try:
        reader = pypdf.PdfReader(io.BytesIO(file_bytes))
        for i, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            pages.append({"page": i + 1, "text": text.strip()})
    except Exception as e:
        logger.error(f"pypdf extraction failed: {e}")
    return pages


def extract_text_from_docx(file_bytes: bytes) -> List[Dict]:
    """Extract text from a DOCX. Returns list of {page: int, text: str}."""
    import docx
    pages = []
    try:
        doc = docx.Document(io.BytesIO(file_bytes))
        full_text = "\n".join([p.text for p in doc.paragraphs if p.text.strip()])
        # DOCX doesn't have real pages; treat entire doc as page 1
        # Split into ~3000 char pseudo-pages for better chunking
        chunk_size = 3000
        for i in range(0, len(full_text), chunk_size):
            pages.append({"page": i // chunk_size + 1, "text": full_text[i:i + chunk_size].strip()})
        if not pages:
            pages.append({"page": 1, "text": full_text})
    except Exception as e:
        logger.error(f"DOCX extraction failed: {e}")
    return pages


def is_scanned_pdf(pages: List[Dict], threshold: int = 50) -> bool:
    """Detect if PDF is scanned (low extractable text)."""
    if not pages:
        return True
    total_chars = sum(len(p["text"]) for p in pages)
    avg_chars = total_chars / len(pages) if pages else 0
    return avg_chars < threshold


def extract_text_with_datalab_ocr(file_bytes: bytes, filename: str) -> List[Dict]:
    """Use Datalab.to API for OCR on scanned PDFs or images."""
    api_key = os.getenv("DATALAB_API_KEY", "")
    base_url = os.getenv("DATALAB_BASE_URL", "https://www.datalab.to/api/v1")

    if not api_key:
        logger.warning("DATALAB_API_KEY not set, returning empty OCR result")
        return [{"page": 1, "text": "[OCR not available - DATALAB_API_KEY not configured]"}]

    url = f"{base_url}/marker"
    headers = {"X-Api-Key": api_key}

    try:
        with tempfile.NamedTemporaryFile(suffix=Path(filename).suffix, delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name

        with open(tmp_path, "rb") as f:
            resp = requests.post(
                url,
                files={"file": (filename, f)},
                data={"output_format": "markdown", "force_ocr": True},
                headers=headers,
                timeout=120,
            )

        os.unlink(tmp_path)

        if resp.status_code == 200:
            data = resp.json()
            # Check if it's an async request
            if "request_check_url" in data:
                # Poll for result
                check_url = data["request_check_url"]
                import time
                for _ in range(60):
                    time.sleep(3)
                    check_resp = requests.get(check_url, headers=headers, timeout=30)
                    if check_resp.status_code == 200:
                        check_data = check_resp.json()
                        if check_data.get("status") == "complete":
                            markdown_text = check_data.get("markdown", "")
                            return _split_markdown_to_pages(markdown_text)
                    elif check_resp.status_code != 202:
                        break
                return [{"page": 1, "text": "[OCR processing timed out]"}]
            else:
                markdown_text = data.get("markdown", "") or data.get("text", "")
                return _split_markdown_to_pages(markdown_text)
        else:
            logger.error(f"Datalab OCR failed: {resp.status_code} {resp.text[:200]}")
            return [{"page": 1, "text": f"[OCR failed: {resp.status_code}]"}]
    except Exception as e:
        logger.error(f"Datalab OCR exception: {e}")
        return [{"page": 1, "text": f"[OCR error: {str(e)}]"}]


def _split_markdown_to_pages(text: str) -> List[Dict]:
    """Split OCR markdown output into pseudo-pages."""
    if not text:
        return [{"page": 1, "text": ""}]
    # Try to split by page markers if present
    pages = []
    parts = text.split("\n---\n")
    if len(parts) <= 1:
        # No page breaks, chunk by size
        chunk_size = 3000
        for i in range(0, len(text), chunk_size):
            pages.append({"page": i // chunk_size + 1, "text": text[i:i + chunk_size].strip()})
    else:
        for i, part in enumerate(parts):
            if part.strip():
                pages.append({"page": i + 1, "text": part.strip()})
    return pages if pages else [{"page": 1, "text": text}]


def extract_text(file_bytes: bytes, filename: str) -> List[Dict]:
    """Main extraction entry point. Decides PDF vs DOCX vs Image and applies OCR if needed."""
    ext = Path(filename).suffix.lower()

    if ext in (".png", ".jpg", ".jpeg", ".tiff", ".bmp", ".webp"):
        logger.info(f"Image file detected, using OCR for {filename}")
        return extract_text_with_datalab_ocr(file_bytes, filename)

    if ext == ".docx":
        logger.info(f"DOCX file detected: {filename}")
        return extract_text_from_docx(file_bytes)

    if ext == ".pdf":
        logger.info(f"PDF file detected: {filename}")
        pages = extract_text_from_pdf(file_bytes)
        if is_scanned_pdf(pages):
            logger.info(f"Scanned/low-text PDF detected, falling back to OCR for {filename}")
            return extract_text_with_datalab_ocr(file_bytes, filename)
        return pages

    if ext == ".txt":
        text = file_bytes.decode("utf-8", errors="replace")
        return [{"page": 1, "text": text}]

    logger.warning(f"Unsupported file type: {ext}")
    return [{"page": 1, "text": f"[Unsupported file type: {ext}]"}]
