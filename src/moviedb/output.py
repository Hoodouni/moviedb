"""CLI table / JSON output helpers."""

from __future__ import annotations

import json
from typing import Any

import typer

from moviedb.contract import ToolResult


def dump_json(data: Any) -> None:
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2))


def emit_tool_result(result: ToolResult, *, as_json: bool = True) -> None:
    """Print ToolResult envelope (JSON) and exit with mapped code on failure.

    Always writes envelope to stdout when as_json=True (agent-friendly).
    On failure with as_json=False, prints human message / candidates to stderr.
    """
    if as_json:
        dump_json(result.to_dict())
        if not result.ok:
            raise typer.Exit(result.exit_code())
        return
    if result.ok:
        return
    err = result.error or {}
    cands = err.get("candidates")
    if err.get("code") == "ambiguous" and cands:
        print_candidates(cands if isinstance(cands, list) else [])
    else:
        typer.echo(str(err.get("message") or "error"), err=True)
    raise typer.Exit(result.exit_code())


def print_movies_table(movies: list[dict[str, Any]]) -> None:
    if not movies:
        typer.echo("(no movies)")
        return
    rows: list[tuple[str, str, str, str]] = []
    for m in movies:
        date = str(m.get("release_date") or m.get("date") or "")[:10]
        number = str(m.get("number") or "")
        mid = str(m.get("id") or "")
        title = str(m.get("title") or m.get("name") or "")
        rows.append((date, number, mid, title))
    w_date = max(4, max(len(r[0]) for r in rows))
    w_num = max(6, max(len(r[1]) for r in rows))
    w_id = max(2, max(len(r[2]) for r in rows))
    header = f"{'date':<{w_date}}  {'number':<{w_num}}  {'id':<{w_id}}  title"
    typer.echo(header)
    typer.echo("-" * min(120, len(header) + 40))
    for date, number, mid, title in rows:
        typer.echo(f"{date:<{w_date}}  {number:<{w_num}}  {mid:<{w_id}}  {title}")


def print_candidates(candidates: list[dict[str, Any]], kind: str = "item") -> None:
    typer.echo(f"ambiguous {kind}:", err=True)
    for i, c in enumerate(candidates[:20], 1):
        cid = c.get("id", "")
        name = c.get("name") or c.get("number") or c.get("title") or ""
        typer.echo(f"  {i}. {cid}  {name}", err=True)


def ok(msg: str) -> None:
    typer.echo(f"ok {msg}")


def die(msg: str, code: int = 1) -> None:
    typer.echo(msg, err=True)
    raise typer.Exit(code)
