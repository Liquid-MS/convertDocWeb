from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from pptx import Presentation
from pptx.util import Emu, Inches, Pt

from app.convert_pdf import ConvertError
from app.naming import download_stem

_MARGIN = Inches(0.4)
_TITLE_BAND = Inches(0.45)
_MAX_SIDE = 2560
_EMU_PER_PIXEL = 914400 / 96
_SIZES = {"16:9": (Inches(13.333), Inches(7.5)), "4:3": (Inches(10), Inches(7.5))}


def _normalize(src: Path, dest_dir: Path, index: int) -> Path:
    try:
        image = Image.open(src)
        image.load()
    except (UnidentifiedImageError, OSError) as error:
        raise ConvertError(f"第 {index} 张图片无法读取") from error
    image = ImageOps.exif_transpose(image)
    has_alpha = image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    )
    if has_alpha:
        image = image.convert("RGBA")
        dest = dest_dir / f"{index:03d}.png"
    else:
        image = image.convert("RGB")
        dest = dest_dir / f"{index:03d}.jpg"
    image.thumbnail((_MAX_SIDE, _MAX_SIDE), Image.Resampling.LANCZOS)
    if dest.suffix == ".png":
        image.save(dest, "PNG")
    else:
        image.save(dest, "JPEG", quality=85)
    image.close()
    return dest


def _place(
    slide_width: int,
    slide_height: int,
    pixel_w: int,
    pixel_h: int,
    bottom_reserve: int,
) -> tuple[int, int, int, int]:
    max_w = slide_width - 2 * int(_MARGIN)
    max_h = slide_height - 2 * int(_MARGIN) - bottom_reserve
    width = int(pixel_w * _EMU_PER_PIXEL)
    height = int(pixel_h * _EMU_PER_PIXEL)
    scale = min(max_w / width, max_h / height, 1)
    width = int(width * scale)
    height = int(height * scale)
    left = int((slide_width - width) / 2)
    top = int(_MARGIN) + int((max_h - height) / 2)
    return left, top, width, height


def _cover(image: Image.Image, box_ratio: float) -> Image.Image:
    width, height = image.size
    if width / height > box_ratio:
        new_width = int(height * box_ratio)
        left = (width - new_width) // 2
        return image.crop((left, 0, left + new_width, height))
    new_height = int(width / box_ratio)
    top = (height - new_height) // 2
    return image.crop((0, top, width, top + new_height))


def _cells(count: int, slide_width: int, slide_height: int) -> list[tuple[int, int, int, int]]:
    margin = int(_MARGIN)
    gap = int(Inches(0.18))
    usable_w = slide_width - 2 * margin
    usable_h = slide_height - 2 * margin
    if count <= 1:
        return [(margin, margin, usable_w, usable_h)]
    if count == 2:
        cell_w = (usable_w - gap) // 2
        return [
            (margin, margin, cell_w, usable_h),
            (margin + cell_w + gap, margin, cell_w, usable_h),
        ]
    cell_w = (usable_w - gap) // 2
    cell_h = (usable_h - gap) // 2
    boxes = []
    for index in range(4):
        column, row = index % 2, index // 2
        boxes.append((margin + column * (cell_w + gap), margin + row * (cell_h + gap), cell_w, cell_h))
    return boxes


def _fit_in_cell(cell: tuple[int, int, int, int], pixel_w: int, pixel_h: int) -> tuple[int, int, int, int]:
    left, top, cell_w, cell_h = cell
    width = max(1, int(pixel_w * _EMU_PER_PIXEL))
    height = max(1, int(pixel_h * _EMU_PER_PIXEL))
    scale = min(cell_w / width, cell_h / height, 1)
    width = int(width * scale)
    height = int(height * scale)
    return left + (cell_w - width) // 2, top + (cell_h - height) // 2, width, height


def _add_title(slide, text: str, left: int, top: int, width: int, height: int) -> None:
    box = slide.shapes.add_textbox(Emu(left), Emu(top), Emu(width), Emu(height))
    frame = box.text_frame
    frame.word_wrap = True
    paragraph = frame.paragraphs[0]
    paragraph.text = text
    if paragraph.runs:
        paragraph.runs[0].font.size = Pt(18)


