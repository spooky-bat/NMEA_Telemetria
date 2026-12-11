# NMEA Telemetria - prototyp

Prototyp systemu telemetrycznego NMEA 0183: symulator nadajnika, odbiornik TCP,
parser, normalizacja danych i zapis do SQLite.

**Status:** Etap 3 z `PLAN.md` ukończony - wspólna konfiguracja, logowanie,
warstwa bazy danych oraz rzeczywista transmisja TCP między dwoma niezależnymi
procesami. Symulator wysyła na razie czytelne porcje testowe; generator zdań
NMEA i parser pojawią się w etapach 4-5.

## Wymagania

- Python 3.10 lub nowszy.
- Brak zewnętrznych bibliotek - całość korzysta ze standardowej biblioteki.

## Struktura

```text
app/
├── common/             # wspólne moduły dla wszystkich programów
│   ├── config.py       # loader config/settings.json
│   ├── logging_setup.py# konfiguracja logów do terminala i logs/
│   ├── shutdown.py     # obsługa Ctrl+C i sygnałów przerwania
│   └── terminal.py     # panele ASCII, liczniki, podgląd bajtów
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

### 2. Odbiornik (terminal 1)

```bash
python receiver/receiver.py
```

Program nasłuchuje na adresie i porcie z `config/settings.json` i pokazuje
panel ze stanem połączenia, licznikiem porcji i bajtów, tempem transmisji,
ostatnią odebraną porcją, liczbą błędów i czasem pracy. Po rozłączeniu klienta
wraca do nasłuchu i czeka na kolejne połączenie. Ctrl+C kończy pracę.

Inny port lub adres:

```bash
python receiver/receiver.py --port 5001
python receiver/receiver.py --host 0.0.0.0
```

### 3. Symulator (terminal 2)

```bash
python simulator/simulator.py
```

Program łączy się z odbiornikiem, wysyła porcje danych w odstępie z konfiguracji
i pokazuje stan połączenia, liczniki, tempo, ostatnią wysłaną porcję oraz błędy.
Gdy odbiornik nie działa, symulator przechodzi w stan `RETRY` i ponawia próbę co
`reconnect_delay_s`. Ctrl+C kończy pracę.

Krótki test z limitem porcji:

```bash
python simulator/simulator.py --frames 10 --interval 0.5
```

Parametry: `--host`, `--port`, `--interval SEK`, `--frames N` (0 = bez limitu).

Kolejność uruchamiania nie jest sztywna: można najpierw uruchomić symulator,
a odbiornik później - symulator sam się połączy, gdy port zacznie nasłuchiwać.

Na etapie 3 symulator wysyła porcje testowe w postaci
`STAGE3 TEST FRAME 000001\r\n`. To celowo nie jest jeszcze zdanie NMEA, ale
dane naprawdę przechodzą przez gniazdo TCP. Generator NMEA pojawi się w etapie 4.

### 4. Podgląd bazy (terminal 3)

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
  "logging": { "level": "INFO", "directory": "logs" },
  "simulator": {
    "interval_ms": 1000,
    "connect_timeout_s": 3.0,
    "reconnect_delay_s": 2.0
  },
  "receiver": {
    "chunk_size": 4096,
    "socket_timeout_s": 0.5,
    "panel_interval_s": 0.5
  }
}
```

Sekcje `simulator` i `receiver` oraz pojedyncze klucze w nich są opcjonalne -
brakujące wartości są zastępowane domyślnymi z `simulator_config.py`
i `receiver_config.py`. Walidator odrzuci błędne typy i wartości spoza
dopuszczalnego zakresu.

## Logi

Każdy program pisze jednocześnie do terminala i do `logs/<nazwa_programu>.log`.
Programy z panelem (`receiver`, `simulator`) pokazują w terminalu tylko
ostrzeżenia i błędy, żeby nie rozbijać panelu - pełny zapis, w tym komunikaty
DEBUG, trafia do pliku. Poziomy są rozdzielone: INFO opisuje normalną pracę,
WARNING nietypowe dane lub zdarzenia, ERROR błąd działania.

## Uwagi techniczne

- Symulator i odbiornik to dwa osobne procesy. Dane płyną wyłącznie przez
  rzeczywiste gniazdo TCP na `127.0.0.1`; nie ma wspólnych funkcji ani kolejek.
- Odbiornik nie zakłada, że jedna porcja `recv` to jedno zdanie NMEA.
  Na tym etapie tylko zlicza i pokazuje surowe porcje - ramkowanie powstanie
  w etapie 5.
- Na Windows odbiornik używa `SO_EXCLUSIVEADDRUSE`, więc drugi proces nie może
  po cichu zająć tego samego portu. Próba kończy się czytelnym błędem.
- Gdy wyjście jest przekierowane do pliku lub rury, panel odświeża się rzadziej
  (co 5 s), żeby nie produkować zbędnych setek kilobajtów tekstu.
