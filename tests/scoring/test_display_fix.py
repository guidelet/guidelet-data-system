"""Display-only rubric/statement rendering, fixed rounds and archived write guards."""

import hashlib
import json
import re
from pathlib import Path

import pytest
from scoring_helpers import login, score_form, score_path, token
from sqlalchemy import select
from test_scoring_display import text as visible_text

from app.models.eval import EvalSet, EvalSetMember
from app.models.types import EvalSetRole, SourcePlatform
from app.models.warehouse import Submission
from app.scoring.rendering import SOURCE_WARNING, rubric_markdown, statement_document
from app.scoring.rubric import CURRENT_RUBRIC
from app.scoring.service import (
    ScoringRejected,
    member_rounds,
    ordered_submission_ids,
    save_score,
    scoring_navigation,
    submit_set,
)
from app.scoring.symbols import SymbolCheckOptions, check_symbols


def test_markdown_is_formatted_and_html_is_sanitized():
    rendered = str(
        rubric_markdown(
            '**bold** *emphasis* `code`\n\n- first\n- second\n\n<script>alert(1)</script><a href="javascript:alert(2)" onclick="attack()">bad</a>'
        )
    )
    assert "<strong>bold</strong>" in rendered and "<em>emphasis</em>" in rendered
    assert "<code>code</code>" in rendered and rendered.count("<li>") == 2
    assert "**" not in rendered and "<script" not in rendered
    assert (
        "javascript:" not in rendered
        and "onclick" not in rendered
        and "alert(1)" not in rendered
    )


@pytest.mark.parametrize("source", ["CODENET", "CODEFORCES"])
def test_statement_math_examples_and_untrusted_html(source):
    original = (
        "<h2>Profit</h2><p>Value $R_t$ and $$10^5$$.</p>"
        if source == "CODENET"
        else "# Task\n\nBound $$$n \\le 10^5$$$.\n\n## Input\n\n```\n3\nabb\ndad\n```\n\n## Output\n\n```\n2\na d\nb a\n```"
    )
    doc = statement_document(
        original + "\n\n<script>attack()</script><img src=x onerror=attack()>",
        source,
        "http://localhost/static/",
    )
    assert "<script>attack()" not in doc and "onerror" not in doc
    assert (
        "/static/vendor/katex/katex.min.js" in doc
        and "/static/statement-math.js" in doc
    )
    assert "cdn." not in doc and "allow-same-origin" not in doc
    if source == "CODENET":
        assert "$R_t$" in doc and "$$10^5$$" in doc and SOURCE_WARNING not in doc
    else:
        assert "$$$n \\le 10^5$$$" in doc
        assert "<h2>Input</h2>" in doc and "<h2>Output</h2>" in doc
        assert "3\nabb\ndad\n" in doc and "2\na d\nb a\n" in doc
        assert SOURCE_WARNING in doc
    assert original.endswith("```") if source == "CODEFORCES" else "$R_t$" in original


def test_upstream_105_is_never_repaired_in_display():
    doc = statement_document("The bound is 1 ≤ n ≤ 105.", "CODEFORCES", "/static")
    assert "1 ≤ n ≤ 105." in doc
    assert SOURCE_WARNING in doc


def test_html_entities_inside_math_are_decoded_once_without_allowing_html():
    doc = statement_document('<p>$R_t$ with $i &lt; j$.</p>', 'CODENET', '/static')
    assert '$i &lt; j$' in doc and '&amp;lt;' not in doc
    unsafe = statement_document('$&lt;script&gt;attack()&lt;/script&gt;$', 'CODENET', '/static')
    assert '<script>attack()' not in unsafe


def test_selfhosted_math_assets_have_pinned_integrity():
    root = Path(__file__).parents[2] / "app/scoring/static/vendor/katex"
    manifest = json.loads((root / "provenance.json").read_text())
    assert manifest["version"] == "0.19.1"
    for name, digest in manifest["sha256"].items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest


