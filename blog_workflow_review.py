"""Review the generated homepage card and article in a local Chromium browser."""
import argparse
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import base64
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from threading import Thread
import time
from urllib.parse import unquote, urlsplit


class PreviewHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        parts = unquote(urlsplit(self.path).path).strip("/").split("/")
        allowed = (parts in ([""], ["index.html"]) or
                   (len(parts) == 2 and parts[0] == "assets") or
                   (len(parts) == 2 and parts[0] == "blogs" and self.path.endswith("/")) or
                   (len(parts) == 3 and parts[0] == "blogs" and parts[2] == "index.html") or
                   (len(parts) >= 4 and parts[0] == "blogs" and parts[2] == "assets"))
        if not allowed or any(part.startswith(".") or "\\" in part or ":" in part for part in parts):
            self.send_error(404)
            return
        path = Path(self.translate_path(self.path)).resolve()
        if not path.is_relative_to(Path(self.directory).resolve()):
            self.send_error(404)
            return
        super().do_GET()

    def list_directory(self, path):
        self.send_error(404)
        return None

    def log_message(self, *_):
        pass


@contextmanager
def preview(root):
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(PreviewHandler, directory=str(root))) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def chromium_candidates():
    configured = os.environ.get("BLOG_CHROMIUM")
    if configured:
        executable = shutil.which(configured) or configured
        if not Path(executable).is_file():
            raise RuntimeError(f"BLOG_CHROMIUM does not point to a browser executable: {configured}")
        return [executable]

    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    cache_dirs = [local / "ms-playwright", Path.home() / ".cache" / "ms-playwright"]
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH") not in (None, "", "0"):
        cache_dirs.insert(0, Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]))
    candidates = []
    for cache in cache_dirs:
        for pattern in ("chromium_headless_shell-*/**/chrome-headless-shell.exe",
                        "chromium_headless_shell-*/**/chrome-headless-shell",
                        "chromium-*/**/chrome.exe", "chromium-*/**/chrome"):
            candidates.extend(sorted(cache.glob(pattern), reverse=True))
    if os.name == "nt":
        install_dirs = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                        r"C:\Program Files", r"C:\Program Files (x86)", local]
        for directory in filter(None, install_dirs):
            candidates.extend(Path(directory) / relative for relative in (
                "Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"))
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    available = list(dict.fromkeys(str(path.resolve()) for path in candidates if path.is_file()))
    if not available:
        raise RuntimeError("No Chromium, Chrome, Edge or Playwright browser was found. "
                           "Install one of these browsers or set BLOG_CHROMIUM to its executable.")
    return available


def chromium():
    return chromium_candidates()[0]


