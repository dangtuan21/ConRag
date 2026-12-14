from __future__ import annotations

import queue
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Optional

from app.ingestion.pipeline import IngestionPipeline

EVENT_JOBS = {
    "page_created": "ingest_page",
    "page_updated": "ingest_page",
    "page_moved": "ingest_page",
    "page_restored": "ingest_page",
    "page_restrictions_updated": "ingest_page",
    "page_removed": "delete_page",
    "page_trashed": "delete_page",
}


def job_from_event(payload: dict) -> Optional[dict]:
    """Maps a Confluence webhook payload to an ingestion job, or None for events we ignore."""
    job_type = EVENT_JOBS.get(payload.get("eventType", ""))
    page_id = (payload.get("page") or {}).get("id")
    if not job_type or not page_id:
        return None
    return {"type": job_type, "page_id": str(page_id)}


class JobRunner:
    """Runs ingestion jobs one at a time on a background thread.

    In-process stand-in for the SQS queue in the architecture; the single worker keeps index
    writes serialized. Also schedules the reconciliation crawl (FR-ING-2).
    """

    def __init__(self, pipeline: IngestionPipeline, reconcile_interval_hours: float = 0.0):
        self.pipeline = pipeline
        self.interval = reconcile_interval_hours * 3600
        self.queue: queue.Queue = queue.Queue()
        self.results: deque = deque(maxlen=50)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._next_reconcile = time.monotonic() + self.interval

    def submit(self, job: dict) -> None:
        self.queue.put(job)

    def run_job(self, job: dict) -> dict:
        try:
            if job["type"] == "crawl":
                result = self.pipeline.crawl()
            elif job["type"] == "ingest_page":
                result = self.pipeline.ingest_page(job["page_id"])
            elif job["type"] == "delete_page":
                result = self.pipeline.delete_page(job["page_id"])
            else:
                raise ValueError(f"unknown job type {job['type']}")
        except Exception as exc:  # keep the worker alive; the failure is visible in /ingest/status
            result = {"error": str(exc)}
        record = {"job": job, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "result": result}
        self.results.append(record)
        return record

    def drain(self) -> None:
        while not self.queue.empty():
            self.run_job(self.queue.get_nowait())

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="ingest-runner", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_job(self.queue.get(timeout=1))
            except queue.Empty:
                if self.interval and time.monotonic() >= self._next_reconcile:
                    self._next_reconcile = time.monotonic() + self.interval
                    self.submit({"type": "crawl"})
