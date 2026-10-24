"""Parquet-only C-RL tests; no app or db_session fixtures."""

import hashlib
import json
import sys
from unittest.mock import patch

import duckdb
import pytest

from pipelines.codenet.rl_snapshot import main
from pipelines.codenet.snapshot import (
    SALT,
    SnapshotError,
    build_snapshot,
    code_hash,
    file_sha256,
    user_split,
)

GIT_SHA = "a" * 40
SUBMISSION_COLUMNS = (
    "submission_id", "problem_id", "user_id", "date", "language",
    "original_language", "filename_ext", "status", "cpu_time",
    "memory", "code_size", "accuracy",
)


def submission(
    sid,
    date,
    status="Wrong Answer",
    code="x",
    language="C++",
    problem="p00000",
    user="u1",
    accuracy="0/1",
):
    return {
        "submission_id": sid,
        "problem_id": problem,
        "user_id": user,
        "date": date,
        "language": language,
        "original_language": language,
        "filename_ext": "",
        "status": status,
        "cpu_time": "bad",
        "memory": "",
        "code_size": "12",
        "accuracy": accuracy,
        "_code": code,
    }


def fixture_inputs(tmp_path, rows):
    staging = tmp_path / "staging"
    seeds = tmp_path / "seeds"
    (staging / "submissions").mkdir(parents=True)
    (staging / "code").mkdir()
    seeds.mkdir()
    (seeds / "status_map.csv").write_text(
        "source,status_raw,verdict\n"
        "CODENET,Accepted,AC\n"
        "CODENET,Wrong Answer,WA\n"
        "CODENET,Runtime Error,RTE\n"
        "CODENET,Output Limit Exceeded,OLE\n"
        "CODENET,Time Limit Exceeded,TLE\n"
        "CODENET,Memory Limit Exceeded,MLE\n"
        "CODENET,Compile Error,CE\n"
        "CODENET,Internal error,IE\n"
        "CODEFORCES,OK,AC\n",
        encoding="utf-8",
    )
    (seeds / "selected_problems.csv").write_text(
        "problem_id,course,level_so_bo,ly_do\np00000,ITP1,L1,test\n",
        encoding="utf-8",
    )
    with duckdb.connect() as connection:
        columns = ", ".join(f"{name} VARCHAR" for name in SUBMISSION_COLUMNS)
        connection.execute(f"CREATE TABLE submissions ({columns})")
        connection.executemany(
            "INSERT INTO submissions VALUES (" + ",".join(["?"] * 12) + ")",
            [tuple(row[name] for name in SUBMISSION_COLUMNS) for row in rows],
        )
        connection.execute(
            "CREATE TABLE code (submission_id VARCHAR, problem_id VARCHAR, "
            "language_dir VARCHAR, filename_ext VARCHAR, size_bytes BIGINT, "
            "code VARCHAR, decode_errors INTEGER, code_raw BLOB)"
        )
        code_rows = [
            (
                row["submission_id"], row["problem_id"], "cpp", "cpp",
                12, row["_code"], 0, None,
            )
            for row in rows
            if row["_code"] != "__MISSING__"
        ]
        if code_rows:
            connection.executemany(
                "INSERT INTO code VALUES (?, ?, ?, ?, ?, ?, ?, ?)", code_rows
            )
        connection.execute(
            "CREATE TABLE problems (id VARCHAR, name VARCHAR, dataset VARCHAR, "
            "time_limit VARCHAR, memory_limit VARCHAR, rating VARCHAR, "
            "tags VARCHAR, complexity VARCHAR)"
        )
        connection.executemany(
            "INSERT INTO problems VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("p00000", "First", "AIZU", "1", None, "", "", ""),
                ("p00001", "Second", "AIZU", "2", "1024", "3", "", ""),
                ("p03000", "Other", "AtCoder", "2", "1024", "", "", ""),
            ],
        )
        for table, path in (
            ("submissions", staging / "submissions" / "source.parquet"),
            ("code", staging / "code" / "source.parquet"),
            ("problems", staging / "problem_list.parquet"),
        ):
            connection.execute(
                f"COPY {table} TO '{path.as_posix()}' (FORMAT PARQUET)"
            )
    return staging, seeds


