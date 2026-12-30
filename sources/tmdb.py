"""Filmy (premiery kinowe w PL) i seriale (platformy w PL) z TMDB."""
from __future__ import annotations

import os
import time
from datetime import date, datetime

import requests

from common import LIMIT, TZ, SourceError, Window, item

API = "https://api.themoviedb.org/3"
MAX_PAGES = 10
# Sieci platform dostępnych w PL: zapowiadane sezony często nie mają jeszcze
# przypisanego dostawcy. Netflix, Prime Video, Disney+, Apple TV+, HBO, Max.
PL_NETWORKS = {213, 1024, 2739, 2552, 49, 3186}
SKIP_GENRES = {10763, 10764, 10767}  # News, Reality, Talk


def get(path: str, **params):
    key = os.environ.get("TMDB_API_KEY")
    if not key:
        raise SourceError("TMDB: brak TMDB_API_KEY")
    for attempt in range(3):
        try:
            response = requests.get(API + path, params={**params, "api_key": key}, timeout=30)
        except requests.RequestException as exc:
            raise SourceError(f"TMDB: błąd połączenia ({type(exc).__name__})")
        if response.status_code == 429 and attempt < 2:
            time.sleep(int(response.headers.get("Retry-After", 5)))
            continue
        if response.status_code != 200:
            raise SourceError(f"TMDB {path}: HTTP {response.status_code}")
        return response.json()


def discover(path: str, **params):
    """Wyniki od najpopularniejszych, strona po stronie."""
    for page in range(1, MAX_PAGES + 1):
        data = get(path, page=page, language="pl-PL", sort_by="popularity.desc", **params)
        yield from data["results"]
        if page >= data["total_pages"]:
            return


def poster(path: str | None) -> str:
    return f"https://image.tmdb.org/t/p/w342{path}" if path else ""


def pl_release_date(details: dict) -> date | None:
    """Pierwsza premiera kinowa w PL (typ 2 = limitowana, 3 = szeroka)."""
    days = []
    for country in details.get("release_dates", {}).get("results", []):
        if country["iso_3166_1"] != "PL":
            continue
        for release in country["release_dates"]:
            if release["type"] in (2, 3):
                moment = datetime.fromisoformat(release["release_date"].replace("Z", "+00:00"))
                days.append(moment.date())  # TMDB zapisuje datę kalendarzową jako północ UTC
    return min(days, default=None)


def movie_item(details: dict, window: Window):
    day = pl_release_date(details)
    if not day or not window.start <= day <= window.end:
        return None
    directors = [p["name"] for p in details.get("credits", {}).get("crew", []) if p["job"] == "Director"]
    return item(
        "movie", details["title"], creator=", ".join(directors), day=day,
        popularity=details.get("popularity", 0),
        url=f"https://www.themoviedb.org/movie/{details['id']}",
        cover=poster(details.get("poster_path")),
    )


def series_items(details: dict, window: Window) -> list[dict]:
    providers = details.get("watch/providers", {}).get("results", {}).get("PL", {})
    platforms = [p["provider_name"] for p in providers.get("flatrate", [])]
    if not platforms:
        platforms = [n["name"] for n in details.get("networks", []) if n["id"] in PL_NETWORKS]
    if not platforms or SKIP_GENRES & {g["id"] for g in details.get("genres", [])}:
        return []
    result = []
    for season in details.get("seasons", []):
        number, aired = season.get("season_number", 0), season.get("air_date")
        if number < 1 or not aired:
            continue
        day = date.fromisoformat(aired)
        if window.start <= day <= window.end:
            result.append(item(
                "series", details["name"],
                creator=", ".join(c["name"] for c in details.get("created_by", [])),
                day=day, platforms=platforms, season=number,
                popularity=details.get("popularity", 0),
                url=f"https://www.themoviedb.org/tv/{details['id']}/season/{number}",
                cover=poster(season.get("poster_path") or details.get("poster_path")),
            ))
    return result


def fetch_movies(window: Window, previous: list[dict]) -> list[dict]:
    result = []
    for start, end in _months(window):
        found = 0
        for movie in discover("/discover/movie", region="PL", with_release_type="2|3", **{
            "release_date.gte": start.isoformat(), "release_date.lte": end.isoformat(),
        }):
            details = get(f"/movie/{movie['id']}", language="pl-PL",
                          append_to_response="credits,release_dates")
            entry = movie_item(details, window)
            if entry and start.isoformat() <= entry["date"] <= end.isoformat():
                result.append(entry)
                found += 1
                if found >= LIMIT:
                    break
    return result


def fetch_series(window: Window, previous: list[dict]) -> list[dict]:
    result, seen = [], {}
    queries = (
        {"watch_region": "PL", "with_watch_monetization_types": "flatrate"},
        {"with_networks": "|".join(map(str, sorted(PL_NETWORKS)))},
    )
    for start, end in _months(window):
        for query in queries:
            found = 0
            for show in discover("/discover/tv", **query, **{
                "air_date.gte": start.isoformat(), "air_date.lte": end.isoformat(),
                "without_genres": ",".join(map(str, sorted(SKIP_GENRES))),
            }):
                if show["id"] not in seen:
                    details = get(f"/tv/{show['id']}", language="pl-PL",
                                  append_to_response="watch/providers")
                    seen[show["id"]] = series_items(details, window)
                    result.extend(seen[show["id"]])
                found += sum(start.isoformat() <= i["date"] <= end.isoformat() for i in seen[show["id"]])
                if found >= LIMIT:
                    break
    return result


def _months(window: Window):
    second = date.fromisoformat(window.months[1] + "-01")
    return ((window.start, window.current_end), (second, window.end))
