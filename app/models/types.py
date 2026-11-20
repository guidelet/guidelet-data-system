import enum

from sqlalchemy import CheckConstraint, Numeric, SmallInteger, Text
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.orm import mapped_column


class Level(enum.Enum):
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"
    L4 = "L4"
    L5 = "L5"


class DataTier(enum.Enum):
    BULK = "BULK"
    CURATED = "CURATED"
    REFERENCE = "REFERENCE"


class SourcePlatform(enum.Enum):
    USACO = "USACO"
    CODENET = "CODENET"
    CODEFORCES = "CODEFORCES"
    EXERCISM = "EXERCISM"
    DIRECT = "DIRECT"


class License(enum.Enum):
    MIT = "MIT"
    UNSTATED = "UNSTATED"
    CODEFORCES_TOS = "CODEFORCES_TOS"
    CODENET = "CODENET"
    OPENR1_ODC_BY = "OPENR1_ODC_BY"


class TestCoverage(enum.Enum):
    NONE = "NONE"
    MAIN_ONLY = "MAIN_ONLY"
    MAIN_EDGE = "MAIN_EDGE"
    FULL = "FULL"


class ComplexityKind(enum.Enum):
    POLYLOG = "POLYLOG"
    EXPONENTIAL = "EXPONENTIAL"
    MULTIVARIATE = "MULTIVARIATE"
    UNKNOWN = "UNKNOWN"


class Language(enum.Enum):
    C = "C"
    CPP = "CPP"
    JAVA = "JAVA"
    PYTHON = "PYTHON"


class Verdict(enum.Enum):
    AC = "AC"
    WA = "WA"
    RTE = "RTE"
    OLE = "OLE"
    TLE = "TLE"
    MLE = "MLE"
    ILE = "ILE"
    IE = "IE"
    SKIPPED = "SKIPPED"
    CE = "CE"


class ScorerType(enum.Enum):
    SYSTEM = "SYSTEM"
    HUMAN = "HUMAN"


class NaReason(enum.Enum):
    NOT_APPLICABLE_BY_RUBRIC = "NOT_APPLICABLE_BY_RUBRIC"
    NO_TEST_DATA = "NO_TEST_DATA"
    DOES_NOT_COMPILE = "DOES_NOT_COMPILE"


class EvalSetRole(enum.Enum):
    GOLD = "GOLD"
    CAL0 = "CAL0"
    CALA = "CALA"
    CALB = "CALB"
    CALC = "CALC"
    CALD = "CALD"
    CALIBRATION = "CALIBRATION"


class TestKind(enum.Enum):
    MAIN = "MAIN"
    EDGE = "EDGE"
    PERF = "PERF"


class TestOrigin(enum.Enum):
    IMPORTED = "IMPORTED"
    AUTHORED = "AUTHORED"
    GENERATED = "GENERATED"


class OracleType(enum.Enum):
    CONSENSUS = "CONSENSUS"
    LLM = "LLM"
    NONE = "NONE"
    IMPORTED = "IMPORTED"


class Retention(enum.Enum):
    ACTIVE = "ACTIVE"
    RETIRED = "RETIRED"


class VerificationStatus(enum.Enum):
    UNVERIFIED = "UNVERIFIED"
    VERIFIED = "VERIFIED"


class FidelityCheck(enum.Enum):
    PASSED = "PASSED"
    INCOMPLETE = "INCOMPLETE"
    FLAGGED = "FLAGGED"


def complexity_columns(axis: str, *, raw_nullable: bool = True) -> dict:
    return {
        f"{axis}Raw": mapped_column(Text, nullable=raw_nullable),
        f"{axis}PolyExp": mapped_column(Numeric(6, 3), nullable=True),
        f"{axis}LogExp": mapped_column(SmallInteger, nullable=True),
        f"{axis}Kind": mapped_column(
            SQLEnum(ComplexityKind, name="complexity_kind_enum", native_enum=True),
            nullable=True,
        ),
    }


def complexity_checks(
    table_name: str, axis: str
) -> tuple[CheckConstraint, CheckConstraint]:
    return (
        CheckConstraint(
            f'("{axis}Kind" IS NULL) = ("{axis}Raw" IS NULL)', name=f"{axis}_kind_raw"
        ),
        CheckConstraint(
            f'"{axis}Kind" IS DISTINCT FROM \'POLYLOG\' OR ("{axis}PolyExp" IS NOT NULL AND "{axis}LogExp" IS NOT NULL)',
            name=f"{axis}_polylog",
        ),
    )