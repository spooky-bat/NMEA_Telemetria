# Changelog

## [0.19.1] - 2026-12-11

### Docs
- `README.md` w katalogu głównym repozytorium - krótki opis prototypu dla
  GitHuba: ASCII-baner, przepływ danych, szybki start, struktura i ograniczenia.

## [0.19.0] - 2026-12-11

### Added
- `usermaps/` w katalogu głównym (obok `run_demo.bat`) - miejsce na własne mapy
  CSV użytkownika, z krótkim `README.txt` opisującym format.
- `tools/demo.py` 0.7.0 - lista map łączy `usermaps/` (`[UŻYTKOWNIK]`) oraz
  wbudowany wzorzec z `tools/maps/` (`[WZORZEC MAPY (demo)]`); pokazuje oba
  foldery i podpowiada, gdzie wrzucać własne pliki.

### Changed
- Wzorcowy plik `tools/maps/rzeczywista_mapa.csv` przemianowany na
  `tools/maps/mapa_referencyjna.csv`; zaktualizowane odnośniki w dokumentacji.
- `tools/csv_to_nmea.py` 0.2.2 - komunikaty i komentarze wskazują nową nazwę
  pliku wzorcowego.

### Docs
- `README.md`, `docs/workflow_cheatsheet.md` i `run-demobat-readme.txt` - opis
  folderu `usermaps/`, etykiet map i nowej nazwy wzorca.

## [0.18.0] - 2026-12-11

### Added
- `tools/demo.py` 0.6.0 - flaga `--fresh`: przed startem czyści wybraną bazę
  (pomiary, ramki, sesje), zeruje liczniki AUTOINCREMENT i próbuje odzyskać
  miejsce przez VACUUM. Krok 3 pokazuje, że czyszczenie wykonano.

### Docs
- `README.md`, `docs/workflow_cheatsheet.md` i `run-demobat-readme.txt` - opis
  `--fresh` i przykład czystego testu.

## [0.17.0] - 2026-12-11

### Added
- `storage/database_reader.py` 0.4.0 - `fetch_measurements_page()`: stronicowany
  odczyt pomiarów z limitem i offsetem, z opcjonalnym porządkiem malejącym.
- `tools/demo.py` 0.5.0 - krok 5 to przeglądarka bazy ze stronami (domyślnie
  po 20): numer strony, `n` następna, `p` poprzednia, `q` wyjście. Ekran
  odświeża się po każdej komendzie. Flaga `--page-size N`.

### Docs
- `README.md`, `docs/workflow_cheatsheet.md` i `run-demobat-readme.txt` - opis
  przeglądania bazy na stronach.

## [0.16.0] - 2026-12-11

### Added
- `run_demo.bat` 0.1.0 w katalogu głównym repozytorium - dwuklik uruchamia
  demo w terminalu: wchodzi do `app/`, wybiera `py -3` albo `python`,
  przekazuje argumenty, a po zakończeniu czeka na klawisz. Czytelny komunikat,
  gdy brak Pythona lub katalogu `app/`.

### Docs
- `README.md` - informacja o uruchamianiu demo dwuklikiem.

## [0.15.1] - 2026-12-11

### Fixed
- `tools/csv_to_nmea.py` 0.2.1 - pusta linia między listą map a pytaniem
  o numer, żeby wyraźnie oddzielić listę od miejsca wyboru (dotyczy też
  kroku 1 w `tools/demo.py`).

## [0.15.0] - 2026-12-11

### Changed
- `tools/demo.py` 0.4.0 - demo prowadzi teraz przez numerowane kroki, każdy
  na czystym ekranie: `KROK 1: WYBÓR MAPY`, `KROK 2: NAZWA POMIARU / SESJI`,
  `KROK 3: PRZYGOTOWANIE BAZY`, `KROK 4: WYSYŁKA I ODBIÓR`,
  `KROK 5: PODGLĄD BAZY`. Ekran czyści się także na starcie programu.

### Docs
- `README.md` i `docs/workflow_cheatsheet.md` - opis pięciu kroków demo.

