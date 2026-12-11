# NMEA Telemetria - prototyp

Prototyp systemu telemetrycznego NMEA 0183: symulator nadajnika, odbiornik TCP,
parser, normalizacja danych i zapis do SQLite.

**Status:** Etap 1-2 z `PLAN.md` ukończony - wspólna konfiguracja, logowanie oraz
warstwa bazy danych (schemat, inicjalizacja, odczyt, podgląd). Transmisja TCP
i parser pojawią się w kolejnych etapach.

## Wymagania

- Python 3.10 lub nowszy.
- Brak zewnętrznych bibliotek - całość korzysta ze standardowej biblioteki.

## Struktura

```text
app/
├── common/             # wspólne moduły dla wszystkich programów
│   ├── config.py       # loader config/settings.json
│   └── logging_setup.py# konfiguracja logów do terminala i logs/
├── simulator/          # samodzielny program nadajnika
│   ├── simulator.py
│   ├── nmea_generator.py
│   └── simulator_config.py
├── receiver/           # samodzielny program odbiornika
│   ├── receiver.py
│   ├── tcp_server.py
│   ├── stream_framer.py
│   ├── nmea_parser.py
│   ├── normalizer.py
│   └── receiver_config.py
├── storage/            # warstwa bazy danych
│   ├── schema.sql
│   ├── init_database.py
│   ├── database_writer.py
│   ├── database_reader.py
│   └── backup_database.py
├── tools/
│   └── database_viewer.py
├── config/
│   └── settings.json
├── data/               # baza SQLite + kopie zapasowe (poza repo)
├── logs/               # pliki logów (poza repo)
├── requirements.txt
├── CHANGELOG.md
└── README.md
```

## Uruchamianie

Wszystkie polecenia wykonuj z katalogu `app/`. Każdy program jest niezależny
i uruchamia się we własnym oknie terminala.

### 1. Inicjalizacja bazy (wymagane raz, przed pierwszym odbiorem)

```bash
python storage/init_database.py
```

Program tworzy plik `data/bathymetry.db`, tabele i indeksy, a następnie
sprawdza zgodność struktury. Można go uruchamiać wielokrotnie - istniejące
pomiary nie są usuwane.

Opcjonalnie inny plik bazy (np. do testów):

```bash
python storage/init_database.py --database data/test.db
```

### 2. Podgląd bazy

Jeden obraz i wyjście:

```bash
python tools/database_viewer.py
```

Podgląd odświeżany co 3 sekundy (Ctrl+C kończy):

```bash
python tools/database_viewer.py --interval 3
```

Parametry: `--limit N` (ile ostatnich pomiarów), `--database SCIEZKA`,
`--interval SEK`.

## Konfiguracja

Wspólne ustawienia sieci, bazy i logowania znajdują się w `config/settings.json`.
Ścieżki względne (np. `data/bathymetry.db`) są liczone od katalogu `app/`,
więc projekt działa po przeniesieniu w inne miejsce.

```json
{
  "network": { "protocol": "tcp", "host": "127.0.0.1", "port": 5000 },
  "database": { "path": "data/bathymetry.db" },
  "logging": { "level": "INFO", "directory": "logs" }
}
```

Logi trafiają jednocześnie do terminala i do `logs/<nazwa_programu>.log`.
