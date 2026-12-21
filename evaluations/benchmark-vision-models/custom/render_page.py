"""Render a single local PDF page using the study's image settings."""

import argparse
import io
from pathlib import Path

try:
    import pymupdf
    from PIL import Image
except ImportError:
    raise SystemExit(
        "Install the optional renderer with python3 -m pip install PyMuPDF Pillow"
    ) from None

ROOT = Path(__file__).resolve().parent.parent


def render(pdf, page_number, output):
    dest = output.resolve()
    if dest.suffix.lower() != ".png" or not any(
        dest.is_relative_to(ROOT / name) for name in ("runs", "private")
    ):
        raise ValueError("Choose a PNG path inside the recipe's runs/ or private/ folder")
    if not pdf.is_file():
        raise ValueError("Input PDF not found")
    with pymupdf.open(pdf) as doc:
        if not doc.is_pdf or doc.needs_pass:
            raise ValueError("Choose a readable, unencrypted PDF")
        if not 1 <= page_number <= len(doc):
            raise ValueError(f"Page number must be between 1 and {len(doc)}")
        page = doc[page_number - 1]
        if page.rect.get_area() * (300 / 72) ** 2 > 100_000_000:
            raise ValueError("Page too large to render at 300 dpi. Crop it locally first.")
        pix = page.get_pixmap(dpi=300, colorspace=pymupdf.csRGB, alpha=False)
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    scale = min(1.0, (4_100_000 / (image.width * image.height)) ** 0.5)
    if scale < 1:
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        image = image.resize(size, Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with dest.open("xb") as stream:
        stream.write(buffer.getbuffer())
    return image.size


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pdf", type=Path)
    cli.add_argument("--page", type=int, required=True, help="Page number, starting at 1")
    cli.add_argument(
        "--output", type=Path, required=True, help="New .png file under runs/ or private/"
    )
    args = cli.parse_args()
    try:
        width, height = render(args.pdf, args.page, args.output)
    except FileExistsError:
        cli.error("Output already exists. Choose a new PNG name.")
    except (OSError, RuntimeError, ValueError, pymupdf.FileDataError):
        cli.error(
            "Could not render this PDF page to a new PNG in runs/ or private/. Check the file, page number and destination."
        )
    print(f"Saved PNG locally ({width} × {height} RGB). No data sent.")
