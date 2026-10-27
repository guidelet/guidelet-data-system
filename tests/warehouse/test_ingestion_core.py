"""The optional CodeNet ingestion runtime keeps partial-read accounting."""

import io
import json
import tarfile

import pytest

pytest.importorskip("pyarrow", reason="Install existing pipelines/codenet/ingest-requirements.lock")

from pipelines.codenet.ingestion import run
from pipelines.codenet.options import IngestOptions


@pytest.mark.parametrize("truncated", [False, True])
def test_tar_ingestion_exit_status_and_member_accounting(tmp_path, truncated):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, data in [
            ("Project_CodeNet/README.md", b"fixture"),
            ("Project_CodeNet/data/p00001/Python/s1.py", b"x" * 100),
        ]:
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    raw = buffer.getvalue()
    if truncated:
        raw = raw[:1539]  # First member complete; second header + 3/100 data bytes.
    source = tmp_path / "source.tar"
    source.write_bytes(raw)
    output = tmp_path / "staging"
    result = run(IngestOptions(input=str(source), output=str(output), include_code=True))
    manifest = json.loads((output / "ingest_manifest.json").read_text(encoding="utf-8"))
    assert result == (2 if truncated else 0)
    assert manifest["status"] == ("incomplete" if truncated else "complete")
    assert manifest["tar_members"] == (1 if truncated else 2)
    assert manifest["input"]["bytes_read"] == len(raw)
    if truncated:
        assert manifest["error"]
        assert manifest["input"]["sha256"] is None
    else:
        assert manifest["counts"]["code_rows"] == 1
        assert len(list((output / "code").glob("*.parquet"))) == 1
