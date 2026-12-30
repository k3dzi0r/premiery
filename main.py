"""Buduje premiery.json. Awaria jednego źródła zostawia jego poprzednie dane."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from common import TZ, SourceError, Window, scrub, select, sort_key
from sources import audiobooks, books, games, tmdb

OUT = Path(__file__).with_name("premiery.json")
SOURCES = {
    "game": games.fetch,
    "movie": tmdb.fetch_movies,
    "series": tmdb.fetch_series,
    "audiobook": audiobooks.fetch,
    "book": books.fetch,
}


def build(old: dict, window: Window, sources=SOURCES):
    items, errors = [], []
    for type_, fetch in sources.items():
        previous = [i for i in old.get("items", []) if i["type"] == type_]
        try:
            found = select(fetch(window, previous), window)
            if not found and any(i["month"] in (*window.months, None) for i in previous):
                raise SourceError("źródło nie zwróciło żadnych pozycji")
        except Exception as exc:  # jedno źródło nie może zepsuć reszty
            reason = str(exc) if isinstance(exc, SourceError) else type(exc).__name__
            errors.append(scrub(f"{type_}: {reason}"))
            found = [i for i in previous if i["month"] in (*window.months, None)]
        print(f"{type_}: {len(found)} pozycji", flush=True)
        items.extend(sorted(found, key=sort_key))
    return items, errors


def main() -> None:
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    items, errors = build(old, Window())
    for error in errors:
        print(f"::warning::{error}")
    if items == old.get("items") and errors == old.get("errors"):
        print("Brak zmian")
        return
    payload = {
        "updated": datetime.now(TZ).isoformat(timespec="seconds"),
        "items": items,
        "errors": errors,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
