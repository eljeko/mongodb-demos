import fcntl
import json
import os
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

_PROCESS_JOB_LOCK = threading.Lock()


def state_dir() -> Path:
    path = Path(os.environ.get("STATE_DIR", "/tmp/mongodb-hot-cold-demo"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_state() -> dict:
    path = state_dir() / "state.json"
    if not path.exists():
        return {"step": 0, "as_of": None, "history": [], "paused": None, "original_uuid": None}
    return json.loads(path.read_text())


def write_state(value: dict) -> None:
    path = state_dir() / "state.json"
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix="state-", text=True)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream, indent=2, default=str)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def record(kind: str, message: str, **details) -> dict:
    value = read_state()
    value.setdefault("history", []).append({
        "at": datetime.now(timezone.utc).isoformat(),
        "kind": kind,
        "message": message,
        **details,
    })
    write_state(value)
    return value


@contextmanager
def exclusive_job(blocking: bool = False):
    lock_path = state_dir() / "job.lock"
    acquired = _PROCESS_JOB_LOCK.acquire(blocking=blocking)
    if not acquired:
        raise RuntimeError("Another setup or archive operation is active. Refresh and try again.")
    try:
        with lock_path.open("a+") as lock:
            flags = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
            try:
                fcntl.flock(lock, flags)
            except BlockingIOError as exc:
                raise RuntimeError("Another setup or archive operation is active. Refresh and try again.") from exc
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
    finally:
        _PROCESS_JOB_LOCK.release()


def stop_requested() -> bool:
    return (state_dir() / "stop.requested").exists()
