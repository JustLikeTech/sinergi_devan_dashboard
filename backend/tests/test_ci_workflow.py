"""CI workflow checks: pure YAML parsing, no database."""

from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"


@pytest.fixture(scope="module")
def wf():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _runs(job):
    return [s.get("run", "") for s in job["steps"]]


def _first(runs, needle):
    return next(i for i, r in enumerate(runs) if needle in r)


def test_ci_triggers(wf):
    # PyYAML parses the key `on` as True
    assert set(wf[True]) == {"push", "pull_request"}


def test_postgis_service(wf):
    assert wf["jobs"]["backend"]["services"]["postgres"]["image"] == "postgis/postgis:16-3.5"


def test_step_order(wf):
    runs = _runs(wf["jobs"]["backend"])
    assert _first(runs, "ruff check") < _first(runs, "pytest") < _first(runs, "pip-audit")
    front = "\n".join(_runs(wf["jobs"]["frontend"]))
    assert "eslint" in front and "node --test" in front


def test_cpu_torch_index(wf):
    runs = _runs(wf["jobs"]["backend"])
    assert "download.pytorch.org/whl/cpu" in runs[_first(runs, "pip install")]


def test_db_init_used(wf):
    steps = wf["jobs"]["backend"]["steps"]
    step = next(s for s in steps if "deploy/db-init.sh" in s.get("run", ""))
    assert str(step["env"]["SAWAHKU_CREATE_TEST_DB"]) == "1"


def test_no_secrets_refs_needed():
    assert "secrets." not in WORKFLOW.read_text(encoding="utf-8")
