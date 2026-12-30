from datetime import timedelta
from archiver.config import T0, T1
from archiver.query import build_query
from archiver.rotation import cutoff_for
from archiver.setup import expected_documents


def test_dataset_is_deterministic_and_unique():
    documents = list(expected_documents())
    assert len(documents) == 12
    assert len({item["_id"] for item in documents}) == 12
    assert {item["customerId"] for item in documents} == {"C001", "C002"}


def test_strict_cutoff_keeps_boundary_hot():
    documents = list(expected_documents())
    cutoff = cutoff_for(T0)
    eligible = [item for item in documents if item["timestamp"] < cutoff]
    boundary = [item for item in documents if item["timestamp"] == cutoff]
    assert len(eligible) == 4
    assert len(boundary) == 2


def test_recent_query_has_no_union():
    route, command = build_query("C001", T1 - timedelta(hours=72), T1 + timedelta(milliseconds=1), T1)
    assert route == "Hot only"
    assert command["find"] == "events"
    assert "$unionWith" not in str(command)


def test_extended_query_uses_union_dedupe_and_sort():
    route, command = build_query("C001", T0 - timedelta(days=6), T1 + timedelta(milliseconds=1), T1)
    stages = command["pipeline"]
    assert route.startswith("Hot + Cold")
    assert any("$unionWith" in stage for stage in stages)
    assert any("$group" in stage for stage in stages)
    assert "$sort" in stages[-1]
