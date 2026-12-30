from datetime import datetime, timezone
import time
from bson import BSON
from pymongo import ReturnDocument
from .config import DB_NAME, HOT, COLD, HOT_WINDOW, BATCH_SIZE, T1
from .db import client, collection_exists, extended_json
from .state import exclusive_job, read_state, stop_requested, write_state


def cutoff_for(as_of: datetime) -> datetime:
    return as_of - HOT_WINDOW


def preview(as_of: datetime) -> dict:
    cutoff = cutoff_for(as_of)
    with client() as conn:
        rows = list(conn[DB_NAME][HOT].find({"timestamp": {"$lt": cutoff}}).sort([("timestamp", 1), ("_id", 1)]))
        boundary = list(conn[DB_NAME][HOT].find({"timestamp": cutoff}).sort("_id", 1))
    return {"cutoff": cutoff, "eligible": rows, "boundary": boundary}


def _identical(left: dict, right: dict) -> bool:
    return BSON.encode(left) == BSON.encode(right)


def _copy_verify(db, originals: list[dict], cutoff: datetime) -> dict:
    ids = [item["_id"] for item in originals]
    existing = {d["_id"]: d for d in db[COLD].find({"_id": {"$in": ids}})}
    for document in originals:
        prior = existing.get(document["_id"])
        if prior is not None and not _identical(prior, document):
            raise RuntimeError(f"Conflicting Cold payload for {document['_id']}; Hot was preserved")
    pipeline = [
        {"$match": {"_id": {"$in": ids}, "timestamp": {"$lt": cutoff}}},
        {"$merge": {"into": COLD, "on": "_id", "whenMatched": "keepExisting", "whenNotMatched": "insert"}},
    ]
    list(db[HOT].aggregate(pipeline))
    copies = {d["_id"]: d for d in db[COLD].find({"_id": {"$in": ids}})}
    verified = [d["_id"] for d in originals if d["_id"] in copies and _identical(copies[d["_id"]], d)]
    if set(verified) != set(ids):
        raise RuntimeError(f"Cold verification failed; verified {verified}, expected {ids}. Hot was preserved")
    return {"ids": ids, "existing": sorted(existing), "verified": verified, "pipeline": pipeline}


def rotate(as_of: datetime, pause_after_first_copy: bool = False) -> dict:
    cutoff = cutoff_for(as_of)
    started = time.monotonic()
    batches = []
    with exclusive_job(), client() as conn:
        if stop_requested():
            raise RuntimeError("The demo is stopping and is not accepting new archive jobs")
        db = conn[DB_NAME]
        if not collection_exists(db, COLD):
            raise RuntimeError("Prepare Cold storage before rotation")
        state = read_state()
        if state.get("paused"):
            raise RuntimeError("A copied batch is paused. Resume it before starting another rotation.")
        before = {HOT: db[HOT].count_documents({}), COLD: db[COLD].count_documents({})}
        while not stop_requested():
            originals = list(db[HOT].find({"timestamp": {"$lt": cutoff}}).sort([("timestamp", 1), ("_id", 1)]).limit(BATCH_SIZE))
            if not originals:
                break
            result = _copy_verify(db, originals, cutoff)
            batch = {**result, "delete": {"_id": {"$in": result["verified"]}, "timestamp": {"$lt": cutoff}}}
            batches.append(batch)
            state = read_state()
            state.setdefault("history", []).append({
                "kind": "copy-verify", "message": "Copied and verified an archive batch",
                "batchIds": result["ids"], "existingCopies": result["existing"],
                "verifiedIds": result["verified"], "pipeline": result["pipeline"],
            })
            if pause_after_first_copy and len(batches) == 1:
                state["paused"] = {"as_of": as_of.isoformat(), "cutoff": cutoff.isoformat(), "batchIds": result["ids"]}
                state["step"] = max(state.get("step", 0), 3)
                state["as_of"] = as_of.isoformat()
                state["history"].append({"kind": "pause", "message": "Paused after Copy and Verify, before Remove from Hot", "batchIds": result["ids"]})
                write_state(state)
                return {"paused": True, "before": before, "batch": batch, "elapsed": time.monotonic() - started}
            deletion = db[HOT].delete_many(batch["delete"])
            if deletion.deleted_count != len(result["verified"]):
                raise RuntimeError(f"Expected to remove {len(result['verified'])} verified Hot records, removed {deletion.deleted_count}")
            state["history"].append({"kind": "remove", "message": "Removed verified IDs from Hot", "batchIds": result["verified"], "delete": batch["delete"]})
            write_state(state)
        after = {HOT: db[HOT].count_documents({}), COLD: db[COLD].count_documents({})}
        state = read_state()
        state["as_of"] = as_of.isoformat()
        state["step"] = max(state.get("step", 0), 4 if as_of < T1 else 6)
        state["history"].append({"kind": "rotation", "message": "Archive rotation completed", "cutoff": cutoff.isoformat(), "before": before, "after": after, "elapsedSeconds": round(time.monotonic() - started, 3)})
        write_state(state)
        return {"paused": False, "before": before, "after": after, "batches": batches, "elapsed": time.monotonic() - started}


def resume() -> dict:
    with exclusive_job(), client() as conn:
        state = read_state()
        paused = state.get("paused")
        if not paused:
            raise RuntimeError("There is no paused batch to resume")
        as_of = datetime.fromisoformat(paused["as_of"])
        cutoff = datetime.fromisoformat(paused["cutoff"])
        db = conn[DB_NAME]
        originals = list(db[HOT].find({"_id": {"$in": paused["batchIds"]}, "timestamp": {"$lt": cutoff}}))
        if {d["_id"] for d in originals} != set(paused["batchIds"]):
            raise RuntimeError("Paused Hot batch changed; no records were removed")
        checked = _copy_verify(db, originals, cutoff)
        deletion = db[HOT].delete_many({"_id": {"$in": checked["verified"]}, "timestamp": {"$lt": cutoff}})
        if deletion.deleted_count != len(checked["verified"]):
            raise RuntimeError("Could not remove the entire reverified paused batch")
        state["paused"] = None
        state["history"].append({"kind": "resume", "message": "Reverified copied IDs and removed them from Hot", "batchIds": checked["verified"]})
        write_state(state)
    return rotate(as_of)


def add_t1_events() -> dict:
    with exclusive_job(), client() as conn:
        db = conn[DB_NAME]
        documents = [{
            "_id": f"T1-{customer}", "timestamp": T1, "customerId": customer, "amount": 200,
            "payload": {"source": "synthetic-demo", "arrival": "T1", "verified": True},
        } for customer in ("C001", "C002")]
        for document in documents:
            db[HOT].update_one({"_id": document["_id"]}, {"$setOnInsert": document}, upsert=True)
        state = read_state()
        state["as_of"] = T1.isoformat()
        state["step"] = max(state.get("step", 0), 5)
        state["history"].append({"kind": "ingest", "message": "Advanced to T1 and inserted two new Hot events", "ids": [d["_id"] for d in documents]})
        write_state(state)
        return {"ids": [d["_id"] for d in documents]}
