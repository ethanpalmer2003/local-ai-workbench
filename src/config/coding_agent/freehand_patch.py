"""Idempotent local patches for the managed FreeHand source checkout.

The web patch reloads the open session when a backgrounded tab returns, reconnects, or comes back
online, and removes abort timers so slow local sessions and checks never time out. A second patch
adds a prompt hook whose stdout is appended to the first model request of each user turn.
"""

import hashlib
import json
import struct
from pathlib import Path
from typing import Any

from src.shared.io import atomic

OLD_HANDLER = """// Back to the page: the session open is seen now (the tab's mark goes), and what changed meanwhile is drawn.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && view.overview) drawSessions();
});
"""

NEW_HANDLER = """// Back to the page: the session open is seen now (the tab's mark goes), and what changed meanwhile is drawn.
// Mobile browsers can suspend an EventSource while a tab is in the background, leaving the live turn and its
// timer frozen after the server has finished; reload the open session so its snapshot and stream resync.
function resyncOpenSession() {
  if (document.hidden || !view.session) return;
  guard(openSession)(view.session);
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    if (view.overview) drawSessions();
    resyncOpenSession();
  }
});
window.addEventListener("pageshow", (event) => { if (event.persisted) resyncOpenSession(); });
window.addEventListener("online", resyncOpenSession);
"""


WINDOW_BOUNDS_OLD = "  const bounds = readState().bounds || {};"
WINDOW_BOUNDS_PREVIOUS = """  const mode = String(process.env.FREEHAND_WINDOW_MODE || "full").trim().toLowerCase();
  const area = screen.getPrimaryDisplay().workArea;
  const bounds = { x: area.x, y: area.y,
    width: mode === "half" ? Math.round(area.width / 2) : area.width, height: area.height };"""
WINDOW_BOUNDS_NEW = """  const mode = String(process.env.FREEHAND_WINDOW_MODE || "half").trim().toLowerCase();
  const area = screen.getPrimaryDisplay().workArea;
  const bounds = { x: area.x, y: area.y,
    width: mode === "full" ? area.width : Math.round(area.width / 2), height: area.height };"""


def _window_bounds_text(text: str) -> str | None:
    if WINDOW_BOUNDS_NEW in text:
        return text
    for old in (WINDOW_BOUNDS_OLD, WINDOW_BOUNDS_PREVIOUS):
        if old in text:
            return text.replace(old, WINDOW_BOUNDS_NEW, 1)
    if "process.env.FREEHAND_WINDOW_MODE" in text:
        return text
    return None


WEB_TIMEOUT_REPLACEMENTS: dict[str, tuple[tuple[str, str], ...]] = {
    "app.js": (
        ("  const timeout = setTimeout(() => controller.abort(), 30000);\n", ""),
        (
            """    if (controller.signal.aborted) {
      throw Object.assign(new Error("The conversation took too long to open. Try again."), { code: "timeout" });
    }
    throw err;
  } finally {
    clearTimeout(timeout);
  }
""",
            """    throw err;
  }
""",
        ),
    ),
    "state.js": (
        (
            "      const abort = new AbortController();\n      const timeout = setTimeout(() => abort.abort(), 15000);\n",
            "",
        ),
        ('          signal: abort.signal, priority: "high",\n', '          priority: "high",\n'),
        ("      } finally { clearTimeout(timeout); }\n", "      }\n"),
    ),
    "workbench.js": (
        (
            """      let timer;
      try {
        // Bound what the person waits for even during DNS resolution or a sign-in refresh.
        const got = await Promise.race([post("connection-models", { id }, sid), new Promise((resolve, reject) => {
          timer = setTimeout(() => reject(Object.assign(new Error("Connection check timed out. Try again later."),
            { code: "discovery_timeout" })), 5000);
        })]);
""",
            """      try {
        const got = await post("connection-models", { id }, sid);
""",
        ),
        ("        clearTimeout(timer);\n", ""),
    ),
}
WEB_TIMEOUT_MARKERS = {
    "app.js": "The conversation took too long to open",
    "state.js": "abort.abort(), 15000",
    "workbench.js": "timer = setTimeout(() => reject(Object.assign(new Error",
}


