"""Fill in the web app's Vietnamese copy with DeepSeek Flash.

    uv run python scripts/translate_vi.py [--only <path part>]

For every catalog folder under web/ (src, packs, examples) it reads
en-US.json and vi-VN.json, translates only the keys vi-VN.json lacks, and
writes vi-VN.json back in en-US.json's key order, keeping every translation
already there. Run it after adding English copy: web/src/locales/__tests__/
keys.test.ts fails while a vi-VN.json misses a key. Each translation is checked
to keep every {{variable}}, $t(...) reference, <tag> and line break; one that
does not is retried alone, and is left in English if it still fails, which the
run lists. Needs DEEPSEEK_API_KEY in .env. Review the result like any copy.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parents[1]
WEB = REPO / "web"
URL = "https://api.deepseek.com/anthropic/v1/messages"
MODEL = "deepseek-flash"
BATCH = 90
CONCURRENCY = 6


def api_key() -> str:
    for line in (REPO / ".env").read_text().splitlines():
        if line.startswith("DEEPSEEK_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"')
    raise SystemExit("no DEEPSEEK_API_KEY in .env")


SYSTEM = """You translate the user interface of AlphaSharpe, an AI investment research web app, from English to Vietnamese (vi-VN).

You get a JSON object of id -> English UI string. Reply with ONLY a JSON object with the same ids, each mapped to its Vietnamese translation. No commentary, no code fences.

