import json
import mimetypes
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

from generator import (
    BASE_DIR,
    VARIANTS_DIR,
    generate_variant,
    load_history,
    reset_history,
)

HOST = "127.0.0.1"
PORT = 8765
UI_FILE = os.path.join(BASE_DIR, "ui.html")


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

    def _send_file(self, path: str):
        if not os.path.isfile(path):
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
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = unquote(self.path.split("?")[0])
        if path in ("/", "/index.html"):
            self._send_file(UI_FILE)
        elif path == "/api/state":
            history = load_history()
            self._send_json(
                {
                    "used_qids_count": len(history.get("used_qids", [])),
                    "used_zids_count": len(history.get("used_zids", [])),
                    "variants": list(reversed(history.get("variants", []))),
                }
            )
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
