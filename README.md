```text
+==============================================================+
|                                                              |
|    N M E   T E L E M E T R I A                               |
|    prototyp telemetrii echosondy i GPS po TCP                |
|                                                              |
+==============================================================+
        ~ ~ ~  sygnał echosondy
       \  |  /
        \ | /
     ----[ GPS ]----[ echosonda ]----
              |
              v
      symulator --> TCP --> odbiornik --> SQLite
```

# NMEA Telemetria

**Testowy prototyp** systemu telemetrii NMEA 0183. Symulator wysyła zdania
po prawdziwym TCP, odbiornik je ramkuje, parsuje, normalizuje i zapisuje do
SQLite. Wszystko w Pythonie, bez zewnętrznych bibliotek.

> To **nie jest produkt** — to prototyp do nauki przepływu danych i testów.
> Dane pochodzą wyłącznie z symulatora lub z plików CSV użytkownika.

## Co potrafi

- `GGA`, `DPT`, `DBT` z prawdziwą sumą kontrolną XOR,
- dzielenie strumienia TCP na zdania (fragmenty, wiele zdań w pakiecie),
- normalizacja: metry, stopnie dziesiętne, ISO 8601 UTC, `NULL` zamiast zera,
- sesje/mapy (`surveys`) i przypisanie pomiarów przez `survey_id`,
- zapis do SQLite + surowe ramki do diagnostyki,
- podgląd bazy w terminalu i kopie zapasowe,
- demonstracja całego procesu w jednym oknie.

## Szybki start (Windows)

```bat
run_demo.bat
```

Dwuklik otwiera terminal i prowadzi przez 5 kroków: wybór mapy → nazwa sesji →
baza → wysyłka/odbiór → przeglądanie bazy. Własne mapy CSV wrzucaj do
`usermaps/`.

Ręcznie:

```bash
cd app
python storage/init_database.py
python receiver/receiver.py
python simulator/simulator.py --frames 10
python tools/database_viewer.py --interval 2
```

## Jak to płynie

```text
simulator.py ──TCP──> tcp_server.py ──> stream_framer.py ──> nmea_parser.py
                                                                │
                                   normalizer.py ──> database_writer.py ──> SQLite
                                                                │
                                 database_viewer.py <───────────┘
                                 backup_database.py ──> data/backups/
```

## Struktura

```text
app/
  simulator/   generator NMEA i klient TCP
  receiver/    serwer TCP, framer, parser, normalizacja
  storage/     schemat, zapis, odczyt, kopie zapasowe
  tools/       podgląd bazy, konwerter CSV, demo
  common/      konfiguracja, logi, rekordy, terminal
  docs/        ściągawki i opis architektury
usermaps/      własne mapy CSV użytkownika
run_demo.bat   launcher demo dwuklikiem
```

## Wymagania

- Python **3.10+**
- standardowa biblioteka, zero zależności
- Windows / Linux / macOS

## Dokumentacja

- [`app/README.md`](app/README.md) — uruchamianie i konfiguracja
- [`app/docs/system_overview.md`](app/docs/system_overview.md) — architektura i baza
- [`app/docs/workflow_cheatsheet.md`](app/docs/workflow_cheatsheet.md) — krok po kroku
- [`app/docs/nmea_reference.md`](app/docs/nmea_reference.md) — pola NMEA
- [`app/CHANGELOG.md`](app/CHANGELOG.md) — historia zmian

## Ograniczenia prototypu

- tylko `GGA`, `DPT`, `DBT`,
- transport wyłącznie TCP (UDP/COM przewidziane, niezrobione),
- brak map i dashboardów graficznych,
- baza rośnie bez limitu — rób kopie (`backup_database.py --keep N`).

```text
  ~~~  to tylko prototyp  ~~~
```