@contextmanager
def devtools(executable, profile_root):
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect
    with tempfile.TemporaryDirectory(prefix="blog-browser-", dir=profile_root) as directory:
        flags = [executable, "--headless", "--no-first-run", "--disable-gpu",
                 "--no-proxy-server", "--host-resolver-rules=EXCLUDE 127.0.0.1, MAP * ~NOTFOUND",
                 "--remote-debugging-port=0", f"--user-data-dir={directory}"]
        with subprocess.Popen(flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as browser:
            try:
                port_file = Path(directory) / "DevToolsActivePort"
                for _ in range(80):
                    try:
                        port, endpoint, *_ = port_file.read_text(encoding="utf-8").splitlines()
                    except (FileNotFoundError, PermissionError, ValueError):
                        pass
                    else:
                        break
                    if browser.poll() is not None:
                        raise RuntimeError(f"Chromium exited with status {browser.returncode}.")
                    time.sleep(.1)
                else:
                    raise TimeoutError("Chromium did not publish its DevTools endpoint.")
                with connect(f"ws://127.0.0.1:{port}{endpoint}", open_timeout=5,
                             max_size=32 * 1024 * 1024) as socket:
                    number = 0

                    def call(method, params=None, session=None):
                        nonlocal number
                        number += 1
                        request = {"id": number, "method": method, "params": params or {}}
                        if session:
                            request["sessionId"] = session
                        socket.send(json.dumps(request))
                        deadline = time.monotonic() + 10
                        while time.monotonic() < deadline:
                            result = json.loads(socket.recv(timeout=max(0.01, deadline - time.monotonic())))
                            if result.get("id") == number:
                                if "error" in result:
                                    raise RuntimeError(result["error"]["message"])
                                return result["result"]
                        raise TimeoutError(f"Chromium did not answer {method}.")
                    yield call
            except WebSocketException as error:
                raise RuntimeError(f"Chromium DevTools connection failed: {error}") from error
            finally:
                browser.terminate()
                try:
                    browser.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    browser.kill()


def check_page(call, session, url, width, slug, article, output):
    call("Emulation.setDeviceMetricsOverride",
         {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, session)
    navigation = call("Page.navigate", {"url": url}, session)
    if navigation.get("errorText"):
        raise RuntimeError(navigation["errorText"])
    card_selector = f'a.post[href="blogs/{slug}/"]'
    js = """(() => {
        if (location.href !== URL || document.readyState !== 'complete') return null;
        const scope = ARTICLE ? document : document.querySelector(CARD);
        if (!scope) return {missingCard: true};
        const imgs = [...scope.querySelectorAll('img')];
        imgs.forEach(i => i.loading='eager');
        return {
          overflow: document.documentElement.scrollWidth > innerWidth + 1,
          images: imgs.length, loaded: imgs.filter(i => i.naturalWidth > 0).length,
          brokenCredits: [...scope.querySelectorAll('figcaption a[href^="#"]')]
              .filter(a => !document.getElementById(a.hash.slice(1))).length,
          cropFit: imgs.filter(i => i.closest('.frame,.post__art')).every(i => {
            const box = i.parentElement.getBoundingClientRect();
            return Math.abs(box.height - box.width * .75) < 1;
          }),
          interaction: !!scope.querySelector('main button, main animate, main animateTransform, main [data-animation]')
        };
    })()"""
    js = js.replace("URL", json.dumps(url)).replace("ARTICLE", json.dumps(article)).replace("CARD", json.dumps(card_selector))
    result = None
    for _ in range(40):
        result = call("Runtime.evaluate", {"expression": js, "returnByValue": True}, session)["result"].get("value")
        if result and (result.get("missingCard") or result["images"] == result["loaded"]):
            break
        time.sleep(.1)
    if not result:
        raise RuntimeError(f"Page did not load at {url}")
    page_size = call("Page.getLayoutMetrics", session=session)["cssContentSize"]
    screenshot = call("Page.captureScreenshot", {
        "format": "png", "captureBeyondViewport": True,
        "clip": {"x": 0, "y": 0, "width": width, "height": page_size["height"], "scale": 1},
    }, session)["data"]
    output.write_bytes(base64.b64decode(screenshot))
    result["evidence"] = str(output)
    result["width"] = width
    result["page"] = "article" if article else "homepage"
    return result


def review(root, slug, output_dir, *, article_only=False):
    """Report browser checks with evidence and preserve a distinct manual-review status."""
    output = Path(output_dir)
    try:
        output.mkdir(parents=True, exist_ok=True)
        with preview(root) as base:
            candidates = chromium_candidates()
            failures = []
            for executable in (candidates + candidates)[:max(2, len(candidates))]:
                checks = []
                try:
                    with devtools(executable, output) as call:
                        target = call("Target.createTarget", {"url": "about:blank"})["targetId"]
                        session = call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
                        pages = ("article",) if article_only else ("homepage", "article")
                        for width in (390, 1440):
                            for page in pages:
                                article = page == "article"
                                checks.append(check_page(call, session, base + ("blogs/" + slug + "/" if article else ""),
                                                         width, slug, article, output / f"{page}-{width}.png"))
                    break
                except (ImportError, OSError, RuntimeError, ValueError, TimeoutError) as error:
                    failures.append(f"{Path(executable).name}: {error}")
            else:
                return {"status": "blocked", "checks": checks,
                        "reason": " ".join(dict.fromkeys(failures))}
    except (OSError, RuntimeError) as error:
        return {"status": "blocked", "checks": [], "reason": str(error)}
    failed = any(check.get("missingCard") or check.get("overflow") or check.get("brokenCredits")
                 or check.get("images") != check.get("loaded") or not check.get("cropFit") for check in checks)
    if failed:
        return {"status": "failed", "checks": checks, "browser": executable,
                "reason": "Inspect the failing browser measurements."}
    return {"status": "pending", "checks": checks,
            "browser": executable,
            "reason": "Automated desktop and mobile checks passed. Inspect the screenshots for legibility and crops"
                      + (" and exercise animation controls and reduced motion." if any(c["interaction"] for c in checks) else ".")}


def main():
    from blog_workflow_state import state_root

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    slug = args.slug.removeprefix("blogs/").removesuffix("/")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or not (root / "blogs" / slug / "index.html").is_file():
        parser.error("Choose a post folder with an existing index.html.")
    output = (args.output or state_root() / "evidence" / slug).resolve()
    if output.is_relative_to(root):
        parser.error("Keep review screenshots outside the repository.")
    result = review(root, slug, output, article_only=bool(re.search(r"-trial(?:-\d+)?$", slug)))
    print(json.dumps(result, indent=2))
    return int(result["status"] in {"blocked", "failed"})


if __name__ == "__main__":
    raise SystemExit(main())
