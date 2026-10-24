"""HTTP test helpers shared by the scoring test modules."""

def token(client):
    with client.session_transaction() as state:
        return state["scoring_csrf"]


def login(web, name="hau", password=None):
    web.client.get("/score/login")
    return web.client.post("/score/login", data={
        "username": name,
        "password": password or f"test-{name}",
        "csrf_token": token(web.client),
    })


def score_path(web, index=0):
    return f"/score/{web.set_id}/{web.identifiers[index]}"


def open_rubric(web, index=0, notes="Initial private notes"):
    return web.client.post(score_path(web, index), data={
        "action": "open",
        "freeNotes": notes,
        "csrf_token": token(web.client),
    })


def score_form(**changes):
    return {
        "B1_level": "3",
        "B2_level": "3",
        "B3_level": "3",
        "freeNotes": "Initial private notes",
        "raterExperience": "5 years",
        **changes,
    }

