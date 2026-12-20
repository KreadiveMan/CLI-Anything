"""JSON / human output helpers."""

from __future__ import annotations

import json
import sys
from typing import Any

USE_JSON: bool = False

_GREEN, _RED, _YELLOW, _DIM, _RST = "\033[38;5;78m", "\033[38;5;196m", "\033[38;5;214m", "\033[2m", "\033[0m"


def emit(data: Any) -> None:
    if USE_JSON:
        print(json.dumps(data, indent=2, default=str, ensure_ascii=False))
        return
    if isinstance(data, list):
        table(data)
    elif isinstance(data, dict):
        _print_dict(data)
    else:
        print(data)


def _print_dict(d: dict) -> None:
    rows = d.get("rows") if isinstance(d.get("rows"), list) else None
    results = d.get("results") if isinstance(d.get("results"), list) else None
    for k, v in d.items():
        if k in ("rows", "results", "operations", "query"):
            continue
        if isinstance(v, dict):
            print(f"  {k}:")
            for k2, v2 in v.items():
                print(f"    {k2:<18} {v2}")
        else:
            print(f"  {k:<20} {v}")
    if rows is not None:
        print()
        table(rows)
    if results:
        print()
        table(results)
    if d.get("mode", "").startswith("VALIDATED"):
        print(f"\n  {_YELLOW}⚠ dry run: nothing changed. Add --apply to execute.{_RST}")
    elif d.get("mode") == "APPLIED":
        print(f"\n  {_GREEN}✓ applied{_RST}")


def table(rows: list[dict], max_width: int = 40) -> None:
    if not rows:
        print("  (no rows)")
        return
    if not isinstance(rows[0], dict):
        for r in rows:
            print(f"  {r}")
        return
    headers = list(rows[0].keys())
    cells = [[_fmt(r.get(h), max_width) for h in headers] for r in rows]
    widths = [max(len(h), *(len(c[i]) for c in cells)) for i, h in enumerate(headers)]
    print("  " + "  ".join(h.ljust(w) for h, w in zip(headers, widths)))
    print("  " + "  ".join("─" * w for w in widths))
    for c in cells:
        print("  " + "  ".join(v.ljust(w) for v, w in zip(c, widths)))
    print(f"  {_DIM}{len(rows)} row(s){_RST}")


def _fmt(v: Any, max_width: int) -> str:
    if v is None:
        return "-"
    if isinstance(v, (list, dict)):
        v = json.dumps(v, ensure_ascii=False)
    s = str(v)
    return s if len(s) <= max_width else s[: max_width - 1] + "…"


def error(message: str, details: Any = None, code: int = 1) -> None:
    if USE_JSON:
        print(json.dumps({"ok": False, "error": message, "details": details},
                         indent=2, default=str, ensure_ascii=False), file=sys.stderr)
    else:
        print(f"  {_RED}✗{_RST} {message}", file=sys.stderr)
        if details:
            for d in details if isinstance(details, list) else [details]:
                print(f"    {d}", file=sys.stderr)
    sys.exit(code)
