# Ściągawka: od CSV do danych w bazie

**Dokument:** `docs/workflow_cheatsheet.md`
**Wersja:** 0.2.0
**Opis:** Krok po kroku co uruchomić, gdzie trafiają pliki, gdzie wrzucić CSV
z danymi wejściowymi i jakie przełączniki (flagi) ma każdy program.

Wszystkie polecenia wykonuj z katalogu `app/`. Każdy program uruchamiaj we
własnym oknie terminala - to osobne procesy, a nie jeden wielki skrypt.

> **Skrót dla niecierpliwych:** `python tools/demo.py` robi cały proces
> w jednym terminalu (wybór mapy, konwersja, wysyłka, odbiór, podgląd bazy).
> Poniższe sekcje opisują ten sam proces krok po kroku, ręcznie.

---

## 1. Gdzie co się zapisuje

| Co | Domyślna lokalizacja | Skąd zmienić |
|---|---|---|
| Baza danych | `app/data/bathymetry.db` | `database.path` w `config/settings.json` lub `--database` |
| Kopie zapasowe | `app/data/backups/` | `storage.backup_directory` lub `--output` |
| Logi programów | `app/logs/<program>.log` | `logging.directory` w konfiguracji |
| Schemat bazy | `app/storage/schema.sql` | plik projektu (nie ruszać ręcznie) |
| Plik CSV z danymi | `usermaps/` (demo) i `app/tools/maps/` (konwerter) | folder map lub `--maps-dir` |
| Plik zdań NMEA (`--output`) | dowolne miejsce, np. `app/tools/sentencje.txt` | opcja `--output` konwertera |

Ścieżki względne liczą się od katalogu, z którego uruchamiasz program. Jeśli
siedzisz w `app/`, to `tools/dane.csv` znaczy `app/tools/dane.csv`.

Katalogi `data/` i `logs/` są poza repozytorium - to dane robocze.

Nazwa mapy/sesji nie jest osobnym plikiem - siedzi w bazie w tabeli `surveys`.
Ustalasz ją przy starcie odbiornika (`--survey`), a wszystkie pomiary tej sesji
dostają ten sam `survey_id`.

---

## 2. Plik CSV z danymi wejściowymi

Format: trzy kolumny - szerokość, długość (stopnie dziesiętne) i głębokość
w metrach. Pierwsza linia to nagłówek (opcjonalny).

```csv
latitude,longitude,depth_m
54.35200,18.64660,12.40
54.35210,18.64670,13.10
54.35220,18.64680,12.80
```

Gdzie go położyć: swoje mapy wrzucaj do `usermaps/` w katalogu głównym
(obok `run_demo.bat`). Demo pokaże je jako `[UŻYTKOWNIK]`. Wbudowany wzorzec
to `app/tools/maps/mapa_referencyjna.csv`, oznaczony na liście jako
`[WZORZEC MAPY (demo)]`. Plik spoza folderów też zadziała, jeśli podasz
`--csv`. Konwerter `csv_to_nmea.py` nadal przegląda `tools/maps/`, a demo -
oba foldery.

Zasady:
- stopnie dziesiętne (nie `ddmm.mmmm`), minus dla S i W,
- głębokość w metrach, liczba nieujemna,
- przecinek lub średnik jako separator - jeśli średnik, zapisz plik z
  rozszerzeniem obsługiwanym przez `csv` (domyślnie przecinek; przy średniku
  otwórz plik w edytorze i podmień, albo użyj przecinka),
- zły wiersz jest pomijany z ostrzeżeniem, reszta jedzie dalej.

---

## 3. Pełny przepływ krok po kroku (dane z CSV)

### Krok 1 - raz: przygotuj bazę

```bash
python storage/init_database.py
```

Tworzy `data/bathymetry.db` z tabelami i indeksami. Można uruchamiać wielokrotnie,
istniejące dane nie znikają.

### Krok 2 - zamień CSV na zdania NMEA

Najpierw zobacz, jakie mapy leżą w `tools/maps/`:

```bash
python tools/csv_to_nmea.py --list
```

Potem uruchom konwersję - skrypt pokaże numerowaną listę i poprosi o numer:

