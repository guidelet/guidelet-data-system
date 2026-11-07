"""Read-only statement matching; no database or verification mutation."""
import hashlib
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from pydantic import Field

from app.scoring.rubric_schema import DataModel

LOOKUP_PATH = Path(__file__).resolve().parents[2] / "seeds/problem_symbols_v1.3.json"


class SymbolReference(DataModel):
    problem_id: str = Field(pattern=r"^codenet-p\d+$")
    title: str
    symbols: list[str]
    source_text: str
    source_reference: str
    verified: bool


def read_lookup(path=LOOKUP_PATH):
    rows = [SymbolReference.model_validate(row) for row in json.loads(path.read_text(encoding="utf-8"))]
    if len({row.problem_id for row in rows}) != len(rows):
        raise ValueError("Duplicate problem symbol reference")
    return rows


class StatementText(HTMLParser):
    BLOCK_TAGS = {"p", "div", "section", "h1", "h2", "h3", "h4", "li", "tr", "td", "th", "br", "pre"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.ignored_depth += 1
        if tag in self.BLOCK_TAGS or tag in {"script", "style"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.ignored_depth:
            self.ignored_depth -= 1
        if tag in self.BLOCK_TAGS or tag in {"script", "style"}:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.ignored_depth:
            self.parts.append(data)


def symbol_occurrences(body, symbol):
    """Whole notation tokens, excluding the English article a/A in prose.

    Math delimiters/punctuation and declarations ("integer a is ...") keep a
    variable meaningful; a followed by an ordinary word is an article. This
    conservative lexical check is evidence for human review, not verification.
    """
    pattern = re.compile(r"(?<!\w)" + re.escape(symbol) + r"(?!\w)")
    for match in pattern.finditer(body):
        if len(symbol) == 1 and symbol.lower() == "a":
            following = re.match(r"\s+([A-Za-z]{2,})\b", body[match.end():])
            declaration = re.search(r"\b(?:integer|integers|number|numbers|variable|variables|value|values)\s+$", body[:match.start()], re.I)
            if following and following[1].lower() not in {"and", "or", "mod"} and not declaration:
                continue
        yield match


@dataclass(frozen=True)
class SymbolCheckOptions:
    statements_dir: Path
    lookup_path: Path = LOOKUP_PATH
    context_chars: int = 100


def check_symbols(options):
    root = options.statements_dir.resolve(strict=True)
    if not root.is_dir() or options.context_chars < 0:
        raise ValueError("Expected a statements directory and nonnegative context size")
    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in {".html", ".htm", ".txt", ".md"})
    report = []
    for row in read_lookup(options.lookup_path):
        source_id = row.problem_id.removeprefix("codenet-")
        matches = [p for p in files if p.stem.removeprefix("codenet-") == source_id or source_id in {part.removeprefix("codenet-") for part in p.relative_to(root).parts[:-1]}]
        statements = []
        hashes = {}
        for path in matches:
            # Do not follow a symlink out of the explicitly requested raw directory.
            path.resolve(strict=True).relative_to(root)
            raw_bytes = path.read_bytes()
            hashes[str(path)] = hashlib.sha256(raw_bytes).hexdigest()
            raw = raw_bytes.decode("utf-8")
            parser = StatementText()
            parser.feed(raw)
            statements.append((str(path), " ".join("".join(parser.parts).split())))
        symbols = []
        for symbol in row.symbols:
            excerpts = []
            for path, body in statements:
                for match in symbol_occurrences(body, symbol):
                    excerpts.append({"path": path, "excerpt": body[max(0, match.start()-options.context_chars):match.end()+options.context_chars]})
            symbols.append({"symbol": symbol, "found": bool(excerpts), "excerpts": excerpts})
        report.append({"problem_id": row.problem_id, "verified": row.verified, "source_directory": str(root), "files": [str(p) for p in matches], "file_sha256": hashes, "symbols": symbols, "status": "no_symbols_declared" if not row.symbols else "checked" if matches else "statement_not_found"})
    return report
