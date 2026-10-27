import csv
import io

import pytest
import test_scoring_web

from app.models.eval import EvalSet
from app.models.types import EvalSetRole
from app.scoring.service import save_score

web = test_scoring_web.web


@pytest.mark.parametrize(
    ("role", "phase", "measurement"),
    [
        (EvalSetRole.CAL0, "SMOKE", ""),
        (EvalSetRole.CALA, "CAL-A", "1"),
        (EvalSetRole.CALB, "CAL-B", "2"),
        (EvalSetRole.CALC, "CAL-C", "3"),
        (EvalSetRole.GOLD, "GOLD", ""),
    ],
)
def test_csv_phase_and_nullable_measurement(web, role, phase, measurement):
    eval_set = web.session.get(EvalSet, web.set_id)
    eval_set.role = role
    if role == EvalSetRole.GOLD:
        eval_set.parentSetId = None
    web.session.flush()

    save_score(
        web.session,
        web.set_id,
        web.identifiers[0],
        "hau",
        test_scoring_web.score_form(),
    )
    web.session.commit()
    test_scoring_web.login(web)
    response = web.client.get(
        f"/score/{web.set_id}/export/hau.csv"
    )
    assert response.status_code == 200
    rows = list(csv.DictReader(
        io.StringIO(response.data.decode("utf-8-sig"), newline="")
    ))
    assert len(rows) == 1
    assert rows[0]["phase"] == phase
    assert rows[0]["measurementNumber"] == measurement