```bash
python tools/csv_to_nmea.py --output tools/sentencje.txt
```

Jawna ścieżka (bez pytania):

```bash
python tools/csv_to_nmea.py --csv tools/maps/mapa_referencyjna.csv --output tools/sentencje.txt
```

Efekt: `tools/sentencje.txt` z liniami typu `$GPGGA,...`, `$SDDPT,...`, `$SDDBT,...`.
Każdy punkt CSV daje komplet trzech zdań. Bez `--output` wynik leci na ekran
(można przekierować `> plik.txt`).

### Krok 3 - uruchom odbiornik (terminal 1)

```bash
python receiver/receiver.py --survey "Moja_mapa"
```

Odbiornik nasłuchuje na `127.0.0.1:5000` (z konfiguracji) i zapisuje do bazy.
Wszystkie pomiary tej sesji trafią do wskazanej mapy. Bez `--survey` program
zapyta o nazwę (Enter = nazwa z datą). Zostaw go włączonego.

### Krok 4 - uruchom symulator z plikiem zdań (terminal 2)

```bash
python simulator/simulator.py --data-file tools/sentencje.txt --frames 5
```

`--frames 5` = wyślij 5 punktów (5 kompletów) i zakończ. Bez `--frames` wysyła
w kółko. Symulator łączy się z odbiornikiem przez prawdziwe TCP i przesyła
zdania z pliku.

### Krok 5 - obejrzyj dane (terminal 3, opcjonalnie w trakcie)

```bash
python tools/database_viewer.py --interval 2
```

Pokazuje liczbę pomiarów, typy (GGA/DPT/DBT), statusy i ostatnie rekordy.
Odświeża co 2 s; Ctrl+C kończy.

### Krok 6 - zrób kopię zapasową (opcjonalnie)

```bash
python storage/backup_database.py --keep 5
```

Spójna kopia do `data/backups/`, zostawia 5 najnowszych.

---

## 4. Wariant bez CSV: symulator sam generuje trasę

Jeśli nie masz pliku CSV, symulator wygeneruje własne dane (ruch pozycji
i głębokości z konfiguracji):

```bash
python storage/init_database.py           # raz
python receiver/receiver.py               # terminal 1
python simulator/simulator.py --frames 10 # terminal 2
python tools/database_viewer.py           # terminal 3
```

Różnica: pomijasz krok z `csv_to_nmea.py` i nie podajesz `--data-file`.

---

## 5. Przełączniki (flagi) wszystkich programów

### `storage/init_database.py`

| Flaga | Znaczenie |
|---|---|
| `--database SCIEZKA` | inny plik bazy (domyślnie z konfiguracji) |

### `receiver/receiver.py`

| Flaga | Znaczenie |
|---|---|
| `--host ADRES` | adres nasłuchu (domyślnie z konfiguracji) |
| `--port PORT` | port nasłuchu (domyślnie z konfiguracji) |
| `--database SCIEZKA` | inny plik bazy do zapisu |
| `--survey NAZWA` | nazwa sesji/mapy dla pomiarów; brak = pytanie lub nazwa z datą |

### `simulator/simulator.py`

| Flaga | Znaczenie |
|---|---|
| `--host ADRES` | adres odbiornika |
| `--port PORT` | port odbiornika |
| `--interval SEK` | odstęp między kompletami zdań |
| `--frames N` | ile kompletów wysłać i zakończyć; `0` = bez limitu |
| `--data-file PLIK` | odtwarzaj zdania z pliku zamiast generować |

### `tools/csv_to_nmea.py`

| Flaga | Znaczenie |
|---|---|
| `--csv PLIK` | jawny plik CSV; bez tego lista map i wybór numeru |
| `--maps-dir KATALOG` | inny folder map; domyślnie `tools/maps/` |
| `--list` | pokaż mapy i zakończ (bez konwersji) |
| `--no-header` | pierwszy wiersz to dane, nie nagłówek |
| `--output PLIK` | zapisz zdania NMEA do pliku; bez tego na ekran |

### `tools/database_viewer.py`

