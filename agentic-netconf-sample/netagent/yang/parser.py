"""Generic YANG statement parser (RFC 7950, Section 6).

Turns YANG source text into a tree of :class:`Statement` objects. The parser
is generic: it does not know about specific keywords, it only implements the
lexical rules (comments, quoting, string concatenation with ``+``, and the
whitespace rules for double-quoted strings from RFC 7950, Section 6.1.3).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, List, Optional, Tuple


class YangSyntaxError(ValueError):
    """Raised for lexical or grammatical errors in YANG source text."""

    def __init__(self, message: str, line: int):
        super().__init__(f"line {line}: {message}")
        self.line = line


@dataclass
class Statement:
    keyword: str
    arg: Optional[str]
    line: int
    substmts: List["Statement"] = field(default_factory=list)

    def find(self, keyword: str) -> Optional["Statement"]:
        """Return the first substatement with *keyword*, or None."""
        for s in self.substmts:
            if s.keyword == keyword:
                return s
        return None

    def find_all(self, keyword: str) -> List["Statement"]:
        return [s for s in self.substmts if s.keyword == keyword]

    def arg_of(self, keyword: str, default: Optional[str] = None) -> Optional[str]:
        s = self.find(keyword)
        return s.arg if s is not None else default


# Token kinds
_QSTR = "qstr"   # quoted string (already unescaped)
_WORD = "word"   # unquoted string / identifier
_SEMI = ";"
_LBRACE = "{"
_RBRACE = "}"

Token = Tuple[str, str, int]  # (kind, value, line)

_ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}


def _column_width(text: str) -> int:
    """Width of *text* in columns, counting a tab as 8 columns (RFC 7950)."""
    col = 0
    for ch in text:
        col = col + 8 - (col % 8) if ch == "\t" else col + 1
    return col


def _strip_indent(line: str, quote_col: int) -> str:
    """Strip leading whitespace up to and including column *quote_col*."""
    col = 0
    i = 0
    while i < len(line) and line[i] in " \t" and col <= quote_col:
        col = col + 8 - (col % 8) if line[i] == "\t" else col + 1
        i += 1
    return line[i:]


def _tokenize(text: str) -> Iterator[Token]:
    i = 0
    n = len(text)
    line = 1
    line_start = 0
    while i < n:
        ch = text[i]
        if ch == "\n":
            line += 1
            i += 1
            line_start = i
            continue
        if ch in " \t\r":
            i += 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                raise YangSyntaxError("unterminated block comment", line)
            line += text.count("\n", i, j)
            if text.count("\n", i, j):
                line_start = text.rfind("\n", i, j) + 1
            i = j + 2
            continue
        if ch in ";{}":
            yield (ch, ch, line)
            i += 1
            continue
        if ch == "'":
            j = text.find("'", i + 1)
            if j < 0:
                raise YangSyntaxError("unterminated single-quoted string", line)
            value = text[i + 1 : j]
            yield (_QSTR, value, line)
            line += value.count("\n")
            if "\n" in value:
                line_start = text.rfind("\n", i, j) + 1
            i = j + 1
            continue
        if ch == '"':
            start_line = line
            quote_col = _column_width(text[line_start:i])
            j = i + 1
            buf: List[str] = []
            while True:
                if j >= n:
                    raise YangSyntaxError("unterminated double-quoted string", start_line)
                c = text[j]
                if c == "\\":
                    if j + 1 >= n or text[j + 1] not in _ESCAPES:
                        raise YangSyntaxError("illegal escape sequence in string", line)
                    buf.append(_ESCAPES[text[j + 1]])
                    j += 2
                    continue
                if c == '"':
                    break
                if c == "\n":
                    line += 1
                    line_start = j + 1
                buf.append(c)
                j += 1
            raw = "".join(buf)
            parts = raw.split("\n")
            if len(parts) > 1:
                # Trailing whitespace before a line break is stripped.
                parts = [p.rstrip(" \t") for p in parts[:-1]] + [parts[-1]]
                # Indentation is stripped up to the column of the opening quote.
                parts = [parts[0]] + [_strip_indent(p, quote_col) for p in parts[1:]]
            yield (_QSTR, "\n".join(parts), start_line)
            i = j + 1
            continue
        # Unquoted string / identifier.
        j = i
        while j < n and text[j] not in " \t\r\n;{}\"'":
            if text.startswith("//", j) or text.startswith("/*", j):
                break
            j += 1
        yield (_WORD, text[i:j], line)
        i = j


def parse_yang(text: str) -> Statement:
    """Parse YANG source *text* and return the single top-level statement."""
    tokens = list(_tokenize(text))
    pos = 0

    def peek() -> Optional[Token]:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> Token:
        nonlocal pos
        if pos >= len(tokens):
            last_line = tokens[-1][2] if tokens else 1
            raise YangSyntaxError("unexpected end of input", last_line)
        tok = tokens[pos]
        pos += 1
        return tok

    def parse_argument() -> Optional[str]:
        tok = peek()
        if tok is None or tok[0] in (_SEMI, _LBRACE, _RBRACE):
            return None
        kind, value, _ = take()
        if kind == _WORD:
            return value
        parts = [value]
        # Quoted strings may be concatenated with '+'.
        while True:
            nxt = peek()
            if nxt is not None and nxt[0] == _WORD and nxt[1] == "+":
                take()
                kind2, value2, line2 = take()
                if kind2 != _QSTR:
                    raise YangSyntaxError("'+' must be followed by a quoted string", line2)
                parts.append(value2)
            else:
                break
        return "".join(parts)

    def parse_statement() -> Statement:
        kind, keyword, line = take()
        if kind != _WORD:
            raise YangSyntaxError(f"expected a keyword, got {keyword!r}", line)
        arg = parse_argument()
        stmt = Statement(keyword, arg, line)
        kind, value, line2 = take()
        if kind == _SEMI:
            return stmt
        if kind != _LBRACE:
            raise YangSyntaxError(f"expected ';' or '{{' after {keyword!r}", line2)
        while True:
            tok = peek()
            if tok is None:
                raise YangSyntaxError(f"missing '}}' for {keyword!r}", line)
            if tok[0] == _RBRACE:
                take()
                return stmt
            stmt.substmts.append(parse_statement())

    if not tokens:
        raise YangSyntaxError("empty input", 1)
    root = parse_statement()
    if pos != len(tokens):
        raise YangSyntaxError("trailing content after top-level statement", tokens[pos][2])
    return root

