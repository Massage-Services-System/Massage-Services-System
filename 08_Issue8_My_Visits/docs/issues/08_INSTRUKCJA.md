# Zadanie #8: dodac moje wizyty i potwierdzane anulowanie

Właściciel z planu: **Oleksandr Zinchuk**. Karta: https://github.com/Massage-Services-System/Massage-Services-System/issues/8

Dodano listę wizyt właściciela, podział na nadchodzące oraz historyczne/anulowane i modal potwierdzenia anulowania. Backend sprawdza użytkownika z podpisanej sesji, odmawia operacji na cudzej wizycie i atomowo zwalnia termin. Błędy API są prezentowane w interfejsie; ponowne anulowanie jest idempotentne.

## Zależności

Zależności merytoryczne: #3, #6, #7.
Paczki plików należy nakładać kolejno **#1 → #2 → … → #11**. Przed tą paczką wymagany jest stan po #7.
Wspólne pliki zastępują wcześniejszą wersję z tego samego repozytorium. Nie usuwaj całych folderów.

## Dodanie do Git

Przed rozpakowaniem pobierz aktualny stan repozytorium (`git pull --ff-only`). Rozpakuj **zawartość** ZIP-a bezpośrednio do korzenia repozytorium, zachowując ścieżki. Potwierdź zastąpienie plików, które rozwija to zadanie. Następnie:

```powershell
git status --short
git add -- app/services.py frontend/assets/app.js docs/issues/08_COMMIT.txt docs/issues/08_INSTRUKCJA.md docs/issues/08_MANIFEST.json
git diff --cached --stat
git commit -F docs/issues/08_COMMIT.txt
git push
```

Na stronie GitHub użyj Add file → Upload files i przeciągnij rozpakowane foldery/pliki, a tytuł oraz opis skopiuj z `docs/issues/08_COMMIT.txt`. Istniejący PDF projektu pozostaje bez zmian.

## Gotowy opis

```text
feat(visits): dodac moje wizyty i potwierdzane anulowanie

Dodano listę wizyt właściciela, podział na nadchodzące oraz historyczne/anulowane i modal potwierdzenia anulowania. Backend sprawdza użytkownika z podpisanej sesji, odmawia operacji na cudzej wizycie i atomowo zwalnia termin. Błędy API są prezentowane w interfejsie; ponowne anulowanie jest idempotentne.

Refs #8
```

## Pliki

- `app/services.py` — aktualizacja
- `frontend/assets/app.js` — aktualizacja
- `docs/issues/08_COMMIT.txt` — nowy plik
- `docs/issues/08_INSTRUKCJA.md` — nowy plik
- `docs/issues/08_MANIFEST.json` — nowy plik

Pliki nie są usuwane. Manifest zawiera nowe sumy SHA-256 i, przy aktualizacji, oczekiwane sumy wcześniejszej wersji. Sekrety, `.env` i baza są wykluczone. `.env.example` jest bezpiecznym wzorem, nie działającym tokenem.

Testy OpenAPI, Telegram live i browser E2E mają jawne ograniczenia opisane w dokumentacji. Paczka #11 przygotowuje wdrożenie, lecz nie tworzy publicznego hostingu.
