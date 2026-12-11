# Changelog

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
