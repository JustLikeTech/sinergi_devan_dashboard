"""Analysis worker: python -m app.worker [--once]. PostgreSQL is the queue (FOR UPDATE SKIP LOCKED)."""

import argparse
import logging
import os
import signal
import socket
import time
from datetime import UTC, datetime, timedelta

import torch
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppSetting, NdviAnalysis, UploadBatch
from app.processing.pipeline import run_analysis

log = logging.getLogger("app.worker")

# BSD 2.5, verbatim
CLAIM_SQL = text("""
UPDATE ndvi_analyses SET status='running', started_at=now(), worker_id=:worker_id, attempts=attempts+1
WHERE id = (SELECT id FROM ndvi_analyses WHERE status='queued'
            ORDER BY queued_at FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING id
""")
STALE_MESSAGE = "Proses terhenti sebelum selesai. Silakan coba lagi."
TERMINAL = {"completed", "completed_pct_only", "failed"}
POLL_SECONDS = 2
RECOVER_SECONDS = 60
HEARTBEAT_SECONDS = 30


def claim(db: Session, worker_id: str) -> int | None:
    analysis_id = db.execute(CLAIM_SQL, {"worker_id": worker_id}).scalar()
    if analysis_id is not None:
        # same transaction: a long-queued row must not look stale before its first heartbeat
        db.execute(text("UPDATE ndvi_analyses SET updated_at = now() WHERE id = :id"), {"id": analysis_id})
        db.execute(
            text(
                "UPDATE upload_batches SET status = 'processing', started_at = now() "
                "WHERE id = (SELECT batch_id FROM ndvi_analyses WHERE id = :id) "
                "AND started_at IS NULL"
            ),
            {"id": analysis_id},
        )
    db.commit()
    db.expire_all()  # raw SQL bypasses the identity map: never serve rows cached from an earlier job
    return analysis_id


def finish_batch_if_done(db: Session, batch_id: int) -> None:
    statuses = db.scalars(select(NdviAnalysis.status).where(NdviAnalysis.batch_id == batch_id)).all()
    if not statuses or any(s not in TERMINAL for s in statuses):
        return
    failed = statuses.count("failed")
    batch = db.get(UploadBatch, batch_id)
    batch.status = "completed" if failed == 0 else "failed" if failed == len(statuses) else "partly_failed"
    batch.finished_at = datetime.now(UTC)
    db.commit()


def recover_stale(db: Session, older_than: timedelta = timedelta(minutes=15)) -> int:
    batch_ids = db.scalars(
        update(NdviAnalysis)
        .where(NdviAnalysis.status == "running", NdviAnalysis.updated_at < func.now() - older_than)
        .values(status="failed", error_message=STALE_MESSAGE, finished_at=func.now())
        .returning(NdviAnalysis.batch_id)
        .execution_options(synchronize_session=False)
    ).all()
    db.commit()
    if batch_ids:
        log.warning("%d stale running analyses marked failed", len(batch_ids))
    for batch_id in {b for b in batch_ids if b is not None}:
        finish_batch_if_done(db, batch_id)
    return len(batch_ids)


class Heartbeat:
    """Touches the running job's updated_at and the worker_heartbeat setting, at most every 30 s.
    Commits on the worker session: run_analysis stages nothing before its own final commit."""

    def __init__(self, db: Session, worker_id: str):
        self.db, self.worker_id = db, worker_id
        self.analysis_id: int | None = None
        self.last = float("-inf")

    def __call__(self) -> None:
        if time.monotonic() - self.last < HEARTBEAT_SECONDS:
            return
        self.last = time.monotonic()
        if self.analysis_id is not None:
            self.db.execute(
                update(NdviAnalysis)
                .where(NdviAnalysis.id == self.analysis_id)
                .values(updated_at=func.now())
                .execution_options(synchronize_session=False)
            )
        value = {"worker_id": self.worker_id, "at": datetime.now(UTC).isoformat()}
        self.db.execute(
            insert(AppSetting)
            .values(key="worker_heartbeat", value=value)
            .on_conflict_do_update(index_elements=["key"], set_={"value": value, "updated_at": func.now()})
        )
        self.db.commit()


def main(argv: list[str] | None = None, session_factory=None) -> None:
    """`session_factory` is for tests (defaults to app.db.SessionLocal)."""
    parser = argparse.ArgumentParser(prog="python -m app.worker")
    parser.add_argument("--once", action="store_true", help="proses antrean sampai kosong lalu berhenti")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    torch.set_num_threads(get_settings().torch_threads)
    if session_factory is None:
        from app.db import SessionLocal as session_factory

    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    stopping = []

    def stop(signum, _frame):
        log.info("signal %s: stopping after the current job", signum)
        stopping.append(signum)

    previous = {s: signal.signal(s, stop) for s in (signal.SIGINT, signal.SIGTERM)}
    db = session_factory()
    beat = Heartbeat(db, worker_id)
    last_recover = float("-inf")
    log.info("worker %s started", worker_id)
    try:
        while not stopping:
            if time.monotonic() - last_recover >= RECOVER_SECONDS:
                recover_stale(db)
                last_recover = time.monotonic()
            beat()
            analysis_id = claim(db, worker_id)
            if analysis_id is None:
                if args.once:
                    break
                time.sleep(POLL_SECONDS)
                continue
            beat.analysis_id = analysis_id
            try:
                run_analysis(db, analysis_id, heartbeat=beat)
                batch_id = db.scalar(select(NdviAnalysis.batch_id).where(NdviAnalysis.id == analysis_id))
                if batch_id is not None:
                    finish_batch_if_done(db, batch_id)
            except Exception:  # one bad job must not stop the worker; recover_stale fails a stuck row later
                log.exception("analysis %s: unexpected worker error", analysis_id)
                db.rollback()
            finally:
                beat.analysis_id = None
    finally:
        for s, handler in previous.items():
            signal.signal(s, handler)
        db.close()
        log.info("worker %s stopped", worker_id)


if __name__ == "__main__":
    main()
