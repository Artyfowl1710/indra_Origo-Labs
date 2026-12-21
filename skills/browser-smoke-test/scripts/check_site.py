"""Fetch a localhost page and verify local script/link/img assets return HTTP 200."""
from __future__ import annotations
import argparse, json, sys, urllib.error, urllib.parse, urllib.request
from html.parser import HTMLParser


class AssetParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.assets: list[tuple[str, str]] = []
        self.stack: list[str] = []
        self.errors: list[str] = []
        self.has_title = False

    def handle_starttag(self, tag: str, attrs):
        t = tag.lower()
        ad = dict(attrs)
        if t == "script" and ad.get("src"):
            self.assets.append(("script", ad["src"]))
        elif t == "link" and ad.get("href") and (ad.get("rel") or "").lower() in ("stylesheet", "icon", "modulepreload", ""):
            self.assets.append(("link", ad["href"]))
        elif t == "img" and ad.get("src"):
            self.assets.append(("img", ad["src"]))
        if t == "title":
            self.has_title = True
        if t in ("script", "style", "title"):
            self.stack.append(t)

    def handle_endtag(self, tag: str):
        t = tag.lower()
        if t in ("script", "style", "title"):
            if self.stack and self.stack[-1] == t:
                self.stack.pop()
            else:
                self.errors.append(f"Mismatched closing tag </{t}>")


def fetch(url: str, timeout: float = 5.0) -> tuple[int, str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "IndraSmokeTest/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "")
            body = resp.read(512_000).decode("utf-8", errors="replace") if "text" in ctype or "html" in ctype else ""
            return int(resp.status), ctype, body
    except urllib.error.HTTPError as exc:
        return int(exc.code), "", ""
    except Exception as exc:
        return 0, str(exc), ""


def main() -> int:
    p = argparse.ArgumentParser(description="Smoke-test localhost HTML and assets")
    p.add_argument("url", help="Base URL (e.g. http://127.0.0.1:8080/)")
    p.add_argument("--timeout", type=float, default=5.0)
    args = p.parse_args()

    status, ctype, html = fetch(args.url, args.timeout)
    if status != 200:
        print(json.dumps({"ok": False, "url": args.url, "status": status, "error": ctype}, indent=2))
        return 1

    parser = AssetParser()
    parser.feed(html)
    issues = list(parser.errors)
    if parser.stack:
        issues.append(f"Unclosed tags: {parser.stack}")

    base = urllib.parse.urlparse(args.url)
    checked = []
    seen = set()
    for kind, raw in parser.assets:
        if raw.startswith(("data:", "javascript:", "mailto:", "#")):
            continue
        full = urllib.parse.urljoin(args.url, raw)
        parsed = urllib.parse.urlparse(full)
        if parsed.netloc != base.netloc or full in seen:
            continue
        seen.add(full)
        st, err, _ = fetch(full, args.timeout)
        checked.append({"kind": kind, "url": full, "status": st})
        if st != 200:
            issues.append(f"Asset {kind} {full} returned status {st} {err}".strip())

    ok = not issues
    print(json.dumps({"ok": ok, "url": args.url, "status": status, "has_title": parser.has_title, "assets_checked": checked, "issues": issues}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
