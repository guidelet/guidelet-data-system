"""Shared CSV contract and calibration settings."""

from dataclasses import dataclass

COLUMNS = (
    "recordId",
    "sourceSubmissionId",
    "problemId",
    "language",
    "evalSet",
    "phase",
    "measurementNumber",
    "raterId",
    "raterExperience",
    "rubricVersion",
    "B1_level",
    "B1_naReason",
    "B2_level",
    "B3_level",
    "B4_naReason",
    "B1_evidence",
    "B2_evidence",
    "B3_evidence",
    "rationale",
    "freeNotes",
    "questionsAsked",
    "uncoveredNotes",
    "correctionOf",
    "scoredAt",
)


CRITERIA = ("B1", "B2", "B3")


NA_REASON = "NOT_APPLICABLE_BY_RUBRIC"


LEVELS = {"1", "2", "3", "4"}


BOOTSTRAP_ITERATIONS = 1000


THRESHOLD = 0.70


@dataclass(frozen=True)
class CalibrationOptions:
    rater_a: str
    rater_b: str
    phase: str
    out: str
    exclude: str = ""
    seed: int = 20261013
