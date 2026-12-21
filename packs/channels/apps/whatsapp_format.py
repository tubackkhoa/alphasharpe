"""Markdown as WhatsApp shows it, split to its 4,096-character message limit.

WhatsApp has its own marks and no escaping: ``*bold*``, ``_italic_``,
``~strike~``, `` `code` ``, a fenced block for monospace, ``> `` quotes and
``- `` lists. It has no headings, tables or link markup, so a heading becomes
a bold line, a table aligned monospace text and a link its text and address.
The text is rendered first and split after, since a table can grow as it is
aligned.
"""

from __future__ import annotations

import re

from src.packs.channels.apps.telegram_format import split

__all__ = ["LIMIT", "split", "to_whatsapp"]

#: Characters one WhatsApp text message holds.
LIMIT = 4096

_FENCE = re.compile(r"^\s{0,3}(```|~~~)\s*([\w+#.-]*)\s*$")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_RULE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")

_CODE_SPAN = re.compile(r"`([^`\n]+)`")
_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")
_BOLD = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_ITALIC_STAR = re.compile(r"(?<![*\w])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![*\w])")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
#: Stands in for a bold mark while italics are rewritten, so ``**x**``
#: turned ``*x*`` is not then read as an italic.
_B = "\x01"


def to_whatsapp(text: str) -> str:
    """Markdown in WhatsApp's marks."""
    out: list[str] = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if _FENCE.match(line):
            body: list[str] = []
            i += 1
            while i < len(lines) and not _FENCE.match(lines[i]):
                body.append(lines[i])
                i += 1
            i += 1  # the closing fence, if any
            out.append("```\n" + "\n".join(body) + "\n```")
            continue
        if (
            _TABLE_ROW.match(line)
            and i + 1 < len(lines)
            and _TABLE_RULE.match(lines[i + 1])
        ):
            rows = [line]
            i += 2
            while i < len(lines) and _TABLE_ROW.match(lines[i]):
                rows.append(lines[i])
                i += 1
            out.append("```\n" + _table(rows) + "\n```")
            continue
        if quote := _QUOTE.match(line):
            out.append("> " + _inline(quote.group(1)))
        elif heading := _HEADING.match(line):
            out.append(f"*{_plain(heading.group(1))}*")
        elif _RULE.match(line):
            out.append("──────────")
        elif bullet := _BULLET.match(line):
            out.append(f"{bullet.group(1)}- {_inline(bullet.group(2))}")
        else:
            out.append(_inline(line))
        i += 1
    return "\n".join(out)


def _cells(row: str) -> list[str]:
    return [cell.strip() for cell in row.strip().strip("|").split("|")]


def _table(rows: list[str]) -> str:
    """A table as aligned monospace text, its marks taken out."""
    cells = [[_plain(c) for c in _cells(row)] for row in rows]
    width = max(len(r) for r in cells)
    cells = [r + [""] * (width - len(r)) for r in cells]
    sizes = [max(len(r[c]) for r in cells) for c in range(width)]
    lines = [
        " | ".join(r[c].ljust(sizes[c]) for c in range(width)).rstrip() for r in cells
    ]
    lines.insert(1, "-+-".join("-" * size for size in sizes))
    return "\n".join(lines)


def _link(match: re.Match[str]) -> str:
    label, url = match.group(1), match.group(2)
    return url if label.strip() == url else f"{label} ({url})"


def _plain(text: str) -> str:
    """Text with its marks taken out, for a heading or a table cell."""
    text = _LINK.sub(_link, text)
    text = _CODE_SPAN.sub(r"\1", text)
    for pattern in (_BOLD, _STRIKE):
        text = pattern.sub(lambda m: m.group(m.lastindex), text)
    return text


def _inline(text: str) -> str:
    """Inline marks in WhatsApp's spelling. Code spans are kept aside first,
    so nothing inside one is read as a mark."""
    spans: list[str] = []

    def keep(value: str) -> str:
        spans.append(value)
        return f"\x00{len(spans) - 1}\x00"

    text = _CODE_SPAN.sub(lambda m: keep(m.group(0)), text)
    text = _LINK.sub(lambda m: keep(_link(m)), text)
    text = _BOLD.sub(lambda m: f"{_B}{m.group(2)}{_B}", text)
    text = _ITALIC_STAR.sub(lambda m: f"_{m.group(1)}_", text)
    text = _STRIKE.sub(lambda m: f"~{m.group(1)}~", text)
    text = text.replace(_B, "*")
    return re.sub(r"\x00(\d+)\x00", lambda m: spans[int(m.group(1))], text)
