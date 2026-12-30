from datetime import timedelta
from bson import BSON
from .config import DB_NAME, HOT, COLD, T0, T1
from .db import client, observed_shards, uuid_string
from .setup import expected_documents
from .state import read_state


def _canonical(value):
    """Normalize document key order without coercing BSON values or array order."""
    if isinstance(value, dict):
        return {key: _canonical(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return value


def complete_expected_documents():
    documents = list(expected_documents())
    documents.extend({
        "_id": f"T1-{customer}", "timestamp": T1, "customerId": customer, "amount": 200,
        "payload": {"source": "synthetic-demo", "arrival": "T1", "verified": True},
    } for customer in ("C001", "C002"))
    return documents


def verify_integrity(expect_t1: bool = True) -> dict:
    with client() as conn:
        db = conn[DB_NAME]
        hot = {d["_id"]: d for d in db[HOT].find()}
        cold = {d["_id"]: d for d in db[COLD].find()}
        expected_docs = complete_expected_documents() if expect_t1 else list(expected_documents())
        expected = {d["_id"]: d for d in expected_docs}
        actual_ids = set(hot) | set(cold)
        missing = sorted(set(expected) - actual_ids)
        unexpected = sorted(actual_ids - set(expected))
        duplicates = sorted(set(hot) & set(cold))
        changed = []
        for identifier in sorted(set(expected) & actual_ids):
            actual = hot.get(identifier, cold.get(identifier))
            if BSON.encode(_canonical(actual)) != BSON.encode(_canonical(expected[identifier])):
                changed.append(identifier)
        state = read_state()
        uuid_ok = uuid_string(db, HOT) == state.get("original_uuid")
        indexes_ok = all({"timestamp_1__id_1", "customerId_1_timestamp_1"}.issubset(db[name].index_information()) for name in (HOT, COLD))
        placement = {HOT: observed_shards(db, HOT), COLD: observed_shards(db, COLD)}
        passed = not missing and not unexpected and not duplicates and not changed and uuid_ok and indexes_ok and placement == {HOT: ["rsHot"], COLD: ["rsCold"]}
        return {
            "passed": passed, "hot": len(hot), "cold": len(cold), "distinct": len(actual_ids),
            "missing": missing, "unexpected": unexpected, "duplicates": duplicates, "changed": changed,
            "uuidUnchanged": uuid_ok, "indexesPresent": indexes_ok, "placement": placement,
        }
