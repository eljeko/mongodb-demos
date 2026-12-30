import time
from pymongo.errors import OperationFailure
from .config import DB_NAME
from .db import client
from .state import state_dir


def bootstrap_cluster(timeout: int = 120) -> dict:
    (state_dir() / "stop.requested").unlink(missing_ok=True)
    started = time.monotonic()
    with client() as conn:
        deadline = started + timeout
        while True:
            try:
                conn.admin.command("ping")
                break
            except Exception:
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"mongos was not ready after {timeout} seconds")
                time.sleep(1)

        existing = {item["_id"] for item in conn.admin.command("listShards").get("shards", [])}
        for shard, host in (("rsHot", "rsHot/hot1:27018"), ("rsCold", "rsCold/cold1:27018")):
            if shard not in existing:
                conn.admin.command({"addShard": host, "name": shard})

        # enableSharding with primaryShard is idempotent only before the database exists.
        primary = next((d["primary"] for d in conn.config.databases.find({"_id": DB_NAME})), None)
        if primary and primary != "rsHot":
            raise RuntimeError(f"Incompatible state: production primary shard is {primary}, expected rsHot")
        if not primary:
            conn.admin.command({"enableSharding": DB_NAME, "primaryShard": "rsHot"})

        return {"shards": sorted(existing | {"rsHot", "rsCold"}), "elapsed": time.monotonic() - started}