def _web_directories(framework_dir: Path) -> list[Path]:
    folders = [framework_dir / "src" / "freehand" / "web"]
    runtime = framework_dir / "desktop" / "runtime" / "freehand" / "_internal" / "freehand" / "web"
    if runtime.is_dir():
        folders.append(runtime)
    dist = framework_dir / "desktop" / "dist"
    if dist.is_dir():
        folders.extend(sorted(dist.glob("*-unpacked/resources/freehand/_internal/freehand/web")))
    return folders


def ensure_web_timeouts(framework_dir: Path) -> bool:
    """Remove FreeHand web abort timers from source and packaged bundles."""
    targets = [
        folder / name
        for folder in _web_directories(framework_dir)
        for name in WEB_TIMEOUT_REPLACEMENTS
        if (folder / name).is_file()
    ]
    if not targets:
        return False
    patched = False
    for path in targets:
        text = path.read_text(encoding="utf-8")
        updated = text
        for old, new in WEB_TIMEOUT_REPLACEMENTS[path.name]:
            if old in updated:
                updated = updated.replace(old, new, 1)
        if updated != text:
            atomic.write_text(path, updated)
            patched = True
        if WEB_TIMEOUT_MARKERS[path.name] in updated:
            return False
        patched = True
    return patched


def _web_resume_targets(framework_dir: Path) -> list[Path]:
    """Source web app plus packaged desktop bundles that serve the same page."""
    targets = [framework_dir / "src" / "freehand" / "web" / "app.js"]
    runtime = framework_dir / "desktop" / "runtime" / "freehand" / "_internal" / "freehand" / "web" / "app.js"
    if runtime.is_file():
        targets.append(runtime)
    dist = framework_dir / "desktop" / "dist"
    if dist.is_dir():
        targets.extend(sorted(dist.glob("*-unpacked/resources/freehand/_internal/freehand/web/app.js")))
    return targets


def ensure_web_resume(framework_dir: Path) -> bool:
    """Apply the web-UI reconnect patch to source and packaged bundles."""
    targets = [path for path in _web_resume_targets(framework_dir) if path.is_file()]
    if not targets:
        return False
    patched = False
    for path in targets:
        text = path.read_text(encoding="utf-8")
        if "function resyncOpenSession()" in text:
            patched = True
            continue
        if OLD_HANDLER not in text:
            return False
        atomic.write_text(path, text.replace(OLD_HANDLER, NEW_HANDLER, 1))
        patched = True
    return patched


def _asar_header(data: bytes) -> tuple[int, dict[str, Any]]:
    header_size = struct.unpack_from("<I", data, 4)[0]
    length = struct.unpack_from("<I", data, 12)[0]
    if header_size != length + 8:
        raise ValueError("unexpected asar header size")
    return 16 + length, json.loads(data[16 : 16 + length].decode("utf-8"))


def _asar_file_nodes(header: dict[str, Any]) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    stack = [header]
    while stack:
        folder = stack.pop()
        files = folder.get("files")
        if not isinstance(files, dict):
            continue
        for node in files.values():
            if not isinstance(node, dict):
                continue
            if isinstance(node.get("files"), dict):
                stack.append(node)
            elif "offset" in node and "size" in node:
                nodes.append(node)
    return sorted(nodes, key=lambda node: int(node["offset"]))


def _asar_integrity(content: bytes, entry: dict[str, Any]) -> None:
    integrity = entry.get("integrity")
    if not isinstance(integrity, dict):
        return
    block = int(integrity.get("blockSize", 4194304))
    integrity["hash"] = hashlib.sha256(content).hexdigest()
    integrity["blocks"] = [
        hashlib.sha256(content[start : start + block]).hexdigest() for start in range(0, len(content), block)
    ]


def _patch_asar_main(path: Path) -> bool:
    data = path.read_bytes()
    base, header = _asar_header(data)
    files = header.get("files")
    if not isinstance(files, dict):
        return False
    entry = files.get("main.js")
    if not isinstance(entry, dict) or "offset" not in entry or "size" not in entry:
        return False
    offset = int(entry["offset"])
    size = int(entry["size"])
    old = data[base + offset : base + offset + size].decode("utf-8")
    patched = _window_bounds_text(old)
    if patched is None:
        return False
    if patched == old:
        return True
    content = patched.encode("utf-8")
    pieces: list[bytes] = []
    cursor = 0
    for node in _asar_file_nodes(header):
        start = int(node["offset"])
        length = int(node["size"])
        payload = content if node is entry else data[base + start : base + start + length]
        node["offset"] = str(cursor)
        node["size"] = len(payload)
        if node is entry:
            _asar_integrity(payload, node)
        pieces.append(payload)
        cursor += len(payload)
    text = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    prefix = struct.pack("<II", 4, 8 + len(text)) + struct.pack("<II", 4 + len(text), len(text))
    atomic.write_bytes(path, prefix + text + b"".join(pieces))
    return True


