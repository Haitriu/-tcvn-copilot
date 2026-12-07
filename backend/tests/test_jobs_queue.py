from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from app.core.config import Settings
from app.core.db import make_engine, utcnow
from app.jobs import queue
from app.jobs.models import Job
from sqlalchemy.orm import Session


def test_claim_next_empty_returns_none(db: Session) -> None:
    assert queue.claim_next(db, "worker-1") is None


def test_claim_next_fifo_by_created_at_and_no_reclaim(db: Session) -> None:
    base_time = utcnow()
    j_late = queue.enqueue(db, "noop", {"name": "late"})
    j_late.created_at = base_time + timedelta(seconds=20)

    j_first = queue.enqueue(db, "noop", {"name": "first"})
    j_first.created_at = base_time

    j_tie_1 = queue.enqueue(db, "noop", {"name": "tie-1"})
    j_tie_1.created_at = base_time + timedelta(seconds=10)

    j_tie_2 = queue.enqueue(db, "noop", {"name": "tie-2"})
    j_tie_2.created_at = base_time + timedelta(seconds=10)
    db.commit()

    claimed_1 = queue.claim_next(db, "w-1")
    claimed_2 = queue.claim_next(db, "w-2")
    claimed_3 = queue.claim_next(db, "w-1")
    claimed_4 = queue.claim_next(db, "w-2")
    claimed_5 = queue.claim_next(db, "w-1")

    assert [c.id for c in (claimed_1, claimed_2, claimed_3, claimed_4) if c is not None] == [
        j_first.id,
        j_tie_1.id,
        j_tie_2.id,
        j_late.id,
    ]
    assert claimed_5 is None

    assert claimed_1 is not None
    assert claimed_1.status == "running"
    assert claimed_1.attempts == 1
    assert claimed_1.locked_by == "w-1"
    assert claimed_1.started_at is not None
    assert claimed_1.locked_at is not None


def test_concurrent_claim_next_across_threads_claims_each_job_once(
    settings: Settings, db: Session
) -> None:
    total_jobs = 20
    num_workers = 8
    job_ids = [queue.enqueue(db, "noop", {"i": i}).id for i in range(total_jobs)]
    db.commit()

    engine = make_engine(settings.database_url)
    barrier = Barrier(num_workers)

    def worker_loop(worker_idx: int) -> list[int]:
        claimed_ids: list[int] = []
        barrier.wait(timeout=3.0)
        with Session(engine, expire_on_commit=False) as session:
            while (job := queue.claim_next(session, f"worker-{worker_idx}")) is not None:
                claimed_ids.append(job.id)
        return claimed_ids

    try:
        with ThreadPoolExecutor(max_workers=num_workers) as pool:
            results = list(pool.map(worker_loop, range(num_workers)))
    finally:
        engine.dispose()

    all_claimed = [jid for batch in results for jid in batch]
    assert len(all_claimed) == total_jobs
    assert set(all_claimed) == set(job_ids)


def test_fail_requeues_until_max_attempts_then_fails(db: Session) -> None:
    job = queue.enqueue(db, "noop", {})
    db.commit()

    for attempt in range(1, job.max_attempts):
        claimed = queue.claim_next(db, "worker-1")
        assert claimed is not None
        assert claimed.attempts == attempt
        assert queue.fail(db, claimed, f"error-{attempt}")
        db.commit()
        refreshed = db.get(Job, job.id, populate_existing=True)
        assert refreshed is not None
        assert refreshed.status == "queued"
        assert refreshed.finished_at is None
        assert refreshed.locked_by is None
        assert refreshed.locked_at is None
        assert refreshed.error == f"error-{attempt}"

    claimed_last = queue.claim_next(db, "worker-1")
    assert claimed_last is not None
    assert claimed_last.attempts == job.max_attempts
    assert queue.fail(db, claimed_last, "final-error")
    db.commit()

    final_job = db.get(Job, job.id, populate_existing=True)
    assert final_job is not None
    assert final_job.status == "failed"
    assert final_job.finished_at is not None
    assert final_job.locked_by is None
    assert final_job.locked_at is None
    assert final_job.error == "final-error"
    assert queue.claim_next(db, "worker-1") is None


def test_complete_with_stale_attempt_returns_false(db: Session) -> None:
    job = queue.enqueue(db, "noop", {})
    db.commit()

    first_claim = queue.claim_next(db, "w-1")
    assert first_claim is not None
    assert first_claim.attempts == 1
    assert queue.fail(db, first_claim.id, "transient", attempt=1)
    db.commit()

    second_claim = queue.claim_next(db, "w-2")
    assert second_claim is not None
    assert second_claim.attempts == 2

    # Worker cũ giữ attempt=1 không được phép hoàn tất job đang ở attempt=2.
    assert not queue.complete(db, job.id, {"stale": True}, attempt=1)
    db.commit()

    still_running = db.get(Job, job.id, populate_existing=True)
    assert still_running is not None
    assert still_running.status == "running"
    assert still_running.attempts == 2
    assert still_running.result is None

    assert queue.complete(db, job.id, {"fresh": True}, attempt=2)
    db.commit()
    done = db.get(Job, job.id, populate_existing=True)
    assert done is not None
    assert done.status == "succeeded"
    assert done.result == {"fresh": True}


def test_cancel_queued_running_and_finished_jobs(db: Session) -> None:
    queued_job = queue.enqueue(db, "noop", {"case": "queued"})
    running_job = queue.enqueue(db, "noop", {"case": "running"})
    succeeded_job = queue.enqueue(db, "noop", {"case": "succeeded"})
    failed_job = queue.enqueue(db, "noop", {"case": "failed"})
    failed_job.max_attempts = 1
    db.commit()

    assert queue.cancel(db, queued_job)
    db.commit()
    q_refreshed = db.get(Job, queued_job.id, populate_existing=True)
    assert q_refreshed is not None
    assert q_refreshed.status == "cancelled"
    assert q_refreshed.finished_at is not None

    claimed_running = queue.claim_next(db, "w-1")
    assert claimed_running is not None and claimed_running.id == running_job.id
    assert queue.cancel(db, claimed_running)
    db.commit()
    r_refreshed = db.get(Job, running_job.id, populate_existing=True)
    assert r_refreshed is not None
    assert r_refreshed.status == "cancelled"
    assert r_refreshed.finished_at is not None
    assert r_refreshed.locked_by is None
    assert r_refreshed.locked_at is None
    # Không thể hoàn tất job đã bị huỷ.
    assert not queue.complete(db, running_job.id, {"late": True}, attempt=1)

    claimed_succ = queue.claim_next(db, "w-1")
    assert claimed_succ is not None and claimed_succ.id == succeeded_job.id
    assert queue.complete(db, claimed_succ, {"ok": True})
    db.commit()
    assert not queue.cancel(db, succeeded_job.id)

    claimed_fail = queue.claim_next(db, "w-1")
    assert claimed_fail is not None and claimed_fail.id == failed_job.id
    assert queue.fail(db, claimed_fail, "boom")
    db.commit()
    assert not queue.cancel(db, failed_job.id)
    assert not queue.cancel(db, queued_job.id)
