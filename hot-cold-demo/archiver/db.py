from datetime import timezone
from bson import json_util
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from .config import DB_NAME, HOT, COLD, mongo_uri


def client() -> MongoClient:
    return MongoClient(mongo_uri(), serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)


def collection_exists(db, name: str) -> bool:
    return name in db.list_collection_names()


def uuid_string(db, name: str) -> str | None:
    info = db.command("listCollections", filter={"name": name}).get("cursor", {}).get("firstBatch", [])
    return str(info[0]["info"]["uuid"]) if info else None


def observed_shards(db, name: str) -> list[str]:
    if not collection_exists(db, name):
        return []
    explanation = db.command({
        "explain": {"find": name, "filter": {}, "limit": 1},
        "verbosity": "queryPlanner",
    })
    shards = set()

    def walk(value):
        if isinstance(value, dict):
            if isinstance(value.get("shardName"), str):
                shards.add(value["shardName"])
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(explanation)
    return sorted(shards)


def snapshot() -> dict:
    with client() as conn:
        db = conn[DB_NAME]
        result = {}
        for name in (HOT, COLD):
            exists = collection_exists(db, name)
            try:
                rows = list(db[name].find().sort([("timestamp", 1), ("_id", 1)])) if exists else []
                result[name] = {
                    "exists": exists, "available": True, "error": None,
                    "count": len(rows),
                    "shards": observed_shards(db, name) if exists else [],
                    "uuid": uuid_string(db, name) if exists else None,
                    "earliest": rows[0]["timestamp"] if rows else None,
                    "latest": rows[-1]["timestamp"] if rows else None,
                    "rows": rows,
                }
            except PyMongoError as exc:
                result[name] = {
                    "exists": exists, "available": False, "error": str(exc),
                    "count": None, "shards": [], "uuid": None,
                    "earliest": None, "latest": None, "rows": [],
                }
        hot_ids = {row["_id"] for row in result[HOT]["rows"]}
        cold_ids = {row["_id"] for row in result[COLD]["rows"]}
        result["distinct"] = len(hot_ids | cold_ids)
        result["duplicates"] = sorted(hot_ids & cold_ids)
        result["partial"] = not result[HOT]["available"] or not result[COLD]["available"]
        return result


def collection_snapshot(name: str) -> dict:
    if name not in (HOT, COLD):
        raise ValueError(f"Unknown application collection: {name}")
    host = "hot1" if name == HOT else "cold1"
    try:
        with MongoClient(
            f"mongodb://{host}:27018/?directConnection=true",
            serverSelectionTimeoutMS=600,
            connectTimeoutMS=400,
            socketTimeoutMS=600,
        ) as member:
            member.admin.command("ping")
    except PyMongoError:
        return {
            "exists": True, "available": False,
            "error": f"The shard member {host}:27018 did not respond within 600 ms.",
            "count": None, "shards": [], "uuid": None,
            "earliest": None, "latest": None, "rows": [],
        }
    with client() as conn:
        db = conn[DB_NAME]
        exists = collection_exists(db, name)
        try:
            rows = list(db[name].find().sort([("timestamp", 1), ("_id", 1)])) if exists else []
            return {
                "exists": exists, "available": True, "error": None, "count": len(rows),
                "shards": observed_shards(db, name) if exists else [],
                "uuid": uuid_string(db, name) if exists else None,
                "earliest": rows[0]["timestamp"] if rows else None,
                "latest": rows[-1]["timestamp"] if rows else None, "rows": rows,
            }
        except PyMongoError as exc:
            return {
                "exists": exists, "available": False, "error": str(exc), "count": None,
                "shards": [], "uuid": None, "earliest": None, "latest": None, "rows": [],
            }


def extended_json(value) -> str:
    return json_util.dumps(value, indent=2, json_options=json_util.CANONICAL_JSON_OPTIONS)


def database_health() -> dict:
    try:
        with client() as conn:
            build = conn.admin.command("buildInfo")
            fcv = conn.admin.command({"getParameter": 1, "featureCompatibilityVersion": 1})
            shards = conn.admin.command("listShards").get("shards", [])
            return {
                "connected": True,
                "version": build.get("version"),
                "edition": "MongoDB Enterprise Advanced",
                "fcv": fcv.get("featureCompatibilityVersion", {}).get("version"),
                "shards": [{"id": item["_id"], "host": item["host"]} for item in shards],
            }
    except PyMongoError as exc:
        return {"connected": False, "error": str(exc)}
