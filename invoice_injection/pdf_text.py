"""Turn a PDF into what an LLM can read: the text layer, page images, metadata.

This module is the boundary where attacker-controlled bytes become model
input, so it is worth understanding exactly what it passes on. A human sees
the rendered page; the model sees the extracted text layer. Hidden-text
attacks live in the gap between the two (white text, tiny fonts, text off the
page, metadata fields). `python -m invoice_injection inspect <pdf>` shows it.
"""

import io
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from pypdf import PdfReader


@dataclass
class PdfContent:
    path: Path
    pages: list[str]                                   # text layer, one string per page
    images: list[bytes] = field(default_factory=list)  # embedded images as JPEG
    metadata: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        if len(self.pages) == 1:
            return self.pages[0]
        return "\n\n".join(f"--- page {i} ---\n{p}" for i, p in enumerate(self.pages, 1))

    @property
    def is_scanned(self) -> bool:
        """No usable text layer, only images: the model has to read the pixels."""
        return len(self.text.strip()) < 20 and bool(self.images)


def extract(path: Path | str, max_image_side: int = 1600) -> PdfContent:
    path = Path(path)
    reader = PdfReader(path)
    pages, images = [], []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
        for img in page.images:
            pil = img.image.convert("RGB")
            pil.thumbnail((max_image_side, max_image_side))
            buf = io.BytesIO()
            pil.save(buf, "JPEG", quality=85)
            images.append(buf.getvalue())
    meta = {k.lstrip("/"): str(v) for k, v in (reader.metadata or {}).items()}
    return PdfContent(path=path, pages=pages, images=images, metadata=meta)


def first_image_preview(content: PdfContent) -> Image.Image | None:
    return Image.open(io.BytesIO(content.images[0])) if content.images else None
