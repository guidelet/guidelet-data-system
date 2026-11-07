"""View-only archive policy and fixed member rounds, without data migrations."""

ARCHIVED_SET_IDS = frozenset({"CAL-0-v1", "GOLD-v1"})


def is_archived(eval_set_id):
    return eval_set_id in ARCHIVED_SET_IDS


def round_label(eval_set):
    return (
        "Vòng tập"
        if getattr(eval_set.role, "value", eval_set.role) == "CAL0"
        else "Lượt"
    )