## [0.14.0] - 2026-12-11

### Added
- `tools/demo.py` 0.3.0 - jawny krok `NAZWA POMIARU / SESJI`: po wyborze mapy
  program pyta o nazwę (Enter = nazwa pliku CSV), a `--survey` pomija pytanie.
  Nazwa trafia do tabeli `surveys` i wiąże wszystkie pomiary sesji przez
  `survey_id`.

### Docs
- `README.md` i `docs/workflow_cheatsheet.md` - opis kroku nazwy pomiaru.

## [0.13.0] - 2026-12-11

### Changed
- `tools/demo.py` 0.2.0 - wolniejsze domyślne tempo (`--interval` 1.0 s), żeby
  wyraźnie widzieć przesyłane punkty. Na dole ekranu stale widoczna tabela
  `OSTATNIE POMIARY W BAZIE` (max 8), odświeżana wraz z resztą ekranu co 0,5 s.
  W sekcji `RECEIVER` pokazywane jest ostatnio odebrane zdanie.

### Docs
- `README.md` i `docs/workflow_cheatsheet.md` - opis tabeli na żywo i tempa.

## [0.12.0] - 2026-12-11

### Added
- `tools/demo.py` 0.1.0 - terminalowy wrapper na cały system w jednym oknie:
  wybór mapy CSV, konwersja na NMEA, uruchomienie odbiornika i symulatora jako
  osobnych procesów po TCP, podgląd na żywo w sekcjach `SENDER` i `RECEIVER`
  oraz końcowy podgląd bazy. Nie duplikuje logiki, nie zmienia architektury.
  Flagi: `--csv`, `--database`, `--survey`, `--frames`, `--interval`, `--port`.

### Docs
- `README.md` - sekcja o demo i tabela flag.
- `docs/workflow_cheatsheet.md` - skrót `python tools/demo.py`, tabela flag.
- `docs/system_overview.md` - wrapper w spisie elementów.

## [0.11.1] - 2026-12-11

### Docs
- `README.md` - dopisany opis tabeli `surveys` i powiązania przez `survey_id`.
- `docs/nmea_reference.md` - informacja, że `survey_id` nie pochodzi ze zdania
  NMEA, tylko z nazwy sesji nadanej przez odbiornik.

## [0.11.0] - 2026-12-11

### Added
- Tabela `surveys` (sesje/mapy): `name` unikalna, `description`, `created_at`.
- Kolumna `measurements.survey_id` (klucz obcy do `surveys`, `ON DELETE SET
  NULL`) oraz indeks `idx_measurements_survey_id`.
- `receiver/receiver.py` 0.5.0 - flaga `--survey NAZWA`: przy starcie ustala
  nazwę sesji (jawna flaga, pytanie w terminalu albo nazwa z datą), tworzy lub
  odnajduje wpis w `surveys` i przypisuje wszystkie pomiary do tej sesji.
  Panel pokazuje `SESJA`, log zawiera nazwę sesji.
- `storage/init_database.py` 0.2.0 - migracja starszych baz: tworzy `surveys`
  i dokłada `survey_id`, nie ruszając danych; raport pokazuje liczbę sesji.
- `storage/database_writer.py` 0.2.0 - `create_or_get_survey()`, zapis
  `survey_id` przy pomiarze, wymagana tabela `surveys`.
- `storage/database_reader.py` 0.3.0 - odczyty dociągają `survey_name`,
  `fetch_survey_counts()` i liczniki sesji w diagnostyce.
- `tools/database_viewer.py` 0.3.0 - kolumna `sesja` i wiersz `Sesje (mapy)`.

### Changed
- `common/records.py` 0.2.0 i `receiver/normalizer.py` 0.2.0 - rekord pomiaru
  niesie opcjonalny `survey_id`.
- `storage/schema.sql` 0.2.0 - nowa tabela i kolumna.

## [0.10.0] - 2026-12-11