def convert_images(sources: list[Path], dest: Path, names: list[str] | None = None, options: dict | None = None) -> dict:
    if not sources:
        raise ConvertError("请至少上传一张图片")
    settings = options or {}
    slide_width, slide_height = _SIZES.get(settings.get("aspect") or "16:9", _SIZES["16:9"])
    fit = settings.get("fit") or "contain"
    per_slide = int(settings.get("per_slide") or 1)
    if per_slide not in {1, 2, 4}:
        per_slide = 1
    cover_title = str(settings.get("cover_title") or "").strip()
    filename_titles = bool(settings.get("filename_titles"))
    labels = names or []
    normalized_dir = dest.parent / "normalized"
    normalized_dir.mkdir(parents=True, exist_ok=True)
    images = [_normalize(src, normalized_dir, index) for index, src in enumerate(sources, start=1)]

    presentation = Presentation()
    presentation.slide_width = slide_width
    presentation.slide_height = slide_height
    blank = presentation.slide_layouts[6]
    width = int(presentation.slide_width)
    height = int(presentation.slide_height)
    if cover_title:
        cover = presentation.slides.add_slide(blank)
        _add_title(cover, cover_title, int(_MARGIN), int((height - int(Inches(1))) / 2), width - 2 * int(_MARGIN), int(Inches(1)))

    reserve = int(_TITLE_BAND) if filename_titles and per_slide == 1 else 0
    caption = int(Inches(0.28))
    for start in range(0, len(images), per_slide):
        group = images[start : start + per_slide]
        boxes = _cells(per_slide, width, height)
        slide = presentation.slides.add_slide(blank)
        for offset, image_path in enumerate(group):
            cell_left, cell_top, cell_w, cell_h = boxes[offset]
            title_gap = reserve if per_slide == 1 else (caption if filename_titles else 0)
            picture_cell = (cell_left, cell_top, cell_w, max(1, cell_h - title_gap))
            with Image.open(image_path) as image:
                if fit == "cover":
                    prepared = _cover(image, picture_cell[2] / max(1, picture_cell[3]))
                    image_path = normalized_dir / f"{start + offset + 1:03d}-cover{image_path.suffix}"
                    prepared.save(image_path)
                    left, top, box_w, box_h = picture_cell
                elif per_slide == 1:
                    left, top, box_w, box_h = _place(width, height, image.size[0], image.size[1], reserve)
                else:
                    left, top, box_w, box_h = _fit_in_cell(picture_cell, image.size[0], image.size[1])
            slide.shapes.add_picture(str(image_path), Emu(left), Emu(top), Emu(box_w), Emu(box_h))
            if filename_titles:
                label = download_stem(labels[start + offset] if start + offset < len(labels) else image_path.name)
                if per_slide == 1:
                    _add_title(slide, label, int(_MARGIN), height - int(_MARGIN) - reserve, width - 2 * int(_MARGIN), reserve)
                else:
                    _add_title(slide, label, cell_left, cell_top + cell_h - caption, cell_w, caption)
    presentation.save(str(dest))
    if not dest.is_file() or dest.stat().st_size == 0:
        raise ConvertError("图片生成 PPT 没有生成文件")
    return {"pages": len(presentation.slides), "bytes": dest.stat().st_size}


def convert_images_to_pdf(sources: list[Path], dest: Path) -> dict:
    if not sources:
        raise ConvertError("请至少上传一张图片")
    normalized_dir = dest.parent / "normalized"
    normalized_dir.mkdir(parents=True, exist_ok=True)
    paths = [_normalize(src, normalized_dir, index) for index, src in enumerate(sources, start=1)]
    images = [Image.open(path).convert("RGB") for path in paths]
    try:
        images[0].save(dest, "PDF", save_all=True, append_images=images[1:], resolution=144)
    finally:
        for image in images:
            image.close()
    if not dest.is_file() or dest.stat().st_size == 0:
        raise ConvertError("图片生成 PDF 没有生成文件")
    return {"pages": len(paths), "bytes": dest.stat().st_size}
