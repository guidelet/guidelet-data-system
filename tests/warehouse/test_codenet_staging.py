"""Read small Parquet fixtures alongside the PostgreSQL test database."""

from datetime import UTC, datetime

import pytest


def test_batches_and_attempt_history(staging):
    batches = list(staging.iter_submission_batches("p02418", 2))

    assert [len(batch) for batch in batches] == [2, 2]
    rows = {
        row["submission_id"]: row
        for batch in batches
        for row in batch
    }
    assert set(rows) == {"s00002", "s00003", "s00004", "s00005"}
    assert staging.ignored_language_count() == 1
    assert rows["s00002"]["attempt_number"] == 2
    assert rows["s00003"]["attempt_number"] == 3
    assert rows["s00004"]["attempt_number"] is None
    assert rows["s00005"]["attempt_number"] == 4
    assert rows["s00002"]["submitted_at"] == datetime.fromtimestamp(
        200, UTC
    )
    assert rows["s00004"]["submitted_at"] is None


def test_raw_values_code_join_and_integer_conversion(staging):
    rows = {
        row["submission_id"]: row
        for batch in staging.iter_submission_batches("p02418", 1)
        for row in batch
    }

    assert rows["s00002"]["status"] == "Compile Error"
    assert rows["s00002"]["original_language"] == "C++14"
    assert rows["s00002"]["cpu_time"] == "bad"
    assert rows["s00002"]["cpu_time_ms"] is None
    assert rows["s00002"]["code_size"] == "bad"
    assert rows["s00002"]["code_size_bytes"] is None
    assert rows["s00003"]["code_size_bytes"] == 0
    assert rows["s00003"]["code"] == "xyz"
    assert rows["s00003"]["decode_errors"] == 1
    assert rows["s00004"]["code"] == ""
    assert rows["s00004"]["memory_kb"] is None
    assert rows["s00005"]["code_count"] == 0
    assert rows["s00005"]["code"] is None


def test_invalid_batch_size_is_rejected(staging):
    with pytest.raises(ValueError, match="batch_size"):
        list(staging.iter_submission_batches("p02418", 0))