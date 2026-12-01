from __future__ import annotations

import subprocess
from pathlib import Path

import fitz
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Emu, Inches, Pt
from pdf2docx import Converter

from app.config import find_tesseract
from app.options import parse_page_selection


class ConvertError(Exception):
    pass


def _selected_pages(document: fitz.Document, pages: str) -> list[int]:
    if document.needs_pass:
        raise ConvertError("这个 PDF 有密码，请先解除密码后再上传")
    if document.page_count < 1:
        raise ConvertError("这个 PDF 没有可转换的页面")
    try:
        return parse_page_selection(pages, document.page_count)
    except ValueError as error:
        raise ConvertError(str(error)) from error


def _page_text(page: fitz.Page) -> str:
    return page.get_text("text").strip()


def _is_scanned(document: fitz.Document, pages: list[int]) -> bool:
    return all(not _page_text(document[page - 1]) for page in pages)


def _write_page_images(document: fitz.Document, pages: list[int], dest: Path) -> None:
    first = document[pages[0] - 1].rect
    word = Document()
    section = word.sections[0]
    section.page_width = Emu(int(first.width * 12700))
    section.page_height = Emu(int(first.height * 12700))
    section.left_margin = Inches(0.4)
    section.right_margin = Inches(0.4)
    section.top_margin = Inches(0.4)
    section.bottom_margin = Inches(0.4)
    usable = int(section.page_width - section.left_margin - section.right_margin)
    image_dir = dest.parent / "word-pages"
    image_dir.mkdir(parents=True, exist_ok=True)
    for index, page_number in enumerate(pages):
        image_path = image_dir / f"{page_number:03d}.jpg"
        pixmap = document[page_number - 1].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        pixmap.save(str(image_path), jpg_quality=85)
        if index:
            word.add_page_break()
        word.add_picture(str(image_path), width=Emu(usable))
    word.save(str(dest))


def _set_run_font(run) -> None:
    run.font.name = "Noto Sans CJK SC"
    run.font.size = Pt(12)
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "Noto Sans CJK SC")


def _ocr_image(image_path: Path) -> str:
    binary = find_tesseract()
    if not binary:
        raise ConvertError("服务器还没有安装文字识别")
    try:
        result = subprocess.run(
            [binary, str(image_path), "stdout", "-l", "chi_sim+eng", "--psm", "6"],
            capture_output=True,
            timeout=60,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ConvertError("文字识别超时，请减少页数后再试") from error
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace")
        if "chi_sim" in detail:
            raise ConvertError("服务器还没有安装中文识别语言包")
        raise ConvertError("文字识别失败，请换一个文件再试")
    return result.stdout.decode("utf-8", "replace").strip()


def _write_ocr(document: fitz.Document, pages: list[int], dest: Path) -> str:
    word = Document()
    image_dir = dest.parent / "ocr-pages"
    image_dir.mkdir(parents=True, exist_ok=True)
    recognized = 0
    extracted = 0
    for index, page_number in enumerate(pages):
        page = document[page_number - 1]
        text = _page_text(page)
        if text:
            extracted += 1
        else:
            image_path = image_dir / f"{page_number:03d}.png"
            pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            pixmap.save(str(image_path))
            text = _ocr_image(image_path)
            recognized += 1
        if index:
            word.add_page_break()
        lines = [line.strip() for line in text.splitlines() if line.strip()] or ["（这一页没有识别出文字）"]
        for line in lines:
            run = word.add_paragraph().add_run(line)
            _set_run_font(run)
    word.save(str(dest))
    if recognized and extracted:
        return "有文字的页面直接提取，扫描页做了识别。结果需要校对，表格和复杂版式不会保留。"
    if recognized:
        return "已识别页面上的文字。结果需要校对，表格和复杂版式不会保留。"
    return "这些页面有文字层，已直接提取。"


def convert_pdf(src: Path, dest: Path, options: dict | None = None) -> dict:
    settings = options or {}
    try:
        document = fitz.open(src)
    except Exception as error:
        raise ConvertError("这个 PDF 无法读取，可能已损坏") from error
    try:
        pages = _selected_pages(document, str(settings.get("pages") or ""))
        scanned = _is_scanned(document, pages)
        mode = settings.get("word_mode") or "auto"
        ocr_note = None
        if mode == "auto":
            mode = "images" if scanned else "editable"
        if mode not in {"images", "editable", "ocr"}:
            raise ConvertError("Word 结果类型不正确")
        if mode == "images":
            _write_page_images(document, pages, dest)
        elif mode == "ocr":
            ocr_note = _write_ocr(document, pages, dest)
        else:
            document.close()
            document = None
            converter = Converter(str(src))
            try:
                converter.convert(str(dest), pages=[page - 1 for page in pages])
            except Exception as error:
                raise ConvertError("PDF 转 Word 失败，请换一个文件再试") from error
            finally:
                converter.close()
    finally:
        if document is not None:
            document.close()

    if not dest.is_file() or dest.stat().st_size == 0:
        raise ConvertError("PDF 转 Word 没有生成文件")
    note = None
    if mode == "ocr":
        note = ocr_note
    elif scanned and mode == "images":
        note = "这份 PDF 没有文字层，已按图片页放入 Word。"
    elif scanned:
        note = "这份 PDF 几乎没有文字层，可编辑结果里可能没有文字。"
    elif mode == "images":
        note = "已按页面图片放入 Word，版式更接近原稿。"
    return {"pages": len(pages), "bytes": dest.stat().st_size, "mode": mode, "scanned": scanned, "note": note}
