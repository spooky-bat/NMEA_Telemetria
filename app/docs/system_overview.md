# Przegląd systemu i struktura bazy

**Dokument:** `docs/system_overview.md`
**Wersja:** 0.1.0
**Opis:** Co jest gotowe w prototypie, jak płyną dane, jak uruchomić programy
oraz jak wygląda baza SQLite od środka. Dokument dla właściciela projektu
i punkt wyjścia przy budowie wizualizera.

---

## 1. Co jest gotowe

| # | Element | Co robi |
|---:|---|---|
| 1 | **Konfiguracja i logi** | jeden `config/settings.json`, walidacja typów i zakresów, wspólny loader; każdy program pisze do `logs/<program>.log`, na konsolę tylko to, co potrzebne |
| 2 | **Baza i schemat** | `schema.sql`: `measurements` (pomiary), `raw_messages` (każde zdanie + status), `schema_meta`, indeksy; `init_database.py` idempotentny |
| 3 | **Transport TCP** | `tcp_server.py` (nasłuch, jedno połączenie, timeouty), odbiornik wraca do nasłuchu po rozłączeniu; na Windows blokada podwójnego bindu |
| 4 | **Generator NMEA** | GGA, DPT, DBT z prawdziwą sumą kontrolną; ruch pozycji i głębokości, weryfikacja checksumy przed wysyłką |
| 5 | **Framer i parser** | skleja strumień w zdania (fragmenty, kilka zdań w pakiecie, śmieci, za długie linie); sprawdza checksumę i dekoduje pola do typowanych rekordów |
| 6 | **Normalizacja i zapis** | wspólny rekord: metry, stopnie dziesiętne, ISO UTC, `NULL` zamiast zera; transakcyjny zapis ramki + pomiaru; opcjonalne przypisanie pozycji GPS z osobnym czasem |
| 7 | **Diagnostyka i kopie** | liczniki transmisji i przetwarzania w panelach i logach; viewer pokazuje typy, statusy i ostatnie błędy; kopia przez mechanizm SQLite z kontrolą integralności i limitem |
| 8 | **Dokumentacja** | `README.md`, `CHANGELOG.md`, `docs/nmea_reference.md` (pola NMEA) i ten dokument |
| 9 | **Wrapper demo** | `tools/demo.py` prowadzi cały proces w jednym terminalu: wybór mapy, konwersja, wysyłka przez symulator, odbiór, podgląd bazy. Nie duplikuje logiki - uruchamia istniejące procesy po TCP |

## 2. Przepływ danych

```text
symulator.py ──TCP──> tcp_server.py ──> stream_framer.py ──> nmea_parser.py
                                                                    │
                                        normalizer.py ──> database_writer.py ──> SQLite
                                                                    │
                                      database_viewer.py <──────────┘
                                      backup_database.py ──> data/backups/
```

- Symulator i odbiornik to **dwa osobne procesy**; dane idą wyłącznie przez
  prawdziwe gniazdo TCP.
- Odbiornik zapisuje **każde** zdanie do `raw_messages`, a pomiar do
  `measurements` tylko wtedy, gdy zdanie jest poprawne i obsługiwane.
- Warstwy nie mieszają odpowiedzialności: transport nie zna NMEA, parser nie
  zna bazy, writer nie parsuje tekstu.

## 3. Uruchamianie

```powershell
cd app
python storage/init_database.py        # raz, przed pierwszym odbiorem
python receiver/receiver.py            # terminal 1
python simulator/simulator.py          # terminal 2
python tools/database_viewer.py --interval 2   # terminal 3
python storage/backup_database.py --keep 5     # terminal 4
```

Wszystkie programy przyjmują `--database SCIEZKA` (poza symulatorem), więc
testy można prowadzić na osobnym pliku, nie ruszając codziennej bazy.

## 4. Struktura bazy danych

### 4.1 Plik i konfiguracja

- Domyślny plik: `app/data/bathymetry.db` (`database.path` w konfiguracji).
- Schemat: `app/storage/schema.sql`, tworzony przez `storage/init_database.py`.
- SQLite nie wymusza typów kolumn; poniższe typy to konwencja zapisu.
- Czasy są przechowywane jako **tekst ISO 8601 w UTC**, np.
  `2026-12-11T03:15:00.250Z`. Dzięki temu sortowanie tekstowe działa jak
  sortowanie czasu i nie trzeba konwertować wartości w zapytaniach.

### 4.2 Tabela `raw_messages` — surowe zdania

Każde zdanie odebrane przez odbiornik, niezależnie od tego, czy udało się je
przetworzyć. Służy do diagnostyki: pozwala porównać tekst wejściowy z wynikiem
parsowania.

