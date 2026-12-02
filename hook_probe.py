"""Throwaway probe: do this repo's hooks run in the cloud scheduled task?

    python3 hook_probe.py record   # run by the SessionStart hook (.claude/settings.json)
    python3 hook_probe.py show     # run by the agent just before `status` (RUNNER.md)

`record` reads the hook input (JSON on stdin) and writes work/hook_probe.json.
It prints nothing: SessionStart hook output would be added to the session.
`show` prints one line saying whether `record` ran and what the transcript
offers a future failure-reporting hook: the run's transaction_id and the
account UUID. Both always exit 0 and never print environment values.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

MARKER = Path(__file__).resolve().parent / "work" / "hook_probe.json"
_TXN = re.compile(r'\\*"transaction_id\\*"\s*:\s*\\*"([A-Za-z0-9_-]{1,100})')
_UUID = re.compile(r"[0-9a-fA-F-]{36}")


def record(stdin_text: str, marker: Path = MARKER) -> None:
    try:
        data = json.loads(stdin_text) if stdin_text.strip() else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "hook_event_name": str(data.get("hook_event_name") or "")[:40],
        "source": str(data.get("source") or "")[:40],
        "transcript_path": str(data.get("transcript_path") or ""),
    }), encoding="utf-8")


def scan_transcript(path: str) -> tuple:
    """(transaction_id or None, account_uuid or None) from a session transcript."""
    txn = account = None
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if account is None and '"session-owner"' in line:
                    try:
                        value = json.loads(line).get("accountUuid")
                    except (ValueError, AttributeError):
                        value = None
                    if isinstance(value, str) and _UUID.fullmatch(value):
                        account = value
                if txn is None:
                    m = _TXN.search(line)
                    if m:
                        txn = m.group(1)
                if txn and account:
                    break
    except OSError:
        pass
    return txn, account


def show(marker: Path = MARKER) -> str:
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "HOOK_PROBE not recorded (the SessionStart hook did not run)"
    path = data.get("transcript_path") or ""
    txn, account = scan_transcript(path) if path else (None, None)
    return (f"HOOK_PROBE recorded at {data.get('recorded_at')} "
            f"event={data.get('hook_event_name') or '-'} source={data.get('source') or '-'} "
            f"transcript={'yes' if path and Path(path).is_file() else 'no'} "
            f"transaction_id={txn or 'not found'} account_uuid={account or 'not found'}")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) == 2 else ""
    try:
        if cmd == "record":
            record(sys.stdin.read())
        elif cmd == "show":
            print(show())
        else:
            print("HOOK_PROBE bad arguments")
    except Exception as exc:  # a probe must never affect the run
        if cmd == "show":
            print(f"HOOK_PROBE error {type(exc).__name__}")
    sys.exit(0)


if __name__ == "__main__":
    main()
