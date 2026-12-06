"""Experimental offline browser rendering, fail closed without Linux network isolation.

No target navigation, browser profile reuse, credentials, or live subresource fetching.
Requires a non-root Linux user, unshare user/net namespace support and explicitly
installed Playwright/Chromium. Windows and live browser fetching are not implemented.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading

MAX_HTML_BYTES = 4 * 1024 * 1024
MAX_TEXT_CHARS = 512_000
MAX_CANDIDATES = 4
WORKER_TIMEOUT = 20
_SLOT = threading.BoundedSemaphore(1)


@dataclass(frozen=True)
class RenderOutcome:
    candidates: tuple[str, ...] = ()
    reason: str = ""


def _namespace():
    return os.readlink("/proc/self/ns/net")


def render_offline(html: str) -> RenderOutcome:
    if not sys.platform.startswith("linux") or os.getuid() == 0:
        return RenderOutcome(reason="ISOLATION_UNAVAILABLE")
    unshare = shutil.which("unshare")
    if not unshare:
        return RenderOutcome(reason="ISOLATION_UNAVAILABLE")
    payload = html.encode("utf-8")
    if len(payload) > MAX_HTML_BYTES:
        return RenderOutcome(reason="HTML_BUDGET")
    if not _SLOT.acquire(timeout=WORKER_TIMEOUT):
        return RenderOutcome(reason="RENDER_BUSY")
    try:
        # Pass only environment needed for the interpreter and browser installation.
        env = {key: os.environ[key] for key in (
            "PATH", "HOME", "XDG_CACHE_HOME", "PLAYWRIGHT_BROWSERS_PATH", "LANG", "LC_ALL"
        ) if key in os.environ}
        command = [unshare, "--user", "--map-current-user", "--net", "--",
                   sys.executable, str(Path(__file__).resolve()), "--worker", _namespace()]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env, start_new_session=True) as proc:
            try:
                raw, _ = proc.communicate(payload, timeout=WORKER_TIMEOUT)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.communicate()
                return RenderOutcome(reason="RENDER_TIMEOUT")
            if proc.returncode or len(raw) > 4 * MAX_TEXT_CHARS * MAX_CANDIDATES + 1024:
                return RenderOutcome(reason="RENDER_UNAVAILABLE")
        result = json.loads(raw)
        if not isinstance(result, list) or len(result) > MAX_CANDIDATES:
            return RenderOutcome(reason="INVALID_RENDER_OUTPUT")
        if any(not isinstance(text, str) or len(text) > MAX_TEXT_CHARS or "\x00" in text
               for text in result):
            return RenderOutcome(reason="INVALID_RENDER_OUTPUT")
        return RenderOutcome(tuple(text for text in result if text.strip()), "RENDERED")
    except (OSError, ValueError, UnicodeError):
        return RenderOutcome(reason="RENDER_UNAVAILABLE")
    finally:
        _SLOT.release()


def _worker(parent_namespace: str):
    # Refuse before importing Playwright unless the OS network namespace changed.
    if not sys.platform.startswith("linux") or _namespace() == parent_namespace:
        return 2
    payload = sys.stdin.buffer.read(MAX_HTML_BYTES + 1)
    if len(payload) > MAX_HTML_BYTES:
        return 2
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, chromium_sandbox=True, timeout=8000)
        try:
            context = browser.new_context(offline=True, service_workers="block",
                                          accept_downloads=False)
            try:
                context.route("**/*", lambda route: route.abort())
                context.route_web_socket("**/*", lambda ws: ws.close())
                page = context.new_page()
                page.on("popup", lambda popup: popup.close())
                page.set_content(payload.decode("utf-8"), wait_until="domcontentloaded", timeout=5000)
                page.wait_for_timeout(500)
                if page.url != "about:blank":
                    return 2
                # Only visible text, never the DOM source, hidden data or cookies.
                candidates = page.evaluate("""(limits) => {
                    const nodes = [...document.querySelectorAll('article,main,[role=main]')]
                        .slice(0, limits[0] - 1);
                    if (document.body) nodes.push(document.body);
                    return nodes.map(node => node.innerText || '')
                        .filter(text => text.length <= limits[1]);
                }""", [MAX_CANDIDATES, MAX_TEXT_CHARS])
                if page.url != "about:blank":
                    return 2
                sys.stdout.buffer.write(json.dumps(candidates, ensure_ascii=False).encode("utf-8"))
            finally:
                context.close()
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--worker":
        raise SystemExit(2)
    raise SystemExit(_worker(sys.argv[2]))
