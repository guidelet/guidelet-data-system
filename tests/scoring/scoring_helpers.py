"""HTTP test helpers shared by the scoring test modules."""
import json


def checklist_answers():
    return {"B1": {"code_lines": 0, "repeat_count": 0, "repeat_lines": "", "mergeable": False, "merge_reason": "", "mixed": False, "units": 1, "reused": False, "inconsistent": False, "blank_changes": False},
            "B2": {"names_reviewed": True, "statement_reviewed": True, "hard_expression": False, "expression_lines": "", "names": []},
            "B3": {"dead_sites": 0, "consistent": False, "comments_appropriate": False, "items": {f"M{i}": {"present": False, "lines": ""} for i in range(1, 12)}}}

def token(client):
    with client.session_transaction() as state:
        return state["scoring_csrf"]


def compact_answers():
    from app.scoring.compact import GROUPS
    answers = checklist_answers()
    answers["B1"].pop("blank_changes")
    answers["B3"] = {"items": answers["B3"]["items"], "reviewed_groups": [g[0] for g in GROUPS]}
    return answers


def login(web, name="hau", password=None):
    web.client.get("/score/login")
    return web.client.post("/score/login", data={
        "username": name,
        "password": password or f"test-{name}",
        "csrf_token": token(web.client),
    })


def score_path(web, index=0):
    return f"/score/{web.set_id}/{web.identifiers[index]}"


def score_form(**changes):
    return {
        "B1_level": "3",
        "B2_level": "3",
        "B3_level": "3",
        "freeNotes": "Initial private notes",
        "raterExperience": "5 years",
        "checklist": json.dumps(compact_answers()),
        "B1_override_reason": "Fixture: người chấm chọn mức này sau khi rà code",
        "B2_override_reason": "Fixture: người chấm chọn mức này sau khi rà code",
        "B3_override_reason": "Fixture: người chấm chọn mức này sau khi rà code",
        **changes,
    }



def historical_score(monkeypatch, session, eval_set, submission, rater, form):
    """Build an original v1.3 draft to preserve its pre-compact assertions."""
    from importlib import import_module
    service = import_module("app.scoring.service")
    with monkeypatch.context() as patch:
        patch.setattr(service, "uses_compact", lambda current: False)
        return service.save_score(session, eval_set, submission, rater,
                                  {**form, "checklist": json.dumps(checklist_answers())})
