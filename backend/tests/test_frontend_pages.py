"""Served HTML pages (route table in app/pages.py) and static checks of every page file."""

import re
from datetime import UTC
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

import pytest

from app import pages
from app.cli import SETTINGS
from app.pages import ADMIN_DYNAMIC, ADMIN_PAGES, APP_DYNAMIC, APP_PAGES, APP_ROOT, PAGES, REDIRECTS, WEB_ROOT
from app.services import codes
from app.services.sessions import SESSION_COOKIE, create_session_token

ALL_FILES = sorted(
    set(PAGES.values())
    | {"403.html"}
    | {f"app/{f}" for f in (*APP_PAGES.values(), *APP_DYNAMIC.values(), *ADMIN_PAGES.values(), *ADMIN_DYNAMIC.values())}
)  # "app/" = APP_ROOT
VOID = {"meta", "link", "input", "img", "br", "hr", "source"}


class Page(HTMLParser):
    """Collects every tag as {tag, attrs, ancestors, text}; text of non-void tags is gathered on close."""

    def __init__(self):
        super().__init__()
        self.tags, self.stack, self.html_attrs, self.title = [], [], {}, ""
        self.head_scripts = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.html_attrs = a
        node = {
            "tag": tag,
            "attrs": a,
            "ancestors": [s["tag"] for s in self.stack],
            "anc": list(self.stack),
            "text": "",
        }
        self.tags.append(node)
        if tag == "script" and "head" in node["ancestors"]:
            self.head_scripts.append(a)
        if tag not in VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        for s in self.stack:
            s["text"] += data
        if self.stack and self.stack[-1]["tag"] == "title":
            self.title += data

    def find(self, tag):
        return [t for t in self.tags if t["tag"] == tag]


def parse(file: str) -> Page:
    p = Page()
    path = APP_ROOT / file.removeprefix("app/") if file.startswith("app/") else WEB_ROOT / file
    p.feed(path.read_text(encoding="utf-8"))
    return p


def test_public_pages_served(client):
    for path in PAGES:
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.headers["content-type"].startswith("text/html")
        assert '<html lang="id">' in r.text
        assert "no-cache" in r.headers["cache-control"]
        assert client.head(path).status_code == 200


