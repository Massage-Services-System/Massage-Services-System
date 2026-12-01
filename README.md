# Massage Services System

Instrukcja po aktualizacji: [Запуск і адмінка (UA)](docs/URUCHOMIENIE_UA.md).

24 strefy, trzy pozycje, indywidualny czas sesji, presety i panel przez Telegram, profile/zdjecia masazystow, osobne grafiki, dni wolne oraz kontakt z klientem przez bota. Projekt zachowuje istniejace Black & Gold.


Telegram Mini App do rezerwacji masazy z polskim interfejsem w kolorach czerni i zlota.

## Funkcje

- Katalog masazy z cenami, czasem trwania i filtrowaniem wedlug stref ciala.
- Interaktywna mapa ciala SVG z widokiem przodu, tylu i podniesiona prawa reka.
- Wybor masazysty, daty i wolnej godziny oraz potwierdzenie rezerwacji.
- Historia wizyt i anulowanie rezerwacji przez jej wlasciciela.
- Logowanie Telegram, podpisane sesje i lokalny tryb demonstracyjny.
- Bot Telegram z komendami i kolejka powiadomien zapisywana w SQLite.

Oferta, ceny i personel w bazie poczatkowej sa danymi demonstracyjnymi.

## Uruchomienie na Windows

Wymagany Python 3.10+ w PATH. Przy pierwszym uruchomieniu potrzebny jest internet do pobrania zaleznosci.

1. Uruchom `START.cmd`. Skrypt utworzy `.venv`, zainstaluje zaleznosci i skopiuje `.env.example` do `.env`, jezeli plik konfiguracji jeszcze nie istnieje.
2. Otworz aplikacje: <http://127.0.0.1:8000>. Dokumentacja Swagger: <http://127.0.0.1:8000/docs>.
3. Aby uruchomic bota, uzupelnij `.env` i uruchom `BOT.cmd` jako drugi proces.

Reczne uruchomienie:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Baza `data/massage.db` jest tworzona automatycznie. Lokalna konfiguracja, baza i srodowisko `.venv` nie sa przechowywane w Git.

Pierwszy wlasciciel: uruchom `REGISTER_OWNER.cmd` na serwerze, wybierz login i haslo (minimum 12 znakow), a nastepnie zaloguj sie na `/admin`. Telegram nie jest potrzebny do logowania wlasciciela. Inni administratorzy prosza o dostep przez bota; wlasciciel zatwierdza ich w zakladce Dostep. Zmiana loginu lub hasla: `REGISTER_OWNER.cmd --reset`. Haslo jest przechowywane tylko jako solony PBKDF2-SHA256; publiczna rejestracja wlasciciela nie istnieje. Rejestracja wymaga interaktywnej konsoli z ukrytym haslem; nie przyjmuje danych z potoku ani argumentow hasla. Reset uniewaznia dotychczasowe sesje wlasciciela. Telegram /owner nie tworzy ani nie przypisuje wlasciciela. SETUP_OWNER.cmd pozostaje zgodnym skrotem do tego samego narzedzia.

## Konfiguracja

| Zmienna | Znaczenie |
|---|---|
| `APP_ENV` | `development` lokalnie lub `production` na serwerze |
| `ALLOW_DEMO` | `true` dla lokalnego demo; `false` w produkcji |
| `DATABASE_URL` | Adres bazy SQLite |
| `TELEGRAM_BOT_TOKEN` | Token bota Telegram |
| `SESSION_SECRET` | Losowy sekret sesji, co najmniej 32 znaki |
| `PUBLIC_APP_URL` | Publiczny adres HTTPS aplikacji dla Telegram |
| `CORS_ORIGINS` | Dozwolone pochodzenia oddzielone przecinkami; puste przy jednym pochodzeniu |
| `FRONTEND_API_BASE` | Opcjonalny adres serwera API, bez `/api/v1` |

Sekret mozna wygenerowac poleceniem:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Telegram i wdrozenie

Bot: <https://t.me/MassageServicesSystem_bot>. Obslugiwane komendy: `/start`, `/moje_wizyty`, `/kontakt`, `/admin`, `/id`, `/pomoc`.

Dla wdrozenia ustaw `APP_ENV=production`, `ALLOW_DEMO=false`, token bota, losowy sekret oraz `PUBLIC_APP_URL` z HTTPS. API i jeden proces `python -m app.bot` musza korzystac z tej samej trwalej bazy. W BotFather ustaw adres Mini App na `PUBLIC_APP_URL`. Dostep do Telegram mozna sprawdzic przez `python -m app.bot --check`.

`Dockerfile` uruchamia API na porcie 8000. Podlacz trwaly, zapisywalny katalog `/app/data` i przekaz konfiguracje przez zmienne srodowiskowe lub `--env-file`. Bot korzysta z tego samego obrazu, z poleceniem `python -m app.bot`. HTTPS zapewnia hosting lub reverse proxy.

## Testy

Uruchom `TEST.cmd` albo:

```powershell
.venv\Scripts\python.exe -m pytest -q
node --check frontend/assets/app.js
```

Testy obejmuja uwierzytelnianie, katalog, dostepnosc, rezerwacje, rownoczesne proby zapisu, izolacje uzytkownikow i anulowanie. Testy HTTP korzystaja z FastAPI TestClient; bez FastAPI dostepny jest adapter Flask, a test OpenAPI jest pomijany. Testy automatyczne nie obejmuja publicznego wdrozenia ani komunikacji z prawdziwym botem.

Opcjonalny lokalny podglad Flask uruchamia `PREVIEW_OFFLINE.cmd` po zainstalowaniu `requirements-preview.txt`. Docelowy serwer korzysta z `app.main:app`.

## Struktura

| Sciezka | Zawartosc |
|---|---|
| `app/` | FastAPI, logika rezerwacji, modele bazy, autoryzacja i bot |
| `frontend/` | HTML, CSS, JavaScript i grafiki |
| `tests/` | Testy API i logiki aplikacji |
| `docs/ARCHITEKTURA.md` | Architektura i model danych |
| `karta_projektu_zespol3.pdf` | Karta projektu zespolowego |
