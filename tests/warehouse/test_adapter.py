"""The source adapter preserves raw batches and mapping rejection details."""

from app.models.types import Verdict
from app.warehouse.adapters import CodeNetAdapter


def test_adapter_reads_batches_and_normalizes_without_mutating_source(staging, tmp_path):
    adapter = CodeNetAdapter(staging.connection, tmp_path, {"Accepted": Verdict.AC})
    adapter.prepare_problem("p02418")
    batches = list(adapter.iter_submission_batches("p02418", 2))
    assert [len(batch) for batch in batches] == [2, 2]
    assert adapter.ignored_language_count() == 1
    row = next(row for batch in batches for row in batch if row["submission_id"] == "s00003")
    before = dict(row)
    result = adapter.normalize(row)
    assert row == before
    assert result.reasons
    assert result.cast_failures == []
    invalid_numbers = next(row for batch in batches for row in batch if row["submission_id"] == "s00002")
    assert adapter.normalize(invalid_numbers).cast_failures == ["cpu_time", "code_size"]