Rules:
- Natural, concise Vietnamese as used in modern software and finance apps; buttons and labels short; sentence case; keep the tone of the source.
- Copy exactly, untranslated: every {{placeholder}} (e.g. {{count}}, {{brand}}, {{name}}), every $t(...) reference, every HTML-like tag such as <1>, </1>, <0/>, <strong>, <code>, markdown syntax (**, `, [text](url)), URLs, file paths, code, keyboard keys (Ctrl, Shift, Enter, Esc, ⌘), environment variable names, CLI commands (la ...), and ellipses.
- Keep line breaks (\\n) where they are.
- Keep these names as they are: AlphaSharpe, LangAlpha, Home, Drive, Desk, Chief of Staff, Claude, Claude Code, MCP, API, SSH, Telegram, WhatsApp, Slack, Discord, Docker, Daytona, E2B, GitHub, Google, TradingView, FMP, SEC, ticker symbols, model and provider names, and product names.
- Glossary: workspace = không gian làm việc; thread / conversation = cuộc trò chuyện; message = tin nhắn; agent = agent; subagent = agent phụ; skill = kỹ năng; automation = tự động hóa; computer = máy tính; sandbox = sandbox; plugin = plugin; connector = trình kết nối; memo = ghi chú; memory = bộ nhớ; turn = lượt; ticker = mã; watchlist = danh sách theo dõi; portfolio = danh mục đầu tư; earnings = báo cáo lợi nhuận; filing = hồ sơ; briefing = bản tin; settings = cài đặt; sign in = đăng nhập; sign out = đăng xuất; plan = gói; vault = kho bí mật; secret = bí mật; approval = phê duyệt; file panel = bảng tệp; share = chia sẻ; organization = tổ chức; team = nhóm; invitation = lời mời.
- A string that is only a symbol, number, code or name: return it unchanged.
- Plural variants (ids ending in _one / _other / _zero etc.) are separate strings: translate each; Vietnamese has no plural inflection.
"""

TOKEN = re.compile(
    r"\{\{[^}]+\}\}|\$t\([^)]*\)|</?\d+/?>|</?[a-zA-Z][a-zA-Z0-9]*[^<>]*?/?>"
)


def tokens(s: str) -> list[str]:
    return sorted(TOKEN.findall(s))


def ok(src: str, out: object) -> bool:
    if not isinstance(out, str) or not out.strip():
        return False
    if tokens(src) != tokens(out):
        return False
    return src.count("\n") == out.count("\n")


def needs_translation(s: str) -> bool:
    bare = TOKEN.sub("", s)
    return bool(re.search(r"[A-Za-z]{2,}", bare))


def flatten(obj, prefix=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from flatten(v, prefix + (k,))
    else:
        yield prefix, obj


def merge(en, vi, done: dict[str, str]):
    """en's shape and order, each string from vi where vi has it, else from
    this run's translations, else the English."""
    if isinstance(en, dict):
        vi = vi if isinstance(vi, dict) else {}
        return {k: merge(v, vi.get(k), done) for k, v in en.items()}
    if isinstance(en, str):
        return vi if isinstance(vi, str) and vi else done.get(en, en)
    return en


def missing(en, vi):
    """The English strings at the keys vi lacks."""
    if isinstance(en, dict):
        vi = vi if isinstance(vi, dict) else {}
        for k, v in en.items():
            yield from missing(v, vi.get(k))
    elif isinstance(en, str) and not (isinstance(vi, str) and vi):
        yield en


async def ask(client: httpx.AsyncClient, key: str, batch: dict[str, str]) -> dict:
    body = {
        "model": MODEL,
        "max_tokens": 32000,
        "thinking": {"type": "disabled"},
        "system": SYSTEM,
        "messages": [
            {"role": "user", "content": json.dumps(batch, ensure_ascii=False)}
        ],
    }
    for attempt in range(4):
        try:
            r = await client.post(
                URL,
                json=body,
                headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                timeout=300,
            )
            if r.status_code in (429, 500, 502, 503, 529):
                await asyncio.sleep(5 * (attempt + 1))
                continue
            r.raise_for_status()
            text = "".join(
                b.get("text", "")
                for b in r.json()["content"]
                if b.get("type") == "text"
            ).strip()
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
            return json.loads(text)
        except (httpx.HTTPError, json.JSONDecodeError, KeyError) as e:
            if attempt == 3:
                print(f"  batch failed: {type(e).__name__}", file=sys.stderr)
                return {}
            await asyncio.sleep(3 * (attempt + 1))
    return {}


async def main() -> None:
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    files = sorted(
        p
        for root in ("src", "packs", "examples")
        for p in (WEB / root).rglob("en-US.json")
        if "__tests__" not in p.parts and "node_modules" not in p.parts
    )
    if only:
        files = [f for f in files if only in str(f)]
    read = lambda p: json.loads(p.read_text()) if p.exists() else {}  # noqa: E731
    todo: list[str] = []
    for f in files:
        for s in missing(read(f), read(f.parent / "vi-VN.json")):
            if needs_translation(s) and s not in todo:
                todo.append(s)
    print(f"{len(files)} catalogs, {len(todo)} strings to translate", flush=True)

    done: dict[str, str] = {}
    still: list[str] = []
    if todo:
        key = api_key()
        sem = asyncio.Semaphore(CONCURRENCY)
        failed: list[str] = []
        async with httpx.AsyncClient() as client:

            async def run(ids: dict[str, str]) -> list[str]:
                async with sem:
                    got = await ask(client, key, ids)
                bad = []
                for i, s in ids.items():
                    if ok(s, got.get(i)):
                        done[s] = got[i]
                    else:
                        bad.append(s)
                return bad

            chunks = [todo[i : i + BATCH] for i in range(0, len(todo), BATCH)]
            for bad in await asyncio.gather(
                *(run({f"s{i}": s for i, s in enumerate(c)}) for c in chunks)
            ):
                failed.extend(bad)
            # One at a time: a batch fails whole when its reply is not JSON.
            for bad in await asyncio.gather(*(run({"s0": s}) for s in failed)):
                still.extend(bad)

    written = 0
    for f in files:
        target = f.parent / "vi-VN.json"
        before = read(target)
        out = merge(read(f), before, done)
        if out != before or not target.exists():
            target.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
            written += 1
    print(f"updated {written} vi-VN.json; {len(still)} strings left in English")
    for s in still:
        print("  EN:", s[:140].replace("\n", "\\n"))


if __name__ == "__main__":
    asyncio.run(main())
