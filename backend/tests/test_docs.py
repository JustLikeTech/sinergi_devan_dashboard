"""Hand-over docs (M6.13): pure file parsing, no database."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_traceability_rows():
    rows = [
        line.split("|")[1].split()[0]
        for line in _read(DOCS / "traceability.md").splitlines()
        if line.startswith("|") and line.split("|")[1].strip()
    ]
    wanted = [f"FR-{n:03d}" for n in [*range(1, 9), *range(13, 19)]] + ["RQ1", "RQ2", "RQ3"]
    assert [w for w in wanted if w not in rows] == []


def test_traceability_tests_exist():
    cites = re.findall(r"`((?:test_\w+\.py|[\w-]+\.test\.js)::[^`]+)`", _read(DOCS / "traceability.md"))
    assert len(cites) >= 20
    missing = []
    for cite in cites:
        name, test = cite.split("::", 1)
        if name.endswith(".js"):
            path, pattern = ROOT / "frontend" / "tests" / name, f"test('{test}'"
        else:
            path, pattern = ROOT / "backend" / "tests" / name, f"def {test}("
        if not path.is_file() or pattern not in _read(path):
            missing.append(cite)
    assert missing == []


def test_runbook_sections():
    text = _read(DOCS / "runbook.md").lower()
    headings = " ".join(line for line in text.splitlines() if line.startswith("#"))
    for word in ("first deploy", "deploy", "rollback", "restart", "logs", "restore", "jwt", "checkpoint"):
        assert word in headings, word


def test_adrs_complete():
    files = sorted((DOCS / "adr").glob("*.md"))
    assert [f.name[:4] for f in files] == [f"{n:04d}" for n in range(1, 13)]
    for f in files:
        assert "Status:" in _read(f), f.name


def test_readme_heading_order():
    heads = [line[3:].strip() for line in _read(ROOT / "README.md").splitlines() if line.startswith("## ")]
    order = ["Ringkasan", "Menjalankan secara lokal", "Tes dan lint", "Deploy", "Dokumen"]
    assert [h for h in heads if h in order] == order
