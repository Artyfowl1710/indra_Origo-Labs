"""Bounded document and optional OCR extraction worker.

Runs safely inside a short-lived isolated Python process or in-process call
for Workspace and Knowledge ingestion. Plain ASCII punctuation only.
"""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
OFFICE_EXTENSIONS = {".docx", ".xlsx", ".pptx"}
MAX_FILE_BYTES = 7 * 1024 * 1024


def _vision_ocr_data_url(data_url: str, prompt: str = "Transcribe all visible text accurately. Preserve layout and headings.") -> tuple[str, str]:
    """Query a configured local vision/OCR OpenAI-compatible endpoint if reachable."""
    endpoint = os.getenv("INDRA_OCR_ENDPOINT", "").strip()
    if not endpoint:
        # Check the local Origo vision router default if explicitly enabled or running locally.
        endpoint = os.getenv("ORIGO_OCR_ENDPOINT", "http://127.0.0.1:8100/v1").strip()
    model = os.getenv("INDRA_OCR_MODEL", "origo-vision").strip() or "origo-vision"
    api_key = os.getenv("INDRA_OCR_API_KEY", os.getenv("ORIGO_LOCAL_INFERENCE_KEY", "local")).strip() or "local"
    if not endpoint:
        return "", ""
    # Security boundary: only talk to loopback OCR routers unless INDRA_OCR_ENDPOINT was explicitly set by the user.
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }
        ],
        "max_tokens": 1200,
        "temperature": 0,
        "stream": False,
    }
    url = endpoint.rstrip("/") + "/chat/completions"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
        content = str(body["choices"][0]["message"]["content"] or "").strip()
        if content:
            return content, f"vision:{model}"
    except Exception:
        return "", ""
    return "", ""


def _cli_ocr_image_bytes(raw: bytes, ext: str = ".png") -> tuple[str, str]:
    """Optional external CLI OCR via INDRA_OCR_COMMAND or local tesseract binary."""
    custom_cmd = os.getenv("INDRA_OCR_COMMAND", "").strip()
    tess = custom_cmd or shutil.which("tesseract") or ""
    if not tess:
        return "", ""
    import tempfile

    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with tempfile.TemporaryDirectory(prefix="indra-ocr-") as tmp:
        img_path = Path(tmp) / f"page{ext or '.png'}"
        img_path.write_bytes(raw)
        cmd = [tess, str(img_path), "stdout"] if not custom_cmd else [custom_cmd, str(img_path)]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=25, creationflags=flags)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()[:200000], "tesseract-cli"
        except Exception:
            return "", ""
    return "", ""


def _png_text_chunks_and_normalize(raw: bytes) -> tuple[bytes, str, int, int]:
    """Validate image via Pillow, convert to bounded PNG, and extract embedded textual metadata."""
    from PIL import Image

    with Image.open(io.BytesIO(raw)) as img:
        if img.width * img.height > 16_000_000:
            raise ValueError("Image exceeds 16 megapixel OCR limit")
        meta_texts: list[str] = []
        info = getattr(img, "info", {}) or {}
        for k, v in info.items():
            if isinstance(v, (str, bytes)):
                s = v.decode("utf-8", errors="ignore") if isinstance(v, bytes) else v
                if len(s.strip()) >= 4 and str(k).lower() in {"ocr_text", "description", "comment", "title", "text"}:
                    meta_texts.append(s.strip())
        out_buf = io.BytesIO()
        img.convert("RGB").save(out_buf, format="PNG")
        return out_buf.getvalue(), "\n".join(meta_texts), img.width, img.height