def test_real_score_statement_endpoint_is_sandboxed_and_sanitized(web):
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'sandbox="allow-scripts"' in page and "allow-same-origin" not in page
    response = web.client.get(score_path(web) + "/statement")
    assert response.status_code == 200
    assert "script-src 'self'" in response.headers["Content-Security-Policy"]
    assert "alert('statement')" not in response.get_data(as_text=True)


def test_every_condition_visible_as_separate_items_no_question_codes_or_truncation(web):
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    for criterion, data in CURRENT_RUBRIC["criteria"].items():
        if criterion == "B4":
            continue
        for level in data["levels"]:
            key = "na" if level["id"] == "N/A" else level["id"]
            block = re.search(
                rf'id="{criterion}-{key}-description">(.*?)</ul>', page, re.S
            )[1]
            for condition in level["when"]:
                expected = condition.replace("**", "").replace("*", "").replace("`", "")
                assert expected in visible_text(block)
            assert block.count("<li>") == len(level["when"])
            assert not re.search(
                r"\bQ[1-6]\b|\b[KH]\b|\bN\b(?!/A)", visible_text(block)
            )
    assert "**" not in visible_text(page)
    css = (Path(__file__).parents[2] / "app/scoring/static/scoring.css").read_text()
    assert "-webkit-line-clamp" not in css


