import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from common import SourceError, Window, item, robots_allows, scrub, select
from main import build
from sources import audiobooks, books, games, tmdb

FIXTURES = Path(__file__).with_name("fixtures")
WINDOW = Window(date(2026, 12, 30))


def load(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def description(text, published="2026-12-18"):
    return f'<div id="audiobook-description"><p>{text}</p></div> "published_at":"{published}T08:00"'


class AudiotekaTest(unittest.TestCase):
    def test_list(self):
        cards = audiobooks.parse_list(load("audioteka_list.html"))
        self.assertEqual(len(cards), 3)
        self.assertEqual(cards[0]["title"], "Ulubione rzeczy. Lacey Flint. Tom 1")
        self.assertEqual(cards[0]["creator"], "Sharon Bolton")
        self.assertEqual(cards[0]["url"],
                         "https://audioteka.com/pl/audiobook/ulubione-rzeczy-lacey-flint-tom-1/")

    def test_month_only(self):
        self.assertEqual(audiobooks.parse_premiere(load("audioteka_item.html"), WINDOW.today),
                         (None, "2027-01"))

    def test_exact_and_missing(self):
        self.assertEqual(audiobooks.parse_premiere(description("Premiera: 5 stycznia 2027."), WINDOW.today),
                         ("2027-01-05", "2027-01"))
        self.assertEqual(audiobooks.parse_premiere(description("Akcja w styczniu."), WINDOW.today),
                         (None, None))

    def test_changed_page(self):
        with self.assertRaises(SourceError):
            audiobooks.parse_premiere("<html></html>", WINDOW.today)


class BooksTest(unittest.TestCase):
    def test_cards(self):
        cards = books.parse_cards(load("lubimyczytac_list.html"))
        self.assertEqual(len(cards), 3)
        self.assertEqual(cards[0]["title"], "Skąd się biorą żubry?")
        self.assertEqual(cards[0]["popularity"], 31)
        self.assertEqual(cards[1]["creator"], "Masami Kurumada")
        self.assertTrue(cards[0]["url"].startswith("https://lubimyczytac.pl/ksiazka/5266769/"))

    def test_release_date_ignores_reviews(self):
        self.assertEqual(books.parse_release_date(load("lubimyczytac_book.html")), date(2029, 9, 30))
        self.assertIsNone(books.parse_release_date('{"@type":"Book","datePublished":""}'))

    def test_first_release(self):
        self.assertEqual(books.parse_first_release(load("lubimyczytac_dates.html")), date(2018, 1, 24))
        self.assertEqual(books.parse_first_release("<dl><dt>Data 1. wydania:</dt><dd>2012-04-24</dd></dl>"),
                         date(2012, 4, 24))
        self.assertIsNone(books.parse_first_release("<dl></dl>"))

    def test_reissue_flag(self):
        card = {"title": "T", "creator": "", "popularity": 1, "url": "u"}
        old = books.book_item(card, date(2027, 1, 13), date(2018, 1, 24))
        self.assertIs(old["reissue"], True)
        self.assertNotIn("reissue", books.book_item(card, date(2027, 1, 13), date(2026, 3, 1)))
        self.assertNotIn("reissue", books.book_item(card, date(2027, 1, 13), None))

    def test_pick_fills_with_reissues_only_below_ten_new(self):
        def entries(count, popularity, **extra):
            return [{"popularity": popularity, **extra} for _ in range(count)]

        reissues = entries(40, 100, reissue=True)
        enough = books.pick(entries(10, 1) + reissues)
        self.assertEqual((len(enough), any(i.get("reissue") for i in enough)), (10, False))
        filled = books.pick(entries(9, 1) + reissues)
        self.assertEqual((len(filled), sum(bool(i.get("reissue")) for i in filled)), (30, 21))
        self.assertEqual(len(books.pick(entries(50, 1))), 30)

    def test_best_skips_year_only(self):
        class Fake(books.Catalog):
            def page(self, n):
                self.last_page = 1
                return [{"url": "u", "title": "T", "creator": "", "popularity": 1}]

            def release_date(self, url):
                return date(2026, 12, 31)

        self.assertEqual(Fake(None, WINDOW).best(WINDOW.today, WINDOW.current_end), [])

    def test_best_searches_pages_by_date(self):
        days = [date(2027, 6, 1), date(2027, 3, 1), date(2027, 1, 20), date(2027, 1, 2), date(2026, 12, 31)]

        class Fake(books.Catalog):
            def page(self, n):
                self.last_page = len(days)
                return [{"url": str(n), "title": str(n), "creator": "", "popularity": n}]

            def release_date(self, url):
                return days[int(url) - 1]

        found = Fake(None, WINDOW).best(date(2027, 1, 1), date(2027, 1, 31))
        self.assertEqual([i["date"] for i in found], ["2027-01-02", "2027-01-20"])


class GamesTest(unittest.TestCase):
    def test_precision(self):
        stamp = int(datetime(2027, 1, 31, tzinfo=timezone.utc).timestamp())

        def game(human):
            return {"name": "X", "hypes": 9, "first_release_date": stamp,
                    "release_dates": [{"date": stamp, "human": human}],
                    "platforms": [{"name": "PC"}],
                    "involved_companies": [{"developer": True, "company": {"name": "Studio"}}]}

        exact, = games.parse_games([game("Jan 31, 2027")])
        self.assertEqual((exact["date"], exact["month"], exact["creator"]),
                         ("2027-01-31", "2027-01", "Studio"))
        monthly, = games.parse_games([game("Jan 2027")])
        self.assertEqual((monthly["date"], monthly["month"]), (None, "2027-01"))
        self.assertEqual(games.parse_games([game("Q1 2027"), game("TBD")]), [])
        yearly, = games.parse_games([game("2027")])
        self.assertEqual((yearly["date"], yearly["month"]), (None, None))

    def test_query_excludes_dlc_and_editions(self):
        query = games.build_query(WINDOW.start, WINDOW.end)
        self.assertIn("game_type = (0,8)", query)
        self.assertIn("version_parent = null", query)
        self.assertIn(f"hypes >= {games.MIN_HYPES}", query)


class TmdbTest(unittest.TestCase):
    def test_movie_uses_polish_theatrical_date(self):
        details = {"id": 1, "title": "Film", "popularity": 5.5, "release_dates": {"results": [
            {"iso_3166_1": "US", "release_dates": [{"type": 3, "release_date": "2026-12-01T00:00:00.000Z"}]},
            {"iso_3166_1": "PL", "release_dates": [
                {"type": 4, "release_date": "2026-12-02T00:00:00.000Z"},
                {"type": 3, "release_date": "2027-01-08T00:00:00.000Z"}]}]}}
        self.assertEqual(tmdb.movie_item(details, WINDOW)["date"], "2027-01-08")

    def test_series_seasons(self):
        details = {"id": 2, "name": "Serial", "popularity": 1,
                   "watch/providers": {"results": {"PL": {"flatrate": [{"provider_name": "Netflix"}]}}},
                   "seasons": [{"season_number": 0, "air_date": "2027-01-01"},
                               {"season_number": 1, "air_date": "2020-01-01"},
                               {"season_number": 2, "air_date": "2027-01-15"}]}
        found, = tmdb.series_items(details, WINDOW)
        self.assertEqual((found["season"], found["date"], found["platforms"]), (2, "2027-01-15", ["Netflix"]))
        details["genres"] = [{"id": 10767}]
        self.assertEqual(tmdb.series_items(details, WINDOW), [])
        details["genres"] = []
        details["watch/providers"] = {}
        self.assertEqual(tmdb.series_items(details, WINDOW), [])


class CommonTest(unittest.TestCase):
    def test_window_crosses_year(self):
        self.assertEqual(WINDOW.months, ["2026-12", "2027-01"])
        self.assertEqual(WINDOW.end, date(2027, 1, 31))

    def test_select_top_by_popularity_then_by_date(self):
        found = select([item("game", "a", day="2027-01-20", popularity=9),
                        item("game", "b", day="2027-01-05", popularity=5),
                        item("game", "c", day="2027-01-01", popularity=1)], WINDOW, limit=2)
        self.assertEqual([i["title"] for i in found], ["b", "a"])

    def test_robots(self):
        robots = "User-agent: *\nDisallow: /a/*/b$\nDisallow: *?sort=*\n\nUser-agent: Bad\nDisallow: /\n"
        self.assertTrue(robots_allows(robots, "/pl/cykl/zapowiedzi/"))
        self.assertFalse(robots_allows(robots, "/a/x/b"))
        self.assertFalse(robots_allows(robots, "/x?sort=1"))

    def test_scrub(self):
        self.assertEqual(scrub("x https://a.pl/p?api_key=1 y"), "x https://a.pl/p y")

    def test_failed_source_keeps_previous_data(self):
        old = {"items": [item("game", "stara", day="2027-01-05"),
                         item("game", "przeterminowana", day="2026-11-05")]}

        def broken(window, previous):
            raise SourceError("IGDB: HTTP 500")

        def working(window, previous):
            return [item("movie", "nowy", day="2027-01-02")]

        items, errors = build(old, WINDOW, {"game": broken, "movie": working})
        self.assertEqual([i["title"] for i in items], ["stara", "nowy"])
        self.assertEqual(errors, ["game: IGDB: HTTP 500"])


if __name__ == "__main__":
    unittest.main()
