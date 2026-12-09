"""Copy frontend/partials/pub-head.html and pub-foot.html into every public page (stdlib only).

Usage: python scripts/sync_partials.py [--check]   (--check exits 1 when a page differs)
"""

import pathlib
import re
import sys

FRONTEND = pathlib.Path(__file__).resolve().parents[1] / "frontend"
PUBLIC = FRONTEND / "public"
HEAD_RE = re.compile(r'<header class="pub-head">.*?</header>', re.S)
FOOT_RE = re.compile(r'<footer class="pub-foot.*?</footer>', re.S)
LINK_RE = re.compile(r'(<li><a href="([^"]*)")>')


def _route(page: pathlib.Path) -> str:
    rel = page.relative_to(PUBLIC).with_suffix("").as_posix()
    return "/" if rel == "index" else "/" + rel


def _head_for(head: str, route: str) -> str:
    """aria-current only on the nav link whose href is this page's route."""
    return LINK_RE.sub(lambda m: m.group(1) + (' aria-current="page">' if m.group(2) == route else ">"), head)


def _swap(pattern: re.Pattern, text: str, block: str) -> str:
    m = pattern.search(text)
    return text[: m.start()] + block + text[m.end() :] if m else text


def sync(check: bool = False) -> list[pathlib.Path]:
    head = (FRONTEND / "partials" / "pub-head.html").read_text(encoding="utf-8").strip()
    foot = (FRONTEND / "partials" / "pub-foot.html").read_text(encoding="utf-8").strip()
    changed = []
    for page in sorted(PUBLIC.rglob("*.html")):
        if "vendor" in page.parts:
            continue
        text = page.read_text(encoding="utf-8")
        if not HEAD_RE.search(text):
            continue
        new = _swap(HEAD_RE, text, _head_for(head, _route(page)))
        new = _swap(FOOT_RE, new, foot)
        if new != text:
            changed.append(page)
            if not check:
                page.write_text(new, encoding="utf-8", newline="\n")
    return changed


if __name__ == "__main__":
    pages = sync(check="--check" in sys.argv)
    for p in pages:
        print(p)
    sys.exit(1 if pages and "--check" in sys.argv else 0)
