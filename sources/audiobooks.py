"""Zapowiedzi audiobooków z Audioteki."""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from common import TZ, PoliteClient, SourceError, Window, item

LIST_URL = "https://audioteka.com/pl/cykl/zapowiedzi/"
MONTHS_GENITIVE = ("stycznia lutego marca kwietnia maja czerwca lipca sierpnia "
                   "września października listopada grudnia").split()
MONTHS_LOCATIVE = ("styczniu lutym marcu kwietniu maju czerwcu lipcu sierpniu "
                   "wrześniu październiku listopadzie grudniu").split()


def parse_list(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    result = []
    for card in soup.select('li[class*="teaser_teaser"]'):
        link = card.select_one('a[href*="/audiobook/"]')
        title = card.select_one('[class*="teaser_title"]')
        author = card.select_one('[class*="teaser_author"]')
        image = card.select_one('img[class*="teaser_coverImage"]')
        if link and title:
            result.append({
                "title": title.get_text(strip=True),
                "creator": author.get_text(strip=True) if author else "",
                "url": urljoin(LIST_URL, link["href"]),
                "cover": image.get("src", "") if image else "",
            })
    return result


def _description(html: str) -> tuple[str, str | None]:
    """Opis produktu i data publikacji strony."""
    node = BeautifulSoup(html, "html.parser").select_one("#audiobook-description")
    if not node:
        raise SourceError("audioteka: brak opisu na podstronie (zmiana strony?)")
    text = node.get_text(" ", strip=True)
    published = re.search(r'\\?"published_at\\?":\\?"(\d{4}-\d{2}-\d{2})', html)
    return text, published[1] if published else None


def parse_premiere(html: str, today: date):
    """(data, miesiąc) tylko z jawnej zapowiedzi w opisie, np. "PREMIERA ... W STYCZNIU".

    published_at to data publikacji strony, nie premiery: służy jedynie do
    ustalenia roku, gdy opis podaje sam miesiąc.
    """
    text, published = _description(html)
    text = " ".join(text.lower().split())
    exact = re.search(
        rf"premiera[^.!?]{{0,40}}?\b(\d{{1,2}}) ({'|'.join(MONTHS_GENITIVE)}) (20\d\d)", text)
    if exact:
        try:
            day = date(int(exact[3]), MONTHS_GENITIVE.index(exact[2]) + 1, int(exact[1]))
        except ValueError:
            return None, None
        return day.isoformat(), day.strftime("%Y-%m")
    month = re.search(
        rf"premiera[^.!?]{{0,40}}?\bwe? ({'|'.join(MONTHS_LOCATIVE)})\b(?: (20\d\d))?", text)
    if not month:
        return None, None
    number = MONTHS_LOCATIVE.index(month[1]) + 1
    if month[2]:
        year = int(month[2])
    else:
        ref = date.fromisoformat(published) if published else today
        year = ref.year + (number < ref.month)
    return None, f"{year}-{number:02d}"


def fetch(window: Window, previous: list[dict], client: PoliteClient | None = None) -> list[dict]:
    client = client or PoliteClient()
    cards = parse_list(client.text(LIST_URL))
    if not cards:
        raise SourceError("audioteka: nie znaleziono pozycji na liście (zmiana strony?)")
    result = []
    for card in cards:
        day, month = parse_premiere(client.text(card["url"]), window.today)
        if month and month not in window.months:
            continue
        result.append(item("audiobook", card["title"], creator=card["creator"],
                           day=day, month=month, url=card["url"], cover=card["cover"]))
    return result
