"""Repo-wide UI contracts: terse prose, explicit refresh and basename model labels."""

import re
from pathlib import Path
from types import SimpleNamespace

from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.launchers.workbench import api as workbench_api

UI_ROOTS = (project_cfg.SCRIPTS_DIR / "launchers", project_cfg.SCRIPTS_DIR / "shared")
UI_SUFFIXES = frozenset({".js", ".cjs", ".html"})
EXCLUDED = frozenset({"node_modules", "__pycache__", "state", "output"})
SENTENCE = re.compile(r"[.!?]\s+[A-Z]")
LITERAL = re.compile(r"(['\"`])((?:\\.|(?!\1).)*)\1")
POLLING = re.compile(r"\bsetInterval\s*\(")
DATA_POLL = re.compile(r"\b(?:refresh|fetch|api\.|status|lifecycle|poll|load)\b", re.IGNORECASE)
PROMPT_LITERALS = (
    "Offer at most one brief correction",
    "Correct my language fully",
    "Do not correct my language unless I ask",
    "Help me practice conversation in",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _served_ui_files() -> list[Path]:
    """Every served UI asset under the launcher, shared browser and hosted test UI trees."""
    files: list[Path] = []
    for root in UI_ROOTS:
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.suffix in UI_SUFFIXES and path.is_file() and not set(path.parts) & EXCLUDED:
                files.append(path)
    return sorted(files)


def relative_path(path: Path) -> str:
    try:
        return path.relative_to(project_cfg.BASE_DIR).as_posix()
    except ValueError:
        return str(path)


def _without_comments(text: str) -> str:
    text = re.sub(r"//[^\n]*", "", text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    script = re.sub(r"<script[\s\S]*?</script>", "", text, flags=re.I)
    return re.sub(r"<style[\s\S]*?</style>", "", script, flags=re.I)


def prose_value(value: str) -> bool:
    if value.endswith("...") or any(marker in value for marker in PROMPT_LITERALS):
        return False
    return bool(SENTENCE.search(value) or (value.endswith((".", "!", "?")) and len(value.split()) >= 3))


def _html_text_issues(path: Path, text: str) -> list[str]:
    issues: list[str] = []
    stripped = _without_comments(text)
    if path.suffix != ".html":
        return issues
    for match in re.finditer(r">([^<>]+)<", stripped):
        value = " ".join(match.group(1).split())
        if value and not value.endswith("...") and prose_value(value):
            line = stripped[: match.start()].count("\n") + 1
            issues.append(f"{relative_path(path)}:{line}: explanatory UI sentence {value[:60]!r}")
    return issues


def _prose_issues(paths: list[Path] | None = None) -> list[str]:
    """Static UI text stays terse across every served UI asset."""
    issues: list[str] = []
    files = _served_ui_files() if paths is None else paths
    for path in files:
        text = _read(path)
        source = _without_comments(text)
        for match in LITERAL.finditer(source):
            value = match.group(2)
            if prose_value(value):
                line = source[: match.start()].count("\n") + 1
                issues.append(f"{relative_path(path)}:{line}: explanatory UI sentence {value[:60]!r}")
        issues.extend(_html_text_issues(path, text))
    return issues


def _polling_issues(paths: list[Path] | None = None) -> list[str]:
    """No UI polls backend data. repeated timers stay for audio flushing only."""
    issues: list[str] = []
    files = _served_ui_files() if paths is None else paths
    for path in files:
        if path.suffix not in {".js", ".cjs", ".html"}:
            continue
        for number, line in enumerate(_read(path).splitlines(), 1):
            if POLLING.search(line) and DATA_POLL.search(line):
                issues.append(f"{relative_path(path)}:{number}: UI polls instead of an explicit refresh")
    return issues


def _pathlike(value: object) -> bool:
    return isinstance(value, str) and ("/" in value or "\\" in value or ":" in value)


def _model_label_issues() -> list[str]:
    """Model columns carry basenames, not filesystem paths."""
    issues: list[str] = []
    sample = SimpleNamespace(
        label="probe/model",
        group="probe",
        category="image",
        path=Path("missing-model-file"),
        filename="nested/dir/weights.gguf",
        notes="",
    )
    rows = workbench_api.model_rows(
        models=[sample], packages=(), measured_reader=lambda: {}, measurement_reader=lambda: []
    )
    filename = rows[0].get("filename")
    if _pathlike(filename):
        issues.append("workbench model filename column must use a basename")
    measurement = workbench_api.measurement_rows(
        [{"model_id": "probe/nested/model.gguf", "framework": "x", "stage": "image"}]
    )[0]
    if _pathlike(measurement.get("model")):
        issues.append("workbench measurement model column must use a basename")
    ui = workbench_api.ui_metadata()
    stage_rows = ui.get("stages")
    if isinstance(stage_rows, list):
        for row in stage_rows:
            if isinstance(row, dict) and _pathlike(row.get("model")):
                issues.append(f"workbench stage {row.get('id')!r} model label carries a path")
    coding = ui.get("coding")
    if isinstance(coding, dict) and _pathlike(coding.get("framework")):
        issues.append("workbench coding framework label carries a path")
    source = _read(project_cfg.component("workbench").launcher_dir / "ui" / "views" / "models.js")
    if "row.model_id" in source:
        issues.append("models view must render the basename model field, not model_id")
    return issues


def _static_view_issues() -> list[str]:
    """The four Static views share one card header with options in rows below it."""
    root = project_cfg.component("workbench").launcher_dir / "ui"
    tests = _read(root / "views" / "tests.js")
    images = _read(root / "views" / "images.js")
    speech = _read(root / "speech" / "speech.html")
    speech_css = _read(root / "speech" / "speech.css")
    ui_css = _read(root / "styles.css")
    shared_css = _read(project_cfg.WORKBENCH_SHARED_CSS)
    index = _read(root / "index.html")
    output_browser = ui_css.split(".output-browser {", 1)[1].split("}", 1)[0]
    head = speech.split('<header class="page-head">', 1)[-1].split("</header>", 1)[0]
    checks = (
        ("card(" in tests and "frame(holder" in tests, "static frame views must render inside the shared card header"),
        ("'Images'" in images and "'Output images'" not in images, "images view must use the shared Images card title"),
        (
            'class="page-head"' in speech and 'class="page-options"' in speech,
            "speech pages must separate the header from the option rows",
        ),
        (
            not any(name in head for name in ("stage-toggles", "language-pickers", "multilingual-pickers")),
            "speech page header must contain only the title",
        ),
        (speech.count('class="option-row') == 3, "speech pages need three option rows below the header"),
        (
            "html[data-hosted=true] .page-head" in speech_css and "html[data-hosted=true] .workspace" in speech_css,
            "hosted static frames must inherit the workbench card header and background",
        ),
        (
            "grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);" in shared_css
            and 'class="chat-layout io-columns"' in speech
            and 'class="io-columns"' in speech
            and "output-browser io-columns" in images,
            "all four Static views must use the shared 50/50 input and output columns",
        ),
        (
            '<link rel="stylesheet" href="/shared/io.css">' in speech
            and '<link rel="stylesheet" href="/shared/io.css">' in index,
            "Workbench and speech pages must load the one shared stylesheet",
        ),
        (
            "html[data-hosted=true] .chat { width:100%; margin:0; }" in speech_css,
            "hosted practice and full stack test must fill the card without centered side padding",
        ),
        (
            "el('div', { class: 'output-left' }, promptField, generateForm, pickerRow)" in images,
            "images prompt textbox must sit at the top of the input column",
        ),
        (
            "comparison-prompt" not in speech and "Text to compare</label>" not in speech,
            "comparison textbox must rely on its placeholder, not a duplicate label",
        ),
        (
            "el('span', { text: 'Prompt' })" not in images and "field('Negative prompt'" not in images,
            "images prompt and negative prompt must rely on placeholders only",
        ),
        (
            ".composer-shell {" in shared_css
            and "min-height: var(--textarea-min-height);" in shared_css
            and ".composer-shell {" not in speech_css
            and ".composer-shell {" not in ui_css
            and "grid-template-columns:minmax(0,1fr)" not in speech_css
            and "grid-template-columns" not in output_browser,
            "all four input columns must share one composer and column stylesheet with no duplicates",
        ),
    )
    issues = [message for passed, message in checks if not passed]
    issues.extend(_static_layout_issues(speech, speech_css, ui_css, shared_css, images))
    return issues


def _static_layout_issues(speech: str, speech_css: str, ui_css: str, shared_css: str, images: str) -> list[str]:
    issues: list[str] = []
    if ".option-row { display:flex; align-items:flex-end;" not in speech_css:
        issues.append("speech option rows must align selects and buttons on the same bottom line")
    chat = speech.split('<div class="chat-composer">', 1)[-1].split('<section id="conversation-history"', 1)[0]
    if 'id="language-settings"' not in chat or chat.index('<form id="form">') > chat.index('id="language-settings"'):
        issues.append("practice textbox must sit above the prompt and language details in the input column")
    comparison = speech.split('<div class="comparison-input">', 1)[-1].split('<section id="comparison-results"', 1)[0]
    if comparison.index("comparison-composer") > comparison.index("comparison-load"):
        issues.append("comparison textbox must sit at the top of the input column")
    if ".gen-field > textarea" not in ui_css or ".gen-field textarea" in ui_css:
        issues.append("image fields must not override the shared composer textarea background")
    if "#measurements #clear-metrics { margin-top:" not in speech_css:
        issues.append("clear measurements must have top spacing below the column header")
    if (
        "flex-direction: column" not in ui_css.split(".topbar {", 1)[1].split("}", 1)[0]
        or "justify-content: flex-start" not in ui_css.split(".topbar-row {", 1)[1].split("}", 1)[0]
        or "left: 0"
        not in shared_css.split("#settings-panel, #model-settings-panel, .slider-panel {", 1)[1].split("}", 1)[0]
        or "justify-content: flex-end" not in ui_css.split(".topbar-controls {", 1)[1].split("}", 1)[0]
    ):
        issues.append("workbench top controls align right while speech settings open left")
    model_panel = ui_css.split("\n#model-settings-panel, .slider-panel {", 1)[1].split("}", 1)[0]
    if "right: 0" not in model_panel or "left: auto" not in model_panel:
        issues.append("model settings panel must open from the right")
    if "animation: model-settings-slide-right" not in model_panel:
        issues.append("model settings panel must slide in from the right")
    return issues


def _css_redundancy_issues() -> list[str]:
    """Shared tokens and primitives stay in one stylesheet. Page CSS keeps only its specifics."""
    root = project_cfg.component("workbench").launcher_dir / "ui"
    speech_css = _read(root / "speech" / "speech.css")
    ui_css = _read(root / "styles.css")
    shared_css = _read(root / "shared" / "io.css")
    settings_override = ui_css.split("#settings-panel, #model-settings-panel, .slider-panel {", 1)[-1].split("}", 1)[0]

    def only_shared(needle: str) -> bool:
        return needle in shared_css and needle not in speech_css and needle not in ui_css

    checks = (
        (only_shared(":root {"), "palette tokens must live in shared CSS"),
        (only_shared("* { box-sizing: border-box; }"), "box sizing must live in shared CSS"),
        (only_shared("\nbody {"), "body base must live in shared CSS"),
        (only_shared("\nbutton {"), "button base must live in shared CSS"),
        (only_shared("\n.panel-head {"), "panel head must live in shared CSS"),
        (only_shared("\n.icon-button {"), "icon button must live in shared CSS"),
        (".toolbar, .actions, .composer-actions" in shared_css, "toolbar and action rows must share one rule"),
        (
            "#settings-panel, #model-settings-panel, .slider-panel {" in shared_css
            and "position: fixed" not in settings_override,
            "settings panel base must live in shared CSS",
        ),
    )
    return [message for passed, message in checks if not passed]


def _ordering_issues() -> list[str]:
    ui = workbench_api.ui_metadata()
    root = project_cfg.component("workbench").launcher_dir / "ui"
    settings = _read(root / "settings.js")
    app = _read(root / "app.js")
    combos = list(ui.get("combinations", []))
    samplers = list(ui.get("image_samplers", []))
    image_models = list(ui.get("image_models", []))
    providers = [row["label"] for row in ui.get("nonlocal_providers", [])]
    coding = [row["title"] for row in ui.get("coding", [])]
    multilingual = [row["title"] for row in ui.get("multilingual", [])]
    listeners = [row["title"] for row in ui.get("listeners", [])]
    views = list(ui.get("views", []))
    groups = list(ui.get("view_groups", []))
    ordered_groups = all(
        [row["label"] for row in views if row["group"] == group["id"]]
        == sorted([row["label"] for row in views if row["group"] == group["id"]], key=str.casefold)
        for group in groups
    )
    checks = (
        (
            "String(left.title).localeCompare(String(right.title)" in settings,
            "stage rows must sort alphabetically by title",
        ),
        (combos == sorted(combos, key=str.casefold), "combination list must be alphabetical"),
        (samplers == sorted(samplers, key=str.casefold), "image sampler list must be alphabetical"),
        (image_models == sorted(image_models, key=str.casefold), "image model list must be alphabetical"),
        (providers == sorted(providers, key=str.casefold), "nonlocal provider list must be alphabetical"),
        (coding == sorted(coding, key=str.casefold), "coding rows must be alphabetical"),
        (multilingual == sorted(multilingual, key=str.casefold), "multilingual rows must be alphabetical"),
        (listeners == sorted(listeners, key=str.casefold), "listener rows must be alphabetical"),
        (ordered_groups, "tab lists must be alphabetical within each group"),
        ("Object.keys(stages).sort" in settings, "stage readiness must be alphabetical"),
        ("[...status.services].sort" in app, "service listener list must be alphabetical"),
    )
    return [message for passed, message in checks if not passed]


def _model_choice_label_issues() -> list[str]:
    settings = _read(project_cfg.component("workbench").launcher_dir / "ui" / "settings.js")
    checks = (
        (
            "showFramework ? row.framework || row.runtime || '' : ''" in settings
            and "framework ? `${row.label} (${framework})` : row.label" in settings,
            "stage model options must show the framework only when multiple frameworks exist",
        ),
    )
    return [message for passed, message in checks if not passed]


def table_layout_issues() -> list[str]:
    """Tables share one compact layout and cannot bypass the shared component."""
    root = project_cfg.component("workbench").launcher_dir / "ui"
    issues: list[str] = []
    styles = _read(root / "styles.css")
    if not re.search(r"table\s*\{[^}]*max-width:\s*none", styles):
        issues.append("workbench tables must scroll horizontally instead of crushing columns")
    if not re.search(r"\.table-wrap\s+td\s*\{[^}]*white-space:\s*nowrap", styles):
        issues.append("workbench table cells must stay on one compact line")
    if len(re.findall(r"(?m)^table\s*\{", styles)) != 1:
        issues.append("workbench table styling must live in one shared rule")
    if not re.search(r"\.card:has\(\.table-box\):not\(:has\(\.list-detail\)\)\s*\{[^}]*width:\s*max-content", styles):
        issues.append("cards around tables must grow with the table instead of overflowing")
    for path in sorted(root.rglob("*.js")):
        if "speech" in path.parts or path.name == "markdown.js":
            continue
        source = _read(path)
        if "<table" in source or "createElement('table')" in source or 'createElement("table")' in source:
            issues.append(f"workbench {path.name} must render through the shared table component")
        if "sortCell(" in source and "table(" not in source and "resourceTable(" not in source:
            issues.append(f"workbench {path.name} must render sortable cells through the shared table component")
    return issues


def collapsible_issues() -> list[str]:
    """Speech settings collapsibles need enough content to justify hiding it."""
    html = _read(project_cfg.component("workbench").launcher_dir / "ui" / "speech" / "speech.html")
    issues: list[str] = []
    stack: list[str] = []
    for match in re.finditer(r"<(/?)details\b[^>]*>", html):
        if not match.group(1):
            stack.append(match.group(0))
            continue
        if not stack:
            continue
        opening = stack.pop()
        start = html.rfind(opening, 0, match.start())
        body = html[start + len(opening) : match.start()]
        if "</summary>" in body:
            body = body.split("</summary>", 1)[1]
        lines = [line.strip() for line in re.sub(r"<[^>]+>", "\n", body).splitlines() if line.strip()]
        if len(lines) < 3:
            issues.append(f"workbench collapsible {opening} needs at least 3 content lines")
    return issues


def _table_search_issues() -> list[str]:
    root = project_cfg.component("workbench").launcher_dir / "ui"
    components = _read(root / "components.js")
    models = _read(root / "views" / "models.js")
    checks = (
        (
            "table-search" in components
            and "search.addEventListener('input', draw)" in components
            and "entry.searchText.includes(query)" in components
            and "No matching rows" in components,
            "every shared table must carry its own search filter",
        ),
        ("type: 'search'" not in models, "models must not add a separate table search"),
    )
    return [message for passed, message in checks if not passed]


def _review_file_count_issues() -> list[str]:
    root = project_cfg.component("workbench").launcher_dir
    view = _read(root / "ui" / "views" / "review.js")
    source = _read(root / "code_review.py")
    checks = (
        ("File count review" in view and "AREA_COLUMNS" in view, "review view needs the file count review table"),
        ("by_area" in source and "all_files" in source, "code review needs all-file counts by area"),
    )
    return [message for passed, message in checks if not passed]


def _listener_marker_issues() -> list[str]:
    root = project_cfg.component("workbench").launcher_dir / "ui"
    html = _read(root / "index.html")
    app = _read(root / "app.js")
    settings = _read(root / "settings.js")
    css = _read(root / "styles.css")
    checks = (
        (
            'id="stage-rows"' in html and "getElementById('stage-rows')" in settings,
            "workbench header needs one stage row container",
        ),
        (
            "runtimeTable = table(" in settings
            and "refreshTable(runtimeTable)" in settings
            and "runtime-framework" in settings
            and "runtime-state" in settings
            and "coding-model" in settings
            and "row.models" in settings,
            "runtime rows must use the shared table component for framework listener, model state and coding select",
        ),
        (
            "service.port" in settings and "service?.loaded" in settings and "status.workbench?.port" in app,
            "runtime rows must report framework ports and loaded model state",
        ),
        (
            'id="listener-count"' in html and "getElementById('listener-count')" in app and "Services ready" not in app,
            "workbench must show one listener active/total count, not a separate services ready readout",
        ),
        (
            'id="service-listeners"' not in html
            and 'id="stage-readiness"' not in html
            and 'id="stage-switches"' not in html,
            "workbench must not duplicate stages and listeners in separate rows",
        ),
        (
            ".runtime-state::before" not in css
            and '.runtime-state[data-state="active"], .runtime-state[data-state="active-proxy"], '
            '.runtime-state[data-state="loaded"] { color: var(--ok); }'
            in css
            and '.runtime-state[data-state="loading"] { color: var(--warn); }' in css,
            "runtime rows must show active and loading states with text color, not a dot",
        ),
    )
    return [message for passed, message in checks if not passed]


def _category_label_issues() -> list[str]:
    """Backend rows render labels owned by model categories, never a second frontend name."""
    ui = workbench_api.ui_metadata()
    labels = model_cfg.CATEGORY_LABELS
    issues = []
    if not set(model_cfg.CATEGORIES) <= set(labels):
        issues.append("model categories must all have a CATEGORY_LABELS entry")
    if len(labels) != len(set(labels.values())):
        issues.append("CATEGORY_LABELS must give each category a unique display label")
    for key in ("stages", "coding", "multilingual"):
        for row in ui.get(key, []):
            category = row.get("category")
            title = row.get("title")
            if not isinstance(category, str) or category not in labels:
                issues.append(f"workbench {key} row {row.get('id')!r} has no category label")
            elif title != model_cfg.category_label(category):
                issues.append(f"workbench {key} row {row.get('id')!r} title is not its category label")
    return issues


STYLE_FONT_VALUE = re.compile(r"^(?:var\(--(?:font-(?:xs|sm|base|h3|h2|h1)|control-font|table-font-size)\)|inherit|0)$")
STYLE_RADIUS_VALUE = re.compile(r"^(?:0|50%|var\(--radius-(?:sm|md|lg)\))$")
STYLE_CONTROL = re.compile(
    r"(?<![-\w])(?:button|input|select|textarea|summary)(?![-\w])"
    r"|\.(?:framework-display|upload-button|icon-button|toggle)\b"
)
STYLE_HEIGHTS = {
    "auto",
    "0",
    "100%",
    "var(--control-height)",
    "var(--slider-height)",
    "var(--checkbox-size)",
    "var(--textarea-min-height)",
    "var(--listbox-height)",
    "var(--icon-size)",
}
STYLE_PADDING = {"0", "var(--control-pad-y) var(--control-pad-x)", "var(--table-cell-y) var(--table-cell-x)"}


def _style_declarations(css: str) -> list[tuple[str, str, str]]:
    text = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rows: list[tuple[str, str, str]] = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        selector = match.group(1).strip()
        if selector.startswith("@"):
            continue
        for piece in match.group(2).split(";"):
            if ":" not in piece:
                continue
            prop, value = piece.split(":", 1)
            rows.append((selector, prop.strip(), value.strip()))
    return rows


def _style_issues(name: str, css: str) -> list[str]:
    issues: list[str] = []
    for selector, prop, value in _style_declarations(css):
        if prop == "font-size" and not STYLE_FONT_VALUE.match(value):
            issues.append(f"{name} {selector} font-size must use a shared font token: {value}")
        if prop == "border-radius" and not all(STYLE_RADIUS_VALUE.match(part) for part in value.split()):
            issues.append(f"{name} {selector} border-radius must use a shared radius token: {value}")
        if not STYLE_CONTROL.search(selector):
            continue
        if prop in ("height", "min-height") and value not in STYLE_HEIGHTS:
            issues.append(f"{name} {selector} control {prop} must use a shared size token: {value}")
        if prop == "padding" and value not in STYLE_PADDING:
            issues.append(f"{name} {selector} control padding must use shared size tokens: {value}")
    return issues


def _style_contract_issues() -> list[str]:
    """Every CSS size comes from the shared token set. no local control sizes."""
    root = project_cfg.component("workbench").launcher_dir / "ui"
    allowed = {"shared/io.css", "styles.css", "speech/speech.css"}
    issues: list[str] = []
    for path in sorted(root.rglob("*.css")):
        rel = path.relative_to(root).as_posix()
        if rel not in allowed:
            issues.append(f"workbench {rel} must stay on the shared stylesheets")
        css = _read(path)
        issues.extend(_style_issues(rel, css))
    shared = _read(root / "shared" / "io.css")
    for token in (
        "--font-xs:",
        "--font-sm:",
        "--font-base:",
        "--font-h3:",
        "--font-h2:",
        "--font-h1:",
        "--control-height:",
        "--control-pad-y:",
        "--control-pad-x:",
        "--control-font:",
        "--radius-sm:",
        "--radius-md:",
        "--radius-lg:",
        "--clip-max:",
        "--clip-short:",
        "--clip-tiny:",
    ):
        if token not in shared:
            issues.append(f"shared style tokens missing {token}")
    return issues


TABLE_LABEL_LIMIT = 8
TABLE_COLUMN_ARRAY = re.compile(r"(?:const|export const)\s+(\w*COLUMNS)\s*=\s*\[(.*?)\];", re.S)


def _column_label_issues(name: str, source: str) -> list[str]:
    issues: list[str] = []
    for match in TABLE_COLUMN_ARRAY.finditer(source):
        name_of, body = match.groups()
        labels = re.findall(r"\[\s*'[^']+'\s*,\s*'([^']+)'\s*\]", body)
        values = labels or re.findall(r"['\"]([^'\"]+)['\"]", body)
        for value in values:
            if len(value) > TABLE_LABEL_LIMIT or not value.islower() or not value.isalnum():
                issues.append(f"{name} {name_of} label {value!r} must be lowercase letters up to 8")
    return issues


def _table_label_issues() -> list[str]:
    root = project_cfg.component("workbench").launcher_dir / "ui"
    issues: list[str] = []
    for path in sorted(root.rglob("*.js")):
        if "speech" in path.parts:
            continue
        source = _read(path)
        issues.extend(_column_label_issues(path.name, source))
    return issues


def _table_memory_unit_issues() -> list[str]:
    root = project_cfg.component("workbench").launcher_dir / "ui"
    components = _read(root / "components.js")
    issues: list[str] = []
    if "export function memoryValue" not in components or "smallUnit" in components:
        issues.append("table memory values must use one active unit, not a GiB/MiB ladder")
    for name in ("models.js", "memory.js"):
        source = _read(root / "views" / name)
        if "memoryValue(" not in source:
            issues.append(f"{name} must render memory cells through memoryValue")
    if "bytes(" in _read(root / "views" / "models.js"):
        issues.append("models table memory cells must not repeat the unit suffix")
    return issues


def _table_clip_issues() -> list[str]:
    root = project_cfg.component("workbench").launcher_dir / "ui"
    components = _read(root / "components.js")
    issues: list[str] = []
    if "export function clipText" not in components or "value.slice(-limit)" not in components:
        issues.append("table clip cells must keep the end of the value without an ellipsis")
    for path in sorted((project_cfg.component("workbench").launcher_dir / "ui").rglob("*.css")):
        css = _read(path)
        if "text-overflow: ellipsis" in css or "text-overflow:ellipsis" in css:
            issues.append(f"{path.name} cutoffs must not use ellipsis")
    if "clipText(value, className)" not in components:
        issues.append("shared clip cell must use the shared start cutoff")
    for name in ("docs.js", "evidence.js", "harnesses.js"):
        source = _read(root / "views" / name)
        if "clipText(" not in source:
            issues.append(f"{name} must use the shared start cutoff for clipped values")
    return issues


def _token_confirm_issues() -> list[str]:
    root = project_cfg.component("workbench").launcher_dir / "ui"
    html = _read(root / "index.html")
    app = _read(root / "app.js")
    issues: list[str] = []
    for needle in ('id="token-confirm"', 'id="token-confirm-cancel"', 'id="token-confirm-remove"'):
        if needle not in html:
            issues.append(f"token confirmation markup missing {needle}")
    for needle in (
        "showTokenConfirm(true)",
        "tokenConfirmCancel?.addEventListener('click', closeTokenConfirm)",
        "api.clearToken()",
    ):
        if needle not in app:
            issues.append(f"token confirmation behavior missing {needle}")
    if "removeToken.addEventListener('click', async" in app:
        issues.append("Remove token must open confirmation before clearing the token")
    return issues


def _table_css_issues(name: str, css: str) -> list[str]:
    issues: list[str] = []
    for match in re.finditer(r"[^{}]*\b(?:th|td)\b[^{}]*\{[^{}]*\}", css):
        block = match.group(0)
        selector = block.split("{", 1)[0].strip()
        for prop, label in (("vertical-align", "vertical"), ("text-align", "text")):
            value = re.search(rf"\b{prop}\s*:\s*([^;]+);", block)
            if value and not value.group(1).strip().startswith("var("):
                issues.append(f"{name} table cell {label} alignment must use shared tokens: {selector}")
        padding = re.search(r"padding\s*:\s*([^;]+);", block)
        if not padding:
            continue
        value = padding.group(1).strip()
        if value == "var(--table-cell-y) var(--table-cell-x)":
            continue
        if value == "0" and selector == "th":
            continue
        issues.append(f"{name} table cell padding must use shared tokens: {selector}")
    return issues


def _table_consistency_issues() -> list[str]:
    """Every Workbench table shares one cell spacing, alignment and type contract."""
    root = project_cfg.component("workbench").launcher_dir / "ui"
    settings = _read(root / "settings.js")
    styles = _read(root / "styles.css")
    speech_css = _read(root / "speech" / "speech.css")
    shared_css = _read(project_cfg.WORKBENCH_SHARED_CSS)
    issues: list[str] = []
    if "runtimeTable = table(" not in settings or "refreshTable(runtimeTable)" not in settings:
        issues.append("runtime table must use the shared table component and refresh hook")
    if re.search(r"\.stage-(?:rows|row|column)\b", styles):
        issues.append("runtime table must not define a separate grid table style")
    for token in (
        "--table-cell-y:",
        "--table-cell-x:",
        "--table-valign:",
        "--table-text-align:",
        "--table-font-size:",
        "--table-line-height:",
    ):
        if token not in shared_css:
            issues.append(f"shared table tokens missing {token}")
    issues.extend(_table_css_issues("styles.css", styles))
    issues.extend(_table_css_issues("speech.css", speech_css))
    return issues


def _lan_exposure_issues() -> list[str]:
    """Workbench header and Links tab must show actual LAN binding and public routes."""
    root = project_cfg.component("workbench").launcher_dir / "ui"
    html = _read(root / "index.html")
    app = _read(root / "app.js")
    links = _read(root / "views" / "links.js")
    checks = (
        ('id="lan-status"' in html, "Workbench header needs a LAN status readout"),
        (
            "workbench.lan_bound" in app and "public_routes" in app and "LAN off" in app,
            "LAN status readout must distinguish bound and loopback states plus public routes",
        ),
        (
            "workbench.lan_url" in links and "title: href" in links,
            "Links LAN anchors must use the LAN address and expose the URL on hover",
        ),
    )
    return [message for passed, message in checks if not passed]


def _framework_option_issues() -> list[str]:
    """Every runtime row counts its framework options and labels choices when there is more than one."""
    root = project_cfg.component("workbench").launcher_dir / "ui"
    settings = _read(root / "settings.js")
    ui = workbench_api.ui_metadata()
    issues: list[str] = []
    for group in ("stages", "coding", "multilingual", "listeners"):
        for row in ui.get(group, []):
            if not isinstance(row, dict):
                continue
            count = row.get("framework_options")
            name = row.get("title") or row.get("id") or group
            if not isinstance(count, int) or count < 1:
                issues.append(f"{group} row {name!r} needs a positive framework_options count")
                continue
            for choice in row.get("models") or []:
                if count > 1 and isinstance(choice, dict) and not choice.get("framework"):
                    issues.append(f"{group} row {name!r} choice {choice.get('id')!r} needs a framework")
    return issues + _runtime_display_issues(settings)


def _runtime_display_issues(settings: str) -> list[str]:
    """Runtime table keeps framework counts and loaded states inside existing cells."""
    issues: list[str] = []
    if "Framework options" in settings:
        issues.append("framework option count belongs in the Framework column, not its own column")
    for key in ("framework_loaded", "model_state"):
        if f"['{key}'," in settings:
            issues.append(f"runtime table must show {key} through cell state, not its own column")
    for needle in (
        "data-framework-options",
        "framework_options",
        "showFramework",
        "ref.frameworkOptions > 1",
        "ref.framework.dataset.state = runtime.frameworkLoaded",
        "ref.model.dataset.state = runtime.modelState",
    ):
        if needle not in settings:
            issues.append(f"runtime table missing framework option behavior: {needle}")
    return issues


def all_issues() -> list[str]:
    return (
        _prose_issues()
        + _polling_issues()
        + _model_label_issues()
        + _category_label_issues()
        + _static_view_issues()
        + _css_redundancy_issues()
        + _listener_marker_issues()
        + _table_consistency_issues()
        + _style_contract_issues()
        + _table_label_issues()
        + _table_memory_unit_issues()
        + _table_clip_issues()
        + _token_confirm_issues()
        + _lan_exposure_issues()
        + _table_search_issues()
        + _review_file_count_issues()
        + _model_choice_label_issues()
        + _ordering_issues()
    )
