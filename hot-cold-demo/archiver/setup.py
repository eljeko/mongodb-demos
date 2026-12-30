from datetime import timedelta
import os
import time
from pymongo import ASCENDING
from .config import DB_NAME, HOT, COLD, T0
from .db import client, collection_exists, observed_shards, uuid_string
from .state import exclusive_job, read_state, write_state


def expected_documents():
    for age in range(6):
        for customer in ("C001", "C002"):
            yield {
                "_id": f"D-{age}-{customer}",
                "timestamp": T0 - timedelta(days=age),
                "customerId": customer,
                "amount": 100 + age,
                "payload": {"source": "synthetic-demo", "ageDays": age, "verified": True},
            }


def ensure_archive_indexes(collection) -> list[str]:
    collection.create_index([("timestamp", ASCENDING), ("_id", ASCENDING)], name="timestamp_1__id_1")
    collection.create_index([("customerId", ASCENDING), ("timestamp", ASCENDING)], name="customerId_1_timestamp_1")
    return ["timestamp_1__id_1", "customerId_1_timestamp_1"]


def seed_initial() -> dict:
    with exclusive_job(), client() as conn:
        db = conn[DB_NAME]
        if collection_exists(db, HOT):
            existing = list(db[HOT].find())
            expected = list(expected_documents())
            if existing and {d["_id"] for d in existing} != {d["_id"] for d in expected}:
                raise RuntimeError("Incompatible events collection: expected the deterministic 12-event dataset")
        else:
            db.create_collection(HOT)
        expected = list(expected_documents())
        for document in expected:
            db[HOT].update_one({"_id": document["_id"]}, {"$setOnInsert": document}, upsert=True)
        indexes = ensure_archive_indexes(db[HOT])
        if db[HOT].count_documents({}) != 12:
            raise RuntimeError("Initial load did not produce exactly 12 Hot events")
        shard = observed_shards(db, HOT)
        if shard != ["rsHot"]:
            raise RuntimeError(f"events placement is {shard}, expected ['rsHot']")
        state = read_state()
        current_uuid = uuid_string(db, HOT)
        if state.get("original_uuid") and state["original_uuid"] != current_uuid:
            raise RuntimeError("events UUID changed; refusing to continue")
        state.update(step=max(state.get("step", 0), 1), as_of=T0.isoformat(), original_uuid=current_uuid)
        state.setdefault("history", []).append({
            "kind": "seed", "message": "Loaded 12 deterministic events and prepared Hot indexes",
            "count": 12, "indexes": indexes,
        })
        write_state(state)
        return {"count": 12, "uuid": current_uuid, "shards": shard, "indexes": indexes}


def prepare_cold(timeout: int | None = None) -> dict:
    timeout = timeout or int(os.environ.get("MOVE_TIMEOUT_SECONDS", "1800"))
    started = time.monotonic()
    with exclusive_job(), client() as conn:
        db = conn[DB_NAME]
        if not collection_exists(db, HOT) or db[HOT].count_documents({}) == 0:
            raise RuntimeError("Load initial events before preparing Cold storage")
        if not collection_exists(db, COLD):
            db.create_collection(COLD)
        # Hot indexes were prepared during Step 1. Rechecking them is idempotent;
        # only the empty Cold collection needs new index builds here.
        ensure_archive_indexes(db[HOT])
        ensure_archive_indexes(db[COLD])
        before = observed_shards(db, COLD)
        if before == ["rsHot"]:
            if db[COLD].count_documents({}) != 0:
                raise RuntimeError("Cold must be empty before moveCollection")
            shard_ids = {s["_id"] for s in conn.admin.command("listShards")["shards"]}
            if "rsCold" not in shard_ids:
                raise RuntimeError("rsCold is not a registered destination shard")
            conn.admin.command({"moveCollection": f"{DB_NAME}.{COLD}", "toShard": "rsCold", "maxTimeMS": timeout * 1000})
        elif before != ["rsCold"]:
            raise RuntimeError(f"Incompatible Cold placement: {before}")
        after = observed_shards(db, COLD)
        if after != ["rsCold"] or observed_shards(db, HOT) != ["rsHot"]:
            raise RuntimeError(f"Placement verification failed: Hot={observed_shards(db, HOT)}, Cold={after}")
        state = read_state()
        if uuid_string(db, HOT) != state.get("original_uuid"):
            raise RuntimeError("events UUID changed during Cold preparation")
        elapsed = time.monotonic() - started
        state["step"] = max(state.get("step", 0), 2)
        state.setdefault("history", []).append({
            "kind": "moveCollection", "message": "Placed the empty Cold collection on rsCold",
            "before": before, "after": after, "elapsedSeconds": round(elapsed, 3),
            "command": {"moveCollection": "production.events_cold", "toShard": "rsCold"},
        })
        write_state(state)
        return {"before": before, "after": after, "elapsed": elapsed}