def run_snapshot(tmp_path, rows, limit=None):
    staging, seeds = fixture_inputs(tmp_path, rows)
    output = tmp_path / "v1"
    manifest = build_snapshot(
        staging, output, seeds, tmp_path / "spill", GIT_SHA, limit
    )
    with duckdb.connect() as connection:
        cursor = connection.execute(
            f"SELECT * FROM '{output.as_posix()}/events/*.parquet' "
            "ORDER BY user_id, ts, submission_id"
        )
        columns = [item[0] for item in cursor.description]
        events = [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]
        cursor = connection.execute(
            f"SELECT * FROM '{output.as_posix()}/problems.parquet' "
            "ORDER BY problem_id"
        )
        columns = [item[0] for item in cursor.description]
        problems = [
            dict(zip(columns, row, strict=True)) for row in cursor.fetchall()
        ]
    return staging, seeds, output, manifest, events, problems


def test_sequence_hash_meaningful_sessions_and_filters(tmp_path):
    rows = [
        submission("s02", "100", code="b", language="Python"),
        submission("s01", "100", code="a"),
        submission("s03", "110", code="b"),
        submission("s04", "120", "Accepted", code="c", accuracy="1/1"),
        submission("s05", "130", code="d"),
        submission("s06", "1930", code="e"),
        submission("s07", "3731", code="f"),
        submission("s08", "3741", code="__MISSING__"),
        submission("s09", "3751", code="g"),
        submission("s10", "3761", code=None),
        submission("s11", "3771", code="h", problem="p00001"),
        submission("s12", "3772", problem="p03000"),
        submission("s13", "3773", "Internal error"),
        submission("s14", "not-an-epoch"),
        submission("s15", "3774", language="Ruby"),
    ]
    _, _, _, manifest, events, problems = run_snapshot(tmp_path, rows)
    assert [event["submission_id"] for event in events] == [
        f"s{number:02}" for number in range(1, 12)
    ]
    assert [event["attempt_no"] for event in events] == list(range(1, 11)) + [1]
    assert [event["is_meaningful"] for event in events] == [
        True, False, False, True, False, False, False,
        False, False, False, True,
    ]
    assert [event["session_id"] for event in events] == [
        1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2,
    ]
    assert events[0]["dt_prev_same_problem_s"] is None
    assert events[1]["dt_prev_same_problem_s"] == 0
    assert events[3]["is_first_ac"] is True
    assert events[3]["solved_before"] is False
    assert all(event["solved_before"] for event in events[4:10])
    assert events[10]["dt_prev_same_problem_s"] is None
    assert events[10]["dt_prev_any_s"] == 10
    assert events[10]["problem_level"] is None
    assert events[0]["cpu_ms"] is None
    assert events[0]["mem_kb"] is None
    assert events[0]["code_bytes"] == 12
    assert manifest["counts"]["excluded"] == {"IE": 1, "invalid_date": 1}
    assert manifest["counts"]["missing_code"] == 2
    assert manifest["reconciliation"] == {
        "equal": True, "source": 13, "snapshot": 11, "excluded": 2,
    }
    assert problems[0]["memory_limit"] is None
    assert problems[0]["rating"] is None
    assert problems[0]["user_count"] == 1
    assert problems[0]["submission_count"] == 10
    assert problems[0]["first_ac_rate"] == 0.0


def test_code_hash_preserves_indentation():
    expected = hashlib.sha256(b"  a\n\n  b").hexdigest()
    assert code_hash("\r\n  a \t\r\n\r\n \t\r\n  b  \r\n") == expected
    assert code_hash("\n  a\n\n  b\n\n") == expected
    assert code_hash("a\n\nb") != expected
    assert code_hash(None) is None
    assert code_hash("") is None


