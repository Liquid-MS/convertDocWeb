from __future__ import annotations

import json
from pathlib import Path

import fitz
from PIL import Image, ImageDraw
from pptx import Presentation


def write_sample(conversion: str, incoming: Path) -> tuple[str, list[str]]:
    incoming.mkdir(parents=True, exist_ok=True)
    if conversion in {"pdf_to_docx", "pdf_to_images"}:
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 80), "示例文档", fontsize=22, fontname="china-s")
        page.insert_text((72, 130), "这一段文字可以放进 Word。", fontsize=14, fontname="china-s")
        path = incoming / "001.pdf"
        document.save(path)
        document.close()
        return "示例文档.pdf", ["示例文档.pdf"]

    if conversion == "word_to_pdf":
        from docx import Document

        document = Document()
        document.add_paragraph("示例文档")
        document.add_paragraph("这一段用来导出 PDF。")
        document.save(incoming / "001.docx")
        return "示例文档.docx", ["示例文档.docx"]

    if conversion in {"ppt_to_images", "ppt_to_pdf"}:
        presentation = Presentation()
        for title in ("第一页", "第二页"):
            slide = presentation.slides.add_slide(presentation.slide_layouts[0])
            slide.shapes.title.text = title
        hidden = presentation.slides.add_slide(presentation.slide_layouts[0])
        hidden.shapes.title.text = "隐藏页"
        hidden._element.set("show", "0")
        path = incoming / "001.pptx"
        presentation.save(path)
        return "示例演示.pptx", ["示例演示.pptx"]

    colors = ((31, 111, 91), (180, 83, 9))
    names = ["示例图片-1.png", "示例图片-2.png"]
    for index, (color, name) in enumerate(zip(colors, names), start=1):
        image = Image.new("RGB", (960, 540), color)
        drawing = ImageDraw.Draw(image)
        drawing.text((48, 48), str(index), fill="white")
        image.save(incoming / f"{index:03d}.png")
    return names[0], names


def write_names(root: Path, names: list[str]) -> None:
    (root / "names.json").write_text(json.dumps(names, ensure_ascii=False), encoding="utf-8")
