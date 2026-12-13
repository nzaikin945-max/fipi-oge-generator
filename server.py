import base64
import json
import mimetypes
import os
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

from fipi_client import FipiClient
from generator import (
    BASE_DIR,
    IMAGES_DIR,
    VARIANTS_DIR,
    generate_variant,
    load_history,
    reset_history,
)

HOST = "127.0.0.1"
PORT = 8765
UI_FILE = os.path.join(BASE_DIR, "ui.html")
SOLVE_FILE = os.path.join(BASE_DIR, "solve.html")


def _safe_variant_path(filename: str) -> str:
    clean = os.path.basename(filename)
    full = os.path.abspath(os.path.join(VARIANTS_DIR, clean))
    if not full.startswith(os.path.abspath(VARIANTS_DIR)):
        return ""
    return full


def _embed_images_base64(html_text: str) -> str:
    """Replace ./images/<file> with inline base64 data URIs for standalone download."""
    def repl(match: re.Match) -> str:
        fname = match.group(1)
        img_path = os.path.abspath(os.path.join(IMAGES_DIR, os.path.basename(fname)))
        if not os.path.isfile(img_path):
            return match.group(0)
        ctype, _ = mimetypes.guess_type(img_path)
        ctype = ctype or "image/png"
        with open(img_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        return f'src="data:{ctype};base64,{b64}"'

    return re.sub(r'src=["\']\./images/([^"\']+)["\']', repl, html_text)


class GeneratorHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, data: dict, status: int = 200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: str, download_name: str = ""):
        if not path or not os.path.isfile(path):
            self.send_error(404, "Not Found")
            return
        ctype, _ = mimetypes.guess_type(path)
        ctype = ctype or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/javascript":
            ctype += "; charset=utf-8"
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = unquote(self.path.split("?")[0])
        if path in ("/", "/index.html"):
            self._send_file(UI_FILE)
        elif path.startswith("/solve/"):
            self._send_file(SOLVE_FILE)
        elif path == "/api/state":
            history = load_history()
            self._send_json(
                {
                    "used_qids_count": len(history.get("used_qids", [])),
                    "used_zids_count": len(history.get("used_zids", [])),
                    "variants": list(reversed(history.get("variants", []))),
                }
            )
        elif path.startswith("/api/download/"):
            fname = path[len("/api/download/") :].lstrip("/")
            full = _safe_variant_path(fname)
            if not full or not os.path.isfile(full):
                self.send_error(404, "Not Found")
                return
            with open(full, "r", encoding="utf-8") as f:
                bundled = _embed_images_base64(f.read()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="OGE_{os.path.basename(full)}"')
            self.send_header("Content-Length", str(len(bundled)))
            self.end_headers()
            self.wfile.write(bundled)
        elif path.startswith("/variants/"):
            rel = path[len("/variants/") :].lstrip("/")
            safe_path = os.path.abspath(os.path.join(VARIANTS_DIR, rel))
            if not safe_path.startswith(os.path.abspath(VARIANTS_DIR)):
                self.send_error(403, "Forbidden")
                return
            self._send_file(safe_path)
        else:
            self.send_error(404, "Not Found")

    def do_POST(self):
        path = unquote(self.path.split("?")[0])
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {}

        if path == "/api/generate":
            avoid_repeats = bool(body.get("avoid_repeats", True))
            try:
                meta = generate_variant(avoid_repeats=avoid_repeats)
                self._send_json({"ok": True, "variant": meta})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, status=500)
        elif path == "/api/check":
            items = body.get("items", [])
            client = FipiClient()
            try:
                client.init_session()
            except Exception as e:
                self._send_json({"ok": False, "error": f"Нет доступа к ФИПИ для проверки: {e}"}, status=502)
                return
            results = {}
            for item in items:
                num = str(item.get("num", ""))
                guid = str(item.get("guid", "")).strip()
                qkind = str(item.get("qkind", "ILI_STD_SHORT"))
                cboxes = int(item.get("cboxes") or 3)
                ans = str(item.get("answer", "")).strip()
                if not ans:
                    results[num] = "empty"
                    continue
                if not guid:
                    results[num] = "unknown"
                    continue
                try:
                    ok = client.verify_answer(guid, ans, qkind_code=qkind, checkbox_count=cboxes)
                    results[num] = "correct" if ok is True else ("wrong" if ok is False else "unknown")
                except Exception:
                    results[num] = "unknown"
            self._send_json({"ok": True, "results": results})
        elif path == "/api/reset":
            reset_history()
            self._send_json({"ok": True})
        else:
            self.send_error(404, "Not Found")


def main():
    os.makedirs(VARIANTS_DIR, exist_ok=True)
    server = ThreadingHTTPServer((HOST, PORT), GeneratorHandler)
    url = f"http://{HOST}:{PORT}/"
    print(f"Генератор вариантов ОГЭ ФИПИ запущен: {url}")
    threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nСервер остановлен.")
        server.server_close()


if __name__ == "__main__":
    main()
