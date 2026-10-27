import json

import duckdb
import pytest

SECRET_SOURCE = "UNIQUE_FAKE_SOURCE_DO_NOT_EXPORT_92017"
SECRET_GENERATION = "UNIQUE_FAKE_COT_DO_NOT_EXPORT_92017"
GIT_SHA = "a" * 40


@pytest.fixture
def inputs(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    manifest = {
        "source": "huggingface",
        "accessed_at": "2026-10-15T12:00:00+07:00",
        "license_note": "fixture license",
        "repos": [
            {"repo": name, "revision": str(number) * 40}
            for number, name in enumerate(
                (
                    "open-r1/codeforces",
                    "open-r1/codeforces-submissions",
                    "open-r1/codeforces-cots",
                ),
                start=1,
            )
        ],
    }
    (raw / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    codenet = tmp_path / "problem_list.parquet"

    with duckdb.connect() as con:
        con.execute(
            """
            CREATE TABLE p (
                id VARCHAR, aliases VARCHAR[], rating BIGINT, tags VARCHAR[],
                editorial VARCHAR, contest_type VARCHAR,
                contest_start_year BIGINT, interaction_format VARCHAR,
                time_limit DOUBLE, memory_limit DOUBLE,
                generated_checker VARCHAR, executable BOOLEAN, title VARCHAR
            )
            """
        )
        rows = [
            ("p1", ["alias1"], 800, ["math"], "ed", "CF", 2020, "", 1, 256, "", True, "A-B!"),
            ("p2", [], 900, ["math"], "ed", "CF", 2020, "", 1, 256, "", True, "Other"),
            ("p3", [], None, [], "ed", "CF", 2021, "", 2, 256, "", True, "Missing"),
            ("p4", [], 1000, [], "ed", "CF", 2021, "interactive", 2, 256, "", True, "Four"),
            ("p5", [], 1000, [], "", "CF", 2021, "", 2, 256, "", True, "Five"),
            ("p6", [], 1100, [], "ed", "CF", 2021, "", 2, 256, "", True, "Six"),
            ("p7", [], 1200, [], "ed", "CF", 2021, "", 2, 256, "", True, "Seven"),
            ("p8", [], 1300, [], "ed", "CF", 2021, "", 2, 256, "", True, "Eight"),
        ]
        con.executemany(
            "INSERT INTO p VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )

        def export(query, path):
            path.parent.mkdir(parents=True, exist_ok=True)
            escaped = str(path).replace("'", "''")
            con.execute(f"COPY ({query}) TO '{escaped}' (FORMAT PARQUET)")

        export(
            "SELECT * FROM p WHERE id <> 'p8'",
            raw / "codeforces/data/train-00000-of-00001.parquet",
        )
        export(
            "SELECT * FROM p WHERE id = 'p8'",
            raw / "codeforces/data/test-00000-of-00001.parquet",
        )
        export(
            "SELECT * FROM p WHERE id = 'p1'",
            raw / "codeforces/verifiable/train-00000-of-00001.parquet",
        )
        export(
            "SELECT * FROM p WHERE id = 'p8'",
            raw / "codeforces/verifiable/test-00000-of-00001.parquet",
        )
        con.execute(
            """
            CREATE TABLE a (
                problem_id VARCHAR, programmingLanguage VARCHAR,
                verdict VARCHAR, creationTimeSeconds DOUBLE,
                source VARCHAR, og_source VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO a VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("p1", "PyPy 3", "OK", 100, SECRET_SOURCE, "original"),
                ("p1", "Python 3", "OK", 101, "print(2)", "print(2)"),
                ("p3", "Python 3", "OK", 102, "print(3)", "print(3)"),
                ("p6", "GNU C++17", "OK", 103, "int main(){}", "int main(){}"),
                ("p7", "Python 3", "OK", 104, "print(7)", "print(7)"),
                ("p8", "Java 17", "OK", 105, "class A {}", "class A {}"),
            ],
        )
        export(
            "SELECT * FROM a",
            raw / "codeforces-submissions/selected_accepted/train-00000-of-00001.parquet",
        )
        con.execute(
            """
            CREATE TABLE i AS
            SELECT problem_id, programmingLanguage,
                   'WRONG_ANSWER'::VARCHAR AS verdict,
                   creationTimeSeconds, source FROM a WHERE problem_id = 'p1'
            """
        )
        export(
            "SELECT * FROM i",
            raw / "codeforces-submissions/selected_incorrect/train-00000-of-00001.parquet",
        )
        export(
            """
            SELECT problem_id, programmingLanguage, verdict,
                   creationTimeSeconds, source FROM a
            UNION ALL SELECT * FROM i
            UNION ALL
            SELECT 'p2', 'Python 3', 'OK', 106, 'print(2)'
            """,
            raw / "codeforces-submissions/data/train-00000-of-00001.parquet",
        )
        con.execute(
            """
            CREATE TABLE cot (
                id VARCHAR, finish_reason VARCHAR, generation VARCHAR,
                accepted_solutions STRUCT(code VARCHAR)[],
                failed_solutions STRUCT(code VARCHAR)[],
                private_tests STRUCT("input" VARCHAR[], output VARCHAR[]),
                generated_tests STRUCT("input" VARCHAR[], output VARCHAR[]),
                public_tests STRUCT("input" VARCHAR[], output VARCHAR[])
            )
            """
        )
        con.execute(
            """
            INSERT INTO cot VALUES (
                'p1', 'stop', ?,
                [{'code': ?}], [],
                {'input': ['1'], 'output': ['2']},
                {'input': [], 'output': []},
                {'input': [], 'output': []}
            )
            """,
            [SECRET_GENERATION, SECRET_SOURCE],
        )
        export(
            "SELECT * FROM cot",
            raw / "codeforces-cots/solutions_w_editorials_py/train-00000-of-00001.parquet",
        )
        export(
            "SELECT * FROM cot",
            raw / "codeforces-cots/solutions_py_decontaminated/train-00000-of-00001.parquet",
        )
        export(
            "SELECT id, finish_reason, generation FROM cot",
            raw / "codeforces-cots/solutions_py/train-00000-of-00001.parquet",
        )
        export(
            """
            SELECT 'cn1'::VARCHAR AS id, ' a  b '::VARCHAR AS name
            UNION ALL SELECT 'cn2', 'Unrelated'
            """,
            codenet,
        )
    (raw / "codeforces-cots" / ".cache").mkdir()
    return raw, codenet