### Added
- `tools/maps/` - folder na mapy CSV; wzorzec `rzeczywista_mapa.csv`
  przeniesiony z `tools/` do `tools/maps/`.
- `tools/csv_to_nmea.py` 0.2.0 - bez `--csv` skrypt skanuje `tools/maps/`,
  pokazuje numerowaną listę plików z liczbą punktów i prosi o wybór mapy.
  Nowe flagi `--list` (sam podgląd) i `--maps-dir KATALOG` (inny folder).
  Pusty folder, brak pliku i błędny wybór kończą się czytelnym komunikatem.

### Changed
- `README.md` i `docs/workflow_cheatsheet.md` - nowa lokalizacja map,
  przykłady z wyborem mapy oraz rozszerzona tabela flag konwertera.

## [0.9.0] - 2026-12-11

### Added
- `simulator/simulator.py` 0.3.0 - przełącznik `--data-file PLIK`: symulator
  odtwarza zdania NMEA z pliku zamiast generować własne. Plik walidowany przy
  starcie (złe sumy kontrolne odrzucane z ostrzeżeniem, pusty/bez poprawnych
  zdań kończy start błędem). Zdania grupowane w cykle po GGA, z zawijaniem na
  końcu, więc `--frames` działa niezależnie od długości pliku. Panel pokazuje
  źródło: `DANE Z PLIKU`.
- `docs/workflow_cheatsheet.md` - ściągawka: gdzie trafiają pliki, gdzie położyć
  CSV, krok po kroku od CSV do bazy oraz tabela flag wszystkich programów.

## [0.8.0] - 2026-12-11

### Added
- `tools/csv_to_nmea.py` - konwerter pliku CSV (`latitude,longitude,depth_m`)
  na zdania NMEA 0183: GGA (pozycja), DPT i DBT (głębokość). Każde zdanie ma
  prawdziwą sumę kontrolną i kończy się CR LF, gotowe do wysłania przez
  symulator. Obsługuje `--csv`, `--no-header`, `--output`; zły wiersz jest
  pomijany z ostrzeżeniem, brak pliku kończy się czytelnym błędem.
- `tools/rzeczywista_mapa.csv` - referencyjny plik CSV z pięcioma punktami
  (54.3520 N, 18.6466 E) i głębokością 12.4-13.5 m, wejście do konwertera.

## [0.7.1] - 2026-12-11

### Added
- `docs/system_overview.md` - przegląd gotowych modułów, przepływ danych,
  uruchamianie oraz pełny opis struktury bazy: tabele, kolumny, indeksy,
  statusy, zasady zapisu i gotowe zapytania SQL pod wizualizer.
- Odnośnik do nowego dokumentu w `README.md`.

## [0.7.0] - 2026-12-11

### Added
- `storage/backup_database.py` - kopia zapasowa przez
  `sqlite3.Connection.backup`: nazwa z datą i godziną, brak nadpisywania,
  kontrola `PRAGMA integrity_check`, liczniki pomiarów i ramek, opcjonalny
  limit zachowywanych kopii (`--keep`), czytelne błędy i kod wyjścia.
- `storage/database_reader.py` 0.2.0 - liczniki typów pomiarów
  (`fetch_type_counts`) i ostatnie błędne ramki (`fetch_recent_raw_errors`);
  diagnostyka zwraca teraz typy i błędy.
- `tools/database_viewer.py` 0.2.0 - rozkład typów, statusy ramek, sekcja
  ostatnich błędów z opisem przyczyny.
- `data/backups/` - katalog kopii zapasowych (poza repo, z `.gitkeep`).

### Changed
- `receiver/receiver.py` 0.4.0 - tempo przetwarzania w zdaniach/s w panelu,
  liczniki zapisu w podsumowaniu logu, wpis diagnostyczny o źródle danych
  i przypisywaniu pozycji przy starcie.
- `common/config.py` 0.5.0 - walidacja `storage.backup_directory`.
- `storage/storage_config.py` 0.2.0 - ścieżka katalogu kopii z konfiguracji.
- `config/settings.json` - `storage.backup_directory`.
- `README.md` - opis kopii zapasowej, rozszerzonego podglądu i diagnostyki.

