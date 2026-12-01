# Architektura

Frontend HTML/CSS/JavaScript i panel `/admin` sa obslugiwane przez FastAPI z jednego pochodzenia. Warstwa `Application` wspoldzieli logike z lokalnym adapterem Flask; produkcja uzywa `app.main:app`.

## Dane

- `zones`: stabilny identyfikator, nazwa, czas w minutach, aktywnosc i kolejnosc. Wbudowane SVG odwzorowuje 24 strefy; dodatkowe strefy sa dostepne na liscie.
- `services` i `service_zones`: presety ze stala cena pakietu i domyslnymi strefami. Czas wynika z sumy czasow stref. Osobny serwis indywidualny wycenia wybrane strefy wedlug stawki minutowej.
- `therapists` i `work_schedules`: osobny grafik i kalendarz kazdego masazysty, godziny w strefie Europe/Warsaw.
- `bookings`: potwierdzone/anulowane wizyty i snapshot nazwy, czasu, ceny oraz wybranych stref. Pozniejsze edycje katalogu nie zmieniaja snapshotu.
- `occupied_slots`: klucz `(therapist_id, date, minute)`, jeden rekord na kazde 5 minut potwierdzonej wizyty; klucz obcy do wizyty.
- `booking_holds`: jedna tymczasowa blokada na uzytkownika, caly przedzial czasu, snapshot wyceny i moment wygasniecia.
- `salon_settings`: wersje migracji i katalogu, stawka minutowa, odstep godzin startowych, wyprzedzenie, horyzont i czas blokady.
- `notification_outbox` i `bot_state`: trwale powiadomienia i offset long pollingu bota.
- `admin_login_attempts`: ograniczenia czestotliwosci wiadomosci; rekordy starsze niz godzine sa usuwane.
- `admin_access`, `admin_audit`: wnioski i uprawnienia oraz rejestr operacji bez tresci wiadomosci.
- `therapist_days_off`: wolne daty kazdego masazysty. Grafiki zawieraja takze flage dnia roboczego.

## Rezerwacja i blokady

1. `/quote` oblicza czas i cene na serwerze. Klient nie moze przeslac wlasnej ceny ani czasu.
2. `/availability` bierze pod uwage grafik, dlugosc calej sesji, potwierdzone wizyty i niewygasle blokady innych osob.
3. Wybor godziny wywoluje uwierzytelnione `/holds`. SQLite `BEGIN IMMEDIATE` blokuje zapis przed sprawdzeniem kolizji i obejmuje caly zapis blokady. Dziala miedzy niezaleznymi procesami, nie tylko watkami jednego workera.
4. Potwierdzenie podaje identyfikator blokady. Serwer sprawdza wlasciciela, waznosc, strefy, masazyste i termin; zachowuje przytrzymana wycene. W tej samej transakcji zapisuje wizyte, wszystkie 5-minutowe sloty i powiadomienie oraz usuwa blokade.
5. Starsi klienci bez blokady tez przechodza sprawdzenie kolizji w tej samej transakcji. Konflikt zwraca HTTP 409.
6. Zamkniecie okna, zmiana masazysty lub daty zwalnia blokade. Utrata polaczenia pozostawia ja najwyzej do wygasniecia. Odczyty natychmiast ignoruja wygasle blokady; kolejne zapisy je usuwaja.
7. Anulowanie potwierdzonej przyszlej wizyty sprawdza wlasciciela lub uprawnienia administratora i transakcyjnie zwalnia caly przedzial. Powtorne anulowanie jest idempotentne.

Inny masazysta moze obslugiwac wizyte rownolegle. Przedzialy sa polotwarte: sesja 10:00-10:30 nie blokuje startu o 10:30. Minimalna jednostka czasu to 5 minut; godziny startowe sa domyslnie co 15 minut.

## Administrator

Wlasciciel loguje sie loginem i haslem na /admin. REGISTER_OWNER.cmd tworzy konto przez konsole serwera (lub dodaje haslo istniejacemu wlascicielowi Telegram); --reset zmienia dane logowania. owner_credentials przechowuje znormalizowany login i solony PBKDF2-SHA256 (600000 iteracji), salon_owners przechowuje role. POST /api/v1/admin/login jest ograniczony wedlug adresu zrodla i loginu, a bledne proby sa zapisywane trwale bez hasel. Publiczne API nie tworzy ani nie resetuje wlasciciela. Wymagana jest interaktywna konsola i ukryty odczyt hasla (12-128 znakow); brak bezpiecznego terminala przerywa operacje. Telegram nie ma sciezki wydania roli wlasciciela, a dawne kody sa nieaktywne. Sesja wlasciciela zawiera podpisana wersje wyliczona z aktualnego hasha hasla. Reset hasla zmienia te wersje i uniewaznia wszystkie poprzednie tokeny wlasciciela; tokeny Telegram nie zastepuja logowania haslem. Inni administratorzy korzystaja ze zweryfikowanej tozsamosci Telegram i wymagaja zatwierdzenia w admin_access; demo nie ma uprawnien. Cofniecie uprawnien jest sprawdzane przy kazdym zadaniu. Dostep panelu wygasa po godzinie, sesja klienta po 12 godzinach. Token jest w sessionStorage i naglowku Authorization; API nie uwierzytelnia za pomoca cookies.

Panel obsluguje strefy, presety, ceny, profile i zdjecia terapeutow, osobne grafiki, dni wolne, wizyty, wiadomosci, dostep i metadane operacji. Administrator widzi klienta rezerwacji; publiczny katalog nie ujawnia danych klientow ani identyfikatorow Telegram. Dzienniki nie zawieraja tresci notatek, wiadomosci ani tokenow. Ograniczenia wiadomosci sa trwale w bazie.

Zdjecia sa dekodowane z ograniczeniem rozmiaru, ponownie kodowane do WebP i zapisywane pod nazwa wynikajaca z hasha; metadane sa usuwane. Serwowany jest tylko data/public/photos. Dla statycznych zasobow z hashem dziala roczny cache, dla API i konfiguracji runtime no-store. Zasoby tekstowe sa kompresowane gzip.

## Migracja i uruchomienie

`app/migrations.py` dodaje brakujace kolumny, zapisuje snapshoty starych wizyt i odbudowuje indeks zajetosci z krokiem 5 minut. Istniejaca baza otrzymuje dodatkowa kopie SQLite przed zmiana schematu. Migracja jest idempotentna; seed nie nadpisuje pozniejszych zmian administratora. Aktualizacje wykonuje sie przy zatrzymanym API i bocie, zachowujac wlasna kopie bazy.

Mechanizm migracji i serializacji zapisu jest przeznaczony dla SQLite. Przejscie na inny silnik wymaga osobnego mechanizmu migracji i blokowania. Powiadomienia bota maja semantyke co najmniej raz; awaria miedzy wyslaniem a oznaczeniem rekordu moze spowodowac powtorzenie.
