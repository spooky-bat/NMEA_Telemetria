# NMEA Telemetria - prototyp

Prototyp systemu telemetrycznego NMEA 0183: symulator nadajnika, odbiornik TCP,
parser, normalizacja danych i zapis do SQLite.

**Status:** Etap 7 z `PLAN.md` ukończony - cały prototyp działa end-to-end:
symulator wysyła zdania NMEA przez TCP, odbiornik je ramkuje, parsuje,
normalizuje i zapisuje do SQLite, a narzędzia pokazują dane i robią spójne
kopie zapasowe. Zostały tylko elementy spoza planu (np. UDP/COM).

Ściągawka standardu NMEA (pola zdań, checksum, współrzędne, mapowanie na bazę)
znajduje się w [`docs/nmea_reference.md`](docs/nmea_reference.md). Opis modułów,
przepływu danych i pełnej struktury bazy (tabele, kolumny, zapytania pod
wizualizer) jest w [`docs/system_overview.md`](docs/system_overview.md).
Praktyczna ściągawka „co uruchomić po kolei, gdzie wrzucić CSV i jakie są
flagi programów" jest w [`docs/workflow_cheatsheet.md`](docs/workflow_cheatsheet.md).

## Wymagania

- Python 3.10 lub nowszy.
- Brak zewnętrznych bibliotek - całość korzysta ze standardowej biblioteki.

## Struktura

