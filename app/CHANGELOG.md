# Changelog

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
