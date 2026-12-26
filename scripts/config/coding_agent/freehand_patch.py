"""Idempotent local patches for the managed FreeHand source checkout.

FreeHand's web UI opens one EventSource per session. Mobile browsers can suspend that stream when a
tab is backgrounded, which leaves the live turn and its elapsed timer frozen even after the server
has finished. The patch reloads the open session from its snapshot when the page returns, reconnects,
or comes back online.
"""

from pathlib import Path

from scripts.shared.io import atomic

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


def ensure_web_resume(framework_dir: Path) -> bool:
    """Apply the web-UI reconnect patch once. return True when the source is patched."""
    path = framework_dir / "src" / "freehand" / "web" / "app.js"
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    if "function resyncOpenSession()" in text:
        return True
    if OLD_HANDLER not in text:
        return False
    atomic.write_text(path, text.replace(OLD_HANDLER, NEW_HANDLER, 1))
    return True
