# NMEA Telemetria - prototyp

Szkielet projektu telemetrycznego NMEA 0183: symulator nadajnika, odbiornik TCP,
parser, normalizacja danych i zapis do SQLite.

Status: **krok zerowy - tylko struktura katalogów i pliki szkieletowe.**

## Struktura

```text
app/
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

Opisy uruchamiania zostaną uzupełnione po implementacji poszczególnych etapów z `PLAN.md`.