```text
app/
├── common/             # wspólne moduły dla wszystkich programów
│   ├── config.py       # loader config/settings.json
│   ├── logging_setup.py# konfiguracja logów do terminala i logs/
│   ├── records.py      # wspólny rekord: ramka i pomiar gotowe do zapisu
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
│   ├── storage_config.py
│   └── backup_database.py
├── tools/
│   ├── database_viewer.py
│   ├── csv_to_nmea.py       # CSV -> zdania NMEA (GGA/DPT/DBT)
│   ├── demo.py              # wrapper: cały proces w jednym terminalu
│   └── maps/                # mapy CSV do konwertera
│       └── mapa_referencyjna.csv  # wzorcowy plik CSV
├── config/
│   └── settings.json
├── docs/
│   ├── nmea_reference.md      # ściągawka NMEA: GGA, DPT, DBT, checksum
│   ├── system_overview.md     # przegląd systemu i struktura bazy pod wizualizer
│   └── workflow_cheatsheet.md # krok po kroku: CSV -> baza, flagi programów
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

Program nasłuchuje na adresie i porcie z `config/settings.json`. Strumień
bajtów jest składany w kompletne zdania NMEA (także gdy jedno zdanie przyjdzie
w dwóch odczytach albo kilka zdań w jednym), a każde zdanie jest sprawdzane
i parsowane. Poprawne zdania trafiają jako pomiary do tabeli `measurements`,
a **każde** zdanie - także błędne - jako surowa ramka do `raw_messages`.
Panel pokazuje stan połączenia, liczniki porcji i bajtów, liczbę zdań
z podziałem na GGA/DPT/DBT, liczbę zapisanych pomiarów i ramek, liczbę błędów
(zła suma kontrolna, złe pola, nieznane typy, śmieci w strumieniu), ostatnie
zdanie oraz zdekodowany odczyt. Po rozłączeniu klienta wraca do nasłuchu
i czeka na kolejne połączenie. Ctrl+C kończy pracę.

Inny port, adres lub plik bazy:

```bash
python receiver/receiver.py --port 5001
python receiver/receiver.py --host 0.0.0.0
python receiver/receiver.py --database data/test.db
```

#### Sesje/mapy (`--survey`)

Przy starcie odbiornik ustala nazwę sesji, do której trafią wszystkie pomiary
danego uruchomienia:

- `--survey "Zatoka_2026"` - jawna nazwa,
- brak flagi w terminalu - program zapyta o nazwę (Enter = nazwa z datą),
- brak interakcji (np. testy) - automatyczna nazwa `sesja_YYYYMMDD_HHMMSS`.

Ta sama nazwa użyta ponownie dopisuje pomiary do istniejącej sesji, więc nie
powstają duplikaty. Panel pokazuje `SESJA`.

```bash
python receiver/receiver.py --survey "Zatoka_2026"
```

Baza musi istnieć i mieć schemat - odbiornik nie tworzy go po cichu. Jeśli
pliku brakuje, program kończy się czytelnym błędem i przypomina o uruchomieniu
`init_database.py`. Opcja `--database` jest przydatna w testach, żeby nie
mieszać danych z codzienną bazą.

### Zapis danych i łączenie pozycji

Każde zdanie jest zapisywane w jednej transakcji: surowa ramka i (jeśli zdanie
było poprawne) wynikowy pomiar. Dzięki temu w bazie zawsze można sprawdzić,
z jakiego tekstu powstał dany rekord.

Pomiar głębokości z DPT/DBT nie ma własnego czasu urządzenia. Odbiornik może
przypisać do niego ostatnią pozycję GPS, ale tylko wtedy, gdy nie jest starsza
niż `storage.attach_position_max_age_s` (domyślnie 5 s). Taka pozycja dostaje
własny znacznik `position_measured_at`, więc widać, z jakiego momentu pochodzi.
Wartość `0` wyłącza mechanizm całkowicie - wtedy pomiar głębokości ma puste
współrzędne.

### 3. Symulator (terminal 2)

```bash
python simulator/simulator.py
```

Program łączy się z odbiornikiem, buduje komplet zdań NMEA 0183 na podstawie
parametrów z konfiguracji i wysyła go w odstępie `interval_ms`. Panel pokazuje
stan połączenia, liczbę kompletów i zdań, liczbę bajtów, tempo, ostatnie zdanie
oraz błędy. Gdy odbiornik nie działa, symulator przechodzi w stan `RETRY`
i ponawia próbę co `reconnect_delay_s`. Ctrl+C kończy pracę.

Krótki test z limitem kompletów:

```bash
python simulator/simulator.py --frames 10 --interval 0.5
```

Parametry: `--host`, `--port`, `--interval SEK`, `--frames N` (0 = bez limitu),
`--data-file PLIK` (opis niżej). `--frames` oznacza liczbę kompletów zdań, a nie
pojedynczych zdań: przy domyślnych trzech typach jeden komplet to trzy ramki NMEA.

#### Odtwarzanie z pliku (`--data-file`)

Zamiast generować trasę, symulator może wysłać zdania zapisane w pliku (np.
wynik `tools/csv_to_nmea.py`):

```bash
python simulator/simulator.py --data-file sentencje.txt --frames 5
```

Plik ma po jednym zdaniu NMEA na linię. Cykl to komplet od jednego `GGA` do
następnego (czyli jeden punkt mapy: GGA + DPT + DBT). Po końcu pliku odtwarzanie
zawija się na początek, więc `--frames` działa niezależnie od długości pliku.
Przy starcie symulator sprawdza sumy kontrolne: zdania błędne są pomijane
z ostrzeżeniem, a plik bez ani jednego poprawnego zdania zatrzymuje start.
Panel w tym trybie pokazuje `DANE Z PLIKU` zamiast listy typów.

Kolejność uruchamiania nie jest sztywna: można najpierw uruchomić symulator,
a odbiornik później - symulator sam się połączy, gdy port zacznie nasłuchiwać.

Symulator generuje prawdziwe zdania z sumą kontrolną, np.:

```text
$GPGGA,023015.25,5421.1200,N,01838.7960,E,1,09,0.9,100.0,M,40.0,M,,*60
$SDDPT,12.40,0.00*60
$SDDBT,40.7,f,12.40,M,6.8,F*3C
```

Pozycja przesuwa się o `latitude_step` i `longitude_step` na komplet, a głębokość
chodzi między `depth_min_m` i `depth_max_m` i zawraca na granicy zakresu.
Wszystkie zdania jednego kompletu opisują ten sam pomiar, więc można je potem
porównać w normalizacji. Przed wysyłką symulator sprawdza sumę kontrolną każdego
zdania - błąd generatora zatrzymuje pracę zamiast wysyłać błędne dane.

### 4. Podgląd bazy (terminal 3)

Jeden obraz i wyjście:

```bash
python tools/database_viewer.py
```

Podgląd odświeżany co 3 sekundy (Ctrl+C kończy):

```bash
python tools/database_viewer.py --interval 3
```

Program pokazuje liczbę pomiarów i surowych ramek, rozkład typów
(GGA/DPT/DBT), sesje/mapy z liczbą pomiarów, statusy parsowania, czas ostatniego
zapisu, ostatnie rekordy (z kolumną `sesja`) oraz ostatnie błędy z opisem
przyczyny. Parametry: `--limit N` (ile ostatnich pomiarów), `--database
SCIEZKA`, `--interval SEK`.

### 5. Własne dane z CSV (konwerter NMEA)

Zamiast generować trasę w symulatorze, można podać własne mapy CSV
z punktami pomiarowymi i zamienić je na zdania NMEA. Mapy trzymamy w
`tools/maps/`; każdy plik ma format jak `tools/maps/mapa_referencyjna.csv`.

Podgląd dostępnych map:

```bash
python tools/csv_to_nmea.py --list
```

Wybór mapy z listy i konwersja:

```bash
python tools/csv_to_nmea.py --output tools/sentencje.txt
```

Skrypt wypisze numerowaną listę plików z `tools/maps/` (z liczbą punktów)
i poprosi o numer. Jawna ścieżka działa bez pytania:

```bash
python tools/csv_to_nmea.py --csv tools/maps/mapa_referencyjna.csv --output tools/sentencje.txt
```

Plik CSV ma trzy kolumny: `latitude,longitude,depth_m` (stopnie dziesiętne
i głębokość w metrach). Pierwsza linia to nagłówek; przy pliku bez nagłówka
dodaj `--no-header`. Konwerter tworzy dla każdego punktu komplet GGA + DPT +
DBT z prawdziwą sumą kontrolną. Zły wiersz jest pomijany z ostrzeżeniem,
brak pliku lub pusty folder kończy się czytelnym błędem. Wynik (`--output`
lub stdout) to gotowe zdania NMEA z końcówkami CR LF, które można wysłać przez
symulator. Inny folder map: `--maps-dir KATALOG`.

### 6. Kopia zapasowa (terminal 4)

```bash
python storage/backup_database.py
```

Program tworzy spójną kopię bazy przez mechanizm backupu SQLite (nie kopiuje
pliku w trakcie zapisu), zapisuje ją w `data/backups/` z datą i godziną
w nazwie, sprawdza `PRAGMA integrity_check` i raportuje liczbę pomiarów oraz
ramek. Istniejąca kopia nigdy nie jest nadpisywana - kolizja w tej samej
sekundzie dostaje sufiks `_2`.

Opcje:

```bash
python storage/backup_database.py --keep 10
python storage/backup_database.py --database data/test.db --output data/backups
```

`--keep N` zostawia N najnowszych kopii i usuwa starsze (0 = bez limitu).
Bez `--keep` nic nie jest usuwane. Kopia jest pełnym plikiem SQLite - można ją
otworzyć tym samym podglądem przez `--database`.

### 7. Demonstracja jednym poleceniem (`tools/demo.py`)

Wrapper prowadzi cały proces w jednym terminalu: wybór mapy CSV, konwersja na
NMEA, wysyłka przez symulator, odbiór i zapis, na końcu podgląd bazy.
Sender i receiver działają w tle jako osobne procesy połączone prawdziwym TCP,
a ekran pokazuje dwie sekcje z nagłówkami `SENDER` i `RECEIVER`.

```bash
python tools/demo.py
```

Można też uruchomić dwuklikiem plik `run_demo.bat` w katalogu głównym
repozytorium (obok `app/`). Otwiera on terminal, wchodzi do `app/`, startuje
demo i po zakończeniu czeka na klawisz, żeby okno nie zniknęło.

Demo prowadzi przez pięć kroków, każdy na czystym ekranie:

1. `KROK 1: WYBÓR MAPY` - lista map z `usermaps/` (obok `run_demo.bat`,
   `[UŻYTKOWNIK]`) oraz z `tools/maps/` (wbudowany `[WZORZEC MAPY (demo)]`),
2. `KROK 2: NAZWA POMIARU / SESJI` - nazwa sesji (Enter = nazwa pliku CSV;
   `--survey` pomija pytanie),
3. `KROK 3: PRZYGOTOWANIE BAZY` - inicjalizacja bazy i pliku zdań;
   z flagą `--fresh` dodatkowo czyści wszystkie dane (pomiary, ramki, sesje),
4. `KROK 4: WYSYŁKA I ODBIÓR` - odbiornik i symulator w tle, panel na żywo,
5. `KROK 5: PODGLĄD BAZY` - przeglądarka bazy ze stronami (domyślnie po 20
   pomiarów). Wpisujesz numer strony, `n` = następna, `p` = poprzednia,
   `q` = wyjście. Ekran odświeża się po każdej komendzie.

Program nie powiela logiki - wywołuje istniejące programy. Nazwa trafia do
tabeli `surveys` i wszystkie pomiary tej sesji dostają ten sam `survey_id`.

Ekran odświeża się co 0,5 s i składa się z trzech części: `SENDER`, `RECEIVER`
oraz stale widocznej tabeli `OSTATNIE POMIARY W BAZIE`, która rośnie w trakcie
transmisji. Domyślny odstęp między punktami to 1 s (`--interval`), żeby dokładnie
widzieć, jak kolejne zdania dochodzą do bazy. W sekcji `RECEIVER` pokazujemy
też ostatnio odebrane zdanie.

Parametry (przydatne do automatyzacji):

```bash
python tools/demo.py --csv tools/maps/mapa_referencyjna.csv --frames 5
python tools/demo.py --database data/test.db --survey "Moja_mapa"
python tools/demo.py --interval 0.1 --port 5000
```

| Flaga | Znaczenie |
|---|---|
| `--csv PLIK` | mapa bez pytania o numer |
| `--database SCIEZKA` | inny plik bazy (domyślnie z konfiguracji) |
| `--survey NAZWA` | nazwa sesji; domyślnie nazwa pliku CSV |
| `--frames N` | ile punktów wysłać; `0` = wszystkie |
| `--interval SEK` | odstęp między punktami (domyślnie 1.0) |
| `--port PORT` | port receivera; `0` = wolny automatycznie |
| `--page-size N` | ile pomiarów na stronę w kroku 5 (domyślnie 20) |
| `--fresh` | usuń całe dane z wybranej bazy przed startem (destrukcyjne) |

Przykład czystego testu na domyślnej bazie:

```bash
python tools/demo.py --csv tools/maps/mapa_referencyjna.csv --survey "MapaTest3" --fresh
```

## Konfiguracja

Wspólne ustawienia sieci, bazy i logowania znajdują się w `config/settings.json`.
Ścieżki względne (np. `data/bathymetry.db`) są liczone od katalogu `app/`,
więc projekt działa po przeniesieniu w inne miejsce.

```json
{
  "network": { "protocol": "tcp", "host": "127.0.0.1", "port": 5000 },
  "database": { "path": "data/bathymetry.db" },
  "storage": {
    "source": "tcp",
    "attach_position_max_age_s": 5.0,
    "backup_directory": "data/backups"
  },
  "logging": { "level": "INFO", "directory": "logs" },
  "simulator": {
    "interval_ms": 1000,
    "connect_timeout_s": 3.0,
    "reconnect_delay_s": 2.0,
    "sentence_types": ["GGA", "DPT", "DBT"],
    "start_latitude": 54.352,
    "start_longitude": 18.6466,
    "latitude_step": 0.00005,
    "longitude_step": 0.00008,
    "depth_start_m": 12.0,
    "depth_min_m": 5.0,
    "depth_max_m": 30.0,
    "depth_step_m": 0.4,
    "depth_offset_m": 0.0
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
  `stream_framer.py` skleja bajty i tnie strumień po LF, więc działa zarówno
  przy zdaniu rozłożonym na dwa odczyty, jak i przy kilku zdaniach w jednym.
- Parser ma własną kopię funkcji sumy kontrolnej - działa w innym procesie niż
  generator i nie importuje warstwy symulatora. Dzięki temu odbiornik nie ufa
  sumie z nadajnika, tylko liczy ją samodzielnie.
- Brak danych w NMEA trafia do bazy jako `NULL`, a zmierzone zero zostaje
  zerem. Dotyczy to współrzędnych, głębokości i czasów - podmiana braku na 0
  byłaby zmyśleniem pomiaru.
- Tabela `raw_messages` przechowuje każde odebrane zdanie wraz ze statusem
  parsowania, także te z błędną sumą kontrolną lub nieobsługiwanym typem.
  Tabela `measurements` zawiera tylko poprawne, znormalizowane pomiary
  i wskazuje na swoją surową ramkę przez `raw_message_id`.
- Tabela `surveys` grupuje pomiary w nazwane sesje/mapy. Każdy pomiar wskazuje
  swoją sesję przez `measurements.survey_id`; sesję ustala odbiornik przy
  starcie (`--survey`, pytanie w terminalu albo nazwa z datą).
- Kopia zapasowa korzysta z `sqlite3.Connection.backup`, a nie z kopiowania
  pliku. Dzięki temu kopia jest spójna także wtedy, gdy odbiornik właśnie
  zapisuje dane (również w trybie WAL).
- Generator NMEA nie zna sieci, a symulator nie zna szczegółów formatu zdań.
  Dzięki temu ten sam generator można podłączyć później do UDP albo portu COM.
- Suma kontrolna liczy się z treści zdania między `$` i `*`. Symulator sprawdza
  ją ponownie przed wysyłką, więc do odbiornika nie trafia zdanie z błędnym
  checksumem.
- Na Windows odbiornik używa `SO_EXCLUSIVEADDRUSE`, więc drugi proces nie może
  po cichu zająć tego samego portu. Próba kończy się czytelnym błędem.
- Gdy wyjście jest przekierowane do pliku lub rury, panel odświeża się rzadziej
  (co 5 s), żeby nie produkować zbędnych setek kilobajtów tekstu.
