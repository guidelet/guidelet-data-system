"""The added CAL-D role works in the existing scoring and export flow."""

import csv
import io

from scoring_helpers import login, score_form

from app.models.eval import EvalSet
from app.models.types import EvalSetRole
from app.scoring.service import save_score


def test_cald_scoring_and_csv_measurement_four(web):
    item = web.session.get(EvalSet, web.set_id)
    item.role = EvalSetRole.CALD
    item.manifest = {"sampler": "mixed-v2"}
    web.session.flush()
    record = save_score(
        web.session, web.set_id, web.identifiers[0], "hau", score_form()
    )
    assert record.phase == "CAL-D" and record.measurementNumber == 4
    web.session.commit()
    login(web)
    response = web.client.get(f"/score/{web.set_id}/export/hau.csv")
    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(response.data.decode("utf-8-sig"))))
    assert rows[0]["phase"] == "CAL-D" and rows[0]["measurementNumber"] == "4"
