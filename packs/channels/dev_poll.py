"""Development only: feed a local backend the deployment bot's Telegram
updates without a public webhook.

Telegram can post to a webhook only at a public HTTPS address. On a machine
with none, this long-polls ``getUpdates`` and posts each update to the local
webhook route with ``TELEGRAM_WEBHOOK_SECRET``, as Telegram would. It refuses
to run while the bot has a webhook set (Telegram allows one or the other),
and never prints the token.

    uv run python packs/channels/dev_poll.py [--backend http://127.0.0.1:8000] \
        [--link-for <user_id>]

``--link-for`` first prints a one-time link that links the Telegram account
which opens it to that user (asked of the backend with the service token).
Reads ``TELEGRAM_BOT_TOKEN``, ``TELEGRAM_WEBHOOK_SECRET`` and
``INTERNAL_SERVICE_TOKEN`` from the environment, else from ``.env``.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import httpx

_ROOT = Path(__file__).resolve().parents[2]


def _setting(name: str) -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    env = _ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            key, _, raw = line.partition("=")
            if key.strip() == name:
                return raw.strip().strip('"').strip("'")
    return ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--backend", default="http://127.0.0.1:8000")
    parser.add_argument("--link-for", metavar="USER_ID")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    token, secret = _setting("TELEGRAM_BOT_TOKEN"), _setting("TELEGRAM_WEBHOOK_SECRET")
    if not token or not secret:
        print(
            "Set TELEGRAM_BOT_TOKEN and TELEGRAM_WEBHOOK_SECRET first.", file=sys.stderr
        )
        return 2
    api = f"https://api.telegram.org/bot{token}"
    with httpx.Client(timeout=httpx.Timeout(70.0, connect=10.0)) as client:
        hook = client.get(f"{api}/getWebhookInfo").json().get("result") or {}
        if hook.get("url"):
            print(
                "The bot has a webhook set; Telegram serves no getUpdates then. Stopping.",
                file=sys.stderr,
            )
            return 1
        me = client.get(f"{api}/getMe").json().get("result") or {}
        print(f"Polling @{me.get('username')} into {args.backend}")
        if args.link_for:
            answer = client.post(
                f"{args.backend}/api/v1/channels/apps/telegram/link",
                headers={
                    "X-Service-Token": _setting("INTERNAL_SERVICE_TOKEN"),
                    "X-User-Id": args.link_for,
                },
            )
            answer.raise_for_status()
            print(f"Open this link and press Start: {answer.json()['url']}")
        offset = None
        while True:
            try:
                params = {"timeout": 50, "allowed_updates": '["message"]'}
                if offset is not None:
                    params["offset"] = offset
                updates = (
                    client.get(f"{api}/getUpdates", params=params).json().get("result")
                    or []
                )
            except httpx.HTTPError as e:
                print(
                    f"getUpdates failed ({type(e).__name__}); retrying", file=sys.stderr
                )
                time.sleep(3)
                continue
            for update in updates:
                offset = update["update_id"] + 1
                answer = client.post(
                    f"{args.backend}/api/v1/channels/telegram/webhook",
                    json=update,
                    headers={"X-Telegram-Bot-Api-Secret-Token": secret},
                )
                print(f"update {update['update_id']} -> {answer.status_code}")


if __name__ == "__main__":
    sys.exit(main())
