from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pymongo import MongoClient

from .config import T0, T1, HOT_WINDOW
from .db import collection_snapshot, database_health
from .query import run_hot_aggregation, run_query
from .rotation import add_t1_events, preview, resume, rotate
from .setup import prepare_cold, seed_initial
from .state import read_state, write_state
from .verify import verify_integrity

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
app = FastAPI(title="MongoDB Hot / Cold Demo API", version="1.0.0")
app.mount("/assets", StaticFiles(directory=WEB_DIR), name="assets")

STEP_LABELS = [
    "Load initial events", "Prepare Cold storage", "Preview eligible events", "Archive at T0",
    "Advance one day and add 2 events", "Archive at T1", "Compare queries",
    "Verify integrity", "End presentation",
]

REVIEWS = {
    1: ("Created the operational collection on rsHot, inserted 12 deterministic events, and prepared both query indexes.",
        {"insert": "events", "documents": "12 deterministic synthetic events", "createIndexes": [
            {"key": {"timestamp": 1, "_id": 1}, "name": "timestamp_1__id_1"},
            {"key": {"customerId": 1, "timestamp": 1}, "name": "customerId_1_timestamp_1"}]}, {"seed"}),
    2: ("Created and indexed the empty Cold collection on rsHot, moved the collection to rsCold, and verified both placements.",
        {"moveCollection": "production.events_cold", "toShard": "rsCold"}, {"moveCollection"}),
    3: ("Performed a read-only strict-cutoff preview. Events exactly at the cutoff remained Hot.",
        {"find": "events", "filter": {"timestamp": {"$lt": "2026-01-07T12:00:00Z"}}, "sort": {"timestamp": 1, "_id": 1}}, {"preview"}),
    4: ("At T0, copied each two-event batch with $merge, verified every BSON value and type, then deleted only verified IDs from Hot.",
        [{"$match": {"_id": {"$in": "selected IDs"}, "timestamp": {"$lt": "2026-01-07T12:00:00Z"}}},
         {"$merge": {"into": "events_cold", "on": "_id", "whenMatched": "keepExisting", "whenNotMatched": "insert"}}],
        {"copy-verify", "remove", "pause", "resume", "rotation"}),
    5: ("Advanced only the simulated clock to T1 and idempotently inserted one event per customer into Hot.",
        {"update": "events", "updates": [{"q": {"_id": "T1-<customer>"}, "u": {"$setOnInsert": "T1 event"}, "upsert": True}]}, {"ingest"}),
    6: ("At T1, archived the January 7 events using the same copy, verify, and ID-specific removal pipeline.",
        [{"$match": {"_id": {"$in": "selected IDs"}, "timestamp": {"$lt": "2026-01-08T12:00:00Z"}}},
         {"$merge": {"into": "events_cold", "on": "_id", "whenMatched": "keepExisting", "whenNotMatched": "insert"}}],
        {"copy-verify", "remove", "rotation"}),
    7: ("Compared Hot-only recent reads with full-history reads that union Hot and Cold, deduplicate by ID, and sort chronologically.",
        {"recent": "find production.events", "historical": "events.aggregate([$match, $unionWith, $group, $replaceRoot, $sort])"}, {"query-step"}),
    8: ("Verified 14 IDs, document content and BSON types, indexes, the original UUID, and shard placement.",
        {"listCollections": {"filter": {"name": {"$in": ["events", "events_cold"]}}},
         "listIndexes": ["production.events", "production.events_cold"],
         "find": ["production.events", "production.events_cold"], "explain": "queryPlanner"}, {"integrity"}),
    9: ("Concluded the guided presentation without changing the database.", {"databaseOperation": None}, {"end"}),
}


def jsonable(value: Any):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def current_payload():
    state = read_state()
    as_of = datetime.fromisoformat(state["as_of"]) if state.get("as_of") else T0
    step = state.get("step", 0)
    current_step = min(step + 1, 9)
    if state.get("paused"):
        current_step = 4
    payload = {
        "health": database_health(), "state": state,
        "stepLabels": STEP_LABELS, "currentStep": current_step,
        "asOf": as_of, "cutoff": as_of - HOT_WINDOW,
    }
    if step == 3 and not state.get("paused"):
        payload["preview"] = preview(T0)
    if step == 7:
        comparison = next((entry.get("comparison") for entry in reversed(state.get("history", [])) if entry.get("kind") == "query-step" and entry.get("comparison")), None)
        if comparison:
            payload["comparison"] = comparison
    return jsonable(payload)


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/health")
def health():
    value = database_health()
    if not value.get("connected"):
        raise HTTPException(503, value.get("error", "MongoDB unavailable"))
    return jsonable(value)


@app.get("/api/demo")
def demo():
    return current_payload()


@app.get("/api/collections/{name}")
def collection(name: str):
    if name not in {"events", "events_cold"}:
        raise HTTPException(404, "Unknown application collection")
    return jsonable(collection_snapshot(name))


@app.get("/api/shards/{shard}/collections")
def shard_collections(shard: str):
    if shard not in {"rsHot", "rsCold"}:
        raise HTTPException(404, "Unknown shard")
    collections = []
    names = ("events",) if shard == "rsHot" else ("events_cold",)
    for name in names:
        item = collection_snapshot(name)
        if item["exists"] and shard in item["shards"]:
            collections.append({
                "name": name,
                "namespace": f"production.{name}",
                "count": item["count"],
            })
    return jsonable({"shard": shard, "database": "production", "collections": collections})