def test_app_page_redirects_to_login(client):
    r = client.get("/app/dasbor", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/auth/login?next=%2Fapp%2Fdasbor"


def test_app_page_with_session(client, db, user):
    client.cookies.set(SESSION_COOKIE, create_session_token(user))
    r = client.get("/app/dasbor", follow_redirects=False)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    user.status = "suspended"
    db.flush()
    assert client.get("/app/dasbor", follow_redirects=False).status_code == 303


def test_app_file_paths_need_session(client, user):
    for path in ("/app/dasbor.html", "/app/", "/app/x/y", "/app/%2e%2e/index.html"):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/auth/login?next="), path
    # variants that reach the static mount instead of the guarded route must not find the page
    for path in ("/APP/dasbor.html", "/app%5cdasbor.html", r"/app\dasbor.html", "/css/%2e%2e/app/dasbor.html"):
        r = client.get(path, follow_redirects=False)
        assert r.status_code in (303, 404) and '<main id="main"></main>' not in r.text, path
    client.cookies.set(SESSION_COOKIE, create_session_token(user))
    r = client.get("/app/dasbor.html")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert client.get("/app/nada.html").status_code == 404
    assert client.get("/app/%2e%2e/index.html").status_code == 404
    assert client.get("/css/x.css").status_code == 404  # static mount still reachable, no redirect


def test_dynamic_app_routes(client, user):
    for path, _file in (
        ("/app/lahan/12", "lahan.html"),
        ("/app/analisis/7", "analisis-detail.html"),
        ("/app/unggah/batch/3", "batch.html"),
    ):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/auth/login?next=" + quote(path, safe=""), path
    r = client.get("/app/lahan/12?tab=zona", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/auth/login?next=%2Fapp%2Flahan%2F12%3Ftab%3Dzona"
    client.cookies.set(SESSION_COOKIE, create_session_token(user))
    for path, file in (
        ("/app/lahan/12", "lahan.html"),
        ("/app/analisis/7", "analisis-detail.html"),
        ("/app/unggah/batch/3", "batch.html"),
    ):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store", path
        assert r.content == (APP_ROOT / file).read_bytes(), path
    assert client.get("/app/lahan/abc").status_code == 404


def test_native_post_goes_back_to_page(client, user):
    r = client.post("/auth/login", data={"identifier": "x", "password": "rahasia"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/auth/login"
    r = client.post("/app/profil", data={"full_name": "x"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/auth/login?next=%2Fapp%2Fprofil"
    r = client.post("/app/dasbor.html", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/auth/login?next=")
    client.cookies.set(SESSION_COOKIE, create_session_token(user))
    for path in ("/app/profil", "/app/dasbor", "/app/dasbor.html"):
        r = client.post(path, data={"a": "b"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == path, path


def test_redirects(client):
    for src, dst in REDIRECTS.items():
        r = client.get(src, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == dst, src


def test_unknown_path_404_page(client):
    r = client.get("/tidak-ada")
    assert r.status_code == 404 and "Halaman tidak ditemukan" in r.text


def test_legacy_frontend_removed(client):
    assert client.get("/lama/").status_code == 404
    assert client.get("/lama/app.js").status_code == 404


def test_tooling_not_served(client):
    for path in ("/package.json", "/eslint.config.js", "/node_modules/eslint/package.json"):
        assert client.get(path).status_code == 404, path


def test_reset_link_points_to_page():
    assert codes.LINK_PATH["password_reset"] == "/auth/reset-password"


@pytest.mark.parametrize("file", ALL_FILES)
def test_html_basics(file):
    p = parse(file)
    assert p.html_attrs.get("lang") == "id"
    assert p.title.strip()
    viewport = next(t["attrs"].get("content", "") for t in p.find("meta") if t["attrs"].get("name") == "viewport")
    assert "maximum-scale" not in viewport and "user-scalable" not in viewport


@pytest.mark.parametrize("file", ALL_FILES)
def test_local_assets_exist(file):
    for t in parse(file).tags:
        ref = t["attrs"].get("src") or t["attrs"].get("href") or ""
        if not ref.startswith("/") or ref.startswith("//"):
            continue
        path = ref.split("#")[0].split("?")[0]
        if re.search(r"\.\w+$", path):
            assert (WEB_ROOT / path.lstrip("/")).is_file(), f"{file}: {ref}"


@pytest.mark.parametrize("file", ALL_FILES)
def test_page_links_resolve(file):
    known = set(PAGES) | set(APP_PAGES) | set(REDIRECTS) | {"/api/me/export"}
    for t in parse(file).tags:
        ref = t["attrs"].get("href") or ""
        if not ref.startswith("/") or ref.startswith("//"):
            continue
        path = re.split(r"[#?]", ref)[0]
        if not re.search(r"\.\w+$", path):
            assert path in known, f"{file}: dangling link {ref}"


@pytest.mark.parametrize("file", ALL_FILES)
def test_no_third_party_assets(file):
    for t in parse(file).tags:
        attr = {"script": "src", "link": "href", "img": "src", "source": "src"}.get(t["tag"])
        ref = t["attrs"].get(attr, "") if attr else ""
        assert not ref.startswith(("http:", "https:", "//")), f"{file}: {ref}"


def _labelled(p, t):
    a = t["attrs"]
    if a.get("aria-label") or a.get("aria-labelledby") or "label" in t["ancestors"]:
        return True
    return any(lb["attrs"].get("for") == a.get("id") and a.get("id") for lb in p.find("label"))


@pytest.mark.parametrize("file", ALL_FILES)
def test_inputs_labelled(file):
    p = parse(file)
    for t in p.find("input") + p.find("select") + p.find("textarea"):
        if t["tag"] == "input" and t["attrs"].get("type") in ("hidden", "submit", "button"):
            continue
        assert _labelled(p, t), f"{file}: unlabelled {t['attrs']}"


@pytest.mark.parametrize("file", ALL_FILES)
def test_images_have_alt(file):
    for t in parse(file).find("img"):
        assert "alt" in t["attrs"], f"{file}: {t['attrs']}"


@pytest.mark.parametrize("file", ALL_FILES)
def test_buttons_named(file):
    for t in parse(file).find("button"):
        assert t["text"].strip() or t["attrs"].get("aria-label"), f"{file}: unnamed button"


@pytest.mark.parametrize("file", ALL_FILES)
def test_password_forms_post(file):
    p = parse(file)
    for f in p.find("form"):
        has_pw = any(i["attrs"].get("type") == "password" and f in i["anc"] for i in p.find("input"))
        if has_pw:
            assert f["attrs"].get("method", "").lower() == "post", file


@pytest.mark.parametrize("file", ALL_FILES)
def test_boot_script_first(file):
    first = parse(file).head_scripts[0]
    assert first.get("src") == "/js/boot.js"
    assert not {"type", "defer", "async"} & first.keys()


PUBLIC = [p for p in PAGES if p != "/komponen"]
LEGAL = {"/legal/privasi": "privacy_notice", "/legal/ketentuan": "terms_of_use", "/legal/cookie": "cookie_policy"}


def _text(path):
    return (WEB_ROOT / PAGES[path]).read_text(encoding="utf-8")


@pytest.mark.parametrize("path", PUBLIC)
def test_footer_links_on_public_pages(path):
    hrefs = {t["attrs"].get("href") for t in parse(PAGES[path]).find("a")}
    assert {"/legal/privasi", "/legal/ketentuan", "/legal/cookie", "/#kontak"} <= hrefs


@pytest.mark.parametrize("path", PUBLIC)
def test_public_head_order(path):
    html = _text(path)
    order = ["/css/tokens.css", "/css/base.css", "/css/public.css", "/js/boot.js"]
    idx = [html.index(f'"{o}"') for o in order]
    assert idx == sorted(idx)


@pytest.mark.parametrize("path", PUBLIC)
def test_public_nav(path):
    hrefs = {t["attrs"].get("href") for t in parse(PAGES[path]).find("a")}
    assert {"/", "/#tentang", "/#layanan", "/auth/register#panduan", "/auth/login", "/auth/register"} <= hrefs


@pytest.mark.parametrize("path,key", LEGAL.items())
def test_legal_pages_show_seed_versions(path, key):
    html = _text(path)
    assert SETTINGS["legal_versions"][key] in html and "Terakhir diperbarui" in html
    for other in set(LEGAL) - {path}:
        assert f'href="{other}"' in html
    assert 'aria-current="page"' in html


LEGAL_TERMS = {
    "/legal/privasi": [
        "UU No. 27 Tahun 2022",
        "Data yang kami kumpulkan",
        "Tujuan pemrosesan",
        "Penyimpanan dan keamanan",
        "Berbagi dengan pihak ketiga",
        "tidak menjual",
        "Esri",
        "OpenStreetMap",
        "WhatsApp",
        "Hak Anda",
        "Kontak pelindungan data",
        "Unduh data saya",
        "Minta hapus akun",
    ],
    "/legal/ketentuan": [
        "Kelayakan",
        "21 tahun",
        "Larangan penggunaan",
        "Hak kekayaan intelektual",
        "lisensi non-eksklusif",
        "Batasan tanggung jawab",
        "perkiraan",
        "Pengakhiran",
        "Hukum yang berlaku",
        "musyawarah",
        "Pengadilan Negeri Jember",
    ],
    "/legal/cookie": [
        "Wajib",
        "Selalu Aktif",
        "Fungsional & Preferensi",
        "Analitik & Kinerja",
        "Pemasaran & Penargetan",
    ],
}


@pytest.mark.parametrize("path", LEGAL_TERMS)
def test_legal_pages_cover_required_sections(path):
    html = _text(path).replace("&amp;", "&")
    for term in LEGAL_TERMS[path]:
        assert term in html, f"{path}: {term}"


def test_landing_copy():
    html = _text("/")
    for term in [
        "Foto disimpan utuh tanpa kompresi.",
        "Bila sinyal putus, tekan Coba Lagi.",
        "di atas 21 tahun",
        "Lihat kesehatan padi Anda dari foto drone biasa",
        "Luas efektif",
        "contoh",
        "Sangat Sehat",
        "Sehat",
        "Kurang Sehat",
        "Rusak",
        "Non Vegetasi",
        "#1a9850",
        "#91cf60",
        "#fee08b",
        "#d73027",
        "#8c8c8c",
        "Kontak pengelola akan diumumkan",
    ]:
        assert term in html, term
    ids = {t["attrs"].get("id") for t in parse("index.html").tags}
    assert {"tentang", "layanan", "cara", "kontak", "main"} <= ids
    assert "Unggahan bisa lanjut" not in html


def test_legal_redirects():
    assert (
        REDIRECTS["/tentang"] == "/#tentang"
        and REDIRECTS["/layanan"] == "/#layanan"
        and REDIRECTS["/kontak"] == "/#kontak"
    )


def test_login_page_copy():
    html = _text("/auth/login")
    for term in [
        "Masuk ke Sawahku",
        "Nama pengguna atau email",
        'autocomplete="username"',
        'autocomplete="current-password"',
        ">Masuk</button>",
        'href="/auth/forgot-password"',
        "Lupa kata sandi?",
        'href="/auth/register"',
        "Sesi Anda berakhir. Silakan masuk kembali.",
        "Kata sandi berhasil diubah. Silakan masuk.",
    ]:
        assert term in html, term
    p = parse("auth/login.html")
    ids = {t["attrs"].get("id"): t for t in p.tags}
    user = next(t for t in p.find("input") if t["attrs"].get("autocomplete") == "username")
    assert any(
        lb["attrs"].get("for") == user["attrs"]["id"] and "Nama pengguna atau email" in lb["text"]
        for lb in p.find("label")
    )
    assert "hidden" in ids["flag-sesi"]["attrs"] and "hidden" in ids["flag-reset"]["attrs"]


def test_verify_page_copy():
    html = _text("/auth/verify-code")
    for term in [
        "Verifikasi Kode",
        "Verifikasi &amp; Masuk",
        "Percayai perangkat ini selama 30 hari",
        "Kirim ulang",
        "Kirim kode lewat email",
        "Bukan Anda?",
        'href="/auth/login"',
        "Kembali ke Login",
        'id="otp"',
    ]:
        assert term in html, term


def test_forgot_page_copy():
    html = _text("/auth/forgot-password")
    for term in [
        "Lupa kata sandi",
        "Nama pengguna atau email",
        ">Kirim</button>",
        "Hubungi admin atau ketua kelompok tani",
        'href="/auth/reset-password"',
        "Saya punya kode dari admin",
    ]:
        assert term in html, term


def test_reset_page_no_referrer():
    assert '<meta name="referrer" content="no-referrer">' in _text("/auth/reset-password")


def test_reset_page_copy():
    html = _text("/auth/reset-password")
    for term in [
        "Atur Ulang Kata Sandi",
        'name="identifier"',
        'name="new_password"',
        'autocomplete="new-password"',
        'id="otp"',
        "Simpan Kata Sandi Baru",
        "Minta kode baru",
    ]:
        assert term in html, term


def test_panduan_daftar_redirect():
    assert REDIRECTS["/panduan-daftar"] == "/auth/register#panduan"


def test_register_page_copy():
    html = _text("/auth/register")
    for term in [
        "Buat Akun Sawahku",
        "Daftar sebagai",
        'value="petani"',
        'value="kelompok_tani"',
        'value="mitra_industri"',
        "Saya berusia di atas 21 tahun.",
        ">Buat Akun</button>",
        'id="panduan"',
        "Contoh: 0812 3456 7890",
        "Hubungi admin lewat WhatsApp (08.00–16.00 WIB) atau minta bantuan ketua kelompok tani",
    ]:
        assert term in html, term
    assert re.search(
        r"Dengan mendaftar, Anda menyetujui\s*<a href=\"/legal/ketentuan\">[^<]*</a>[^<]*<a href=\"/legal/privasi\">",
        html,
    )
    p = parse("auth/register.html")
    names = {t["attrs"].get("name"): t for t in p.find("input")}
    for n in ["username", "full_name", "password", "email", "phone", "company_name", "age_confirmed"]:
        assert n in names, n
    assert names["age_confirmed"]["attrs"]["type"] == "checkbox"
    assert any("Daftar sebagai" in t["text"] for t in p.find("legend"))
    assert "Panduan Daftar Langkah demi Langkah" in html


def test_register_has_no_birth_date_or_confirm():
    p = parse("auth/register.html")
    inputs = p.find("input")
    assert not [t for t in inputs if t["attrs"].get("type") == "date"]
    assert len([t for t in inputs if t["attrs"].get("type") == "password"]) == 1
    assert not [t for t in inputs if t["attrs"].get("name") == "ui_mode"]


@pytest.mark.parametrize("path", PUBLIC)
def test_cookie_banner_loaded(path):
    # public.js and cookie.js import consent.js; auth pages import it directly or through otp/page modules
    src = re.search(r'type="module" src="(/js/pages/[^"]+)"', _text(path))
    assert src, path
    js = (WEB_ROOT / src.group(1).lstrip("/")).read_text(encoding="utf-8")
    assert "consent.js" in js, f"{path}: {src.group(1)} does not load consent.js"


APP_FILES = sorted(
    {f"app/{f}" for f in (*APP_PAGES.values(), *APP_DYNAMIC.values(), *ADMIN_PAGES.values(), *ADMIN_DYNAMIC.values())}
)


@pytest.mark.parametrize("file", APP_FILES)
def test_app_pages_have_shell_slots(file):
    p = parse(file)
    skip = [a for a in p.find("a") if a["attrs"].get("href") == "#main"]
    assert skip and skip[0]["text"].strip() == "Langsung ke konten utama"
    assert {t["attrs"].get("id") for t in p.tags} >= {"shell-nav", "shell-top", "main"}
    assert any(t["attrs"].get("id") == "main" and t["tag"] == "main" for t in p.tags)
    assert any(t["attrs"].get("type") == "module" for t in p.find("script"))
    assert any(t["attrs"].get("href") == "/css/shell.css" for t in p.find("link"))


def test_no_segera_page():
    assert not (APP_ROOT / "segera.html").exists()
    assert "segera.html" not in APP_PAGES.values()


def test_profil_route():
    assert APP_PAGES["/app/profil"] == "profil.html"


def test_profil_page_structure():
    p = parse("app/profil.html")
    tabs = [t for t in p.find("button") if t["attrs"].get("role") == "tab"]
    assert any(t["attrs"].get("role") == "tablist" for t in p.tags)
    assert [(t["text"].strip(), t["attrs"]["aria-controls"]) for t in tabs] == [
        ("Profil Publik", "profil-publik"),
        ("Keamanan & Login", "keamanan"),
        ("Preferensi & Tampilan", "preferensi"),
    ]
    panels = {t["attrs"].get("id") for t in p.tags if t["attrs"].get("role") == "tabpanel"}
    assert panels == {"profil-publik", "keamanan", "preferensi"}
    named = {t["attrs"].get("name"): t for t in p.find("input") + p.find("select") + p.find("textarea")}
    for n in ("full_name", "username", "nickname", "domicile", "bio", "user_type", "company_name"):
        assert n in named, n
    assert named["bio"]["tag"] == "textarea" and named["bio"]["attrs"]["maxlength"] == "160"
    sel = named["user_type"]
    assert sel["tag"] == "select"
    opts = [(o["attrs"]["value"], o["text"].strip()) for o in p.find("option") if sel in o["anc"]]
    assert opts == [("petani", "Petani"), ("kelompok_tani", "Kelompok Tani"), ("mitra_industri", "Mitra Industri")]
    files = [t for t in p.find("input") if t["attrs"].get("type") == "file"]
    assert files and files[0]["attrs"]["accept"] == "image/jpeg,image/png,image/webp"
    labels = {t["text"].strip() for t in p.find("button")}
    assert {"Simpan Perubahan", "Batal"} <= labels
    assert (APP_ROOT / "profil.html").read_text(encoding="utf-8").count('src="/js/pages/profil.js"') == 1


def test_profil_security_and_prefs_markup():
    p = parse("app/profil.html")
    named = {t["attrs"].get("name"): t for t in p.find("input") if t["attrs"].get("type") not in ("radio",)}
    assert named["current_password"]["attrs"]["autocomplete"] == "current-password"
    for n in ("new_password", "confirm_password"):
        assert named[n]["attrs"]["autocomplete"] == "new-password"
    buttons = {t["text"].strip() for t in p.find("button")}
    assert {"Perbarui Kata Sandi", "Minta hapus akun", "Kembalikan ke bawaan"} <= buttons
    links = {t["attrs"].get("href"): t for t in p.find("a")}
    assert links["/auth/forgot-password"]["text"].strip() == "Lupa kata sandi saat ini?"
    export = links["/api/me/export"]
    assert "download" in export["attrs"] and export["text"].strip() == "Unduh data saya"
    radios = {}
    for t in p.find("input"):
        if t["attrs"].get("type") == "radio":
            radios.setdefault(t["attrs"]["name"], []).append(t["attrs"]["value"])
    assert radios == {
        "text_scale": ["100", "112", "125", "150"],
        "cursor": ["normal", "large", "xlarge"],
        "ui_mode": ["amateur", "professional"],
    }
    labels = {t["text"].strip() for t in p.find("label")}
    assert {"Normal", "Besar", "Sangat besar", "Amatir", "Profesional"} <= labels
    for n in ("high_contrast", "reduce_motion"):
        sw = [t for t in p.find("input") if t["attrs"].get("name") == n][0]["attrs"]
        assert sw["type"] == "checkbox" and sw["role"] == "switch"
    assert "Contoh teks: Padi di Petak C perlu dicek minggu ini." in " ".join(t["text"] for t in p.find("p"))


def test_404_page_loads_public_module():
    html = (WEB_ROOT / "404.html").read_text(encoding="utf-8")
    assert '"/js/pages/public.js"' in html and html.index('"/js/boot.js"') < html.index('"/js/pages/public.js"')


def test_login_uses_shared_password_toggle():
    assert "aria-pressed" not in (WEB_ROOT / "auth/login.html").read_text(encoding="utf-8")
    assert "enhancePasswordField" in (WEB_ROOT / "js/pages/login.js").read_text(encoding="utf-8")


def test_leaflet_vendored():
    base = WEB_ROOT / "vendor/leaflet"
    assert "1.9.4" in (base / "leaflet.js").read_text(encoding="utf-8")
    assert (base / "LICENSE").is_file() and (base / "leaflet.css").is_file()
    for img in ("layers", "layers-2x", "marker-icon", "marker-icon-2x", "marker-shadow"):
        assert (base / "images" / f"{img}.png").is_file()


MAP_FILES = ["app/dasbor.html", "app/lahan.html", "app/analisis-detail.html"]


@pytest.mark.parametrize("file", MAP_FILES)
def test_map_pages_load_leaflet(file):
    if not (APP_ROOT / file.removeprefix("app/")).is_file():
        pytest.skip("page not created yet")
    p = parse(file)
    assert any(t["attrs"].get("href") == "/vendor/leaflet/leaflet.css" for t in p.find("link"))
    scripts = p.head_scripts
    srcs = [s.get("src") for s in scripts]
    assert srcs[0] == "/js/boot.js"
    leaflet = srcs.index("/vendor/leaflet/leaflet.js")
    assert "defer" in scripts[leaflet]
    first_module = next(i for i, s in enumerate(scripts) if s.get("type") == "module")
    assert leaflet < first_module


@pytest.mark.parametrize("file", [f for f in APP_FILES if f != "app/profil.html"])
def test_app_css_linked(file):
    hrefs = [t["attrs"].get("href") for t in parse(file).find("link")]
    assert "/css/app.css" in hrefs and hrefs.index("/css/app.css") > hrefs.index("/css/shell.css")


def test_large_cursor_exemptions():
    base = (WEB_ROOT / "css/base.css").read_text(encoding="utf-8")
    for size in ("large", "xlarge"):
        assert re.search(
            rf"html\[data-cursor={size}\][^{{}}]*:disabled[^{{}}]*\[aria-disabled=true\][^{{}}]*\{{\s*cursor:[^}}]*not-allowed",
            base,
        )
    app = (WEB_ROOT / "css/app.css").read_text(encoding="utf-8")
    for size in ("large", "xlarge"):
        for cls, fallback in ((".leaflet-grab", "grab"), (".leaflet-interactive", "pointer")):
            assert re.search(
                rf"html\[data-cursor={size}\] \.leaflet-container ?{re.escape(cls)}[^{{}}]*\{{\s*cursor:\s*"
                rf"url\([^)]*cursor-{size}\.svg\x22?\)[^}}]*,\s*{fallback}",
                app,
            ), (size, cls)


def test_cookie_banner_wraps_by_space():
    base = (WEB_ROOT / "css/base.css").read_text(encoding="utf-8")
    assert re.search(r"\.cookie-banner\s*\{[^}]*display:\s*flex;[^}]*flex-wrap:\s*wrap", base)
    assert re.search(r"\.cookie-banner p\s*\{[^}]*flex:\s*1 1 22rem", base)
    assert re.search(r"\.cookie-acts\s*\{[^}]*flex-wrap:\s*wrap", base)
    assert not re.search(r"min-width:\s*48em\)\s*\{\s*\.cookie-banner", base)


def test_no_manual_focus_trap():
    js = WEB_ROOT / "js/lib"
    assert "key !== 'Tab'" not in (js / "consent.js").read_text(encoding="utf-8")
    ui = (js / "ui.js").read_text(encoding="utf-8")
    assert "showModal(" in ui and "'cancel'" in ui


def test_dasbor_markup():
    assert APP_PAGES["/app/dasbor"] == "dasbor.html"
    p = parse("app/dasbor.html")
    by_id = {t["attrs"]["id"]: t for t in p.tags if "id" in t["attrs"]}
    for i in ("greeting", "stat-cards", "peta", "legend", "alerts", "feed", "class-table", "layer-switch"):
        assert i in by_id, i
    assert "only-pro" in by_id["layer-switch"]["attrs"]["class"].split()
    assert any("only-pro" in (a["attrs"].get("class") or "").split() for a in by_id["class-table"]["anc"])
    radios = [t for t in p.find("input") if t["attrs"].get("name") == "layer"]
    assert sorted(t["attrs"]["value"] for t in radios) == ["health", "ndvi", "real"]
    text = (APP_ROOT / "dasbor.html").read_text(encoding="utf-8")
    for term in (
        "Peta Kesehatan Sawah",
        "Warna selalu disertai nama kelas. Ketuk petak di peta untuk melihat rinciannya.",
    ):
        assert term in text, term
    hrefs = {t["attrs"].get("href") for t in p.find("a")}
    assert {"/app/unggah", "/app/lahan"} <= hrefs


def test_lahan_markup():
    assert APP_PAGES["/app/lahan"] == "lahan.html"
    p = parse("app/lahan.html")
    by_id = {t["attrs"]["id"]: t for t in p.tags if "id" in t["attrs"]}
    for i in ("peta", "panel", "tools", "detail", "field-cards", "plot-table"):
        assert i in by_id, i

    def mode(t, cls):
        return cls in (t["attrs"].get("class") or "").split() or any(
            cls in (a["attrs"].get("class") or "").split() for a in t["anc"]
        )

    assert mode(by_id["field-cards"], "only-amatir")
    table = by_id["plot-table"]
    assert table["tag"] == "table" and "cards" in table["attrs"]["class"].split() and mode(table, "only-pro")
    ths = []
    for t in p.find("th"):
        if any(a is table or a["attrs"].get("id") == "plot-table" for a in t["anc"]):
            ths.append(t)
    assert [t["text"].strip() for t in ths[1:]] == [
        "ID",
        "Petak",
        "Luas (ha)",
        "Varietas",
        "Tanam",
        "Fase · HST",
        "NDVI rata-rata",
        "Simpangan baku",
        "% Sehat",
        "Kelas dominan",
        "Analisis terakhir",
    ]
    assert ths[0]["text"].strip() == ""
    boxes = [t for t in p.find("input") if t["attrs"].get("aria-label") == "Pilih semua"]
    assert len(boxes) == 1 and boxes[0]["attrs"]["type"] == "checkbox"
    pro_text = [t["text"].strip() for t in p.tags if "only-pro" in (t["attrs"].get("class") or "").split()]
    assert "Sistem koordinat: WGS 84 (EPSG:4326)" in pro_text
    labels = {t["text"].strip() for t in p.find("label")}
    assert {"Cari", "Lahan", "Kelas NDVI", "Fase", "Impor batas lahan"} <= labels
    files = [t for t in p.find("input") if t["attrs"].get("type") == "file"]
    assert [t["attrs"].get("accept") for t in files] == [".geojson,.json,.kml,.zip"]
    buttons = {t["text"].strip(): t for t in p.find("button")}
    for name in ("Tambah Lahan", "+ Petak Baru", "Analisis ulang", "Bandingkan tren", "Ekspor CSV", "Ekspor GeoJSON"):
        assert name in buttons, name
    for name in ("Tambah Lahan", "+ Petak Baru"):
        assert any(a["attrs"].get("id") == "tools" for a in buttons[name]["anc"]), name
    assert mode(buttons["+ Petak Baru"], "only-pro") and not mode(buttons["Tambah Lahan"], "only-pro")


def test_lahan_tools_markup():
    p = parse("app/lahan.html")
    by_id = {t["attrs"]["id"]: t for t in p.tags if "id" in t["attrs"]}

    def pro(t):
        return "only-pro" in (t["attrs"].get("class") or "").split() or any(
            "only-pro" in (a["attrs"].get("class") or "").split() for a in t["anc"]
        )

    buttons = {t["text"].strip(): t for t in p.find("button")}
    for name in ("Gambar batas", "Ubah titik", "Belah petak", "Ukur jarak", "Hapus"):
        assert name in buttons and pro(buttons[name]), name
        assert any(a["attrs"].get("id") == "tools" for a in buttons[name]["anc"]), name
    steps = [t for t in p.find("ol") if any(a["attrs"].get("id") == "tambah" for a in t["anc"])]
    assert len(steps) == 1
    assert [li["text"].strip() for li in p.find("li") if li["anc"] and li["anc"][-1] is steps[0]] == [
        "Beri nama",
        "Tentukan batas",
        "Simpan",
    ]
    for name in ("Gambar di peta", "Jalan menyusuri pematang (GPS)", "Ketik koordinat"):
        assert name in buttons, name
    assert "Titik koordinat, satu per baris" in {t["text"].strip() for t in p.find("label")}
    assert "draw-bar" in (by_id["draw-bar"]["attrs"].get("class") or "")
    tpl = by_id["field-form-tpl"]
    assert tpl["tag"] == "template"
    form = by_id["field-form"]
    assert form["tag"] == "form" and any(a is tpl for a in form["anc"])
    inputs = {
        t["attrs"].get("name"): t
        for t in p.tags
        if t["tag"] in ("input", "select") and any(a is form for a in t["anc"])
    }
    assert {
        "name",
        "parent_field_id",
        "variety",
        "planted",
        "growth_phase",
        "village",
        "manual_area_ha",
        "farmer_group_id",
    } <= set(inputs)
    assert "required" in inputs["name"]["attrs"]
    assert inputs["planted"]["attrs"]["type"] == "date"
    area = inputs["manual_area_ha"]
    assert area["attrs"]["type"] == "number" and area["attrs"]["step"] == "0.0001" and pro(area)
    for sel in ("parent_field_id", "growth_phase", "farmer_group_id"):
        assert inputs[sel]["tag"] == "select", sel
    opts = [t["text"].strip() for t in p.find("option") if any(a is inputs["farmer_group_id"] for a in t["anc"])]
    assert opts[0] == "Tidak dibagikan"


def test_lahan_detail_markup():
    p = parse("app/lahan.html")
    by_id = {t["attrs"]["id"]: t for t in p.tags if "id" in t["attrs"]}
    detail = by_id["detail"]
    inside = [t for t in p.tags if any(a is detail for a in t["anc"])]

    def pro(t):
        return "only-pro" in (t["attrs"].get("class") or "").split() or any(
            "only-pro" in (a["attrs"].get("class") or "").split() for a in t["anc"]
        )

    heads = {t["text"].strip(): t for t in inside if t["tag"] in ("h2", "h3")}
    for name in ("Info lahan", "Analisis terakhir", "Petak di lahan ini", "Zona", "Tren"):
        assert name in heads and not pro(heads[name]), name
    for name in ("Bandingkan dua analisis", "Perubahan antar tanggal"):
        assert name in heads and pro(heads[name]), name
    for i in (
        "detail-info",
        "detail-latest",
        "detail-children",
        "detail-zones",
        "detail-trend",
        "detail-compare",
        "detail-drift",
    ):
        assert i in by_id and any(a is detail for a in by_id[i]["anc"]), i
    controls = {t["text"].strip(): t for t in inside if t["tag"] in ("button", "a")}
    for name in ("Ubah data", "Unggah Foto Baru", "Gambar zona", "Tutup detail"):
        assert name in controls, name
    assert pro(controls["Gambar zona"]) and not pro(controls["Tutup detail"])
    box = [t for t in inside if t["tag"] == "input" and t["attrs"].get("name") == "create_petak"]
    assert len(box) == 1 and box[0]["attrs"]["type"] == "checkbox"
    assert "Jadikan petak baru" in {t["text"].strip() for t in inside if t["tag"] == "label"}


def test_disabled_button_style_and_step_spacing():
    base = (WEB_ROOT / "css" / "base.css").read_text(encoding="utf-8")
    assert re.search(r"\.btn:disabled, \.btn\[aria-disabled=true\]\s*\{[^}]*dashed[^}]*cursor:\s*not-allowed", base)
    assert re.search(r"\.btn\[aria-disabled=true\]:hover[^{]*\{[^}]*background:\s*var\(--c-bg\)", base)
    for size in ("large", "xlarge"):  # the custom cursors keep not-allowed on disabled controls
        assert re.search(
            rf"html\[data-cursor={size}\] :is\(:disabled, \[aria-disabled=true\]\)\s*\{{[^}}]*not-allowed", base
        )
    app = (WEB_ROOT / "css" / "app.css").read_text(encoding="utf-8")
    assert re.search(r"\.steps li\s*\{[^}]*list-style-position:\s*inside", app)


def test_app_layout_follows_available_width():
    """The map split and tables size by #main's width (container query), not the viewport.

    Sidebar and text size shrink it.
    """
    css = (WEB_ROOT / "css" / "app.css").read_text(encoding="utf-8")
    assert re.search(r"#main\s*\{[^}]*container-type:\s*inline-size", css)
    assert re.search(r"@container \(min-width: 50rem\)\s*\{\s*\.map-split\s*\{", css)
    for media in re.findall(r"@media[^{]*\{((?:[^{}]|\{[^}]*\})*)\}", css):
        assert ".map-split" not in media and ".stats" not in media and "table.cards" not in media


def test_unggah_markup():
    assert APP_PAGES["/app/unggah"] == "unggah.html"
    p = parse("app/unggah.html")
    text = (APP_ROOT / "unggah.html").read_text(encoding="utf-8")
    for term in ("Foto disimpan utuh tanpa kompresi.", "Bila sinyal putus, tekan Coba Lagi."):
        assert term in text, term

    def mode(t, cls):
        return cls in (t["attrs"].get("class") or "").split() or any(
            cls in (a["attrs"].get("class") or "").split() for a in t["anc"]
        )

    steps = [t for t in p.find("ol") if mode(t, "only-amatir")]
    assert len(steps) == 1
    assert [li["text"].strip() for li in p.find("li") if li["anc"] and li["anc"][-1] is steps[0]] == [
        "Pilih lahan",
        "Pilih foto",
        "Lihat hasil",
    ]
    labels = {t["attrs"].get("for"): t["text"].strip() for t in p.find("label") if t["attrs"].get("for")}
    assert labels["field_id"] == "Foto ini untuk lahan mana?"
    field = next(t for t in p.find("select") if t["attrs"].get("id") == "field_id")
    assert field["attrs"]["name"] == "field_id"
    first = next(t for t in p.find("option") if field in t["anc"])
    assert first["text"].strip() == "Cocokkan otomatis lewat GPS foto"
    files = [t for t in p.find("input") if t["attrs"].get("type") == "file"]
    assert len(files) == 1 and "multiple" in files[0]["attrs"]
    assert files[0]["attrs"]["accept"] == ".jpg,.jpeg,.tif,.tiff,image/jpeg,image/tiff"
    wrap = next(a for a in files[0]["anc"] if a["tag"] == "label")
    assert wrap["text"].strip() == "Pilih foto JPEG atau GeoTIFF"
    buttons = {t["text"].strip(): t for t in p.find("button")}
    assert mode(buttons["Mulai Analisis"], "only-amatir") and mode(buttons["Mulai Pemrosesan"], "only-pro")
    assert "Kembalikan bawaan" in buttons and mode(buttons["Kembalikan bawaan"], "only-pro")
    by_id = {t["attrs"]["id"]: t for t in p.tags if "id" in t["attrs"]}
    for i, name in (
        ("model_version_id", "Model"),
        ("tile_size_px", "Ukuran tile inferensi"),
        ("skip_without_gps", "Lewati foto tanpa GPS"),
        ("save_geotiff", "Simpan NDVI sebagai GeoTIFF"),
        ("mosaic", "Gabungkan foto bertampalan (segera hadir)"),
    ):
        assert i in by_id and mode(by_id[i], "only-pro"), i
        assert any(t["text"].strip() == name for t in p.find("label")), name
    assert by_id["model_version_id"]["tag"] == by_id["tile_size_px"]["tag"] == "select"
    assert by_id["thresholds"]["tag"] == "div" and mode(by_id["thresholds"], "only-pro")
    assert "disabled" in by_id["mosaic"]["attrs"] and by_id["mosaic"]["attrs"]["type"] == "checkbox"
    radios = [t for t in p.find("input") if t["attrs"].get("name") == "ortho_kind"]
    assert sorted(t["attrs"]["value"] for t in radios) == ["ndvi_real", "rgb"] and all(
        mode(t, "only-pro") for t in radios
    )
    assert {"Foto RGB", "NDVI asli (multispektral)"} <= {t["text"].strip() for t in p.find("label")}
    table = by_id["check-table"]
    assert table["tag"] == "table" and "cards" in table["attrs"]["class"].split()
    heads = [t["text"].strip() for t in p.find("th") if table in t["anc"]]
    assert heads == [
        "File",
        "Format",
        "Ukuran",
        "Kamera",
        "Waktu ambil",
        "Lintang",
        "Bujur",
        "Ketinggian (m)",
        "Pitch gimbal",
        "GSD (cm/px)",
        "Status",
    ]
    assert "Tips foto" in text and "Perkiraan waktu proses" in text


def test_batch_markup():
    assert APP_DYNAMIC["/app/unggah/batch/{item_id:int}"] == "batch.html"
    p = parse("app/batch.html")
    text = (APP_ROOT / "batch.html").read_text(encoding="utf-8")
    assert "Foto disimpan utuh tanpa kompresi." in text
    by_id = {t["attrs"]["id"]: t for t in p.tags if "id" in t["attrs"]}
    assert by_id["stages"]["tag"] == "ol"
    assert "batch-summary" in by_id and "batch-files" in by_id
    start = next(t for t in p.find("button") if t["text"].strip() == "Mulai Pemrosesan")
    assert "hidden" in start["attrs"]
    assert by_id["batch-live"]["attrs"]["role"] == "status"
    assert "/js/pages/batch.js" in text


def test_analisis_detail_markup():
    p = parse("app/analisis-detail.html")
    text = (APP_ROOT / "analisis-detail.html").read_text(encoding="utf-8")
    by_id = {t["attrs"]["id"]: t for t in p.tags if "id" in t["attrs"]}
    for i in (
        "stages",
        "result-map",
        "overlay-img",
        "threshold-bar",
        "readout",
        "class-table",
        "fallback",
        "meta",
        "stats",
        "hotspots",
    ):
        assert i in by_id, i
    assert by_id["overlay-img"]["tag"] == "img" and "alt" in by_id["overlay-img"]["attrs"]
    assert "hidden" in by_id["fallback"]["attrs"]
    for i in ("meta", "stats", "hotspots"):
        assert "only-pro" in by_id[i]["attrs"].get("class", "") or any(
            "only-pro" in a["attrs"].get("class", "") for a in by_id[i]["anc"]
        ), i
    for phrase in ("Indeks Rentang NDVI (sintetis)", "Pilih lahan", "Isi luas manual", "Luas lahan (ha)"):
        assert phrase in text, phrase
    manual = by_id["manual_area_ha"]["attrs"]
    assert (manual["type"], manual["min"], manual["step"]) == ("number", "0.0001", "0.0001")
    buttons = {t["text"].strip(): t for t in p.find("button")}
    for name in ("Terapkan batas", "Kembalikan bawaan", "Coba lagi", "Buat pembanding CycleGAN"):
        assert name in buttons, name
    for name in ("Terapkan batas", "Kembalikan bawaan", "Buat pembanding CycleGAN"):
        b = buttons[name]
        assert "only-pro" in b["attrs"].get("class", "") or any(
            "only-pro" in a["attrs"].get("class", "") for a in b["anc"]
        ), name
    assert "/js/pages/analisis-detail.js" in text


def test_riwayat_markup():
    assert APP_PAGES["/app/analisis"] == "analisis.html"
    p = parse("app/analisis.html")
    text = (APP_ROOT / "analisis.html").read_text(encoding="utf-8")
    by_id = {t["attrs"]["id"]: t for t in p.tags if "id" in t["attrs"]}
    labels = {t["attrs"].get("for"): t["text"].strip() for t in p.find("label")}
    assert (labels["field_id"], labels["status"]) == ("Lahan", "Status")
    options = {}
    for o in p.find("option"):
        for a in o["anc"]:
            if a["tag"] == "select":
                options.setdefault(a["attrs"].get("id"), []).append(o["text"].strip())
    assert options["field_id"] == ["Semua lahan"]
    assert options["status"] == [
        "Semua status",
        "Menunggu antrean",
        "Sedang diproses",
        "Selesai",
        "Selesai (hanya persen)",
        "Gagal",
    ]
    assert "riwayat-list" in by_id
    table = by_id["riwayat-table"]
    assert table["tag"] == "table" and "cards" in table["attrs"]["class"].split()
    heads = [t["text"].strip() for t in p.find("th") if table in t["anc"]]
    assert heads == ["Tanggal", "Lahan", "Sumber", "Status", "Rusak", "Luas", "Aksi"]
    assert any(b["text"].strip() == "Muat lebih banyak" for b in p.find("button"))
    assert "/js/pages/analisis.js" in text


def test_kelompok_markup():
    assert APP_PAGES["/app/kelompok"] == "kelompok.html"
    p = parse("app/kelompok.html")
    text = (APP_ROOT / "kelompok.html").read_text(encoding="utf-8")
    by_id = {t["attrs"]["id"]: t for t in p.tags if "id" in t["attrs"]}
    form = by_id["create-group"]
    assert form["tag"] == "form"
    inputs = {t["attrs"].get("name"): t for t in p.find("input") if form in t["anc"]}
    assert set(inputs) == {"name", "regency", "village"}
    assert "required" in inputs["name"]["attrs"] and inputs["name"]["attrs"]["maxlength"] == "100"
    labels = {t["attrs"].get("for"): t["text"].strip() for t in p.find("label")}
    assert [labels[inputs[n]["attrs"]["id"]] for n in ("name", "regency", "village")] == [
        "Nama kelompok",
        "Kabupaten",
        "Desa",
    ]
    assert any(b["text"].strip() == "Buat Kelompok" for b in p.find("button") if form in b["anc"])
    assert "groups" in by_id
    assert "Lahan Anda dibagikan ke kelompok lewat Lahan &amp; Petak, tombol Ubah data." in text
    assert "/js/pages/kelompok.js" in text


def test_prefs_form_posts():
    forms = {t["attrs"].get("id"): t for t in parse("app/profil.html").find("form")}
    assert forms["prefs-form"]["attrs"].get("method") == "post"


def test_public_skip_link_wording():
    files = [f for f in WEB_ROOT.rglob("*.html") if not {"lama", "vendor"} & set(f.relative_to(WEB_ROOT).parts)]
    assert files
    for f in files:
        p = Page()
        p.feed(f.read_text(encoding="utf-8"))
        skips = [t for t in p.find("a") if t["attrs"].get("href") == "#main"]
        assert [t["text"].strip() for t in skips] == ["Langsung ke konten utama"], f.name


DYNAMIC_SAMPLES = ("/app/lahan/12", "/app/analisis/7", "/app/unggah/batch/3")


def test_dynamic_app_post_and_head(client, user):
    for path in DYNAMIC_SAMPLES:
        r = client.post(path, data={"a": "b"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/auth/login?next=" + quote(path, safe=""), path
        r = client.head(path, follow_redirects=False)
        assert r.status_code == 303, path
    client.cookies.set(SESSION_COOKIE, create_session_token(user))
    for path in DYNAMIC_SAMPLES:
        assert (
            client.head(path, follow_redirects=False).status_code
            == client.get(path, follow_redirects=False).status_code
            == 200
        ), path


@pytest.mark.parametrize("path", ["/css/base.css", "/js/boot.js", "/vendor/leaflet/leaflet.js"])
def test_static_assets_revalidate(client, path):
    r = client.get(path)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache" and r.headers["etag"], path
    r = client.get(path, headers={"If-None-Match": r.headers["etag"]})
    assert r.status_code == 304 and r.headers["cache-control"] == "no-cache"


def test_other_static_gets_no_cache_from_middleware(client):
    assert client.get("/img/icons.svg").headers["cache-control"] == "no-cache"


def test_dialogs_are_size_containers():
    """table.cards / .stats container queries need a container; modals are appended to <body>, outside #main."""
    app = (WEB_ROOT / "css/app.css").read_text(encoding="utf-8")
    assert re.search(r"dialog\.modal\s*\{\s*container-type:\s*inline-size", app)


def test_phone_layout_rules():
    """150% text on a 360 px phone.

    Grids must not grow to their widest child, stats drop to one column, header is two rows.
    """
    app = (WEB_ROOT / "css/app.css").read_text(encoding="utf-8")
    for sel in ("#dash-body", ".cards-grid", ".up-main, .up-side", "#groups"):
        assert re.search("^" + re.escape(sel) + r"\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)", app, re.M), (
            sel
        )
    assert re.search(
        r"@container \(max-width: [\d.]+rem\)\s*\{\s*\.stats\s*\{\s*grid-template-columns:\s*minmax\(0,\s*1fr\)", app
    )
    shell = (WEB_ROOT / "css/shell.css").read_text(encoding="utf-8")
    m = re.search(r"@media \(max-width: 47\.99em\)\s*\{\s*\.top\s*\{([^}]*)\}", shell)
    assert m and "display: grid" in m[1] and "grid-template-rows: auto auto" in m[1]
    assert (
        ".top .mode { grid-column: 1 / 3; grid-row: 2;" in shell
    )  # mode spans the fr track so the menu column stays narrow
    dash = (APP_ROOT / "dasbor.html").read_text(encoding="utf-8")
    assert re.search(r'<div class="table-wrap">\s*<table id="petak-table"', dash)


@pytest.fixture
def admin_user(db):
    from datetime import datetime

    from app.models import User

    u = User(
        username="admin1",
        full_name="Admin",
        password_hash="x",
        user_type="petani",
        role="admin",
        status="active",
        age_confirmed_at=datetime.now(UTC),
    )
    db.add(u)
    db.flush()
    return u


ADMIN_ROUTES = [*ADMIN_PAGES.items(), ("/admin/users/5", "admin/user.html")]


@pytest.mark.parametrize("path,file", ADMIN_ROUTES)
def test_admin_pages_guard(client, user, admin_user, path, file):
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/auth/login?next=" + quote(path, safe="")
    client.cookies.set(SESSION_COOKIE, create_session_token(user))
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 403 and r.headers["content-type"].startswith("text/html")
    assert "Akses ditolak" in r.text and 'id="shell-nav"' not in r.text
    client.cookies.set(SESSION_COOKIE, create_session_token(admin_user))
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.content == (APP_ROOT / file).read_bytes()
    assert client.head(path).status_code == 200


def test_admin_pages_edge_cases(client, admin_user):
    r = client.get("/admin/users?role=admin", follow_redirects=False)
    assert r.headers["location"] == "/auth/login?next=%2Fadmin%2Fusers%3Frole%3Dadmin"
    client.cookies.set(SESSION_COOKIE, create_session_token(admin_user))
    r = client.get("/admin/users/abc")
    assert r.status_code == 404 and "Halaman tidak ditemukan" in r.text


def test_admin_redirects(client):
    for src, dst in (("/admin", "/admin/users"), ("/admin/roles", "/admin/users?role=admin")):
        r = client.get(src, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == dst, src


def test_app_fallback_hides_admin_files(client, user, admin_user):
    for who in (user, admin_user):
        client.cookies.set(SESSION_COOKIE, create_session_token(who))
        r = client.get("/app/admin/users.html")
        assert r.status_code == 404 and "Halaman tidak ditemukan" in r.text


def test_403_page():
    p = parse("403.html")
    assert "Akses ditolak" in p.title
    assert any(a["attrs"].get("href") == "/app/dasbor" for a in p.find("a"))


def test_register_page_has_no_role_field():
    p = parse("auth/register.html")
    for t in p.find("input") + p.find("select"):
        assert not {t["attrs"].get("name"), t["attrs"].get("id")} & {"role", "is_admin"}
    assert "Admin" not in (WEB_ROOT / "auth/register.html").read_text(encoding="utf-8")


JS = WEB_ROOT / "js"
BACKEND_APP = Path(pages.__file__).parent


def _label_keys(name):
    body = re.search(
        rf"export const {name} = \{{(.*?)\n?\}};", (JS / "lib/labels.js").read_text(encoding="utf-8"), re.S
    ).group(1)
    return set(re.findall(r"(?:^|[\s,{])([a-z_]+):\s*'", body))


def test_audit_action_labels_cover_backend():
    src = "\n".join(p.read_text(encoding="utf-8") for p in BACKEND_APP.rglob("*.py"))
    assert set(re.findall(r'audit\(\s*db,\s*"([a-z_]+)"', src)) | {"status_change", "role_change"} == _label_keys(
        "AUDIT_ACTION_LABEL"
    )
    assert set(re.findall(r'entity="([a-z_]+)"', src)) == _label_keys("ENTITY_LABEL")


def test_setting_forms_match_rules():
    from app.api.admin import SETTING_RULES

    src = (JS / "lib/admin-flow.js").read_text(encoding="utf-8")
    forms = src[src.index("export const SETTING_FORMS") : src.index("export const READONLY_SETTINGS")]
    keys = re.findall(r"key: '([a-z_]+)'", forms)
    assert keys and set(keys) <= set(SETTING_RULES)
    for key in keys:
        block = re.split(r"\{ key: '", forms)[1:]
        block = next(b for b in block if b.startswith(key + "'"))
        fields = [
            (m[0] or None, int(m[1]), int(m[2]))
            for m in re.findall(r"(?:num|int)\((?:'([a-z_]+)'|null), '[^']*', (\d+), (\d+)\)", block)
        ]
        assert fields, key
        for name, lo, hi in fields:
            for v, ok in ((lo, True), (hi, True), (lo - 1, False), (hi + 1, False)):
                if name is None:
                    value = v
                else:
                    value = {n: lo_ for n, lo_, _ in fields}
                    value[name] = v
                assert bool(SETTING_RULES[key](value)) is ok, (key, name, v)


def test_icons_have_admin_symbols():
    svg = (WEB_ROOT / "img/icons.svg").read_text(encoding="utf-8")
    assert 'id="shield"' in svg and 'id="chart"' in svg


def _options(p, sel_id):
    sel = next(t for t in p.find("select") if t["attrs"].get("id") == sel_id)
    return [o["text"].strip() for o in p.find("option") if sel in o["anc"]]


def test_admin_users_markup():
    p = parse("app/admin/users.html")
    form = next(t for t in p.find("form") if t["attrs"].get("id") == "user-filter")
    q = next(t for t in p.find("input") if t["attrs"].get("id") == "uf-q")
    assert q["attrs"]["type"] == "search" and form in q["anc"]
    labels = {t["attrs"].get("for"): t["text"].strip() for t in p.find("label")}
    assert labels["uf-q"] == "Cari nama, nama pengguna, atau email"
    assert _options(p, "uf-status") == ["Semua status", "Menunggu verifikasi", "Aktif", "Ditangguhkan"]
    assert _options(p, "uf-type") == ["Semua peran", "Petani", "Kelompok Tani", "Mitra Industri"]
    assert _options(p, "uf-role") == ["Semua akses", "Pengguna", "Admin"]
    assert any(
        form in b["anc"] and b["attrs"].get("type") == "submit" and b["text"].strip() == "Cari"
        for b in p.find("button")
    )
    table = next(t for t in p.find("table") if t["attrs"].get("id") == "users-table")
    assert "cards" in table["attrs"]["class"].split()
    src = (JS / "lib/admin-flow.js").read_text(encoding="utf-8")
    cols = re.search(r"USER_COLUMNS = \[(.*?)\]", src).group(1)
    assert [t["text"].strip() for t in p.find("th") if table in t["anc"]] == re.findall(r"'([^']+)'", cols)
    ids = {t["attrs"].get("id"): t for t in p.tags}
    assert ids["users-live"]["attrs"]["role"] == "status" and "users-state" in ids and "users-pager" in ids
    assert any(s["attrs"].get("src") == "/js/pages/admin-users.js" for s in p.find("script"))


def test_admin_user_markup():
    p = parse("app/admin/user.html")
    ids = {t["attrs"].get("id"): t for t in p.tags}

    def heading(sec):
        return [t["text"].strip() for t in p.find("h2") if ids[sec] in t["anc"]]

    def ths(tid):
        return [t["text"].strip() for t in p.find("th") if ids[tid] in t["anc"]]

    assert (
        heading("account") == ["Akun"]
        and heading("user-fields") == ["Lahan"]
        and heading("user-analyses") == ["Riwayat analisis"]
    )
    assert all(ids[s]["tag"] == "section" for s in ("account", "user-fields", "user-analyses"))
    assert "cards" in ids["fields-table"]["attrs"]["class"].split() and ids["user-fields"] in ids["fields-table"]["anc"]
    assert ths("fields-table") == ["Nama lahan", "Fase", "Lokasi", "Luas", "Dibuat", "Aksi"]
    assert (
        "cards" in ids["analyses-table"]["attrs"]["class"].split()
        and ids["user-analyses"] in ids["analyses-table"]["anc"]
    )
    assert ths("analyses-table") == ["Tanggal", "Lahan", "Sumber", "Status", "Rusak", "Luas", "Aksi"]
    assert ids["user-analyses"] in ids["analyses-pager"]["anc"] and ids["analyses-pager"]["tag"] == "div"
    assert any("Tampilan ini dicatat di log audit." in t["text"] for t in p.tags)
    assert not p.find("form") and not p.find("input")
    assert not {b["text"].strip() for b in p.find("button")} & {"Hapus", "Ubah", "Simpan", "Unggah"}
    assert any(s["attrs"].get("src") == "/js/pages/admin-user.js" for s in p.find("script"))


def test_admin_content_markup():
    p = parse("app/admin/content.html")
    ids = {t["attrs"].get("id"): t for t in p.tags}

    def heading(sec):
        return [t["text"].strip() for t in p.find("h2") if ids[sec] in t["anc"]]

    assert heading("schemes") == ["Skema kelas kesehatan"] and heading("settings") == ["Pengaturan sistem"]
    assert heading("settings-readonly") == ["Diatur lewat server"]
    assert all(ids[s]["tag"] == "section" for s in ("schemes", "settings", "settings-readonly"))
    text = " ".join(t["text"] for t in p.tags)
    assert "Perubahan langsung berlaku untuk semua pengguna dan dicatat di log audit." in text
    assert (
        "Skema aktif dipakai untuk legenda dan ringkasan dasbor serta analisis NDVI asli. "
        "Analisis sintetis tetap memakai skema model masing-masing; hasil lama tidak berubah."
    ) in text
    assert any(s["attrs"].get("src") == "/js/pages/admin-content.js" for s in p.find("script"))


def test_admin_reports_markup():
    p = parse("app/admin/reports.html")
    ids = {t["attrs"].get("id"): t for t in p.tags}
    assert ids["report"]["tag"] == "div"
    assert any(b["text"].strip() == "Muat ulang" for b in p.find("button"))
    assert any("Angka gabungan, tanpa data pribadi." in t["text"] for t in p.tags)
    assert ids["report-live"]["attrs"]["role"] == "status"
    assert any(s["attrs"].get("src") == "/js/pages/admin-reports.js" for s in p.find("script"))


def test_admin_audit_markup():
    p = parse("app/admin/audit-log.html")
    ids = {t["attrs"].get("id"): t for t in p.tags}
    form = ids["audit-filter"]
    assert form["tag"] == "form"
    assert _options(p, "af-action") == ["Semua aksi"]
    actor = ids["af-actor"]
    assert actor["attrs"]["inputmode"] == "numeric" and form in actor["anc"]
    labels = {t["attrs"].get("for"): t["text"].strip() for t in p.find("label")}
    assert labels["af-actor"] == "ID pelaku"
    assert any(
        form in b["anc"] and b["attrs"].get("type") == "submit" and b["text"].strip() == "Terapkan"
        for b in p.find("button")
    )
    table = ids["audit-table"]
    assert "cards" in table["attrs"]["class"].split()
    src = (JS / "lib/admin-flow.js").read_text(encoding="utf-8")
    cols = re.search(r"AUDIT_COLUMNS = \[(.*?)\]", src).group(1)
    assert [t["text"].strip() for t in p.find("th") if table in t["anc"]] == re.findall(r"'([^']+)'", cols)
    assert ids["audit-pager"]["tag"] == "div" and ids["audit-live"]["attrs"]["role"] == "status"
    assert any(s["attrs"].get("src") == "/js/pages/admin-audit-log.js" for s in p.find("script"))


def test_reset_code_not_logged():
    src = (JS / "components/user-actions.js").read_text(encoding="utf-8")
    for bad in ("console.", "sessionStorage", "localStorage", "history."):
        assert bad not in src, bad
    assert src.count(".code") == 1
    start = src.index("function codeDialog(")  # codeDialog is the last function in the file
    tail = src[start + 1 :]
    assert src.index(".code") > start and "function " not in tail
    assert not [ln for ln in src.splitlines() if "toast(" in ln and "code" in ln]
