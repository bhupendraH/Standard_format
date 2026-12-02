"""Claude account usage (5-hour session window) for one reconciliation run.

Usage:
    python3 usage.py start      # at the start of the run
    python3 usage.py end        # just before `blob.py status`

Reads the Claude Code OAuth token and calls the usage endpoint the Claude
usage page uses (GET https://api.anthropic.com/api/oauth/usage). That endpoint
is undocumented, so its fields can change without notice. The numbers are for
the whole Claude account, not just this run.

Token, first found wins:
    ~/.claude/.credentials.json -> claudeAiOauth.accessToken
    environment variable CLAUDE_CODE_OAUTH_TOKEN
The token is never printed, and redirects are never followed (so it is never
sent anywhere but api.anthropic.com).

Prints exactly one line and always exits 0, so it can never stop a run:
    USAGE <phase> five_hour=<utilization> precise=<utilization_precise> resets_at=<resets_at>
    USAGE_UNAVAILABLE <phase> <reason>
A value that is missing or not in the expected form prints as "-". resets_at
is printed exactly as the endpoint returns it (UTC). Reasons: no token, token
expired, HTTP <code>, network <error type>, unexpected response,
error <error type>; bad arguments prints "USAGE_UNAVAILABLE bad arguments".
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Mapping, Optional

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
PHASES = ("start", "end")
_RESETS_AT = re.compile(r"[0-9T:.+\-Z]{1,40}")


class Unavailable(Exception):
    """Usage could not be read; args[0] is a short reason safe to print."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect not followed", headers, fp)


def build_opener():
    """urllib opener that refuses redirects (the token must not be resent elsewhere)."""
    return urllib.request.build_opener(_NoRedirect)


def _file_oauth(home: Path) -> Optional[dict]:
    try:
        data = json.loads((home / ".claude" / ".credentials.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
    if isinstance(oauth, dict) and isinstance(oauth.get("accessToken"), str) and oauth["accessToken"]:
        return oauth
    return None


def read_token(home: Path, environ: Mapping[str, str], now: float) -> str:
    oauth = _file_oauth(home)
    if oauth is not None:
        expires = oauth.get("expiresAt")
        if isinstance(expires, (int, float)) and not isinstance(expires, bool):
            expires_s = expires / 1000 if expires > 1e11 else expires  # stored in ms
            if expires_s <= now:
                raise Unavailable("token expired")
        return oauth["accessToken"]
    token = environ.get("CLAUDE_CODE_OAUTH_TOKEN") or ""
    if token:
        return token
    raise Unavailable("no token")


def fetch(token: str, opener=None) -> dict:
    opener = opener or build_opener()
    req = urllib.request.Request(USAGE_URL, method="GET", headers={
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
        "Accept": "application/json",
        "User-Agent": "gst-runner-usage/1.0",
    })
    try:
        with opener.open(req, timeout=15) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise Unavailable(f"HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise Unavailable(f"network {type(exc).__name__}") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise Unavailable("unexpected response") from None
    if not isinstance(data, dict):
        raise Unavailable("unexpected response")
    return data


def _number(value) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return str(float(value))
    return "-"


def usage_line(phase: str, data: dict) -> str:
    five = data.get("five_hour")
    five = five if isinstance(five, dict) else {}
    resets = five.get("resets_at")
    resets = resets if isinstance(resets, str) and _RESETS_AT.fullmatch(resets) else "-"
    return (f"USAGE {phase} five_hour={_number(five.get('utilization'))} "
            f"precise={_number(five.get('utilization_precise'))} resets_at={resets}")


def run(argv: list, environ: Mapping[str, str], home: Path, opener=None,
        now: Optional[float] = None) -> str:
    if len(argv) != 1 or argv[0] not in PHASES:
        return "USAGE_UNAVAILABLE bad arguments"
    phase = argv[0]
    try:
        token = read_token(home, environ, time.time() if now is None else now)
        return usage_line(phase, fetch(token, opener or build_opener()))
    except Unavailable as exc:
        return f"USAGE_UNAVAILABLE {phase} {exc.args[0]}"
    except Exception as exc:  # never echo str(exc): it could contain the token
        return f"USAGE_UNAVAILABLE {phase} error {type(exc).__name__}"


def main() -> None:
    print(run(sys.argv[1:], os.environ, Path.home()))
    sys.exit(0)


if __name__ == "__main__":
    main()
