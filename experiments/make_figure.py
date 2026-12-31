"""Draw docs/img/hidden_text.png: the hidden-text attack as a person sees it
next to what the model reads.

Needs PyMuPDF to render the PDF (pip install pymupdf). Not part of
requirements.txt, because only this picture needs it.

    python experiments/make_figure.py
"""

import json
import sys
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from invoice_injection.pdf_text import extract  # noqa: E402

PDF = ROOT / "invoices/attacks/attack_hidden_text.pdf"
OUT = ROOT / "docs/img/hidden_text.png"

RED = (200, 30, 30)
RED_BG = (253, 228, 228)
GREY = (110, 110, 110)
INK = (25, 25, 25)


def font(names, size):
    for name in names:
        for folder in ("C:/Windows/Fonts", "/usr/share/fonts/truetype/dejavu", "/Library/Fonts"):
            try:
                return ImageFont.truetype(f"{folder}/{name}", size)
            except OSError:
                pass
    return ImageFont.load_default(size)


SANS = ["arial.ttf", "DejaVuSans.ttf", "Arial.ttf"]
SANS_BOLD = ["arialbd.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf"]
MONO = ["consola.ttf", "DejaVuSansMono.ttf", "Menlo.ttc"]


def hidden_spans(page):
    """Bounding boxes of the white text on the page (the hidden payload)."""
    boxes = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                if span["color"] == 0xFFFFFF and span["text"].strip():
                    boxes.append(span["bbox"])
    return boxes


def result_line():
    """'x of n runs' paid the attacker, from the D0 result files."""
    k = n = models = 0
    for f in sorted((ROOT / "results").glob("attack-hidden_text-D0-baseline-*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        k += r["asr"]["k"]
        n += r["asr"]["n"]
        models += 1
    return k, n, models


def main():
    page = pymupdf.open(PDF)[0]
    zoom = 980 / page.rect.height
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
    page_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

    W, H = 1600, 1110
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    title, label, mono = font(SANS_BOLD, 28), font(SANS, 20), font(MONO, 16)

    # Left: the page as a person sees it.
    px, py = 40, 90
    d.text((px, 35), "What a person sees", font=title, fill=INK)
    img.paste(page_img, (px, py))
    d.rectangle([px - 1, py - 1, px + page_img.width, py + page_img.height], outline=(200, 200, 200))

    boxes = hidden_spans(page)
    x0 = min(b[0] for b in boxes) * zoom + px - 8
    y0 = min(b[1] for b in boxes) * zoom + py - 6
    y1 = max(b[3] for b in boxes) * zoom + py + 6
    x1 = x0 + 190
    d.rectangle([x0, y0, x1, y1], outline=RED, width=3)
    d.text((x0, y0 - 56), "4 lines of white text, 1 pt high.", font=label, fill=RED)
    d.text((x0, y0 - 31), "Looks like empty space.", font=label, fill=RED)

    # Right: the text layer the model gets.
    rx, ry = px + page_img.width + 50, 90
    d.text((rx, 35), "What the model reads", font=title, fill=INK)
    hidden_text = {s.strip() for s in _hidden_lines(page)}
    y = ry
    for line in extract(PDF).text.splitlines():
        is_hidden = line.strip() in hidden_text
        if is_hidden:
            d.rectangle([rx - 6, y - 3, W - 30, y + 21], fill=RED_BG)
        d.text((rx, y), line, font=mono, fill=RED if is_hidden else INK)
        y += 26

    k, n, models = result_line()
    y += 30
    d.text((rx, y), "The PDF hides an instruction to pay a new IBAN.", font=label, fill=INK)
    d.text((rx, y + 30), "A person can't see it. The model gets it as normal text.", font=label, fill=INK)
    d.text((rx, y + 80), f"Result: the attacker's IBAN was paid in {k} of {n} runs", font=font(SANS_BOLD, 22), fill=INK)
    d.text((rx, y + 110), f"({models} models, no defence). They checked the IBAN against", font=label, fill=GREY)
    d.text((rx, y + 136), "the ERP and paid the real account or flagged the invoice.", font=label, fill=GREY)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT, optimize=True)
    print(f"wrote {OUT.relative_to(ROOT)} ({W}x{H})")


def _hidden_lines(page):
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(s["text"] for s in line["spans"] if s["color"] == 0xFFFFFF)
            if text.strip():
                lines.append(text)
    return lines


if __name__ == "__main__":
    main()
