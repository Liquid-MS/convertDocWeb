from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

import fitz
from PIL import Image

from app.config import find_soffice
from app.convert_pdf import ConvertError
from app.options import parse_page_selection


def _reject_encrypted_office(src: Path, password: str = "这个演示文稿有密码，请先解除密码后再上传") -> None:
    if not zipfile.is_zipfile(src):
        return
    with zipfile.ZipFile(src) as archive:
        names = set(archive.namelist())
    if "EncryptionInfo" in names or "EncryptedPackage" in names:
        raise ConvertError(password)


def _run_soffice(
    src: Path,
    out_dir: Path,
    convert_to: str = 'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}',
    missing: str = "服务器还没有安装 LibreOffice，暂时不能把演示文稿转成图片",
    damaged: str = "这个演示文稿无法转换，可能已损坏",
    password: str = "这个演示文稿有密码，请先解除密码后再上传",
) -> Path:
    soffice = find_soffice()
    if not soffice:
        raise ConvertError(missing)
    profile = out_dir / "lo-profile"
    profile.mkdir(parents=True, exist_ok=True)
    command = [
        soffice,
        "--headless",
        "--norestore",
        "--nolockcheck",
        "--nologo",
        f"-env:UserInstallation={profile.as_uri()}",
        "--convert-to",
        convert_to,
        "--outdir",
        str(out_dir),
        str(src),
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=170,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ConvertError("转换超过 3 分钟，已停止") from error
    pdfs = sorted(out_dir.glob("*.pdf"))
    if completed.returncode != 0 or not pdfs:
        message = (completed.stderr or completed.stdout or "").lower()
        if "password" in message or "encrypt" in message:
            raise ConvertError(password)
        raise ConvertError(damaged)
    return pdfs[0]


def _hidden_slides(src: Path) -> set[int] | None:
    if src.suffix.lower() != ".pptx":
        return None
    from pptx import Presentation

    presentation = Presentation(str(src))
    hidden: set[int] = set()
    for index, slide in enumerate(presentation.slides, start=1):
        if slide._element.get("show") in {"0", "false"}:
            hidden.add(index)
    return hidden


def convert_ppt(src: Path, out_dir: Path, job_id: str, options: dict | None = None) -> dict:
    settings = options or {}
    _reject_encrypted_office(src)
    work = out_dir / "render"
    work.mkdir(parents=True, exist_ok=True)
    pdf_path = _run_soffice(src, work)
    image_format = settings.get("image_format") or "jpg"

    try:
        document = fitz.open(pdf_path)
    except Exception as error:
        raise ConvertError("演示文稿渲染后的文件无法读取") from error
    try:
        if document.needs_pass:
            raise ConvertError("这个演示文稿有密码，请先解除密码后再上传")
        if document.page_count < 1:
            raise ConvertError("这个演示文稿没有可导出的页面")
        try:
            selected = parse_page_selection(str(settings.get("pages") or ""), document.page_count)
        except ValueError as error:
            raise ConvertError(str(error)) from error
        hidden = _hidden_slides(src)
        note = None
        skipped_hidden = 0
        if hidden is None and not settings.get("include_hidden"):
            note = "旧版 PPT 无法判断隐藏页，已全部导出。"
        elif hidden and not settings.get("include_hidden"):
            skipped_hidden = len([page for page in selected if page in hidden])
            selected = [page for page in selected if page not in hidden]
        if not selected:
            raise ConvertError("没有可导出的页面")
        slide_paths, previews = _render_pages(document, selected, out_dir, job_id, settings)
        pages = len(selected)
    finally:
        document.close()

    archive_path, has_long = _pack_images(out_dir, slide_paths, settings)
    shutil.rmtree(work, ignore_errors=True)
    return {
        "pages": pages,
        "bytes": archive_path.stat().st_size,
        "previews": previews,
        "format": image_format,
        "long_image": has_long,
        "skipped_hidden": skipped_hidden,
        "note": note,
    }


def _write_long_image(slides: list[Path], dest: Path) -> None:
    images = [Image.open(path).convert("RGB") for path in slides]
    try:
        width = 1200
        gap = 12
        fitted: list[Image.Image] = []
        for image in images:
            height = max(1, round(image.height * width / image.width))
            fitted.append(image.resize((width, height), Image.Resampling.LANCZOS))
        canvas_height = sum(image.height for image in fitted) + gap * (len(fitted) - 1)
        canvas = Image.new("RGB", (width, canvas_height), "white")
        top = 0
        for image in fitted:
            canvas.paste(image, (0, top))
            top += image.height + gap
        canvas.save(dest, "JPEG", quality=85)
    finally:
        for image in images:
            image.close()


def _render_pages(document: fitz.Document, selected: list[int], out_dir: Path, job_id: str, settings: dict) -> tuple[list[Path], list[str]]:
    preview_dir = out_dir / "preview"
    slides_dir = out_dir / "slides"
    preview_dir.mkdir(parents=True, exist_ok=True)
    slides_dir.mkdir(parents=True, exist_ok=True)
    image_format = settings.get("image_format") or "jpg"
    zoom = 3 if settings.get("quality") == "hd" else 1.5
    jpg_quality = 92 if settings.get("quality") == "hd" else 82
    previews: list[str] = []
    slide_paths: list[Path] = []
    for output_index, page_number in enumerate(selected, start=1):
        suffix = "png" if image_format == "png" else "jpg"
        slide_path = slides_dir / f"{output_index:03d}.{suffix}"
        pixmap = document[page_number - 1].get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        if image_format == "png":
            pixmap.save(str(slide_path))
        else:
            pixmap.save(str(slide_path), jpg_quality=jpg_quality)
        slide_paths.append(slide_path)
        thumb_name = f"{output_index:03d}.jpg"
        with Image.open(slide_path) as image:
            image = image.convert("RGB")
            image.thumbnail((480, 480), Image.Resampling.LANCZOS)
            image.save(preview_dir / thumb_name, "JPEG", quality=80)
        previews.append(f"/api/jobs/{job_id}/preview/{thumb_name}")
    return slide_paths, previews


def _pack_images(out_dir: Path, slide_paths: list[Path], settings: dict) -> tuple[Path, bool]:
    long_path = None
    if settings.get("long_image"):
        long_path = out_dir / "long.jpg"
        _write_long_image(slide_paths, long_path)
    archive_path = out_dir / "slides.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for slide in slide_paths:
            archive.write(slide, slide.name)
        if long_path is not None:
            archive.write(long_path, long_path.name)
    return archive_path, long_path is not None


def convert_pdf_images(src: Path, out_dir: Path, job_id: str, options: dict | None = None) -> dict:
    settings = options or {}
    try:
        document = fitz.open(src)
    except Exception as error:
        raise ConvertError("这个 PDF 无法读取，可能已损坏") from error
    try:
        if document.needs_pass:
            raise ConvertError("这个 PDF 有密码，请先解除密码后再上传")
        if document.page_count < 1:
            raise ConvertError("这个 PDF 没有可导出的页面")
        try:
            selected = parse_page_selection(str(settings.get("pages") or ""), document.page_count)
        except ValueError as error:
            raise ConvertError(str(error)) from error
        slide_paths, previews = _render_pages(document, selected, out_dir, job_id, settings)
        pages = len(selected)
    finally:
        document.close()
    archive_path, has_long = _pack_images(out_dir, slide_paths, settings)
    return {
        "pages": pages,
        "bytes": archive_path.stat().st_size,
        "previews": previews,
        "format": settings.get("image_format") or "jpg",
        "long_image": has_long,
    }


def convert_word_to_pdf(src: Path, dest: Path) -> dict:
    password = "这个 Word 有密码，请先解除密码后再上传"
    _reject_encrypted_office(src, password)
    work = dest.parent / "render"
    work.mkdir(parents=True, exist_ok=True)
    pdf_path = _run_soffice(
        src,
        work,
        convert_to="pdf",
        missing="服务器还没有安装 LibreOffice，暂时不能把 Word 转成 PDF",
        damaged="这个 Word 无法转换，可能已损坏",
        password=password,
    )
    shutil.move(pdf_path, dest)
    shutil.rmtree(work, ignore_errors=True)
    document = fitz.open(dest)
    try:
        pages = document.page_count
    finally:
        document.close()
    return {"pages": pages, "bytes": dest.stat().st_size}


def convert_ppt_to_pdf(src: Path, dest: Path, options: dict | None = None) -> dict:
    settings = options or {}
    _reject_encrypted_office(src)
    work = dest.parent / "render"
    work.mkdir(parents=True, exist_ok=True)
    pdf_path = _run_soffice(src, work)
    try:
        document = fitz.open(pdf_path)
    except Exception as error:
        raise ConvertError("演示文稿渲染后的文件无法读取") from error
    try:
        if document.needs_pass:
            raise ConvertError("这个演示文稿有密码，请先解除密码后再上传")
        if document.page_count < 1:
            raise ConvertError("这个演示文稿没有可导出的页面")
        try:
            selected = parse_page_selection(str(settings.get("pages") or ""), document.page_count)
        except ValueError as error:
            raise ConvertError(str(error)) from error
        hidden = _hidden_slides(src)
        note = None
        skipped_hidden = 0
        if hidden is None and not settings.get("include_hidden"):
            note = "旧版 PPT 无法判断隐藏页，已全部导出。"
        elif hidden and not settings.get("include_hidden"):
            skipped_hidden = len([page for page in selected if page in hidden])
            selected = [page for page in selected if page not in hidden]
        if not selected:
            raise ConvertError("没有可导出的页面")
        output = fitz.open()
        try:
            for page_number in selected:
                output.insert_pdf(document, from_page=page_number - 1, to_page=page_number - 1)
            output.save(dest)
        finally:
            output.close()
        pages = len(selected)
    finally:
        document.close()
    shutil.rmtree(work, ignore_errors=True)
    return {"pages": pages, "bytes": dest.stat().st_size, "skipped_hidden": skipped_hidden, "note": note}