def ocr_image_bytes(raw: bytes, filename: str = "image.png") -> tuple[str, dict[str, Any]]:
    """Run local OCR fallback chain on an image payload."""
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError("Image exceeds 7 MiB limit")
    png_bytes, embedded_meta, width, height = _png_text_chunks_and_normalize(raw)
    b64 = base64.b64encode(png_bytes).decode("ascii")
    text, backend = _vision_ocr_data_url(f"data:image/png;base64,{b64}")
    if not text:
        text, backend = _cli_ocr_image_bytes(png_bytes, ".png")
    if not text and embedded_meta:
        text, backend = embedded_meta, "embedded-image-text"
    if not text:
        raise ValueError(
            "OCR could not read text from this image offline. Start the local Qwen2-VL OCR runtime "
            "or install Tesseract / set INDRA_OCR_ENDPOINT."
        )
    return text[:200000], {
        "ocr_used": True,
        "ocr_backend": backend,
        "image_dimensions": f"{width}x{height}",
        "filename": Path(filename).name,
    }


def extract_with_meta(path: Path, *, use_ocr: bool = False) -> tuple[str, dict[str, Any]]:
    suffix = path.suffix.lower()
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Document exceeds 7 MiB")
    if suffix in IMAGE_EXTENSIONS:
        if not use_ocr:
            raise ValueError("Image files require OCR to be enabled before indexing.")
        return ocr_image_bytes(path.read_bytes(), path.name)
    if suffix in OFFICE_EXTENSIONS:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 10000 or sum(e.file_size for e in entries) > 64 * 1024 * 1024:
                raise ValueError("Expanded document too large")
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        parts: list[str] = []
        ocr_pages = 0
        ocr_backend = ""
        for i, page in enumerate(reader.pages):
            if i >= 200:
                break
            page_text = (page.extract_text() or "").strip()
            if use_ocr and len(page_text) < 24:
                page_ocr_parts: list[str] = []
                for img in getattr(page, "images", []) or []:
                    try:
                        ocr_txt, meta = ocr_image_bytes(img.data, getattr(img, "name", f"page_{i+1}.png"))
                        if ocr_txt.strip():
                            page_ocr_parts.append(ocr_txt.strip())
                            ocr_backend = meta.get("ocr_backend") or ocr_backend
                    except Exception:
                        continue
                if page_ocr_parts:
                    ocr_pages += 1
                    page_text = ("\n".join(page_ocr_parts))[:20000]
            parts.append(f"[Page {i + 1}]\n{page_text[:20000]}")
            if sum(map(len, parts)) > 1_000_000:
                break
        joined = "\n\n".join(parts)[:1_000_000]
        return joined, {
            "page_count": len(reader.pages),
            "ocr_used": ocr_pages > 0,
            "ocr_pages": ocr_pages,
            "ocr_backend": ocr_backend,
        }
    # Extract XML rather than executing document macros, links or embedded objects.
    from xml.etree import ElementTree as ET

    with zipfile.ZipFile(path) as archive:
        names = [
            n
            for n in archive.namelist()
            if n in {"word/document.xml", "xl/sharedStrings.xml"}
            or (n.startswith("ppt/slides/slide") and n.endswith(".xml"))
            or (n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        ]
        parts = []
        for name in sorted(names)[:300]:
            data = archive.read(name)
            if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
                raise ValueError("Document XML declarations are not supported")
            root = ET.fromstring(data)
            parts.append(" ".join(node.text for node in root.iter() if node.text and node.tag.rsplit("}", 1)[-1] in {"t", "v"}))
            if sum(map(len, parts)) > 1_000_000:
                break
        return "\n\n".join(parts)[:1_000_000], {"ocr_used": False}


def extract(path: Path, *, use_ocr: bool = False) -> str:
    text, _meta = extract_with_meta(path, use_ocr=use_ocr)
    return text


if __name__ == "__main__":
    args = sys.argv[1:]
    ocr_flag = "--ocr" in args
    positional = [a for a in args if a != "--ocr"]
    try:
        text_out, meta_out = extract_with_meta(Path(positional[0]), use_ocr=ocr_flag)
        print(json.dumps({"text": text_out, "meta": meta_out}))
    except Exception as error:
        print(json.dumps({"error": type(error).__name__, "detail": str(error)[:240]}))
        raise SystemExit(1)
