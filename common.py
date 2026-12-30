"""Wspólne: okno dat, grzeczne pobieranie stron, wybór pozycji."""
from __future__ import annotations

import os
import re
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo("Europe/Warsaw")
USER_AGENT = "premiery-bot/1.0 (+https://github.com/k3dzi0r/premiery)"
LIMIT = 30  # maks. pozycji na kategorię i miesiąc
MIN_DELAY = 2.0  # sekundy między żądaniami do scrapowanej strony
SECRET_NAMES = ("IGDB_CLIENT_ID", "IGDB_CLIENT_SECRET", "TMDB_API_KEY")


class SourceError(RuntimeError):
    pass


class Window:
    """Bieżący i następny miesiąc."""

    def __init__(self, today: date | None = None):
        self.today = today or datetime.now(TZ).date()
        first = self.today.replace(day=1)
        second = (first + timedelta(days=32)).replace(day=1)
        third = (second + timedelta(days=32)).replace(day=1)
        self.start = first
        self.current_end = second - timedelta(days=1)
        self.end = third - timedelta(days=1)
        self.months = [first.strftime("%Y-%m"), second.strftime("%Y-%m")]


def item(type_, title, *, creator="", day=None, month=None, platforms=(),
         season=None, popularity=0, url="", cover=""):
    if isinstance(day, date):
        day = day.isoformat()
    return {
        "type": type_,
        "title": title,
        "creator": creator,
        "date": day,
        "month": day[:7] if day else month,
        "platforms": list(platforms),
        "season": season,
        "popularity": popularity,
        "url": url,
        "cover": cover,
    }


def sort_key(entry):
    return (entry["date"] or (entry["month"] or "9999-99") + "-99", entry["title"])


def select(items, window: Window, limit: int = LIMIT):
    """Najpopularniejsze w każdym miesiącu, potem po dacie.

    Pozycje bez znanego miesiąca tworzą osobną grupę z tym samym limitem.
    """
    result = []
    for month in [*window.months, None]:
        group = [i for i in items if i["month"] == month]
        group.sort(key=lambda i: -i["popularity"])  # stabilne: remisy wg kolejności źródła
        result.extend(group[:limit])
    return sorted(result, key=sort_key)


def scrub(message: str) -> str:
    """Usuwa sekrety i parametry adresów z komunikatów."""
    for name in SECRET_NAMES:
        value = os.environ.get(name)
        if value:
            message = message.replace(value, "***")
    return re.sub(r"(https?://[^\s?'\"]+)\?[^\s'\"]*", r"\1", message)


def robots_allows(robots_txt: str, path: str) -> bool:
    """Reguły grupy `User-agent: *` (z obsługą * i $); wygrywa najdłuższa."""
    agents, rules, in_rules = [], [], False
    for line in robots_txt.splitlines():
        key, sep, value = line.split("#", 1)[0].partition(":")
        if not sep:
            continue
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(value)
        elif key in ("allow", "disallow"):
            in_rules = True
            if value and "*" in agents:
                rules.append((key == "allow", value))
    matched = []
    for allow, pattern in rules:
        regex = re.escape(pattern.rstrip("$")).replace(r"\*", ".*")
        if pattern.endswith("$"):
            regex += "$"
        if re.match(regex, path):
            matched.append((len(pattern), allow))
    return max(matched)[1] if matched else True


class PoliteClient:
    """Sesja do scrapowania: robots.txt, odstępy, żadnego obchodzenia blokad."""

    def __init__(self, delay: float = MIN_DELAY):
        self.delay = delay
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.robots: dict[str, str] = {}
        self.last: dict[str, float] = {}

    def _send(self, method, url, **kwargs):
        host = urlsplit(url).netloc
        for attempt in (1, 2):
            wait = self.last.get(host, 0) + self.delay - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                response = self.session.request(method, url, timeout=30, **kwargs)
            except requests.RequestException as exc:
                if attempt == 2:
                    raise SourceError(f"{host}: błąd połączenia ({type(exc).__name__})")
                continue
            finally:
                self.last[host] = time.monotonic()
            # Ponawiamy tylko błędy serwera. 403/429 to blokada: kończymy.
            if response.status_code < 500 or attempt == 2:
                return response

    def request(self, method, url, **kwargs):
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self.robots:
            r = self._send("GET", base + "/robots.txt")
            if r.status_code not in (200, 404):
                raise SourceError(f"{parts.netloc}: robots.txt HTTP {r.status_code}")
            self.robots[base] = r.text if r.status_code == 200 else ""
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        if not robots_allows(self.robots[base], path):
            raise SourceError(f"{parts.netloc}: robots.txt zabrania {parts.path}")
        response = self._send(method, url, **kwargs)
        if response.status_code != 200:
            raise SourceError(f"{parts.netloc}{parts.path}: HTTP {response.status_code}")
        response.encoding = "utf-8"
        return response

    def text(self, url):
        return self.request("GET", url).text
