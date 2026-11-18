"""Pure doubled-LF inspection and one-pass preview; no persistence or ingest hooks."""
from dataclasses import dataclass

RULE = "doubled-lf-v1"


def lf_lines(code: str) -> list[str]:
    """Split LF only, excluding the empty sentinel after a final LF."""
    if not code:
        return []
    lines = code.split("\n")
    if code.endswith("\n"):
        lines.pop()
    return lines


@dataclass(frozen=True)
class Inspection:
    line_count: int
    even_count: int
    blank_even_count: int
    has_cr: bool

    @property
    def repairable(self) -> bool:
        return self.even_count >= 10 and self.blank_even_count == self.even_count and not self.has_cr

    @property
    def suspicious(self) -> bool:
        return self.even_count >= 10 and 5 * self.blank_even_count >= 4 * self.even_count

    @property
    def selection_excluded(self) -> bool:
        return self.suspicious and self.blank_even_count < self.even_count

    @property
    def group(self) -> str:
        if self.repairable:
            return "repairable"
        return "unrepairable" if self.suspicious else "unaffected"


def inspect_doubled_lf(code: str) -> Inspection:
    lines = lf_lines(code)
    even = lines[1::2]
    return Inspection(len(lines), len(even), sum(not line.strip() for line in even), "\r" in code)


def preview_doubled_lf(code: str) -> str:
    """Apply exactly one approved-rule pass, retaining the original final-LF flag.

    This preview has no journal: callers must not treat repeated previews as an
    idempotent persisted operation. A result can itself match the input rule.
    """
    if not inspect_doubled_lf(code).repairable:
        return code
    return "\n".join(lf_lines(code)[::2]) + ("\n" if code.endswith("\n") else "")
