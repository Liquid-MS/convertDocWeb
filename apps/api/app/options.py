from __future__ import annotations

import json
import re

_PAGES = re.compile(r"^[0-9,\-\s]+$")


def clean_options(conversion: str, raw: str | None) -> dict:
    if raw is None or not str(raw).strip():
        data: dict = {}
    else:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ValueError("选项格式不正确") from error
        if not isinstance(data, dict):
            raise ValueError("选项格式不正确")

    pages = str(data.get("pages") or "").strip()
    if pages and (len(pages) > 80 or not _PAGES.match(pages)):
        raise ValueError("页码请写成 1-3,5 这种格式")

    if conversion == "pdf_to_docx":
        mode = data.get("word_mode") or "auto"
        if mode not in {"auto", "editable", "images", "ocr"}:
            raise ValueError("Word 结果类型不正确")
        return {"pages": pages, "word_mode": mode}

    if conversion in {"ppt_to_images", "pdf_to_images"}:
        image_format = data.get("image_format") or "jpg"
        quality = data.get("quality") or "standard"
        if image_format not in {"jpg", "png"}:
            raise ValueError("图片格式只支持 JPG 和 PNG")
        if quality not in {"standard", "hd"}:
            raise ValueError("清晰度只支持标准和高清")
        result = {
            "pages": pages,
            "image_format": image_format,
            "quality": quality,
            "long_image": bool(data.get("long_image")),
        }
        if conversion == "ppt_to_images":
            result["include_hidden"] = bool(data.get("include_hidden"))
        return result

    if conversion == "ppt_to_pdf":
        return {"pages": pages, "include_hidden": bool(data.get("include_hidden"))}

    if conversion in {"word_to_pdf", "images_to_pdf"}:
        return {}

    aspect = data.get("aspect") or "16:9"
    fit = data.get("fit") or "contain"
    per_slide = str(data.get("per_slide") or "1")
    if aspect not in {"16:9", "4:3"}:
        raise ValueError("页面比例只支持 16:9 和 4:3")
    if fit not in {"contain", "cover"}:
        raise ValueError("图片显示方式不正确")
    if per_slide not in {"1", "2", "4"}:
        raise ValueError("每页图片数量只支持 1、2、4")
    cover_title = str(data.get("cover_title") or "").strip()
    deck_name = str(data.get("deck_name") or "").strip()
    if len(cover_title) > 80 or len(deck_name) > 80:
        raise ValueError("标题不能超过 80 个字")
    return {
        "aspect": aspect,
        "fit": fit,
        "per_slide": int(per_slide),
        "cover_title": cover_title,
        "filename_titles": bool(data.get("filename_titles")),
        "deck_name": deck_name,
    }


def parse_page_selection(text: str, page_count: int) -> list[int]:
    raw = (text or "").strip()
    if not raw:
        return list(range(1, page_count + 1))
    chosen: list[int] = []
    seen: set[int] = set()
    for part in raw.split(","):
        piece = part.strip()
        if not piece:
            continue
        if "-" in piece:
            start_text, end_text = piece.split("-", 1)
            if not start_text.strip() or not end_text.strip():
                raise ValueError("页码请写成 1-3,5 这种格式")
            start, end = int(start_text), int(end_text)
            if start < 1 or end < start:
                raise ValueError("页码请写成 1-3,5 这种格式")
            numbers = range(start, end + 1)
        else:
            numbers = [int(piece)]
        for number in numbers:
            if number < 1 or number > page_count:
                raise ValueError(f"没有第 {number} 页")
            if number not in seen:
                chosen.append(number)
                seen.add(number)
    if not chosen:
        raise ValueError("请至少选择一页")
    return chosen
