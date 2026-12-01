# Zadanie #6: sprawdzac dostepnosc i atomowo rezerwowac termin

Właściciel z planu: **Ihor Kozmuk; integracja Bohdan Oleksiv**. Karta: https://github.com/Massage-Services-System/Massage-Services-System/issues/6

Dodano dostępność zgodną z grafikiem, strefą Europe/Warsaw, długością masażu i istniejącymi wizytami. Zapis obejmuje wszystkie 30-minutowe części seansu w jednej transakcji. Złożony klucz slotów blokuje również częściowe nakładanie sesji różnej długości i wyścig równoczesnych żądań. Błąd konfliktu zwraca 409. Listę i anulowanie wizyt dodaje #8.

## Zależności

Zależności merytoryczne: #2, #3, #4.
Paczki plików należy nakładać kolejno **#1 → #2 → … → #11**. Przed tą paczką wymagany jest stan po #5.
Wspólne pliki zastępują wcześniejszą wersję z tego samego repozytorium. Nie usuwaj całych folderów.

## Dodanie do Git

Przed rozpakowaniem pobierz aktualny stan repozytorium (`git pull --ff-only`). Rozpakuj **zawartość** ZIP-a bezpośrednio do korzenia repozytorium, zachowując ścieżki. Potwierdź zastąpienie plików, które rozwija to zadanie. Następnie:

```powershell
git status --short
git add -- app/services.py docs/issues/06_COMMIT.txt docs/issues/06_INSTRUKCJA.md docs/issues/06_MANIFEST.json
git diff --cached --stat
git commit -F docs/issues/06_COMMIT.txt
git push
```

Na stronie GitHub użyj Add file → Upload files i przeciągnij rozpakowane foldery/pliki, a tytuł oraz opis skopiuj z `docs/issues/06_COMMIT.txt`. Istniejący PDF projektu pozostaje bez zmian.

## Gotowy opis

```text
feat(booking): sprawdzac dostepnosc i atomowo rezerwowac termin

Dodano dostępność zgodną z grafikiem, strefą Europe/Warsaw, długością masażu i istniejącymi wizytami. Zapis obejmuje wszystkie 30-minutowe części seansu w jednej transakcji. Złożony klucz slotów blokuje również częściowe nakładanie sesji różnej długości i wyścig równoczesnych żądań. Błąd konfliktu zwraca 409. Listę i anulowanie wizyt dodaje #8.

Refs #6
```

## Pliki

- `app/services.py` — aktualizacja
- `docs/issues/06_COMMIT.txt` — nowy plik
- `docs/issues/06_INSTRUKCJA.md` — nowy plik
- `docs/issues/06_MANIFEST.json` — nowy plik

Pliki nie są usuwane. Manifest zawiera nowe sumy SHA-256 i, przy aktualizacji, oczekiwane sumy wcześniejszej wersji. Sekrety, `.env` i baza są wykluczone. `.env.example` jest bezpiecznym wzorem, nie działającym tokenem.

Testy OpenAPI, Telegram live i browser E2E mają jawne ograniczenia opisane w dokumentacji. Paczka #11 przygotowuje wdrożenie, lecz nie tworzy publicznego hostingu.
