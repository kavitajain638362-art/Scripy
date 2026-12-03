"""Run with python -m scripy_server.worker; no collection runs in API requests."""
import logging
import signal
import threading
import time
import uuid

from scripy_core import ScrapeConfig, ScrapeError, Scraper
from .settings import Settings
from .store import LostLease, Store

log = logging.getLogger("scripy.worker")


class Worker:
    def __init__(self, settings, store=None):
        self.settings = settings.validate()
        self.store = store or Store(settings.database_url or settings.database)
        self.identifier = uuid.uuid4().hex
        self.shutdown = threading.Event()
        self.wake = threading.Event()
        self.active_stop = None

    def stop(self, *_):
        self.shutdown.set()
        self.wake.set()
        if self.active_stop:
            self.active_stop.set()

    def run_once(self):
        self.store.heartbeat(self.identifier)
        job = self.store.claim(self.identifier)
        if not job:
            return False
        identifier = job["id"]
        stop, done = threading.Event(), threading.Event()
        self.active_stop = stop

        def heartbeat():
            while not done.wait(1):
                try:
                    if self.store.heartbeat(self.identifier, identifier):
                        stop.set()
                except Exception:
                    stop.set()
                    return

        thread = threading.Thread(target=heartbeat, daemon=True)
        thread.start()
        try:
            config = ScrapeConfig(**job["config"])
            if (config.browser or config.auto_browser) and not self.settings.browser_enabled:
                raise ScrapeError("Browser rendering is disabled on this worker. Choose Standard loading or enable the browser worker.")
            scraper = Scraper(config, stop=stop,
                log=lambda message: self.store.event(identifier, self.identifier, message),
                on_records=lambda batch: self.store.add_records(identifier, self.identifier, batch),
                on_checkpoint=lambda state: self.store.checkpoint(identifier, self.identifier, state),
                resume_state=job["checkpoint"], initial_records=list(self.store.all_rows(identifier)))
            result = scraper.run()
            errors = list(result.errors)
            counts = self.store.counts(identifier)
            if counts and set(counts) <= {"Page"}:
                errors.append("Only page metadata was collected. No requested content records were available; review access checks or extraction settings.")
            status = "queued" if self.shutdown.is_set() else "cancelled" if result.cancelled else ("partial" if result.records else "failed") if errors else "succeeded"
            self.store.finish(identifier, self.identifier, status, errors=errors, limited=result.limited, pages=result.pages)
            log.info("job_finished id=%s status=%s rows=%d", identifier, status, sum(counts.values()))
        except LostLease:
            log.warning("lease_lost id=%s", identifier)
        except Exception as exc:
            log.exception("job_failed id=%s", identifier)
            try:
                message = str(exc) if isinstance(exc, (ScrapeError, ValueError)) else "The worker encountered an internal error. Saved records remain available; retry or contact the operator with the job ID."
                saved = sum(self.store.counts(identifier).values())
                with self.store.connection() as db:
                    pages = db.execute("SELECT pages FROM jobs WHERE id=?", (identifier,)).fetchone()[0]
                self.store.finish(identifier, self.identifier, "partial" if saved else "failed", errors=[message], pages=pages)
            except LostLease:
                pass
        finally:
            done.set()
            thread.join(timeout=2)
            self.active_stop = None
        return True

    def run(self):
        cleanup_at = 0
        while not self.shutdown.is_set():
            try:
                if time.monotonic() >= cleanup_at:
                    self.store.cleanup(self.settings.retention_days,self.settings.audit_days,self.settings.account_retention_days)
                    cleanup_at = time.monotonic()+86400
                if not self.run_once():
                    self.wake.wait(10 if self.settings.embedded_worker else 1)
                    self.wake.clear()
            except Exception:
                log.error('worker_cycle_failed; retrying saved jobs shortly')
                self.shutdown.wait(10)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    worker = Worker(Settings.from_env())
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, worker.stop)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, worker.stop)
    worker.run()


if __name__ == "__main__":
    main()