class ActionRequest(BaseModel):
    pauseAfterCopy: bool = False


@app.post("/api/actions/{action}")
def action(action: str, request: ActionRequest):
    try:
        if action == "seed":
            result = seed_initial()
        elif action == "prepare":
            result = prepare_cold()
        elif action == "prepare-all":
            result = {"seed": seed_initial(), "placement": prepare_cold()}
        elif action == "preview":
            result = preview(T0)
            state = read_state()
            state["step"] = max(state.get("step", 0), 3)
            state.setdefault("history", []).append({
                "kind": "preview", "message": "Previewed eligible and boundary events",
                "eligibleIds": [d["_id"] for d in result["eligible"]],
                "boundaryIds": [d["_id"] for d in result["boundary"]],
                "cutoff": result["cutoff"],
            })
            write_state(state)
        elif action == "rotate-t0":
            result = rotate(T0, request.pauseAfterCopy)
        elif action == "resume":
            result = resume()
        elif action == "add-t1":
            result = add_t1_events()
        elif action == "rotate-t1":
            result = rotate(T1)
        elif action == "compare":
            end = T1.replace(day=12, hour=0, minute=0, second=0, microsecond=0)
            recent = run_query("C001", T1 - timedelta(days=3), end, T1)
            full = run_query("C001", T0.replace(day=5, hour=0, minute=0, second=0, microsecond=0), end, T1)
            comparison = {
                "recent": {"label": "C001 · Last 72 hours", "route": recent["route"], "count": recent["distinct"], "ids": [row["_id"] for row in recent["rows"]], "command": recent["command"], "duration": recent["duration"]},
                "full": {"label": "C001 · Full history", "route": full["route"], "count": full["distinct"], "ids": [row["_id"] for row in full["rows"]], "command": full["command"], "duration": full["duration"]},
                "exclusiveEnd": end,
            }
            state = read_state()
            state["step"] = max(state.get("step", 0), 7)
            state.setdefault("history", []).append({"kind": "query-step", "message": "Executed the C001 recent and full-history comparison", "comparison": comparison})
            write_state(state)
            result = comparison
        elif action == "verify":
            result = verify_integrity()
            if not result["passed"]:
                raise RuntimeError(f"Integrity verification failed: {result}")
            state = read_state()
            state["step"] = max(state.get("step", 0), 8)
            state.setdefault("history", []).append({"kind": "integrity", "message": "Verified 14 distinct events with correct placement and unchanged content", "result": result})
            write_state(state)
        elif action == "end":
            state = read_state()
            state["step"] = 9
            state.setdefault("history", []).append({"kind": "end", "message": "Guided presentation completed"})
            write_state(state)
            result = {"complete": True}
        elif action == "repeat":
            state = read_state()
            as_of = datetime.fromisoformat(state["as_of"]) if state.get("as_of") else T0
            result = rotate(as_of)
        else:
            raise HTTPException(404, "Unknown action")
        return {"result": jsonable(result), "demo": current_payload()}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/reviews/{number}")
def review(number: int):
    if number not in REVIEWS:
        raise HTTPException(404, "Unknown step")
    explanation, command, kinds = REVIEWS[number]
    history = [entry for entry in read_state().get("history", []) if entry.get("kind") in kinds]
    if number in (4, 6):
        date = "2026-01-07" if number == 4 else "2026-01-08"
        history = [entry for entry in history if date in str(entry)]
    return jsonable({"number": number, "label": STEP_LABELS[number - 1], "explanation": explanation, "command": command, "evidence": history})


class QueryRequest(BaseModel):
    customer: str = "C001"
    preset: str = "Last 72 hours"
    explain: bool = False


@app.post("/api/query")
def query(request: QueryRequest):
    state = read_state()
    as_of = datetime.fromisoformat(state["as_of"]) if state.get("as_of") else T0
    cutoff = as_of - HOT_WINDOW
    hot_resilience = request.preset == "Last 72 hours aggregation"
    if request.preset in ("Last 72 hours", "Last 72 hours aggregation"):
        start, end = cutoff, as_of + timedelta(milliseconds=1)
    elif request.preset == "Historical only":
        start, end = T0 - timedelta(days=6), cutoff
    elif request.preset == "Full history":
        start, end = T0 - timedelta(days=6), as_of + timedelta(milliseconds=1)
    else:
        raise HTTPException(400, "Unknown interval preset")
    try:
        if hot_resilience:
            value = run_hot_aggregation(None if request.customer == "All" else request.customer, start, end, True)
            try:
                with MongoClient("mongodb://cold1:27018/?directConnection=true", serverSelectionTimeoutMS=1500, connectTimeoutMS=1500) as cold:
                    cold.admin.command("ping")
                value["coldShardAvailable"] = True
            except Exception:
                value["coldShardAvailable"] = False
        else:
            value = run_query(None if request.customer == "All" else request.customer, start, end, as_of, request.explain)
        value["selection"] = {"customer": request.customer, "preset": request.preset, "start": start, "end": end, "asOf": as_of}
        return jsonable(value)
    except Exception as exc:
        raise HTTPException(409, f"Historical query failed; no partial result is returned: {exc}") from exc