@pytest.mark.parametrize("prefixed", [False, True])
def test_symbol_matching_normalizes_both_ids_and_file_names_without_near_matches(
    tmp_path, prefixed
):
    stem = ("codenet-" if prefixed else "") + "p02257"
    correct = tmp_path / (stem + ".html")
    correct.write_text("<p>N is the number of values.</p>", encoding="utf-8")
    for near in (
        "p022570.html",
        "xp02257.html",
        "codenet-p02257-extra.html",
        "p02257.js",
    ):
        (tmp_path / near).write_text("N should not match", encoding="utf-8")
    nested = tmp_path / "codenet-p02258"
    nested.mkdir()
    nested_file = nested / "statement.html"
    nested_file.write_text("<p>n prices R and R_t.</p>", encoding="utf-8")
    before = {str(p): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    rows = check_symbols(SymbolCheckOptions(tmp_path))
    prime = next(r for r in rows if r["problem_id"] == "codenet-p02257")
    assert prime["files"] == [str(correct)] and prime["symbols"][0]["found"]
    assert prime["file_sha256"] == {
        str(correct): hashlib.sha256(correct.read_bytes()).hexdigest()
    }
    profit = next(r for r in rows if r["problem_id"] == "codenet-p02258")
    assert profit["files"] == [str(nested_file)] and all(
        s["found"] for s in profit["symbols"]
    )
    assert prime["source_directory"] == str(tmp_path.resolve())
    assert all(not r["verified"] for r in rows)
    assert before == {
        str(p): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()
    }


def prepare_rounds(web, role):
    ev = web.session.get(EvalSet, web.set_id)
    ev.role = role
    ev.randomSeed = 20261106
    original = web.session.get(Submission, web.identifiers[0])
    count = 20 if role == EvalSetRole.CAL0 else 40
    ids = list(web.identifiers)
    for i in range(count - len(ids)):
        sid = web.set_id + f"-round-{i:02d}"
        web.session.add(
            Submission(
                id=sid,
                learnerId=original.learnerId,
                problemId=original.problemId,
                source=SourcePlatform.DIRECT,
                sourceSubmissionId=sid,
                originalLanguage=original.originalLanguage,
                code="print(1)",
            )
        )
        ids.append(sid)
    web.session.flush()
    rounds = {sid: 1 if i < count // 2 else 2 for i, sid in enumerate(ids)}
    for sid in ids:
        member = web.session.get(EvalSetMember, (web.set_id, sid))
        if member is None:
            member = EvalSetMember(
                evalSetId=web.set_id,
                submissionId=sid,
                langGroup="PYTHON",
                statusGroup="AC",
                codeSizeTercile=1,
                errorPosition="T1",
            )
            web.session.add(member)
        member.round = rounds[sid] if role != EvalSetRole.CAL0 else None
    ev.manifest = {
        "sampler": "mixed-v2",
        **({"practiceRound": rounds} if role == EvalSetRole.CAL0 else {}),
    }
    web.session.commit()
    return rounds


@pytest.mark.parametrize("role", [EvalSetRole.CAL0, EvalSetRole.CALC, EvalSetRole.CALD])
def test_fixed_rounds_filter_shuffle_and_navigation_never_cross_round(web, role):
    rounds = prepare_rounds(web, role)
    assert member_rounds(web.session, web.set_id) == rounds
    for rater in ("hau", "khoi"):
        first = ordered_submission_ids(web.session, web.set_id, rater, 1)
        second = ordered_submission_ids(web.session, web.set_id, rater, 2)
        assert len(first) == len(second) == (10 if role == EvalSetRole.CAL0 else 20)
        assert all(rounds[sid] == 1 for sid in first) and all(
            rounds[sid] == 2 for sid in second
        )
        assert ordered_submission_ids(web.session, web.set_id, rater) == first + second
        assert ordered_submission_ids(web.session, web.set_id, rater, 1) == first
        assert (
            scoring_navigation(web.session, web.set_id, first[-1], rater).next_id
            is None
        )
    login(web)
    response = web.client.get(f"/score/{web.set_id}/?round=1")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert all(sid in body for sid, n in rounds.items() if n == 1)
    assert all(sid not in body for sid, n in rounds.items() if n == 2)
    sid = ordered_submission_ids(web.session, web.set_id, "hau", 1)[0]
    page = web.client.get(f"/score/{web.set_id}/{sid}?round=1").get_data(as_text=True)
    assert ("Vòng tập 1" if role == EvalSetRole.CAL0 else "Lượt 1") in page
    assert web.client.get(f"/score/{web.set_id}/{sid}?round=2").status_code == 404
    assert web.client.get(f"/score/{web.set_id}/?round=3").status_code == 400


@pytest.mark.parametrize("archived_id", ["CAL-0-v1", "GOLD-v1"])
def test_archived_sets_are_readonly_at_ui_and_service_without_deleting_members(
    web, archived_id
):
    web.session.add(
        EvalSet(
            id=archived_id,
            role=EvalSetRole.GOLD,
            randomSeed=1,
            scriptGitSha="test",
            manifest={},
        )
    )
    web.session.flush()
    web.session.add(
        EvalSetMember(
            evalSetId=archived_id,
            submissionId=web.identifiers[0],
            langGroup="PYTHON",
            statusGroup="AC",
            codeSizeTercile=1,
            errorPosition="T1",
        )
    )
    web.session.commit()
    for operation in (
        lambda: save_score(
            web.session, archived_id, web.identifiers[0], "hau", score_form()
        ),
        lambda: submit_set(web.session, archived_id, "hau"),
    ):
        with pytest.raises(ScoringRejected, match="lưu trữ"):
            operation()
    login(web)
    home = web.client.get("/score/").get_data(as_text=True)
    assert home.index("Đã lưu trữ") < home.index(archived_id)
    page = web.client.get(f"/score/{archived_id}/{web.identifiers[0]}").get_data(
        as_text=True
    )
    assert "fieldset disabled" in page and 'class="save-buttons"' not in page
    response = web.client.post(
        f"/score/{archived_id}/{web.identifiers[0]}",
        data={"csrf_token": token(web.client), "action": "save", **score_form()},
    )
    assert response.status_code == 400
    assert web.session.get(EvalSetMember, (archived_id, web.identifiers[0])) is not None
    assert list(
        web.session.scalars(
            select(EvalSetMember).where(EvalSetMember.evalSetId == archived_id)
        )
    )