| Flaga | Znaczenie |
|---|---|
| `--limit N` | ile ostatnich pomiarów pokazać |
| `--database SCIEZKA` | inny plik bazy (np. kopia) |
| `--interval SEK` | odświeżanie co N sekund; bez tego jeden obraz i koniec |

### `storage/backup_database.py`

| Flaga | Znaczenie |
|---|---|
| `--database SCIEZKA` | plik bazy do kopiowania |
| `--output KATALOG` | katalog docelowy kopii |
| `--keep N` | zostaw N najnowszych kopii, usuń starsze; `0` = bez limitu |

### `tools/demo.py`

| Flaga | Znaczenie |
|---|---|
| `--csv PLIK` | mapa bez pytania o numer |
| `--database SCIEZKA` | inny plik bazy |
| `--survey NAZWA` | nazwa sesji; domyślnie nazwa pliku CSV |
| `--frames N` | ile punktów wysłać; `0` = wszystkie |
| `--interval SEK` | odstęp między punktami (domyślnie 1.0) |
| `--port PORT` | port receivera; `0` = wolny automatycznie |
| `--page-size N` | ile pomiarów na stronę w kroku 5 (domyślnie 20) |
| `--fresh` | usuń wszystkie dane z bazy przed startem (destrukcyjne) |

Demo prowadzi przez 5 kroków, każdy na czystym ekranie: 1) wybór mapy,
2) nazwa pomiaru/sesji, 3) przygotowanie bazy, 4) wysyłka i odbiór,
5) podgląd bazy - przeglądarka ze stronami: numer strony, `n` następna,
`p` poprzednia, `q` wyjście; ekran odświeża się po każdej komendzie.
Ekran kroku 4 odświeża się co 0,5 s i pokazuje na dole stale aktualizowaną
tabelę `OSTATNIE POMIARY W BAZIE`, więc widać, jak wpisy dochodzą w trakcie
wysyłki. Nazwa sesji ląduje w tabeli `surveys` (Enter = nazwa pliku CSV,
`--survey` pomija pytanie). Flaga `--fresh` czyści przed startem wszystkie
dane z wybranej bazy (pomiary, ramki, sesje) - używać świadomie.

---

## 6. Najważniejsze klucze `config/settings.json`

| Klucz | Znaczenie |
|---|---|
| `network.host`, `network.port` | domyślny adres/port odbiornika i symulatora |
| `network.protocol` | `tcp` (na razie) |
| `database.path` | domyślny plik bazy |
| `logging.level`, `logging.directory` | poziom i katalog logów |
| `simulator.interval_ms` | domyślny odstęp wysyłki |
| `simulator.sentence_types` | które zdania generować (GGA/DPT/DBT) |
| `simulator.start_latitude/longitude` | punkt startu trasowania |
| `simulator.depth_min_m/depth_max_m/depth_step_m` | zakres głębokości |
| `storage.source` | etykieta źródła w pomiarach (np. `tcp`) |
| `storage.attach_position_max_age_s` | maks. wiek pozycji GPS przypinanej do głębokości; `0` wyłącza |
| `storage.backup_directory` | domyślny katalog kopii |

---

## 7. Szybka checklista

Najszybciej: `python tools/demo.py` (wybór mapy i cały proces w jednym).

Ręcznie:
1. `python storage/init_database.py`
2. Wrzuć CSV do `app/tools/maps/` (np. `moja_mapa.csv`).
3. `python tools/csv_to_nmea.py --list` - sprawdź, czy mapa jest na liście.
4. `python tools/csv_to_nmea.py --output tools/sentencje.txt` - wybierz numer mapy.
5. `python receiver/receiver.py --survey "Moja_mapa"` (terminal 1)
6. `python simulator/simulator.py --data-file tools/sentencje.txt --frames 5` (terminal 2)
7. `python tools/database_viewer.py --interval 2` (terminal 3)
8. `python storage/backup_database.py --keep 5` (kiedy chcesz kopię)

Skrót: zamiast kroków 3-4 możesz podać jawnie
`--csv tools/maps/moja_mapa.csv`.

Baza: `app/data/bathymetry.db`. Kopie: `app/data/backups/`. Logi: `app/logs/`.
