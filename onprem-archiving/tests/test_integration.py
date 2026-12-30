import os
from datetime import timedelta
import pytest
from archiver.config import T0, T1
from archiver.db import database_health, snapshot
from archiver.query import run_query
from archiver.rotation import add_t1_events, resume, rotate
from archiver.setup import prepare_cold, seed_initial
from archiver.verify import verify_integrity

pytestmark = pytest.mark.skipif(not os.environ.get("MONGODB_URI"), reason="requires the isolated Compose cluster")


def test_complete_workflow_and_idempotency():
    assert database_health()["connected"]
    seed_initial()
    prepare_cold()
    assert snapshot()["events"]["count"] == 12
    paused = rotate(T0, pause_after_first_copy=True)
    assert paused["paused"]
    data = snapshot()
    assert (data["events"]["count"], data["events_cold"]["count"], data["distinct"]) == (12, 2, 12)
    resume()
    rotate(T0)
    data = snapshot()
    assert (data["events"]["count"], data["events_cold"]["count"], data["distinct"]) == (8, 4, 12)
    add_t1_events()
    rotate(T1)
    data = snapshot()
    assert (data["events"]["count"], data["events_cold"]["count"], data["distinct"]) == (8, 6, 14)
    assert run_query("C001", T1 - timedelta(days=3), T1.replace(day=12, hour=0), T1)["distinct"] == 4
    assert run_query("C001", T0.replace(day=5, hour=0), T1.replace(day=12, hour=0), T1)["distinct"] == 7
    integrity = verify_integrity()
    assert integrity["passed"], integrity

    # Conflict injection is last and isolated to this disposable Compose project.
    from archiver.db import client
    from archiver.config import DB_NAME, HOT, COLD
    with client() as conn:
        db = conn[DB_NAME]
        original = db[HOT].find_one({"_id": "D-2-C001"})
        conflicting = {**original, "amount": -1}
        db[COLD].insert_one(conflicting)
    with pytest.raises(RuntimeError, match="Conflicting Cold payload"):
        rotate(T1 + timedelta(days=3))
    with client() as conn:
        db = conn[DB_NAME]
        assert db[HOT].find_one({"_id": "D-2-C001"}) == original
        db[COLD].delete_one({"_id": "D-2-C001"})