def test_meaningful_threshold_and_missing_previous_code(tmp_path):
    _, _, _, _, events, _ = run_snapshot(
        tmp_path,
        [
            submission("s01", "100", code=None),
            submission("s02", "110", code="a"),
            submission("s03", "119", code="b"),
            submission("s04", "129", code="c"),
            submission("s05", "139", code="c \n\n"),
            submission("s06", "149", "Accepted", code="d"),
            submission("s07", "159", code="e"),
        ],
    )
    assert [event["is_meaningful"] for event in events] == [
        False, False, False, True, False, True, False,
    ]


def test_accuracy_and_verdict_groups(tmp_path):
    _, _, _, manifest, events, _ = run_snapshot(
        tmp_path,
        [
            submission("s01", "100", "Accepted", accuracy="4/4"),
            submission("s02", "110", "Runtime Error", accuracy=""),
            submission("s03", "120", "Output Limit Exceeded", accuracy=None),
            submission("s04", "130", "Time Limit Exceeded", accuracy="2/1"),
            submission("s05", "140", "Memory Limit Exceeded", accuracy="0/0"),
            submission("s06", "150", "Compile Error", accuracy="bad"),
            submission("s07", "160", accuracy="2147483648/2147483648"),
        ],
    )
    assert [event["verdict_group"] for event in events] == [
        "AC", "ERR", "ERR", "TLE_MLE", "TLE_MLE", "CE", "ERR",
    ]
    assert (events[0]["passed"], events[0]["total"]) == (4, 4)
    assert all(
        event["passed"] is None and event["total"] is None
        for event in events[1:]
    )
    assert manifest["counts"]["invalid_accuracy"] == 6


def test_split_stability_manifest_and_reproduction(tmp_path):
    rows = [
        submission(
            f"s{number:03}", str(100 + number),
            user=f"u{number // 2}", code=str(number),
        )
        for number in range(100)
    ]
    staging, seeds, output, manifest, events, _ = run_snapshot(tmp_path, rows)
    by_user = {}
    for event in events:
        by_user.setdefault(event["user_id"], set()).add(event["split"])
        digest = hashlib.sha256(
            (SALT + event["user_id"]).encode("utf-8")
        ).hexdigest()
        bucket = int(digest[:8], 16) % 100
        expected = "train" if bucket < 80 else "val" if bucket < 90 else "test"
        assert event["split"] == expected == user_split(event["user_id"])
    assert all(len(splits) == 1 for splits in by_user.values())
    assert manifest["git_sha"] == GIT_SHA
    assert manifest["parameters"]["salt"] == SALT
    assert manifest["parameters"]["meaningful_seconds"] == 10
    assert manifest["parameters"]["session_seconds"] == 1800
    assert manifest["counts"]["users"] == 50
    assert manifest["counts"]["user_problem_pairs"] == 50
    assert sum(
        row["rows"]
        for row in manifest["counts"]["by_split_language_verdict_group"]
    ) == 100
    assert manifest["status_map"]["sha256"] == file_sha256(
        seeds / "status_map.csv"
    )
    assert len(manifest["sources"]) == 3
    assert json.loads(
        (output / "manifest.json").read_text(encoding="utf-8")
    ) == manifest
    for item in manifest["outputs"]:
        assert file_sha256(output / item["path"]) == item["sha256"]

    repeated = build_snapshot(
        staging, tmp_path / "repeat", seeds, tmp_path / "spill", GIT_SHA
    )
    assert manifest["outputs"] == repeated["outputs"]
    assert manifest["counts"] == repeated["counts"]
    with pytest.raises(SnapshotError, match="Immutable output"):
        build_snapshot(staging, output, seeds, tmp_path / "spill", GIT_SHA)


def test_limit_uses_problem_metadata_order(tmp_path):
    _, _, _, manifest, events, problems = run_snapshot(
        tmp_path,
        [submission("s01", "100", problem="p00001")],
        limit=1,
    )
    assert manifest["parameters"]["problem_ids"] == ["p00000"]
    assert events == []
    assert len(problems) == 1
    assert problems[0]["submission_count"] == 0
    assert problems[0]["first_ac_rate"] is None