def ensure_window_mode(framework_dir: Path) -> bool:
    """Make FreeHand start in its configured full or half monitor layout."""
    source = framework_dir / "desktop" / "main.js"
    dist = framework_dir / "desktop" / "dist"
    archives = sorted(dist.glob("*-unpacked/resources/app.asar")) if dist.is_dir() else []
    results: list[bool] = []
    if source.is_file():
        text = source.read_text(encoding="utf-8")
        patched = _window_bounds_text(text)
        if patched is None:
            results.append(False)
        else:
            if patched != text:
                atomic.write_text(source, patched)
            results.append(True)
    for archive in archives:
        try:
            results.append(_patch_asar_main(archive))
        except (OSError, ValueError, KeyError, TypeError, struct.error):
            results.append(False)
    return bool(results) and all(results)


HOOKS_EVENTS_OLD = 'EVENTS = ("on_session_start", "pre_bash", "post_bash", "post_turn")'
HOOKS_EVENTS_NEW = 'EVENTS = ("on_session_start", "pre_bash", "post_bash", "post_turn", "prompt")'
HOOKS_RUN_SOURCE = '''def run_prompt(payload: dict[str, Any], cwd: Path | None = None) -> str:
    """Run configured prompt hooks and return their stdout as model context, capped."""
    texts: list[str] = []
    for spec in configured("prompt"):
        try:
            code, out, _err = _run_shell_json(
                spec["command"], {"event": "prompt", **payload}, spec["timeout_s"], cwd=cwd
            )
        except (subprocess.TimeoutExpired, OSError):
            continue
        if code == 0 and out.strip():
            texts.append(out.strip())
    return "\\n".join(texts)[:4000]


'''
HOOKS_ATTACH_OLD = """    agent.pre_bash_hook = pre_bash
    agent.post_bash_hook = post_bash
    run_event("on_session_start", {"session": sid, "cwd": str(cwd)}, cwd=cwd, blocking=False)"""
HOOKS_ATTACH_NEW = """    def prompt(text: str) -> str:
        return run_prompt({"session": sid, "cwd": str(cwd), "prompt": text}, cwd=cwd)

    agent.pre_bash_hook = pre_bash
    agent.post_bash_hook = post_bash
    agent.prompt_hook = prompt
    run_event("on_session_start", {"session": sid, "cwd": str(cwd)}, cwd=cwd, blocking=False)"""
AGENT_INIT_OLD = """        self.pre_bash_hook: Callable[[str], str | None] | None = None
        self.post_bash_hook: Callable[[str, int, float], Any] | None = None"""
AGENT_INIT_NEW = """        self.pre_bash_hook: Callable[[str], str | None] | None = None
        self.post_bash_hook: Callable[[str, int, float], Any] | None = None
        self.prompt_hook: Callable[[str], str] | None = None
        self.prompt_reminder = ""\n"""
AGENT_SUBMIT_OLD = """                self.flush_notes()
                self.items.append(self.provider.user([{"type": "input_text", "text": text}, *(images or [])]))"""
AGENT_SUBMIT_NEW = """                self.flush_notes()
                self.prompt_reminder = self.prompt_hook(text) if self.prompt_hook else ""
                self.items.append(self.provider.user([{"type": "input_text", "text": text}, *(images or [])]))"""
AGENT_SENDING_OLD = '        self._req = self.trace.request(body, key, self.meta["turn"], cache_points)'
AGENT_SENDING_NEW = """        reminder = self.prompt_reminder
        if reminder and key in ("input", "messages") and isinstance(body.get(key), list):
            self.prompt_reminder = ""
            body[key] = [*body[key], self.provider.note(reminder)]
        self._req = self.trace.request(body, key, self.meta["turn"], cache_points)"""
