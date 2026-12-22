"""Output image browsing and saving for the workbench: the images and my-images roots, metadata-aware."""

from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import TypedDict

from PIL import Image

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.shared.image_formats import embedded_metadata, webp_bytes
from scripts.shared.io import atomic

OUTPUT_IMAGE_EXTENSIONS = {".jpeg", ".jpg", ".png", ".webp"}
OUTPUT_IMAGE_DEPTH = 6
MAX_IMAGE_UPLOAD_BYTES = 25 * 1024 * 1024


class OutputImageRow(TypedDict):
    path: str
    name: str
    folder: str
    modified: float
    size_bytes: int
    width: int | None
    height: int | None
    has_metadata: bool


class OutputImages(TypedDict):
    folder: str
    folders: list[str]
    folders_with_metadata: list[str]
    images: list[OutputImageRow]


def _output_roots(root: Path | None = None) -> dict[str, Path]:
    """Display root name to folder: proxy outputs under images, workbench outputs under my-images."""
    if root is not None:
        return {"images": root.resolve()}
    return {"images": project_cfg.SDCPP_OUTPUT_DIR.resolve(), "my-images": project_cfg.MY_IMAGES_DIR.resolve()}


def _split_output_path(relative: str, roots: dict[str, Path]) -> tuple[str, Path]:
    """Root name and contained target for one prefixed display path (unprefixed means the images root)."""
    parts = relative.split("/") if relative else []
    if parts and parts[0] in roots:
        name = parts[0]
        rest = "/".join(parts[1:])
    else:
        name = "images" if "images" in roots else next(iter(roots))
        rest = relative
    active_root = roots[name]
    path = (active_root / rest).resolve() if rest else active_root
    if not path.is_relative_to(active_root):
        raise ValueError("output image path is outside the output images folder")
    return name, path


def _output_image_files(current: Path, depth: int) -> list[Path]:
    """Image files at or below one folder, in sorted walk order, within the depth bound."""
    found: list[Path] = []

    def collect(folder: Path, level: int) -> None:
        try:
            entries = sorted(folder.iterdir(), key=lambda entry: entry.name.casefold())
        except OSError:
            return
        for entry in entries:
            try:
                if entry.is_file() and entry.suffix.lower() in OUTPUT_IMAGE_EXTENSIONS:
                    found.append(entry)
                elif entry.is_dir() and not entry.is_symlink() and level < OUTPUT_IMAGE_DEPTH:
                    collect(entry, level + 1)
            except OSError:
                continue

    collect(current, depth)
    return found


def _has_metadata(path: Path) -> bool:
    try:
        with Image.open(path) as image:
            return bool(embedded_metadata(image))
    except (OSError, SyntaxError, ValueError):
        return False


def _output_folders(roots: dict[str, Path]) -> tuple[list[str], list[str]]:
    """Every folder at or above an image file, beside those at or above a metadata-bearing image."""
    folders: set[str] = set()
    with_metadata: set[str] = set()
    for name, root in roots.items():
        for path in _output_image_files(root, 1):
            parent = path.parent.relative_to(root).as_posix()
            parts = [] if parent == "." else parent.split("/")
            chain = [name]
            for index in range(1, len(parts) + 1):
                chain.append(f"{name}/{'/'.join(parts[:index])}")
            folders.update(chain)
            if _has_metadata(path):
                with_metadata.update(chain)
    return sorted(folders), sorted(with_metadata)


def _output_image_row(path: Path, root: Path, prefix: str = "") -> OutputImageRow | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    width: int | None = None
    height: int | None = None
    has_metadata = False
    try:
        with Image.open(path) as image:
            width, height = image.size
            has_metadata = bool(embedded_metadata(image))
    except (OSError, SyntaxError, ValueError):
        pass
    relative = path.relative_to(root)
    folder = relative.parent.as_posix()
    display_folder = "" if folder == "." else folder
    return {
        "path": f"{prefix}/{relative.as_posix()}" if prefix else relative.as_posix(),
        "name": path.name,
        "folder": f"{prefix}/{display_folder}" if display_folder else prefix,
        "modified": stat.st_mtime,
        "size_bytes": stat.st_size,
        "width": width,
        "height": height,
        "has_metadata": has_metadata,
    }


def output_images(folder: str = "", *, root: Path | None = None) -> OutputImages:
    """Image files at or below one output folder, beside every folder that holds images.

    An empty folder means every root. A prefixed folder (images/... or my-images/...) means that subtree.
    """
    roots = _output_roots(root)
    if folder:
        name, target = _split_output_path(folder, roots)
        if not target.is_dir():
            raise FileNotFoundError(folder)
        targets = [(name, roots[name], target)]
        rest = target.relative_to(roots[name]).as_posix()
        current = name if rest == "." else f"{name}/{rest}"
    else:
        targets = [(name, active_root, active_root) for name, active_root in roots.items()]
        current = ""
    rows: list[OutputImageRow] = []
    for name, active_root, target in targets:
        for path in _output_image_files(target, 1):
            row = _output_image_row(path, active_root, name)
            if row is not None:
                rows.append(row)
    rows.sort(key=lambda row: row["path"].casefold())
    folders, folders_with_metadata = _output_folders(roots)
    return {"folder": current, "folders": folders, "folders_with_metadata": folders_with_metadata, "images": rows}


def output_image_file(relative: str, *, root: Path | None = None) -> Path:
    """The one contained output image file a prefixed display path names."""
    _name, path = _split_output_path(relative, _output_roots(root))
    if not path.is_file() or path.suffix.lower() not in OUTPUT_IMAGE_EXTENSIONS:
        raise FileNotFoundError(relative)
    return path


def output_image_details(relative: str, *, root: Path | None = None) -> dict[str, object]:
    """One output image row plus the exact generation metadata stored in the file."""
    roots = _output_roots(root)
    prefix, path = _split_output_path(relative, roots)
    path = output_image_file(relative, root=root)
    row = _output_image_row(path, roots[prefix], prefix)
    if row is None:
        raise FileNotFoundError(relative)
    try:
        with Image.open(path) as image:
            metadata = embedded_metadata(image)
    except (OSError, SyntaxError, ValueError):
        metadata = ""
    return {**row, "metadata": metadata}


def image_file_details(data: bytes) -> dict[str, object]:
    """Generation metadata and size read from uploaded image bytes, without saving them."""
    try:
        with Image.open(BytesIO(data)) as image:
            return {
                "width": image.width,
                "height": image.height,
                "format": image.format or "",
                "metadata": embedded_metadata(image),
            }
    except (OSError, SyntaxError, ValueError) as error:
        raise ValueError("uploaded file is not a readable image") from error


def save_workbench_image(data: bytes, model: str) -> str:
    """Save one workbench generation under my-images in the proxy model layout, as WebP with metadata."""
    profile = model if model in base_cfg.SDCPP_MODEL_KEYS else base_cfg.SDCPP_SERVICE.model
    folder = project_cfg.MY_IMAGES_DIR / base_cfg.SDCPP_MODEL_KEYS[profile]
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    path = folder / f"sdcpp_{stamp}_0.webp"
    atomic.write_bytes(path, webp_bytes(data))
    return path.relative_to(project_cfg.OUTPUT_DIR).as_posix()
