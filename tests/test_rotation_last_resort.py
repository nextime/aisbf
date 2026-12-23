"""
Copyright (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

A rotation entry marked ``last_resort: true`` is held aside and engaged only
when every normal provider is unavailable or has failed. These tests pin the
partitioning of tagged models out of the normal pool.
"""

from aisbf.handlers import _partition_last_resort


def test_partition_splits_and_preserves_order():
    models = [
        {"name": "a", "_last_resort": False},
        {"name": "lr1", "_last_resort": True},
        {"name": "b"},  # untagged == normal
        {"name": "lr2", "_last_resort": True},
    ]
    normal, last_resort = _partition_last_resort(models)
    assert [m["name"] for m in normal] == ["a", "b"]
    assert [m["name"] for m in last_resort] == ["lr1", "lr2"]


def test_no_last_resort():
    normal, last_resort = _partition_last_resort([{"name": "a"}, {"name": "b"}])
    assert [m["name"] for m in normal] == ["a", "b"]
    assert last_resort == []


def test_all_last_resort():
    normal, last_resort = _partition_last_resort([{"name": "a", "_last_resort": True}])
    assert normal == []
    assert [m["name"] for m in last_resort] == ["a"]
