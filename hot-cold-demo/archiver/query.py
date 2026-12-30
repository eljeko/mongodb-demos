import time
from datetime import datetime
from .config import DB_NAME, HOT, COLD, HOT_WINDOW
from .db import client
from .state import exclusive_job


def build_query(customer: str | None, start: datetime, end: datetime, as_of: datetime):
    match = {"timestamp": {"$gte": start, "$lt": end}}
    if customer:
        match["customerId"] = customer
    if start >= as_of - HOT_WINDOW:
        return "Hot only", {"find": HOT, "filter": match, "sort": {"timestamp": 1, "_id": 1}}
    pipeline = [
        {"$match": match},
        {"$set": {"_sourceLocation": "Hot"}},
        {"$unionWith": {"coll": COLD, "pipeline": [{"$match": match}, {"$set": {"_sourceLocation": "Cold"}}]}},
        {"$group": {"_id": "$_id", "document": {"$first": "$$ROOT"}, "sourceLocations": {"$addToSet": "$_sourceLocation"}}},
        {"$set": {"document.sourceLocations": "$sourceLocations"}},
        {"$replaceRoot": {"newRoot": "$document"}},
        {"$unset": "_sourceLocation"},
        {"$sort": {"timestamp": 1, "_id": 1}},
    ]
    return "Hot + Cold with deduplication", {"aggregate": HOT, "pipeline": pipeline, "cursor": {}}


def run_query(customer: str | None, start: datetime, end: datetime, as_of: datetime, explain: bool = False) -> dict:
    if start >= end:
        raise ValueError("The inclusive start must be before the exclusive end")
    route, command = build_query(customer, start, end, as_of)
    started = time.monotonic()
    with exclusive_job(blocking=True), client() as conn:
        db = conn[DB_NAME]
        if command.get("find"):
            rows = list(db[HOT].find(command["filter"]).sort([("timestamp", 1), ("_id", 1)]))
            for row in rows:
                row["sourceLocations"] = ["Hot"]
            plan = db.command({"explain": command, "verbosity": "executionStats"}) if explain else None
        else:
            rows = list(db[HOT].aggregate(command["pipeline"]))
            plan = db.command({"explain": command, "verbosity": "executionStats"}) if explain else None
    return {"route": route, "command": command, "rows": rows, "distinct": len({r["_id"] for r in rows}), "duration": time.monotonic() - started, "explain": plan}


def run_hot_aggregation(customer: str | None, start: datetime, end: datetime, explain: bool = True) -> dict:
    """Run a targeted aggregation that never references the Cold collection."""
    if start >= end:
        raise ValueError("The inclusive start must be before the exclusive end")
    match = {"timestamp": {"$gte": start, "$lt": end}}
    if customer:
        match["customerId"] = customer
    pipeline = [
        {"$match": match},
        {"$set": {"sourceLocations": ["Hot"]}},
        {"$sort": {"timestamp": 1, "_id": 1}},
    ]
    command = {"aggregate": HOT, "pipeline": pipeline, "cursor": {}}
    started = time.monotonic()
    with exclusive_job(blocking=True), client() as conn:
        db = conn[DB_NAME]
        rows = list(db[HOT].aggregate(pipeline))
        plan = db.command({"explain": command, "verbosity": "queryPlanner"}) if explain else None
    shards = set()

    def collect(value):
        if isinstance(value, dict):
            if isinstance(value.get("shardName"), str):
                shards.add(value["shardName"])
            if isinstance(value.get("shards"), dict):
                shards.update(value["shards"].keys())
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    collect(plan)
    return {
        "route": "Hot-only aggregation — Cold independent", "command": command, "rows": rows,
        "distinct": len({row["_id"] for row in rows}), "duration": time.monotonic() - started,
        "explain": plan, "observedShards": sorted(shards), "referencesCold": False,
    }
