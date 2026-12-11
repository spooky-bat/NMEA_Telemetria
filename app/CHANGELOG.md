# Changelog

## [0.4.1] - 2026-12-11

### Added
- `docs/nmea_reference.md` - ściągawka standardu NMEA 0183 dla prototypu:
  anatomia zdania, suma kontrolna z przykładem, format współrzędnych, tabela
  talkerów, pola GGA, DPT i DBT, zasada "puste pole ≠ zero", mapa na kod
  i schemat bazy oraz szybka diagnostyka zdania.
- Odnośnik do ściągawki w `README.md`.

## [0.4.0] - 2026-12-11

### Added
- `simulator/nmea_generator.py` - generator zdań NMEA 0183: GGA (pozycja, jakość
  fixa, satelity, HDOP, wysokość), DPT (głębokość i offset w metrach) oraz DBT
  (ta sama głębokość w stopach, metrach i sążniach). Suma kontrolna jest zawsze
  liczona z treści zdania, nigdy wstawiana jako placeholder.
- Konwersja stopni dziesiętnych na format NMEA `ddmm.mmmm` / `dddmm.mmmm`
  z półkulą N/S oraz E/W i zaokrąglaniem minut do 60. Współrzędna spoza
  zakresu geograficznego zatrzymuje symulator zamiast trafić do strumienia.
- Symulacja ruchu: pozycja przesuwa się o krok na komplet zdań, a głębokość
  chodzi w zadanym zakresie i zawraca na granicy.
- `verify_sentence()` - kontrola budowy zdania i sumy kontrolnej, używana przez
  symulator przed wysyłką oraz w testach.
- Parametry generatora w `config/settings.json`: `sentence_types`,
  `start_latitude`, `start_longitude`, `latitude_step`, `longitude_step`,
  `depth_start_m`, `depth_min_m`, `depth_max_m`, `depth_step_m`,
  `depth_offset_m`.

### Changed
- `simulator/simulator.py` 0.2.0 - wysyła komplet zdań NMEA zamiast porcji
  testowych, liczy komplety i zdania, pokazuje ostatnie zdanie oraz typy zdań.
  `--frames` oznacza teraz liczbę kompletów.
- `simulator/simulator_config.py` 0.2.0 - buduje `GeneratorConfig` i normalizuje
  typy zdań do wielkich liter.
- `common/config.py` 0.3.0 - walidacja parametrów generatora, w tym zakresów
  geograficznych, nieujemnych głębokości i listy typów zdań bez duplikatów.
  Funkcja `_check_number` obsługuje teraz także górny zakres i odrzuca NaN.
- `README.md` - opis generatora, przykładowe zdania i znaczenie `--frames`.

## [0.3.0] - 2026-12-11

### Added
- `common/terminal.py` - panele ASCII o stałej szerokości, formatowanie
  liczników i czasu pracy, podgląd bajtów z oznaczeniami `\r\n` oraz wskaźnik
  aktywności TX/RX gaśnie po braku ruchu.
- `common/shutdown.py` - wspólna flaga zatrzymania i obsługa Ctrl+C, SIGTERM
  oraz SIGBREAK, a także przerywalne oczekiwanie dla pętli programów.
- `receiver/tcp_server.py` - serwer TCP: nasłuch, przyjmowanie jednego
  połączenia, odbiór porcji z timeoutem, wykrywanie rozłączenia klienta.
  Na Windows używa `SO_EXCLUSIVEADDRUSE`, żeby drugi proces nie zajął portu.
- `receiver/receiver.py` - samodzielny odbiornik: pętla nasłuchu, liczniki
  połączeń, porcji i bajtów, panel statusu, powrót do nasłuchu po rozłączeniu.
- `simulator/simulator.py` - samodzielny nadajnik TCP: łączenie, wysyłka
  porcji testowych, automatyczne ponawianie połączenia, panel statusu.
- `receiver/receiver_config.py` i `simulator/simulator_config.py` - typowane
  obiekty konfiguracji budowane z `config/settings.json`.
- Parametry `--host`, `--port`, `--interval`, `--frames` w programach.

### Changed
- `common/config.py` 0.2.0 - walidacja opcjonalnych sekcji `simulator`
  i `receiver` (typy, zakresy, odrzucanie wartości logicznych w polach liczbowych).
- `common/logging_setup.py` 0.2.0 - parametr `console_level`, dzięki któremu
  programy z panelem wysyłają INFO tylko do pliku.
- `config/settings.json` - dodano sekcje `simulator` i `receiver`.
- `README.md` - opis uruchamiania odbiornika i symulatora oraz zachowania
  przy przekierowanym wyjściu.

## [0.2.0] - 2026-12-11

### Added
- `common/config.py` - wspólny loader `config/settings.json` z walidacją wartości
  i rozwiązywaniem ścieżek względnych na katalog `app/`.
- `common/logging_setup.py` - wspólna konfiguracja logowania do terminala i do
  `logs/<nazwa_programu>.log`.
- `storage/schema.sql` - tabele `measurements`, `raw_messages`, `schema_meta`
  oraz indeksy pod najczęstsze zapytania.
- `storage/init_database.py` - tworzenie bazy, weryfikacja struktury bez
  usuwania danych, opcjonalny parametr `--database`.
- `storage/database_reader.py` - funkcje odczytu: ostatnie pomiary, zakres
  czasu, liczniki, diagnostyka, połączenie tylko do odczytu.
- `tools/database_viewer.py` - terminalowy podgląd bazy z trybem odświeżania.
- Pakiety (`__init__.py`) w katalogach `common`, `storage`, `receiver`,
  `simulator`, `tools`.

### Changed
- `config/settings.json` - dodano `logging.directory`, ścieżka katalogu logów.
- `README.md` - opis uruchamiania bazy i podglądu.

## [0.1.0] - 2026-12-11

### Added
- Utworzono strukturę katalogów projektu w katalogu `app/`.
- Dodano puste pliki modułów: symulator, odbiornik, warstwa bazy danych, narzędzia.
- Dodano `config/settings.json` z podstawową konfiguracją sieci i bazy.
- Dodano `requirements.txt`, `README.md` i `CHANGELOG.md`.
- Utworzono pustą bazę `data/bathymetry.db`.
