"""Markdown as Telegram shows it: split to its message limit, then each part
written in the HTML subset the Bot API takes (``parse_mode=HTML``).

Telegram counts a message's limit in the characters it shows, after the
tags are parsed, so a part cut from the markdown at the limit always fits:
the markup only ever takes characters away. A part Telegram still refuses
is sent again as its markdown, as written.
"""

from __future__ import annotations

import html
import re

#: Characters one Telegram message shows.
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
_ITALIC_UNDERSCORE = re.compile(r"(?<![_\w])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![_\w])")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")


# -- splitting ---------------------------------------------------------------


def split(text: str, limit: int = LIMIT) -> list[str]:
    """``text`` in parts of at most ``limit`` characters, cut at a blank line
    where one falls late enough, else at a line, else at a space. A code
    block cut in two is closed in the first part and opened again in the
    next, so each part reads on its own."""
    text = text.strip("\n")
    parts: list[str] = []
    while text:
        if len(text) <= limit:
            parts.append(text)
            break
        # Room for a fence closed at the end of this part.
        cut = _cut_at(text, limit - 4)
        head, rest = text[:cut].rstrip(), text[cut:].lstrip("\n")
        fence = _open_fence(head)
        if fence is not None:
            head += "\n" + fence[:3]
            rest = f"{fence}\n{rest}"
        if head.strip():
            parts.append(head)
        text = rest
    return parts


def _cut_at(text: str, room: int) -> int:
    window = text[:room]
    for mark in ("\n\n", "\n", " "):
        at = window.rfind(mark)
        if at > room // 2:
            return at + len(mark)
    return room


def _open_fence(text: str) -> str | None:
    """The opening line of a code block ``text`` leaves open, or None."""
    opened: str | None = None
    for line in text.split("\n"):
        match = _FENCE.match(line)
        if match is None:
            continue
        if opened is None:
            opened = line.strip()
        else:
            opened = None
    return opened


# -- rendering ---------------------------------------------------------------


def to_html(text: str) -> str:
    """One part's markdown as Telegram HTML."""
    out: list[str] = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = _FENCE.match(line)
        if fence:
            body: list[str] = []
            i += 1
            while i < len(lines) and not _FENCE.match(lines[i]):
                body.append(lines[i])
                i += 1
            i += 1  # the closing fence, if any
            code = html.escape("\n".join(body), quote=False)
            lang = fence.group(2)
            if lang:
                out.append(
                    f'<pre><code class="language-{html.escape(lang)}">{code}</code></pre>'
                )
            else:
                out.append(f"<pre>{code}</pre>")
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
            out.append(f"<pre>{html.escape(_table(rows), quote=False)}</pre>")
            continue
        if _QUOTE.match(line):
            quoted: list[str] = []
            while i < len(lines) and (match := _QUOTE.match(lines[i])):
                quoted.append(_inline(match.group(1)))
                i += 1
            out.append("<blockquote>" + "\n".join(quoted) + "</blockquote>")
            continue
        out.append(_line(line))
        i += 1
    return "\n".join(out)


def _line(line: str) -> str:
    if heading := _HEADING.match(line):
        return f"<b>{_inline(heading.group(1))}</b>"
    if _RULE.match(line):
        return "──────────"
    if bullet := _BULLET.match(line):
        return f"{bullet.group(1)}• {_inline(bullet.group(2))}"
    return _inline(line)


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


def _plain(text: str) -> str:
    text = _LINK.sub(r"\1", text)
    text = _CODE_SPAN.sub(r"\1", text)
    for pattern in (_BOLD, _STRIKE):
        text = pattern.sub(lambda m: m.group(m.lastindex), text)
    return text


def _inline(text: str) -> str:
    """Inline marks as tags, everything else escaped. Code spans are kept
    aside first, so nothing inside one is read as a mark."""
    spans: list[str] = []

    def keep(match: re.Match[str]) -> str:
        spans.append(f"<code>{html.escape(match.group(1), quote=False)}</code>")
        return f"\x00{len(spans) - 1}\x00"

    text = _CODE_SPAN.sub(keep, text)
    text = html.escape(text, quote=False)

    def link(match: re.Match[str]) -> str:
        url = match.group(2).replace('"', "%22")
        if not re.match(r"^(https?|tg|mailto):", url, re.IGNORECASE):
            return match.group(0)
        spans.append(f'<a href="{url}">{match.group(1)}</a>')
        return f"\x00{len(spans) - 1}\x00"

    text = _LINK.sub(link, text)
    text = _BOLD.sub(lambda m: f"<b>{m.group(2)}</b>", text)
    text = _STRIKE.sub(lambda m: f"<s>{m.group(1)}</s>", text)
    text = _ITALIC_STAR.sub(lambda m: f"<i>{m.group(1)}</i>", text)
    text = _ITALIC_UNDERSCORE.sub(lambda m: f"<i>{m.group(1)}</i>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: spans[int(m.group(1))], text)
