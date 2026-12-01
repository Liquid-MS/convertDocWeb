import unittest

from app.naming import download_stem, suffix_of


class NamingTests(unittest.TestCase):
    def test_suffix(self) -> None:
        self.assertEqual(suffix_of("报告.PDF"), ".pdf")
        self.assertEqual(suffix_of("照片.jpeg"), ".jpeg")

    def test_download_stem_strips_forbidden_characters(self) -> None:
        self.assertEqual(download_stem('合同:最终版?.pdf'), "合同最终版")
        self.assertEqual(download_stem("///"), "转换结果")


if __name__ == "__main__":
    unittest.main()
