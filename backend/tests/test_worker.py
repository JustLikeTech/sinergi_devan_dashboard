from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, text, update
from sqlalchemy.orm import Session
from test_pipeline import env, make_image  # noqa: F401  (env is a fixture)

from app import worker
from app.models import AppSetting, HealthClassScheme, Image, NdviAnalysis, UploadBatch, User
from app.services.analyses import queue_analysis


def make_analysis(db, user, tmp_path, **cols):
    a = queue_analysis(db, user, image=make_image(db, user, tmp_path))
    for k, v in cols.items():
        setattr(a, k, v)
    db.flush()
    return a


def test_stale_running_jobs_marked_failed(db, user, env):
    old = make_analysis(db, user, env, status="running")
    fresh = make_analysis(db, user, env, status="running")
    for a, mins in ((old, 16), (fresh, 5)):
        db.execute(
            update(NdviAnalysis).where(NdviAnalysis.id == a.id).values(updated_at=func.now() - timedelta(minutes=mins))
        )
    assert worker.recover_stale(db) == 1
    db.expire_all()
    assert db.get(NdviAnalysis, old.id).status == "failed"
    assert db.get(NdviAnalysis, old.id).error_message == "Proses terhenti sebelum selesai. Silakan coba lagi."
    assert db.get(NdviAnalysis, fresh.id).status == "running"


def test_claim_increments_attempts(db, user, env):
    a = make_analysis(db, user, env)
    assert worker.claim(db, "host:1") == a.id
    db.expire_all()
    a = db.get(NdviAnalysis, a.id)
    assert (a.status, a.attempts, a.worker_id) == ("running", 1, "host:1") and a.started_at is not None
    assert worker.claim(db, "host:1") is None


def test_claim_skips_locked_rows(app_engine):
    """Two real connections: rows must be committed so both can see them; deleted in finally."""
    setup = Session(app_engine)
    ids = {}
    try:
        u = User(
            username="claimtest",
            full_name="Claim",
            password_hash="x",
            user_type="petani",
            status="active",
            age_confirmed_at=datetime.now(UTC),
        )
        s = HealthClassScheme(code="claimtest", name="Claim test")
        setup.add_all([u, s])
        setup.flush()
        img = Image(
            uploader_id=u.id,
            storage_path="images/x.jpg",
            original_filename="x.jpg",
            mime_type="image/jpeg",
            size_bytes=1,
            sha256="0" * 64,
            metadata_status="stripped",
        )
        setup.add(img)
        setup.flush()
        rows = [
            NdviAnalysis(requested_by=u.id, image_id=img.id, ndvi_source="real_multispectral", scheme_id=s.id)
            for _ in range(2)
        ]
        setup.add_all(rows)
        setup.commit()
        ids = {"user": u.id, "scheme": s.id, "image": img.id, "rows": [r.id for r in rows]}

        first, second = Session(app_engine), Session(app_engine)
        try:
            got1 = first.execute(worker.CLAIM_SQL, {"worker_id": "w1"}).scalar()  # transaction stays open
            assert got1 in ids["rows"]
            second.execute(text("SET LOCAL lock_timeout = '2s'"))  # a regression fails fast, not hangs
            got2 = worker.claim(second, "w2")
            assert got2 == next(r for r in ids["rows"] if r != got1)
        finally:
            first.rollback()
            first.close()
            second.close()
    finally:
        setup.rollback()
        if ids:
            setup.execute(delete(NdviAnalysis).where(NdviAnalysis.id.in_(ids["rows"])))
            setup.execute(delete(Image).where(Image.id == ids["image"]))
            setup.execute(delete(HealthClassScheme).where(HealthClassScheme.id == ids["scheme"]))
            setup.execute(delete(User).where(User.id == ids["user"]))
            setup.commit()
        setup.close()


def test_claim_starts_batch(db, user, env):
    batch = UploadBatch(owner_id=user.id, code="Batch #2026-12-08-01", status="queued")
    db.add(batch)
    db.flush()
    make_analysis(db, user, env, batch_id=batch.id)
    worker.claim(db, "host:1")
    db.expire_all()
    batch = db.get(UploadBatch, batch.id)
    assert batch.status == "processing" and batch.started_at is not None


@pytest.mark.parametrize(
    "statuses, expected",
    [
        (["completed", "completed_pct_only", "failed"], "partly_failed"),
        (["failed", "failed"], "failed"),
        (["completed", "completed_pct_only"], "completed"),
    ],
)
def test_batch_rollup(db, user, env, statuses, expected):
    batch = UploadBatch(owner_id=user.id, code="Batch #2026-12-08-02", status="processing")
    db.add(batch)
    db.flush()
    rows = [make_analysis(db, user, env, batch_id=batch.id, status="running") for _ in statuses]
    worker.finish_batch_if_done(db, batch.id)
    assert db.get(UploadBatch, batch.id).status == "processing"  # not all terminal yet
    for a, st in zip(rows, statuses):
        a.status = st
    db.flush()
    worker.finish_batch_if_done(db, batch.id)
    db.expire_all()
    batch = db.get(UploadBatch, batch.id)
    assert batch.status == expected and batch.finished_at is not None


def test_worker_once_processes_queue(db, user, env, fake_generator, monkeypatch):
    threads = []
    monkeypatch.setattr(worker.torch, "set_num_threads", threads.append)
    aid = make_analysis(db, user, env).id
    db.commit()
    worker.main(["--once"], session_factory=lambda: db)
    assert db.get(NdviAnalysis, aid).status == "completed_pct_only"
    assert threads, "torch threads set at worker start"
    beat = db.get(AppSetting, "worker_heartbeat").value
    assert beat["worker_id"].endswith(f":{__import__('os').getpid()}")
    datetime.fromisoformat(beat["at"])


def test_worker_survives_unexpected_job_error(db, user, env, fake_generator, monkeypatch):
    calls = []

    def boom(db_, analysis_id, *, heartbeat):
        calls.append(analysis_id)
        raise RuntimeError("kaboom")

    monkeypatch.setattr(worker, "run_analysis", boom)
    monkeypatch.setattr(worker.torch, "set_num_threads", lambda n: None)
    ids = [make_analysis(db, user, env).id for _ in range(2)]
    db.commit()
    worker.main(["--once"], session_factory=lambda: db)
    assert sorted(calls) == sorted(ids)  # the loop went on after the first failure


def test_health_reports_worker(client, db):
    assert client.get("/api/health").json()["worker"] == "none"
    db.merge(AppSetting(key="worker_heartbeat", value={"worker_id": "h:1", "at": datetime.now(UTC).isoformat()}))
    db.flush()
    body = client.get("/api/health").json()
    assert body["worker"] == "ok" and body["db"] == "ok" and body["status"] == "ok"
    old = (datetime.now(UTC) - timedelta(seconds=120)).isoformat()
    db.merge(AppSetting(key="worker_heartbeat", value={"worker_id": "h:1", "at": old}))
    db.flush()
    assert client.get("/api/health").json()["worker"] == "stale"
