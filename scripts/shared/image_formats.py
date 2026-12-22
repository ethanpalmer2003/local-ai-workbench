"""Generated image files are stored as compact WebP, generation metadata included."""

import re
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


def canonical_parameters(text: str) -> str:
    """One generation block for every saver: prompt, optional negative line, then the settings line.

    A1111-style text already in that shape passes through unchanged. Loose human notes
    (a Model line, a Prompt note, a Settings line) are rewritten into the same shape.
    Anything unrecognized passes through unchanged so no recorded setting is lost.
    """
    lines = text.splitlines()
    model_line = next((line for line in lines if line.startswith("Model: ")), "")
    settings_line = next((line for line in lines if line.startswith("Settings: ")), "")
    prompt_line = next((line for line in lines if line.startswith("Prompt")), "")
    prompt_match = re.search(r"\):\s*(.*)", prompt_line)
    if not (model_line and settings_line and prompt_match):
        return text
    fields: list[str] = []
    for label, pattern in (
        ("Steps", r"\bsteps\s*(\d+)"),
        ("Sampler", r"Settings:\s*([A-Za-z0-9_+]+)"),
        ("CFG scale", r"\bcfg\s*([0-9]*\.?[0-9]+)"),
        ("Seed", r"\bseed\s*(\d+)"),
        ("Size", r"(\d+x\d+)"),
    ):
        match = re.search(pattern, settings_line, re.IGNORECASE)
        if match:
            fields.append(f"{label}: {match.group(1)}")
    fields.append(f"Model: {model_line.removeprefix('Model: ').strip()}")
    return "\n".join([prompt_match.group(1).strip(), ", ".join(fields)])


def _source_metadata(image: Image.Image) -> str:
    """Generation text the source image carries: canonical prompt/settings block, plus source script."""
    parts: list[str] = []
    if image.info.get("parameters"):
        parts.append(canonical_parameters(str(image.info["parameters"])))
    if image.info.get("dgl"):
        parts.append(str(image.info["dgl"]))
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
