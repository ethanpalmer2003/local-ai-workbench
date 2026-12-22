"""Generated image files are stored as compact WebP, generation metadata included."""

from io import BytesIO
from xml.sax.saxutils import escape

from PIL import Image

WEBP_QUALITY = 85
DESCRIPTION_TAG = 270


def _converted(image: Image.Image) -> Image.Image:
    if image.mode == "P":
        return image.convert("RGBA" if "transparency" in image.info else "RGB")
    if image.mode not in ("RGB", "RGBA"):
        return image.convert("RGB")
    return image


def _source_metadata(image: Image.Image) -> str:
    """Generation text the source image carries: prompt and settings block, plus source script when present."""
    parts = [str(image.info[key]) for key in ("parameters", "dgl") if image.info.get(key)]
    return "\n".join(parts)


def embedded_metadata(image: Image.Image) -> str:
    """Generation text stored in an encoded image: text chunks, else the EXIF description."""
    text = _source_metadata(image)
    if text:
        return text
    description = image.getexif().get(DESCRIPTION_TAG)
    return str(description) if description else ""


def _save_webp(image: Image.Image, output: BytesIO, quality: int, metadata: str) -> None:
    if not metadata:
        image.save(output, format="WEBP", quality=quality, method=6)
        return
    exif = Image.Exif()
    exif[DESCRIPTION_TAG] = metadata.encode("utf-8")
    xmp = (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:description><rdf:Alt><rdf:li xml:lang="x-default">{escape(metadata)}</rdf:li></rdf:Alt></dc:description>'
        "</rdf:Description></rdf:RDF></x:xmpmeta>"
    ).encode()
    image.save(output, format="WEBP", quality=quality, method=6, exif=exif.tobytes(), xmp=xmp)


def webp_bytes(data: bytes, quality: int = WEBP_QUALITY) -> bytes:
    """Convert one encoded image to lossy WebP bytes, keeping its generation metadata."""
    with Image.open(BytesIO(data)) as image:
        metadata = _source_metadata(image)
        output = BytesIO()
        _save_webp(_converted(image), output, quality, metadata)
        return output.getvalue()


def with_metadata(data: bytes, metadata: str, quality: int = WEBP_QUALITY) -> bytes:
    """Re-save encoded image bytes as WebP carrying the given generation metadata text."""
    with Image.open(BytesIO(data)) as image:
        existing = _source_metadata(image)
        combined = "\n".join(part for part in (existing, metadata) if part)
        output = BytesIO()
        _save_webp(_converted(image), output, quality, combined)
        return output.getvalue()
