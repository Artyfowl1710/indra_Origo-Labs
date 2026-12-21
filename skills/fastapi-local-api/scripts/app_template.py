"""Minimal local JSON API with /health and CORS (FastAPI if installed, else stdlib)."""
from __future__ import annotations
import argparse, json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware
    import uvicorn
    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False


def make_fastapi_app():
    app = FastAPI(title="Indra Local API")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health():
        return {"ok": True, "engine": "fastapi"}

    @app.post("/echo")
    def echo(payload: dict):
        return {"received": payload}

    return app


class StdlibHandler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict):
        raw = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self):
        self._send(200, {"ok": True})

    def do_GET(self):
        if self.path.rstrip("/") == "/health":
            return self._send(200, {"ok": True, "engine": "stdlib"})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return self._send(400, {"error": "invalid json"})
        if self.path.rstrip("/") == "/echo":
            return self._send(200, {"received": data})
        return self._send(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        return


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    args = p.parse_args()
    if HAS_FASTAPI:
        uvicorn.run(make_fastapi_app(), host=args.host, port=args.port)
    else:
        srv = ThreadingHTTPServer((args.host, args.port), StdlibHandler)
        srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
