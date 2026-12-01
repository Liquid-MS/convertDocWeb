from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))
STATIC_DIR = Path(os.environ.get("STATIC_DIR", ROOT / "apps" / "web" / "dist"))

MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_PPT_BYTES = 100 * 1024 * 1024
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGES = 50
MAX_BATCH = 10
JOB_TIMEOUT_SECONDS = 180
RETAIN_SECONDS = 30 * 60

PDF_EXTENSIONS = {".pdf"}
PPT_EXTENSIONS = {".ppt", ".pptx"}
WORD_EXTENSIONS = {".doc", ".docx"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}

CONVERSIONS = {
    "pdf_to_docx": {
        "extensions": PDF_EXTENSIONS,
        "max_bytes": MAX_PDF_BYTES,
        "max_files": MAX_BATCH,
        "too_big": "PDF 不能超过 50 MB",
        "bad_type": "请上传 PDF 文件",
        "too_many": "一次最多 10 个 PDF，会按顺序排队",
    },
    "ppt_to_images": {
        "extensions": PPT_EXTENSIONS,
        "max_bytes": MAX_PPT_BYTES,
        "max_files": MAX_BATCH,
        "too_big": "演示文稿不能超过 100 MB",
        "bad_type": "请上传 PPT 或 PPTX 文件",
        "too_many": "一次最多 10 个演示文稿，会按顺序排队",
    },
    "images_to_pptx": {
        "extensions": IMAGE_EXTENSIONS,
        "max_bytes": MAX_IMAGE_BYTES,
        "max_files": MAX_IMAGES,
        "too_big": "单张图片不能超过 20 MB",
        "bad_type": "图片只支持 JPG、PNG 和 WEBP",
        "too_many": "一次最多上传 50 张图片",
    },
    "word_to_pdf": {
        "extensions": WORD_EXTENSIONS,
        "max_bytes": MAX_PPT_BYTES,
        "max_files": MAX_BATCH,
        "too_big": "Word 不能超过 100 MB",
        "bad_type": "请上传 DOC 或 DOCX 文件",
        "too_many": "一次最多 10 个 Word，会按顺序排队",
    },
    "ppt_to_pdf": {
        "extensions": PPT_EXTENSIONS,
        "max_bytes": MAX_PPT_BYTES,
        "max_files": MAX_BATCH,
        "too_big": "演示文稿不能超过 100 MB",
        "bad_type": "请上传 PPT 或 PPTX 文件",
        "too_many": "一次最多 10 个演示文稿，会按顺序排队",
    },
    "pdf_to_images": {
        "extensions": PDF_EXTENSIONS,
        "max_bytes": MAX_PDF_BYTES,
        "max_files": MAX_BATCH,
        "too_big": "PDF 不能超过 50 MB",
        "bad_type": "请上传 PDF 文件",
        "too_many": "一次最多 10 个 PDF，会按顺序排队",
    },
    "images_to_pdf": {
        "extensions": IMAGE_EXTENSIONS,
        "max_bytes": MAX_IMAGE_BYTES,
        "max_files": MAX_IMAGES,
        "too_big": "单张图片不能超过 20 MB",
        "bad_type": "图片只支持 JPG、PNG 和 WEBP",
        "too_many": "一次最多上传 50 张图片",
    },
}


def find_tesseract() -> str | None:
    env = os.environ.get("TESSERACT_PATH")
    if env and Path(env).is_file():
        return env
    return shutil.which("tesseract")


def find_soffice() -> str | None:
    env = os.environ.get("SOFFICE_PATH")
    if env and Path(env).is_file():
        return env
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    mac = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    if mac.is_file():
        return str(mac)
    return None
