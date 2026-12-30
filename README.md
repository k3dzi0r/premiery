# Premiery

Premiery gier, filmów, seriali, audiobooków i książek na bieżący i następny miesiąc
(strefa `Europe/Warsaw`). GitHub Actions odświeża dane raz dziennie rano.

Strona: <https://k3dzi0r.github.io/premiery/> (`index.html`, GitHub Pages z gałęzi `main`).

Dane: `https://raw.githubusercontent.com/k3dzi0r/premiery/main/premiery.json`

Ręczne uruchomienie: **Actions → Aktualizuj premiery → Run workflow**.

## Sekrety

`Settings → Secrets and variables → Actions`: `IGDB_CLIENT_ID`, `IGDB_CLIENT_SECRET`
(aplikacja w konsoli deweloperskiej Twitch), `TMDB_API_KEY` (klucz v3).

## Zasady

- Maks. 30 pozycji na kategorię i miesiąc: najpopularniejsze, potem po dacie.
- Seriale bez programów informacyjnych, reality i talk-show (gatunki TMDB).
- Książki: `"reissue": true`, gdy pierwsze wydanie (polskie, a bez niego pierwsze w ogóle)
  jest starsze o ponad rok; bez tego klucza w pozostałych.
- Gry ze znanym tylko rokiem: `date` i `month` są `null`.
- Książki bez dokładnej daty (31.12 w lubimyczytac to sam rok) są pomijane. Na miesiąc: 30
  najpopularniejszych nowości; gdy jest ich mniej niż 10, listę do 30 dopełniają wznowienia.
- `date: null`, gdy dzień premiery nie jest znany; `month: null`, gdy nieznany jest też miesiąc
  (takie pozycje mają osobny limit 30).
- Popularność: IGDB `hypes`, TMDB `popularity`, lubimyczytac liczba czytelników.
  Audioteka nie udostępnia miary (`0`, kolejność z listy).
- Audioteka zwykle podaje w opisie tylko miesiąc; rok wynika z daty publikacji strony.
- Książki: lista zapowiedzi zawiera tylko przyszłe tytuły, więc wydane już w bieżącym
  miesiącu są przenoszone z poprzedniego pliku.
- Gdy źródło zawiedzie, zostają jego poprzednie dane, a powód trafia do `errors`.
- Scraping: respektowany `robots.txt`, min. 2 s między żądaniami, bez obchodzenia blokad.

## Lokalnie

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -t .
python main.py
```

Dane: [IGDB](https://www.igdb.com), [TMDB](https://www.themoviedb.org), Audioteka, lubimyczytac.pl.
This product uses the TMDB API but is not endorsed or certified by TMDB.
