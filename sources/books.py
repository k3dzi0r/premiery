"""Zapowiedzi książek z lubimyczytac.pl.

Lista zapowiedzi jest ułożona od najpóźniejszej daty wydania, ale karty nie
pokazują daty. Dlatego: szukamy binarnie stron obejmujących dany miesiąc,
układamy kandydatów po liczbie czytelników i datę bierzemy z podstron.
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from common import LIMIT, PoliteClient, SourceError, Window, item

BASE = "https://lubimyczytac.pl"
LIST_URL = BASE + "/book/standardFilteredDataPageContent"
PER_PAGE = 30
MAX_PAGES_PER_MONTH = 60
MIN_NEW = 10  # poniżej tylu nowości w miesiącu lista jest dopełniana wznowieniami


def parse_cards(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    result = []
    for card in soup.select("div.book-card"):
        title = card.select_one("a.book-card__title")
        if not title or not title["href"].startswith("/ksiazka/"):
            continue
        readers = card.select_one(".book-card__readers .book-card__highlighted")
        image = card.select_one("img.book-card__cover-image")
        cover = image.get("src", "") if image else ""
        result.append({
            "title": title.get_text(strip=True),
            "creator": ", ".join(a.get_text(strip=True) for a in card.select(".book-card__author a")),
            "url": urljoin(BASE, title["href"]),
            "popularity": int(re.sub(r"\D", "", readers.get_text()) or 0) if readers else 0,
            "cover": "" if "default-book" in cover else cover,
        })
    return result


def parse_release_date(html: str) -> date | None:
    """Data wydania z danych schema.org książki (pierwsze datePublished; dalsze to opinie)."""
    m = re.search(r'"@type"\s*:\s*"Book".*?"datePublished"\s*:\s*"([^"]*)"', html, re.S)
    if not m or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", m[1]):
        return None
    try:
        return date.fromisoformat(m[1])
    except ValueError:
        return None


def parse_first_release(html: str) -> date | None:
    """Data pierwszego wydania: polskiego, a gdy strona go nie podaje, w ogóle."""
    soup = BeautifulSoup(html, "html.parser")
    fields = {}
    for term in soup.find_all("dt"):
        value = term.find_next_sibling("dd")
        if value:
            fields[term.get_text(" ", strip=True).rstrip(":")] = value.get_text(strip=True)
    for label in ("Data 1. wyd. pol.", "Data 1. wydania"):
        try:
            return date.fromisoformat(fields[label])
        except (KeyError, ValueError):
            continue
    return None


def year_only(day: date) -> bool:
    """31.12 to w lubimyczytac wypełniacz: znany jest tylko rok."""
    return (day.month, day.day) == (12, 31)


def book_item(card: dict, day: date, first: date | None) -> dict:
    entry = item("book", card["title"], creator=card["creator"], day=day,
                 popularity=card["popularity"], url=card["url"], cover=card.get("cover", ""))
    if first and day - first > timedelta(days=365):
        entry["reissue"] = True
    return entry


def pick(entries: list[dict]) -> list[dict]:
    """Jeden miesiąc: 30 najpopularniejszych nowości; gdy jest ich mniej niż 10, reszta to wznowienia."""
    ranked = sorted(entries, key=lambda i: -i["popularity"])
    new = [i for i in ranked if not i.get("reissue")][:LIMIT]
    if len(new) >= MIN_NEW:
        return new
    return new + [i for i in ranked if i.get("reissue")][:LIMIT - len(new)]


class Catalog:
    def __init__(self, client: PoliteClient, window: Window):
        self.client = client
        self.years = sorted({window.start.year, window.end.year})
        self.pages: dict[int, list[dict]] = {}
        self.dates: dict[str, date | None] = {}
        self.first: dict[str, date | None] = {}
        self.last_page = 1

    def page(self, number: int) -> list[dict]:
        if number not in self.pages:
            response = self.client.request("POST", LIST_URL, headers={"X-Requested-With": "XMLHttpRequest"}, data={
                "page": number, "listId": "booksFilteredList", "paginatorType": "Standard",
                "orderBy": "published-desc", "isAnnouncement": 1, "onlyPublished": 1,
                "bookType": 1, "publishedYear[]": [self.years[0], self.years[-1]],
            })
            try:
                data = response.json()["data"]
                cards = parse_cards(data["content"])
                self.last_page = max(1, math.ceil(int(data["count"]) / PER_PAGE))
            except (ValueError, KeyError, TypeError):
                raise SourceError("lubimyczytac: nieoczekiwana odpowiedź listy")
            if not cards and number <= self.last_page:
                raise SourceError("lubimyczytac: pusta lista (zmiana strony?)")
            self.pages[number] = cards
        return self.pages[number]

    def release_date(self, url: str) -> date | None:
        if url not in self.dates:
            html = self.client.text(url)
            self.dates[url] = parse_release_date(html)
            self.first[url] = parse_first_release(html)
        return self.dates[url]

    def first_page_reaching(self, limit: date) -> int:
        """Pierwsza strona, której pierwsza datowana książka ma datę <= limit."""
        self.page(1)
        low, high = 1, self.last_page + 1
        while low < high:
            middle = (low + high) // 2
            day = next(filter(None, (self.release_date(c["url"]) for c in self.page(middle))), None)
            if day is None:
                raise SourceError("lubimyczytac: brak dat wydania na podstronach")
            if day <= limit:
                high = middle
            else:
                low = middle + 1
        return low

    def best(self, start: date, end: date) -> list[dict]:
        first = max(1, self.first_page_reaching(end) - 1)
        last = min(self.last_page, self.first_page_reaching(start - timedelta(days=1)))
        if last - first >= MAX_PAGES_PER_MONTH:
            raise SourceError("lubimyczytac: zbyt wiele stron dla jednego miesiąca")
        candidates = {c["url"]: c for n in range(first, last + 1) for c in self.page(n)}
        result, new = [], 0
        for card in sorted(candidates.values(), key=lambda c: -c["popularity"]):
            day = self.release_date(card["url"])
            if not day or year_only(day) or not start <= day <= end:
                continue
            entry = book_item(card, day, self.first.get(card["url"]))
            result.append(entry)
            new += not entry.get("reissue")
            if new >= LIMIT:
                break
        return result


def released(previous: list[dict], window: Window) -> list[dict]:
    """Książki już wydane w tym miesiącu znikają z zapowiedzi: zachowujemy je."""
    return [
        i for i in previous
        if i["date"] and not i["date"].endswith("-12-31")
        and window.start.isoformat() <= i["date"] <= window.today.isoformat()
    ]


def fetch(window: Window, previous: list[dict], client: PoliteClient | None = None) -> list[dict]:
    catalog = Catalog(client or PoliteClient(), window)
    second = window.current_end + timedelta(days=1)
    result = catalog.best(window.today, window.current_end) + catalog.best(second, window.end)
    known = {i["url"] for i in result}
    result += [i for i in released(previous, window) if i["url"] not in known]
    return [e for month in window.months for e in pick([i for i in result if i["month"] == month])]
