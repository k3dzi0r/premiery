"""Gry z IGDB."""
from __future__ import annotations

import os
import re
from datetime import date, datetime, time, timedelta, timezone

import requests

from common import SourceError, Window, item

MIN_HYPES = 5  # próg zainteresowania przed premierą
GAME_TYPES = (0, 8)  # 0 = gra podstawowa, 8 = remake; bez DLC, portów i reedycji
MONTH_NAMES = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _timestamp(day: date) -> int:
    return int(datetime.combine(day, time(), timezone.utc).timestamp())


def build_query(start: date, end: date) -> str:
    types = ",".join(map(str, GAME_TYPES))
    return (
        "fields name,url,hypes,first_release_date,platforms.name,cover.image_id,"
        "release_dates.date,release_dates.human,"
        "involved_companies.developer,involved_companies.company.name; "
        f"where first_release_date >= {_timestamp(start)} "
        f"& first_release_date < {_timestamp(end + timedelta(days=1))} "
        f"& hypes >= {MIN_HYPES} & game_type = ({types}) & version_parent = null; "
        "sort hypes desc; limit 200;"
    )


def release_precision(game: dict):
    """(dzień, miesiąc) premiery; (None, None), gdy znany tylko rok.

    None, gdy znany tylko kwartał albo nic.
    """
    first = game.get("first_release_date")
    humans = [r.get("human", "") for r in game.get("release_dates", []) if r.get("date") == first]
    for human in humans:
        m = re.fullmatch(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", human)
        if m and m[1] in MONTH_NAMES:
            day = date(int(m[3]), MONTH_NAMES.index(m[1]) + 1, int(m[2]))
            return day.isoformat(), day.strftime("%Y-%m")
    for human in humans:
        m = re.fullmatch(r"([A-Z][a-z]{2}) (\d{4})", human)
        if m and m[1] in MONTH_NAMES:
            return None, f"{m[2]}-{MONTH_NAMES.index(m[1]) + 1:02d}"
    # IGDB zapisuje sam rok jako 31.12 tego roku.
    if any(re.fullmatch(r"\d{4}", human) for human in humans):
        return None, None
    return None


def parse_games(games: list[dict]) -> list[dict]:
    result = []
    for game in games:
        precision = release_precision(game)
        if not precision:
            continue
        day, month = precision
        developers = [
            c["company"]["name"] for c in game.get("involved_companies", [])
            if c.get("developer") and c.get("company")
        ]
        image = (game.get("cover") or {}).get("image_id")
        result.append(item(
            "game", game["name"], creator=", ".join(developers), day=day, month=month,
            platforms=[p["name"] for p in game.get("platforms", [])],
            popularity=game.get("hypes", 0), url=game.get("url", ""),
            cover=f"https://images.igdb.com/igdb/image/upload/t_cover_big/{image}.jpg" if image else "",
        ))
    return result


def _post(url, **kwargs):
    try:
        response = requests.post(url, timeout=30, **kwargs)
    except requests.RequestException as exc:
        raise SourceError(f"IGDB: błąd połączenia ({type(exc).__name__})")
    if response.status_code != 200:
        raise SourceError(f"IGDB: HTTP {response.status_code}")
    return response.json()


def fetch(window: Window, previous: list[dict]) -> list[dict]:
    client_id = os.environ.get("IGDB_CLIENT_ID")
    secret = os.environ.get("IGDB_CLIENT_SECRET")
    if not client_id or not secret:
        raise SourceError("IGDB: brak IGDB_CLIENT_ID lub IGDB_CLIENT_SECRET")
    token = _post("https://id.twitch.tv/oauth2/token", data={
        "client_id": client_id, "client_secret": secret, "grant_type": "client_credentials",
    })["access_token"]
    headers = {"Client-ID": client_id, "Authorization": f"Bearer {token}"}
    result = []
    # Osobne zapytanie na miesiąc, żeby jeden nie wypchnął drugiego z limitu.
    for start, end in ((window.start, window.current_end),
                       (window.current_end + timedelta(days=1), window.end)):
        games = _post("https://api.igdb.com/v4/games", headers=headers, data=build_query(start, end))
        result.extend(parse_games(games))  # limit na miesiąc nakłada select()
    return result
