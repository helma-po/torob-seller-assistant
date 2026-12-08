"""Read product metadata from a public HTTPS page."""
import ipaddress
import json
import re
import socket
import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit, urlunsplit


class ProductPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}
        self.title = []
        self.products = []
        self.in_title = False
        self.script = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta":
            key = attrs.get("property") or attrs.get("name")
            if key and attrs.get("content"):
                self.meta[key.lower()] = attrs["content"].strip()
        elif tag == "title":
            self.in_title = True
        elif tag == "script" and attrs.get("type") == "application/ld+json":
            self.script = []

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        if self.script is not None:
            self.script.append(data)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag == "script" and self.script is not None:
            try:
                document = json.loads("".join(self.script))
                nodes = document if isinstance(document, list) else [document]
                for node in nodes:
                    if not isinstance(node, dict):
                        continue
                    graph = node.get("@graph")
                    if isinstance(graph, list):
                        nodes.extend(graph)
                    types = node.get("@type", [])
                    if "Product" in (types if isinstance(types, list) else [types]):
                        self.products.append(node)
            except (ValueError, RecursionError):
                pass
            self.script = None

    def report(self, url):
        product = self.products[0] if len(self.products) == 1 else {}
        title = product.get("name") or self.meta.get("og:title") or "".join(self.title)
        fields = {}
        for label, value in [("عنوان صفحه", title), ("برند", product.get("brand")),
                             ("مدل", product.get("model")), ("شناسه کالا", product.get("sku"))]:
            if isinstance(value, dict):
                value = value.get("name")
            if isinstance(value, (str, int)) and str(value).strip():
                fields[label] = str(value).strip()[:250]
        image = product.get("image") or self.meta.get("og:image")
        if image:
            fields["تصویر"] = "نشانی تصویر در صفحه درج شده است."
        return {"source": url, "fields": fields, "answer": (
            "اطلاعات درج‌شده در صفحه را با عنوان و مدل کالای خودتان مقایسه کنید."
            if fields else "صفحه باز شد، اما اطلاعات قابل خواندن محصول در HTML آن پیدا نشد."
        ), "notice": "نتیجه بر اساس صفحه عمومی است. برای وضعیت درخواست، تاریخچه پنل فروشگاه را ببینید."}


def inspect_url(url):
    for _ in range(4):
        p = urlsplit(url)
        if p.scheme != "https" or not p.hostname or p.username or p.password or p.port not in (443, None):
            raise ValueError("لینک کامل HTTPS صفحه محصول را وارد کنید.")
        host = p.hostname.encode("idna").decode()
        if not re.fullmatch(r"[a-zA-Z0-9.-]+", host):
            raise ValueError("دامنه معتبر وارد کنید.")
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        ips = [ipaddress.ip_address(a[4][0]) for a in addresses]
        if not ips or not all(i.is_global and not i.is_multicast for i in ips):
            raise ValueError("لینک باید مربوط به یک سایت عمومی باشد.")
        ip = str(ips[0]) if ips[0].version == 4 else f"[{ips[0]}]"
        encoded = urlunsplit(("https", host, quote(p.path or "/", safe="/%:@!$&'()*+,;=-._~"),
                              quote(p.query, safe="=&%/?:+;,@"), ""))
        with tempfile.TemporaryDirectory() as tmp:
            body = Path(tmp) / "page"
            response = subprocess.run(["curl","-q","--silent","--globoff","--noproxy","*","--proto","=https",
                "--resolve",f"{host}:443:{ip}","--max-time","8","--max-filesize","2097152",
                "--output",str(body),"--write-out","%{http_code}\n%{content_type}\n%{redirect_url}",encoded],
                capture_output=True, timeout=10)
            if response.returncode:
                raise ValueError("دریافت صفحه ممکن نشد. دسترسی عمومی لینک و اتصال اینترنت را بررسی کنید.")
            code, mime, redirect = response.stdout.decode(errors="replace").split("\n", 2)
            if code in ("301","302","303","307","308") and redirect:
                url = urljoin(encoded, redirect)
                continue
            if code != "200":
                raise ValueError("سایت اجازه خواندن صفحه را نداد یا صفحه در دسترس نیست (HTTP "+code+").")
            if "html" not in mime.lower():
                raise ValueError("این لینک به صفحه HTML محصول اشاره نمیکند.")
            parser = ProductPage()
            parser.feed(body.read_text(encoding="utf-8", errors="replace"))
            return parser.report(encoded)
    raise ValueError("تعداد تغییر آدرس صفحه بیش از حد است.")