| Kolumna | Typ | Znaczenie |
|---|---|---|
| `id` | INTEGER | klucz główny, autoinkrementacja |
| `received_at` | TEXT | czas odbioru zdania, ISO 8601 UTC |
| `raw_text` | TEXT | pełne zdanie NMEA bez kończącego CR LF |
| `sentence_type` | TEXT | `GGA` / `DPT` / `DBT` / inny; `NULL` gdy nie dało się rozpoznać |
| `checksum_ok` | INTEGER | `1` = poprawna, `0` = błędna, `NULL` = nie dało się sprawdzić |
| `parse_status` | TEXT | wynik parsowania, patrz 4.7 |
| `error_detail` | TEXT | opis błędu, gdy `parse_status != 'ok'`; inaczej `NULL` |

### 4.3 Tabela `surveys` — sesje/mapy

Grupuje pomiary pod nazwą, np. „Zatoka_2026". Jeden wiersz to jedna sesja,
a pomiary wskazują ją przez `measurements.survey_id`.

| Kolumna | Typ | Znaczenie |
|---|---|---|
| `id` | INTEGER | klucz główny, autoinkrementacja |
| `name` | TEXT | nazwa sesji/mapy, **unikalna** |
| `description` | TEXT | opcjonalny opis |
| `created_at` | TEXT | czas utworzenia, ISO 8601 UTC |

Nazwę ustala odbiornik przy starcie (`--survey`, pytanie w terminalu albo
nazwa z datą). Powtórne użycie tej samej nazwy dopisuje pomiary do istniejącej
sesji - nie powstaje duplikat.

### 4.4 Tabela `measurements` — znormalizowane pomiary

Tylko poprawne, obsługiwane zdania. Wspólny format niezależny od typu NMEA:
głębokość zawsze w metrach, współrzędne w stopniach dziesiętnych.

| Kolumna | Typ | Znaczenie |
|---|---|---|
| `id` | INTEGER | klucz główny, autoinkrementacja |
| `received_at` | TEXT | czas odbioru zdania, ISO 8601 UTC |
| `measured_at` | TEXT | czas pomiaru z urządzenia (GGA); `NULL` dla DPT/DBT |
| `latitude` | REAL | szerokość w stopniach dziesiętnych, minus dla S |
| `longitude` | REAL | długość w stopniach dziesiętnych, minus dla W |
| `depth_m` | REAL | głębokość w metrach; `NULL` dla GGA |
| `message_type` | TEXT | typ źródłowego zdania: `GGA`, `DPT` lub `DBT` |
| `source` | TEXT | pochodzenie danych, domyślnie `tcp` (`storage.source`) |
| `position_measured_at` | TEXT | czas GPS przypisanego do pomiaru głębokości; `NULL` gdy brak |
| `survey_id` | INTEGER | klucz obcy do `surveys.id` (sesja/mapa), `ON DELETE SET NULL` |
| `raw_message_id` | INTEGER | klucz obcy do `raw_messages.id`, `ON DELETE SET NULL` |

Jak czytać rekordy:

- **GGA** — `latitude`/`longitude` wypełnione, `depth_m` jest `NULL`,
  `measured_at` to czas z GPS.
- **DPT/DBT** — `depth_m` wypełnione, `measured_at` jest `NULL` (zdanie nie
  niesie czasu urządzenia). Jeśli odbiornik przypisał ostatnią pozycję GPS,
  pojawią się `latitude`/`longitude`, a `position_measured_at` powie, z jakiego
  momentu pochodzi ta pozycja. Domyślnie przypisujemy pozycję nie starszą niż
  5 s (`storage.attach_position_max_age_s`, `0` wyłącza).
- Brak danych to **`NULL`**, nigdy `0`. Zmierzone zero zostaje zerem.

### 4.5 Tabela `schema_meta` — metadane schematu

| Kolumna | Typ | Znaczenie |
|---|---|---|
| `key` | TEXT | nazwa klucza (klucz główny) |
| `value` | TEXT | wartość tekstowa |

Wiersz `schema_version = '1'` pozwala rozpoznać wersję struktury bez zaglądania
do kodu.

### 4.6 Indeksy

| Indeks | Tabela | Kolumna |
|---|---|---|
| `idx_measurements_received_at` | `measurements` | `received_at` |
| `idx_measurements_message_type` | `measurements` | `message_type` |
| `idx_measurements_survey_id` | `measurements` | `survey_id` |
| `idx_raw_messages_received_at` | `raw_messages` | `received_at` |

Pod typowe zapytania: „ostatnie pomiary”, „pomiary po typie”, „pomiary sesji”,
„porządek czasu”.