HOOKS_POST_BASH_OLD = """    def post_bash(command: str, exit_code: int, duration_s: float) -> None:
        run_event("post_bash", {"session": sid, "cwd": str(cwd), "command": command, "exit_code": exit_code,
                                "duration_s": round(duration_s, 3)}, cwd=cwd, blocking=False)"""
HOOKS_POST_BASH_NEW = """    def post_bash(
        command: str, exit_code: int, duration_s: float, output_path: Path | None = None
    ) -> None:
        output_tail = ""
        if output_path is not None:
            try:
                with output_path.open("rb") as stream:
                    stream.seek(max(0, output_path.stat().st_size - 8000))
                    output_tail = stream.read(8000).decode("utf-8", "replace")
            except OSError:
                output_tail = ""
        run_event(
            "post_bash",
            {"session": sid, "cwd": str(cwd), "command": command, "exit_code": exit_code,
             "duration_s": round(duration_s, 3), "output_tail": output_tail},
            cwd=cwd,
            blocking=False,
        )"""
AGENT_POST_BASH_OLD = """        if self.post_bash_hook:
            try:
                self.post_bash_hook(cmd, rc, dur)
            except Exception:  # noqa: BLE001
                pass"""
AGENT_POST_BASH_NEW = """        if self.post_bash_hook:
            try:
                self.post_bash_hook(cmd, rc, dur, outfile)
            except Exception:  # noqa: BLE001
                pass"""


def _apply(path: Path, replacements: list[tuple[str, str]]) -> str | None:
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    for old, _new in replacements:
        if old not in text:
            return None
    for old, new in replacements:
        text = text.replace(old, new, 1)
    return text


def _prompt_targets(framework_dir: Path) -> list[tuple[Path, Path]]:
    """Source checkout plus packaged desktop bundles that run the same hooks and agent."""
    folders = [framework_dir / "src" / "freehand"]
    runtime = framework_dir / "desktop" / "runtime" / "freehand" / "_internal" / "freehand"
    if runtime.is_dir():
        folders.append(runtime)
    dist = framework_dir / "desktop" / "dist"
    if dist.is_dir():
        folders.extend(sorted(dist.glob("*-unpacked/resources/freehand/_internal/freehand")))
    return [
        (folder / "hooks.py", folder / "runtime" / "agent.py")
        for folder in folders
        if (folder / "hooks.py").is_file() and (folder / "runtime" / "agent.py").is_file()
    ]


def ensure_prompt_hook(framework_dir: Path) -> bool:
    """Add a prompt hook event to every FreeHand hooks/agent pair and inject its output into each turn."""
    targets = _prompt_targets(framework_dir)
    if not targets:
        return False
    patched = False
    for hooks, agent in targets:
        hook_text = hooks.read_text(encoding="utf-8")
        agent_text = agent.read_text(encoding="utf-8")
        prompt_done = "agent.prompt_hook = prompt" in hook_text and "self.provider.note(reminder)" in agent_text
        if prompt_done:
            patched_hooks, patched_agent = hook_text, agent_text
        else:
            patched_hooks = _apply(
                hooks,
                [
                    (HOOKS_EVENTS_OLD, HOOKS_EVENTS_NEW),
                    ("\n\ndef run_status_line_command(", "\n\n" + HOOKS_RUN_SOURCE + "def run_status_line_command("),
                    (HOOKS_ATTACH_OLD, HOOKS_ATTACH_NEW),
                ],
            )
            patched_agent = _apply(
                agent,
                [
                    (AGENT_INIT_OLD, AGENT_INIT_NEW),
                    (AGENT_SUBMIT_OLD, AGENT_SUBMIT_NEW),
                    (AGENT_SENDING_OLD, AGENT_SENDING_NEW),
                ],
            )
            if patched_hooks is None or patched_agent is None:
                return False
        if HOOKS_POST_BASH_OLD in patched_hooks:
            patched_hooks = patched_hooks.replace(HOOKS_POST_BASH_OLD, HOOKS_POST_BASH_NEW, 1)
        if AGENT_POST_BASH_OLD in patched_agent:
            patched_agent = patched_agent.replace(AGENT_POST_BASH_OLD, AGENT_POST_BASH_NEW, 1)
        if patched_hooks != hook_text:
            atomic.write_text(hooks, patched_hooks)
        if patched_agent != agent_text:
            atomic.write_text(agent, patched_agent)
        patched = True
    return patched
