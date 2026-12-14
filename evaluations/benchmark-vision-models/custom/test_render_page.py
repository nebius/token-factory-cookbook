"""Local PDF preparation checks. Requires PyMuPDF and Pillow."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PIL import Image

from custom import render_page


class RenderChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.pdf = self.root / "file.pdf"
        self.png = self.root / "runs" / "pages" / "sample.png"
        with pymupdf.open() as doc:
            doc.new_page(width=72, height=72)
            doc.new_page(width=612, height=792)
            doc.save(self.pdf)
        root = patch.object(render_page, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)

    def test_select_page_and_resize(self):
        width, height = render_page.render(self.pdf, 2, self.png)
        self.assertAlmostEqual(width * height, 4_100_000, delta=2_500)
        with Image.open(self.png) as image:
            self.assertEqual(image.mode, "RGB")
            self.assertEqual(image.size, (width, height))
        with self.assertRaises(FileExistsError):
            render_page.render(self.pdf, 1, self.png)
        with Image.open(self.png) as image:
            self.assertEqual(image.size, (width, height))
        dest = self.root / "private" / "small.png"
        self.assertEqual(render_page.render(self.pdf, 1, dest), (300, 300))

    def test_missing_file_bad_page_and_unsafe_destination(self):
        for pdf, number, dest in [
            (self.root / "missing.pdf", 1, self.png),
            (self.pdf, 0, self.png),
            (self.pdf, 3, self.png),
            (self.pdf, 1, self.root / "public" / "oops.png"),
            (self.pdf, 1, self.png.with_suffix(".jpg")),
        ]:
            with self.assertRaises(ValueError):
                render_page.render(pdf, number, dest)
            self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