@pytest.mark.parametrize(
    "field", ["submission_id", "user_id", "problem_id", "date"]
)
@pytest.mark.parametrize("value", [None, ""])
def test_null_or_empty_keys_stop(tmp_path, field, value):
    row = submission("s01", "100")
    row[field] = value
    staging, seeds = fixture_inputs(tmp_path, [row])
    with pytest.raises(SnapshotError, match="Invalid submission key/date: total=1"):
        build_snapshot(
            staging, tmp_path / "v1", seeds, tmp_path / "spill", GIT_SHA
        )
    assert not (tmp_path / "v1").exists()


def test_unknown_status_stops(tmp_path):
    staging, seeds = fixture_inputs(
        tmp_path, [submission("s01", "100", status="Unknown status")]
    )
    with pytest.raises(SnapshotError, match="Unmapped status"):
        build_snapshot(
            staging, tmp_path / "v1", seeds, tmp_path / "spill", GIT_SHA
        )
    assert not (tmp_path / "v1").exists()


def test_verdict_outside_mapping_stops(tmp_path):
    staging, seeds = fixture_inputs(tmp_path, [submission("s01", "100")])
    path = seeds / "status_map.csv"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "CODENET,Wrong Answer,WA", "CODENET,Wrong Answer,UNKNOWN"
        ),
        encoding="utf-8",
    )
    with pytest.raises(SnapshotError, match="Invalid CODENET mapping"):
        build_snapshot(
            staging, tmp_path / "v1", seeds, tmp_path / "spill", GIT_SHA
        )


def test_copy_failure_does_not_publish_output(tmp_path):
    staging, seeds = fixture_inputs(tmp_path, [submission("s01", "100")])
    output = tmp_path / "v1"
    connection = duckdb.connect()

    class FailSecondCopy:
        def __init__(self):
            self.copy_count = 0

        def __getattr__(self, name):
            return getattr(connection, name)

        def execute(self, query, *args, **kwargs):
            if query.lstrip().upper().startswith("COPY"):
                self.copy_count += 1
                if self.copy_count == 2:
                    raise duckdb.IOException("injected COPY failure")
            return connection.execute(query, *args, **kwargs)

    failing_connection = FailSecondCopy()
    with patch(
        "pipelines.codenet.snapshot.duckdb.connect",
        return_value=failing_connection,
    ):
        with pytest.raises(duckdb.IOException, match="injected COPY failure"):
            build_snapshot(
                staging, output, seeds, tmp_path / "spill", GIT_SHA
            )
    assert failing_connection.copy_count == 2
    assert not output.exists()
    assert list(tmp_path.glob("v1.tmp-*")) == []


def test_memory_limit_cli_sets_duckdb_and_manifest(tmp_path):
    staging, seeds = fixture_inputs(tmp_path, [submission("s01", "100")])
    real_connect = duckdb.connect
    settings = []

    class RecordSettings:
        def __init__(self):
            self.connection = real_connect()

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, query, *args, **kwargs):
            if query.startswith("SET memory_limit ="):
                settings.append(query)
            return self.connection.execute(query, *args, **kwargs)

    for name, extra_args, expected in (
        ("default", [], "512MB"),
        ("custom", ["--memory-limit", "256MB"], "256MB"),
    ):
        output = tmp_path / name
        arguments = [
            "rl_snapshot.py",
            "--staging-dir", str(staging),
            "--output-dir", str(output),
            "--seeds-dir", str(seeds),
            "--temp-directory", str(tmp_path / "spill"),
            "--git-sha", GIT_SHA,
            *extra_args,
        ]
        with patch.object(sys, "argv", arguments):
            with patch(
                "pipelines.codenet.snapshot.duckdb.connect",
                side_effect=RecordSettings,
            ):
                assert main() == 0
        manifest = json.loads(
            (output / "manifest.json").read_text(encoding="utf-8")
        )
        assert manifest["parameters"]["memory_limit"] == expected
        assert settings[-1] == f"SET memory_limit = '{expected}'"