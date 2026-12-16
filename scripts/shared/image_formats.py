"""Generated image files are stored as compact WebP."""

from io import BytesIO

from PIL import Image

WEBP_QUALITY = 85


def webp_bytes(data: bytes, *, quality: int = WEBP_QUALITY) -> bytes:
    """Convert one encoded image to lossy WebP bytes for workspace output files."""
    with Image.open(BytesIO(data)) as image:
        if image.mode == "P":
            image = image.convert("RGBA" if "transparency" in image.info else "RGB")
        elif image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGB")
        output = BytesIO()
        image.save(output, format="WEBP", quality=quality, method=6)
        return output.getvalue()