## [0.6.0] - 2026-12-11

### Added
- `receiver/normalizer.py` - wspólny rekord pomiaru: głębokość zawsze w metrach,
  współrzędne w stopniach dziesiętnych, czasy w ISO 8601 UTC, brak danych jako
  `None`. GGA aktualizuje tracker pozycji, DPT/DBT mogą dostać ostatnią pozycję
  GPS tylko w zadanym wieku i z osobnym `position_measured_at`.
- `storage/database_writer.py` - zapis surowej ramki i pomiaru w jednej
  transakcji, parametryzowany SQL, wykrywanie braku schematu, licznik pomiarów.
- `storage/storage_config.py` - ścieżka bazy, nazwa źródła i wiek pozycji
  z sekcji `database` i `storage`.
- `common/records.py` - wspólny kontrakt `RawMessageRecord` i
  `MeasurementRecord` między normalizatorem a warstwą bazy, bez wzajemnych
  importów.
- Opcja `--database` w odbiorniku - pozwala zapisywać do innego pliku, np.
  w testach.
- `peek_sentence_type()` w parserze - rozpoznaje typ zdania także wtedy, gdy
  suma kontrolna jest błędna, żeby zapisać to w diagnostyce.

### Changed
- `receiver/receiver.py` 0.3.0 - pełny łańcuch: TCP -> framer -> parser ->
  normalizator -> SQLite. Każde zdanie trafia do `raw_messages`, poprawne
  dodatkowo do `measurements`. Panel pokazuje liczbę zapisanych pomiarów
  i ramek oraz błędy zapisu. Start bez zainicjalizowanej bazy kończy się
  czytelnym błędem.
- `common/config.py` 0.4.0 - walidacja opcjonalnej sekcji `storage`.
- `config/settings.json` - sekcja `storage` z `source` i
  `attach_position_max_age_s`.
- `docs/nmea_reference.md` 0.3.0 - normalizator i writer oznaczone jako gotowe.
- `README.md` - opis zapisu, przypisywania pozycji i opcji `--database`.

## [0.5.0] - 2026-12-11

### Added
- `receiver/stream_framer.py` - składa strumień TCP w kompletne zdania NMEA:
  obsługuje zdanie rozłożone na kilka odczytów, kilka zdań w jednym odczycie,
  śmieci przed `$`, puste linie i LF bez CR. Zdania przekraczające limit
  82 znaków oraz śmieci są odrzucane i liczone. Bufor bez końca linii jest
  przycinany, więc uszkodzony strumień nie rośnie w pamięci bez końca.
- `receiver/nmea_parser.py` - parser zdania: sprawdza strukturę i sumę
  kontrolną, rozpoznaje talker i typ, dekoduje GGA, DPT i DBT do typowanych
  rekordów (`GgaData`, `DptData`, `DbtData`). Puste pola zostają jako `None`,
  a błędy są rozdzielone na `ChecksumError`, `FieldError` i
  `UnsupportedSentence`.
- Konwersja współrzędnych NMEA na stopnie dziesiętne z kontrolą formatu,
  zakresu i zgodności półkuli z osią.
- `handle_sentence()` i `describe_reading()` w odbiorniku - przetwarzanie
  i czytelny opis zdania, wydzielone z pętli, żeby dały się testować bez sieci.

### Changed
- `receiver/receiver.py` 0.2.0 - odbiornik używa framera i parsera, liczy
  zdania z podziałem na GGA/DPT/DBT, błędy sumy kontrolnej, błędne pola,
  nieznane typy oraz śmieci w strumieniu. Panel pokazuje ostatnie zdanie
  i zdekodowany odczyt; podsumowanie w logu zawiera pełne liczniki.
- `docs/nmea_reference.md` 0.2.0 - framer i parser oznaczone jako gotowe,
  z nazwami funkcji wejściowych.
- `README.md` - opis działania odbiornika z framerem i parserem.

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
