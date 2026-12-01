# Architektura

Frontend jest zwykłym HTML/CSS/JavaScript, bez frameworka i etapu budowania. FastAPI obsługuje frontend i `/api/v1` pod jednym pochodzeniem. Python/SQLAlchemy współdzieli reguły domeny między serwerem i lokalnym adapterem do przeglądu.

```mermaid
flowchart TD
  T[Telegram WebApp] --> F[Frontend HTML CSS JS]
  F --> A[FastAPI /api/v1]
  A --> S[Salon i walidacja sesji]
  S --> D[(SQLite)]
  B[Proces bota] --> D
  B --> TG[Telegram Bot API]
```

## Model danych

`users` przechowuje unikalny identyfikator Telegram. `services` wiąże się wiele-do-wielu ze `zones`. `therapists` ma tygodniowy grafik `work_schedules`. `bookings` wskazuje użytkownika, masaż i masażystę, a cenę oraz długość utrwala jako wartości z chwili rezerwacji.

`occupied_slots` ma złożony klucz `(therapist_id, date, minute)` i klucz obcy do rezerwacji. Każde 30 minut wizyty otrzymuje własny wiersz. Zapobiega to nakładaniu się sesji 30/60/90 minut niezależnie od ich godzin rozpoczęcia.

`notification_outbox` utrwala wiadomość w tej samej transakcji co zapis lub anulowanie. `bot_state` przechowuje offset odebranych aktualizacji. Dostarczanie powiadomień ma semantykę co najmniej raz; awaria między wysłaniem a zatwierdzeniem flagi może spowodować powtórną wiadomość.

## Transakcja rezerwacji

1. Uwierzytelnienie sesji i walidacja formularza Pydantic.
2. Weryfikacja zakresu dat, grafiku masażysty i wszystkich 30-minutowych części wizyty.
3. W jednej transakcji: zapis `bookings`, `occupied_slots` i `notification_outbox`.
4. Próba naruszenia klucza slotów wycofuje całą transakcję i zwraca 409.
5. Frontend zachowuje masaż, masażystę i datę, odświeża godziny i prosi o wybór nowej.

Anulowanie weryfikuje właściciela oraz początek wizyty. Zmiana statusu i usunięcie zajętych slotów następują w jednej transakcji. Powtórne anulowanie tej samej wizyty jest idempotentne.

## Tożsamość i granice

Frontend nie wybiera identyfikatora użytkownika. Backend sprawdza podpis Telegram initData i `auth_date`, następnie wydaje własny podpisany token na 12h. Każda operacja na wizytach wyprowadza użytkownika z tokenu. Ścieżki do `.env`, bazy i źródeł Pythona nie są serwowane.

Lokalny adapter Flask korzysta z tego samego `Application` i `Salon`. Umożliwia test kontraktu w środowisku bez FastAPI, ale nie dowodzi poprawności uruchomienia ASGI/OpenAPI. Publiczne wdrożenie musi użyć `app.main:app`, wyłączyć demo i mieć HTTPS.

Inicjalizacja `create_all` jest wystarczająca dla pierwszej wersji schematu. Zmiany istniejącego schematu wymagają migracji — nie następują automatycznie przez samo `create_all`. Przed rzeczywistą eksploatacją potrzebne są kopie bezpieczeństwa bazy, jej migracje i konfiguracja operatora.

