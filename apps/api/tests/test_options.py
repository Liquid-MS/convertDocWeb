import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import fitz
from docx import Document
from PIL import Image, ImageDraw
from pptx import Presentation

from app.config import find_tesseract
from app.convert_images import convert_images, convert_images_to_pdf
from app.convert_pdf import ConvertError
from app.convert_ppt import convert_pdf_images
from app.convert_pdf import convert_pdf
from app.options import clean_options, parse_page_selection
from app.samples import write_sample


class OptionTests(unittest.TestCase):
    def test_page_selection(self):
        self.assertEqual(parse_page_selection("1-3,5", 6), [1, 2, 3, 5])
        self.assertEqual(parse_page_selection("", 2), [1, 2])

    def test_rejects_bad_word_mode(self):
        with self.assertRaises(ValueError):
            clean_options("pdf_to_docx", json.dumps({"word_mode": "layout"}))

    def test_ocr_needs_engine(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "blank.pdf"
            document = fitz.open()
            document.new_page()
            document.save(source)
            document.close()
            with patch("app.convert_pdf.find_tesseract", return_value=None):
                with self.assertRaises(ConvertError):
                    convert_pdf(source, root / "out.docx", {"word_mode": "ocr"})

    def test_ocr_keeps_existing_text(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "text.pdf"
            document = fitz.open()
            page = document.new_page()
            page.insert_text((72, 72), "This page already has a real text layer.")
            document.save(source)
            document.close()
            with patch("app.convert_pdf.find_tesseract", return_value=None):
                summary = convert_pdf(source, root / "out.docx", {"word_mode": "ocr"})
            text = "\n".join(paragraph.text for paragraph in Document(str(root / "out.docx")).paragraphs)
            self.assertIn("text layer", text)
            self.assertIn("直接提取", summary["note"])

    def test_ocr_reads_page_text(self):
        if not find_tesseract():
            self.skipTest("本机没有 tesseract")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image_path = root / "page.png"
            image = Image.new("RGB", (900, 240), "white")
            ImageDraw.Draw(image).text((40, 90), "Hello OCR", fill="black")
            image.save(image_path)
            source = root / "scan.pdf"
            document = fitz.open()
            page = document.new_page(width=900, height=240)
            page.insert_image(page.rect, filename=str(image_path))
            document.save(source)
            document.close()
            summary = convert_pdf(source, root / "out.docx", {"word_mode": "ocr"})
            text = "\n".join(paragraph.text for paragraph in Document(str(root / "out.docx")).paragraphs)
            self.assertEqual(summary["mode"], "ocr")
            self.assertIn("Hello", text)

    def test_short_text_stays_editable(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "short.pdf"
            document = fitz.open()
            page = document.new_page()
            page.insert_text((72, 72), "纪要")
            document.save(source)
            document.close()
            summary = convert_pdf(source, root / "out.docx", {"word_mode": "auto"})
            self.assertEqual(summary["mode"], "editable")
            self.assertFalse(summary["scanned"])

    def test_scan_becomes_images(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "blank.pdf"
            document = fitz.open()
            document.new_page()
            document.save(source)
            document.close()
            summary = convert_pdf(source, root / "out.docx", {"word_mode": "auto"})
            self.assertEqual(summary["mode"], "images")
            self.assertTrue(summary["scanned"])
            self.assertTrue((root / "out.docx").stat().st_size > 0)

    def test_image_deck_options(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            _filename, names = write_sample("images_to_pptx", root / "input")
            summary = convert_images(
                sorted((root / "input").glob("*.png")),
                root / "out.pptx",
                names,
                {"aspect": "4:3", "fit": "cover", "cover_title": "封面", "filename_titles": True},
            )
            presentation = Presentation(str(root / "out.pptx"))
            self.assertEqual(summary["pages"], 3)
            self.assertLess(int(presentation.slide_width), int(presentation.slide_height * 1.5))

    def test_four_images_share_two_slides(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sources = []
            for index, color in enumerate(((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0))):
                path = root / f"{index}.png"
                Image.new("RGB", (120, 80), color).save(path)
                sources.append(path)
            summary = convert_images(sources, root / "out.pptx", options={"per_slide": 4})
            presentation = Presentation(str(root / "out.pptx"))
            self.assertEqual(summary["pages"], 1)
            self.assertEqual(len(presentation.slides[0].shapes), 4)
            summary = convert_images(sources, root / "two.pptx", options={"per_slide": 2})
            self.assertEqual(summary["pages"], 2)

    def test_images_and_pdf_pages(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            filename, _names = write_sample("images_to_pdf", root / "input")
            summary = convert_images_to_pdf(sorted((root / "input").glob("*.png")), root / "out.pdf")
            self.assertEqual(summary["pages"], 2)
            self.assertTrue(filename.endswith(".png"))
            source = root / "input" / "001.pdf"
            document = fitz.open()
            document.new_page()
            document.new_page()
            document.save(source)
            document.close()
            exported = convert_pdf_images(source, root / "images", "job", {"pages": "2", "image_format": "png"})
            self.assertEqual(exported["pages"], 1)
            self.assertTrue((root / "images" / "slides" / "001.png").is_file())

    def test_sample_hides_one_slide(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_sample("ppt_to_images", root)
            presentation = Presentation(str(next(root.glob("*.pptx"))))
            hidden = [slide._element.get("show") for slide in presentation.slides]
            self.assertEqual(hidden, [None, None, "0"])


if __name__ == "__main__":
    unittest.main()
