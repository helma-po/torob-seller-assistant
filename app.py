"""Local seller assistant. Python 3, standard library only."""
from inspect_product import inspect_url
import subprocess
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib import request

ROOT = Path(__file__).resolve().parent


def normalize(text):
    return " ".join(re.findall(r"\w+", text.translate(str.maketrans("يك‌", "یک ")).lower()))


def reply(question, guides, model):
    words = " " + normalize(question) + " "
    hits = [g for g in guides if any(" " + normalize(t) + " " in words for t in [g["topic"], *g["terms"]])]
    if not hits:
        return {"answer": "برای این سوال منبعی پیدا نکردم. موضوع یا متن پیام پنل رو دقیق‌تر بنویس."}
    if len(hits) > 1:
        return {"answer": "اول کدوم موضوع رو بررسی کنیم؟", "choices": [g["topic"] for g in hits]}
    guide = hits[0]
    result = {"answer": guide["answer"], "source": guide["source"]}
    if model:
        payload = {"model": model, "stream": False, "system": (ROOT / "prompt.txt").read_text(),
                   "prompt": json.dumps({"question": question, "source": guide["answer"]}, ensure_ascii=False)}
        try:
            with request.urlopen(request.Request("http://127.0.0.1:11434/api/generate", data=json.dumps(payload).encode(),
                                                 headers={"Content-Type": "application/json"}), timeout=45) as response:
                generated = json.load(response)["response"].strip()
            if generated:
                result["answer"] = generated
        except (OSError, ValueError, KeyError):
            result["notice"] = "مدل محلی در دسترس نبود. پاسخ ذخیره‌شده نمایش داده شد."
    return result


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, mime):
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def json(self, code, value):
        self.send(code, json.dumps(value, ensure_ascii=False).encode(), "application/json")

    def do_GET(self):
        path = self.path.partition("?")[0]
        if path == "/font.css":
            return self.send(200, (ROOT / "font.css").read_bytes(), "text/css")
        if path == "/api/topics":
            return self.json(200, [g["topic"] for g in self.server.guides])
        if path == "/market" and not self.server.pro:
            return self.send(403, (ROOT / "locked.html").read_bytes(), "text/html")
        page = {"/": "index.html", "/market": "trends.html"}.get(path)
        if page:
            return self.send(200, (ROOT / page).read_bytes(), "text/html")
        self.send_error(404)

    def do_POST(self):
        if self.path not in ("/api/ask", "/api/inspect"):
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 16000:
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            if self.path == "/api/inspect":
                url = data["url"]
                if not isinstance(url, str) or len(url) > 4000:
                    raise ValueError()
                try:
                    return self.json(200, inspect_url(url.strip()))
                except ValueError as exc:
                    return self.json(400, {"answer":str(exc)})
                except (OSError, subprocess.TimeoutExpired):
                    return self.json(502, {"answer":"اتصال به سایت برقرار نشد."})
            question = data["question"]
            if not isinstance(question, str) or not 0 < len(question.strip()) <= 1000:
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            return self.json(400, {"answer": "سوال معتبر وارد کن."})
        self.json(200, reply(question, self.server.guides, self.server.model))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--pro", action="store_true", help="simulate an active market subscription")
    cli.add_argument("--port", type=int, default=8765)
    cli.add_argument("--model", help="optional installed Ollama model")
    args = cli.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    private = ROOT / "knowledge.local.json"
    server.guides = json.loads((private if private.exists() else ROOT / "knowledge.json").read_text())
    server.pro, server.model = args.pro, args.model
    print(f"http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever()