### 4.7 Statusy `raw_messages.parse_status`

| Status | Znaczenie |
|---|---|
| `ok` | zdanie poprawne; jeśli typ jest obsługiwany, powstał też pomiar |
| `checksum_error` | suma kontrolna nie zgadza się z treścią |
| `unsupported` | poprawne NMEA, ale typ spoza prototypu (np. `RMC`) |
| `malformed` | błąd struktury lub niedozwolona wartość pola |

### 4.8 Zasady zapisu

- Ramka i pomiar powstają w **jednej transakcji**; pomiar wskazuje swoją ramkę
  przez `raw_message_id`.
- Każdy pomiar wskazuje sesję przez `survey_id`; sesję tworzy lub odnajduje
  odbiornik przy starcie na podstawie nazwy.
- Odbiornik nie tworzy bazy po cichu. Brak pliku lub tabel kończy start
  czytelnym błędem i przypomnieniem o `init_database.py`.
- Odbiornik używa jednego połączenia SQLite i zapisuje sekwencyjnie, więc
  wizualizer może czytać bazę równolegle (SQLite pozwala na wielu czytelników).
- Kopie zapasowe w `data/backups/` to pełne pliki SQLite — otwierają się tak
  samo jak baza główna (`--database`).

## 5. Zapytania pod wizualizer

Przykłady gotowe do wklejenia (SQLite):

```sql
-- Ostatnie pomiary do tabeli
SELECT id, received_at, message_type, depth_m, latitude, longitude,
       position_measured_at
FROM measurements
ORDER BY received_at DESC
LIMIT 50;

-- Profil głębokości: czas, głębokość i pozycja (jeśli przypisana)
SELECT received_at, depth_m, latitude, longitude, position_measured_at
FROM measurements
WHERE depth_m IS NOT NULL
ORDER BY received_at;

-- Ślad GPS: tylko zdania GGA (mają pozycję i czas urządzenia)
SELECT measured_at, latitude, longitude
FROM measurements
WHERE message_type = 'GGA'
  AND latitude IS NOT NULL
  AND longitude IS NOT NULL
ORDER BY measured_at;

-- Sesje/mapy z liczbą pomiarów
SELECT s.id, s.name, s.created_at, COUNT(m.id) AS pomiary
FROM surveys AS s
LEFT JOIN measurements AS m ON m.survey_id = s.id
GROUP BY s.id
ORDER BY s.name;

-- Statystyki do nagłówka wizualizera
SELECT COUNT(*) AS pomiary,
       MIN(received_at) AS od,
       MAX(received_at) AS do
FROM measurements;

SELECT message_type, COUNT(*) AS ile
FROM measurements
GROUP BY message_type;

-- Diagnostyka: nieudane zdania z ostatnich 24 godzin
SELECT received_at, sentence_type, parse_status, error_detail, raw_text
FROM raw_messages
WHERE parse_status != 'ok'
  AND substr(received_at, 1, 19) >= datetime('now', '-1 day')
ORDER BY received_at DESC;

-- Powiązanie pomiaru z surowym zdaniem
SELECT m.id, m.message_type, m.depth_m, m.latitude, m.longitude,
       r.raw_text, r.parse_status
FROM measurements AS m
LEFT JOIN raw_messages AS r ON r.id = m.raw_message_id
ORDER BY m.received_at DESC
LIMIT 20;
```

Uwaga do filtrowania czasu: `received_at` jest tekstem ISO z `Z`. W SQLite
`datetime('now')` zwraca format `YYYY-MM-DD HH:MM:SS` (spacja, bez `Z`), więc
przy porównaniach można albo przyciąć tekst (`substr(received_at, 1, 19)`),
albo porównywać z jawnie podanym zakresem ISO.

## 6. Ograniczenia i uwagi

- Prototyp obsługuje tylko `GGA`, `DPT`, `DBT`; inne typy trafiają do
  `raw_messages` jako `unsupported`.
- Transport to na razie TCP; UDP i port COM są przewidziane architektonicznie,
  ale niezaimplementowane.
- Brak wizualizacji graficznej — `database_viewer.py` jest tekstowym
  narzędziem diagnostycznym, nie dashboardem.
- Baza rośnie bez limitu; przy dłuższej pracy warto okresowo robić kopię
  (`backup_database.py --keep N`) i archiwizować starsze pliki.

## 7. Gdzie szukać dalej

- `docs/nmea_reference.md` — znaczenie pól GGA/DPT/DBT, checksum, współrzędne.
- `README.md` — uruchamianie, konfiguracja, logi.
- `CHANGELOG.md` — historia zmian i wersje plików.
