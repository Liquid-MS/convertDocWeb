from __future__ import annotations

import re
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import CONVERSIONS, STATIC_DIR, find_soffice, find_tesseract
from app.db import get_job, init_db, insert_job, job_dir, queue_ahead
from app.naming import download_stem, suffix_of
from app.options import clean_options
from app.samples import write_names, write_sample
from app.worker import cancel_job, enqueue, purge_files, start_worker

_PREVIEW_NAME = re.compile(r"^\d{3}\.jpg$")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    start_worker()
    yield


app = FastAPI(title="文档转换", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _public_job(job: dict) -> dict:
    return {
        "id": job["id"],
        "type": job["type"],
        "status": job["status"],
        "progress": job["progress"],
        "error": job["error"],
        "summary": job["summary"],
        "ahead": queue_ahead(job["id"]) if job["status"] == "queued" else 0,
        "download_name": job["download_name"],
    }


async def _save_upload(upload: UploadFile, dest: Path, max_bytes: int, too_big: str) -> None:
    size = 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("wb") as handle:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                handle.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=400, detail=too_big)
            handle.write(chunk)
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="文件是空的")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "ppt": find_soffice() is not None, "ocr": find_tesseract() is not None}


@app.post("/api/jobs")
async def create_job(
    conversion: str = Form(..., alias="type"),
    files: list[UploadFile] = File(...),
    options: str = Form(""),
) -> dict:
    spec = CONVERSIONS.get(conversion)
    if spec is None:
        raise HTTPException(status_code=400, detail="不支持的转换类型")
    try:
        parsed = clean_options(conversion, options)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not files:
        raise HTTPException(status_code=400, detail="请先选择文件")
    if len(files) > spec["max_files"]:
        raise HTTPException(status_code=400, detail=spec["too_many"])

    saved: list[tuple[str, str]] = []
    for upload in files:
        suffix = suffix_of(upload.filename or "")
        if suffix not in spec["extensions"]:
            raise HTTPException(status_code=400, detail=spec["bad_type"])
        saved.append((upload.filename or f"file{suffix}", suffix))

    separate = conversion not in {"images_to_pptx", "images_to_pdf"} and len(files) > 1
    if not separate:
        job_id = uuid.uuid4().hex
        root = job_dir(job_id)
        incoming = root / "input"
        incoming.mkdir(parents=True, exist_ok=True)
        try:
            for index, upload in enumerate(files, start=1):
                suffix = suffix_of(upload.filename or "")
                await _save_upload(
                    upload,
                    incoming / f"{index:03d}{suffix}",
                    spec["max_bytes"],
                    spec["too_big"],
                )
            write_names(root, [name for name, _suffix in saved])
        except Exception:
            shutil.rmtree(root, ignore_errors=True)
            raise
        return _queue_new_job(job_id, conversion, saved[0][0], parsed)

    created: list[str] = []
    try:
        for upload, (name, suffix) in zip(files, saved):
            job_id = uuid.uuid4().hex
            created.append(job_id)
            root = job_dir(job_id)
            incoming = root / "input"
            incoming.mkdir(parents=True, exist_ok=True)
            await _save_upload(upload, incoming / f"001{suffix}", spec["max_bytes"], spec["too_big"])
            write_names(root, [name])
    except Exception:
        for job_id in created:
            shutil.rmtree(job_dir(job_id), ignore_errors=True)
        raise
    public = [
        _queue_new_job(job_id, conversion, name, parsed)
        for job_id, (name, _suffix) in zip(created, saved)
    ]
    return {**public[0], "jobs": public}


@app.post("/api/jobs/sample")
def create_sample(conversion: str = Form(..., alias="type"), options: str = Form("")) -> dict:
    spec = CONVERSIONS.get(conversion)
    if spec is None:
        raise HTTPException(status_code=400, detail="不支持的转换类型")
    try:
        parsed = clean_options(conversion, options)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    job_id = uuid.uuid4().hex
    root = job_dir(job_id)
    try:
        filename, names = write_sample(conversion, root / "input")
        write_names(root, names)
    except Exception:
        import shutil

        shutil.rmtree(root, ignore_errors=True)
        raise
    return _queue_new_job(job_id, conversion, filename, parsed)


def _queue_new_job(job_id: str, conversion: str, source_name: str, options: dict) -> dict:
    if conversion == "pdf_to_docx":
        download_name = f"{download_stem(source_name)}.docx"
    elif conversion in {"ppt_to_images", "pdf_to_images"}:
        download_name = f"{download_stem(source_name)}.zip"
    elif conversion in {"word_to_pdf", "ppt_to_pdf", "images_to_pdf"}:
        download_name = f"{download_stem(source_name)}.pdf"
    else:
        download_name = f"{download_stem(options.get('deck_name') or source_name)}.pptx"
    insert_job(job_id, conversion, download_name, options)
    enqueue(job_id)
    job = get_job(job_id)
    assert job is not None
    return _public_job(job)


@app.post("/api/jobs/{job_id}/cancel")
def cancel(job_id: str) -> dict:
    try:
        cancel_job(job_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="找不到这个任务") from error
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    job = get_job(job_id)
    assert job is not None
    return _public_job(job)


@app.get("/api/jobs/{job_id}")
def read_job(job_id: str) -> dict:
    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到这个任务")
    return _public_job(job)


def _result_path(job: dict) -> Path:
    output = job_dir(job["id"]) / "output"
    if job["type"] in {"ppt_to_images", "pdf_to_images"}:
        return output / "slides.zip"
    if job["type"] == "images_to_pptx":
        return output / "result.pptx"
    if job["type"] in {"word_to_pdf", "ppt_to_pdf", "images_to_pdf"}:
        return output / "result.pdf"
    return output / "result.docx"


@app.get("/api/jobs/{job_id}/preview/{name}")
def preview(job_id: str, name: str) -> FileResponse:
    if not _PREVIEW_NAME.match(name):
        raise HTTPException(status_code=404, detail="找不到预览")
    job = get_job(job_id)
    if job is None or job["status"] != "succeeded":
        raise HTTPException(status_code=404, detail="找不到预览")
    path = job_dir(job_id) / "output" / "preview" / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="找不到预览")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/api/jobs/{job_id}/download")
def download(job_id: str) -> FileResponse:
    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到这个任务")
    if job["status"] == "expired":
        raise HTTPException(status_code=410, detail="文件已删除，请重新转换")
    if job["status"] != "succeeded":
        raise HTTPException(status_code=409, detail="转换还没有完成")
    path = _result_path(job)
    if not path.is_file():
        raise HTTPException(status_code=410, detail="文件已删除，请重新转换")
    from urllib.parse import quote

    media = {
        "pdf_to_docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "ppt_to_images": "application/zip",
        "pdf_to_images": "application/zip",
        "images_to_pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "word_to_pdf": "application/pdf",
        "ppt_to_pdf": "application/pdf",
        "images_to_pdf": "application/pdf",
    }
    filename = quote(job["download_name"])
    return FileResponse(
        path,
        media_type=media.get(job["type"], "application/octet-stream"),
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        background=_purge_after(job_id),
    )


def _purge_after(job_id: str):
    from starlette.background import BackgroundTask

    return BackgroundTask(purge_files, job_id)


if STATIC_DIR.is_dir():
    assets = STATIC_DIR / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}")
    def frontend(full_path: str) -> FileResponse:
        candidate = STATIC_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(STATIC_DIR / "index.html")
