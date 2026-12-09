"""Public header/footer partials stay in sync, and no page has inline style or script (pure file parsing)."""

import importlib.util
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
spec = importlib.util.spec_from_file_location("sync_partials", ROOT / "scripts" / "sync_partials.py")
sync_partials = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync_partials)


def _pages():
    public = [p for p in (FRONTEND / "public").rglob("*.html") if "vendor" not in p.parts]
    return sorted(public + list((FRONTEND / "app").rglob("*.html")))


def test_public_partials_in_sync():
    assert sync_partials.sync(check=True) == []


def test_aria_current_only_on_own_route():
    index = (FRONTEND / "public" / "index.html").read_text(encoding="utf-8")
    privasi = (FRONTEND / "public" / "legal" / "privasi.html").read_text(encoding="utf-8")
    assert '<a href="/" aria-current="page">Beranda</a>' in index
    assert index.count("aria-current") == 1
    assert "aria-current" not in privasi.split("</header>")[0].split('<header class="pub-head">')[1]


def test_every_public_header_page_is_synced():
    pages = [p for p in (FRONTEND / "public").rglob("*.html") if '<header class="pub-head">' in p.read_text("utf-8")]
    assert len(pages) >= 10
    assert any(p.name == "403.html" for p in pages)


class _Inline(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found, self.script_src = [], False

    def handle_starttag(self, tag, attrs):
        names = {k for k, _ in attrs}
        if tag == "style":
            self.found.append("<style>")
        if "style" in names:
            self.found.append("style=")
        self.found += [f"{k}=" for k in names if k.startswith("on")]
        self.script_src = tag == "script" and "src" not in names
        if self.script_src and dict(attrs).get("type") != "application/json":
            self.found.append("inline <script>")


def test_no_inline_style_or_script():
    bad = {}
    for page in _pages():
        parser = _Inline()
        parser.feed(page.read_text(encoding="utf-8"))
        if parser.found:
            bad[str(page.relative_to(FRONTEND))] = parser.found
    assert bad == {}
