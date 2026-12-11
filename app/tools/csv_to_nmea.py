"""
Module: csv_to_nmea.py
Version: 0.2.2
Description: Konwerter pliku CSV (szerokość, długość, głębokość) na zdania NMEA
0183 (GGA, DPT, DBT). Potrafi pokazać mapy z folderu tools/maps/ i pozwolić
wybrać jedną do przetworzenia. Korzysta z funkcji z nmea_generator.py.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

# Dodanie katalogu projektu do ścieżki importów, aby móc użyć modułu nmea_generator
# (generowanie prawdziwych sum kontrolnych, formatowanie zdań itp.)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from simulator.nmea_generator import (  # noqa: E402
    build_dbt_sentence,
    build_dpt_sentence,
    build_gga_sentence,
)

# Domyślny folder z mapami: tools/maps/ obok tego skryptu. Użytkownik może
# wrzucać tam wiele plików CSV w formacie mapa_referencyjna.csv.
DEFAULT_MAPS_DIR = Path(__file__).resolve().parent / "maps"


def list_map_files(maps_dir: Path) -> list[Path]:
    """Zwraca posortowaną listę plików .csv z folderu map.

    Zwracamy tylko pliki, nie katalogi. Gdy folder nie istnieje, zwracamy
    pustą listę - decyzję o komunikacie zostawia wywołujący.
    """
    if not maps_dir.is_dir():
        return []
    return sorted(path for path in maps_dir.glob("*.csv") if path.is_file())


def count_data_rows(csv_path: Path) -> int | None:
    """Liczy wiersze danych w pliku CSV, z pominięciem nagłówka, jeśli jest.

    Funkcja jest lekka i nie waliduje wartości - służy tylko do pokazania
    liczby punktów na liście map. Gdy pliku nie da się odczytać, zwraca None.
    """
    try:
        with open(csv_path, newline="", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
    except OSError:
        return None

    if not rows:
        return 0

    first_cell = rows[0][0].strip().lower() if rows[0] else ""
    has_header = first_cell in {"latitude", "lat", "x", "easting"}
    data_rows = rows[1:] if has_header else rows
    return sum(1 for row in data_rows if any(cell.strip() for cell in row))


def choose_map_file(maps_dir: Path) -> Path:
    """Pokazuje listę map i prosi o wybór numeru; zwraca wybraną ścieżkę.

    Lista numerowana ułatwia wybór bez przepisywania nazw plików. Błędny numer
    powtarza pytanie, a pusty folder kończy się czytelnym wyjątkiem.
    """
    files = list_map_files(maps_dir)
    if not files:
        raise FileNotFoundError(
            f"Brak plików CSV w folderze map: {maps_dir}. "
            "Wrzuć plik w formacie mapa_referencyjna.csv albo podaj --csv."
        )

    print(f"Dostępne mapy w {maps_dir}:")
    for index, path in enumerate(files, start=1):
        points = count_data_rows(path)
        points_text = f"{points} punktów" if points is not None else "?"
        print(f"  {index}) {path.name}   ({points_text})")

    # Pusty wiersz oddziela listę map od pytania - łatwiej zauważyć, gdzie
    # trzeba wpisać numer, zwłaszcza gdy lista jest długa.
    print()

    while True:
        try:
            raw = input(f"Wybierz numer mapy [1-{len(files)}]: ").strip()
        except EOFError as error:
            raise ValueError(
                "Brak wyboru mapy (koniec wejścia). Podaj --csv lub uruchom "
                "interaktywnie."
            ) from error

        if raw.isdigit() and 1 <= int(raw) <= len(files):
            return files[int(raw) - 1]
        print(f"Nieprawidłowy wybór. Podaj liczbę od 1 do {len(files)}.")


def load_csv_rows(csv_path: Path, has_header: bool = True) -> list[dict]:
    """Wczytuje wiersze z pliku CSV.

    Zwraca listę słowników z kluczami: latitude, longitude, depth_m.
    """
    rows: list[dict] = []
    with open(csv_path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle) if has_header else csv.reader(handle)
        for row in reader:
            if has_header:
                try:
                    lat = float(row["latitude"])
                    lon = float(row["longitude"])
                    depth = float(row["depth_m"])
                except (KeyError, ValueError) as error:
                    print(
                        f"OSTRZEŻENIE: Pominięto nieprawidłowy wiersz: "
                        f"{row} ({error})",
                        file=sys.stderr,
                    )
                    continue
            else:
                # Kolejność bez nagłówka: latitude, longitude, depth_m.
                try:
                    lat = float(row[0])
                    lon = float(row[1])
                    depth = float(row[2])
                except (ValueError, IndexError) as error:
                    print(
                        f"OSTRZEŻENIE: Pominięto nieprawidłowy wiersz: "
                        f"{row} ({error})",
                        file=sys.stderr,
                    )
                    continue

            rows.append({"latitude": lat, "longitude": lon, "depth_m": depth})
    return rows


def process_row(row: dict) -> list[str]:
    """Dla jednego wiersza CSV zwraca komplet zdań NMEA (GGA + DPT + DBT).

    Korzystamy z funkcji generatora, więc każde zdanie ma prawdziwą sumę
    kontrolną i kończy się CR LF. Czas w GGA to bieżący czas UTC - symulator
    nie ma własnego zegara GPS, a odbiornik i tak stempluje czas odbioru.
    """
    lat = row["latitude"]
    lon = row["longitude"]
    depth_m = row["depth_m"]

    # GGA - pozycja, jakość fixa, satelity, HDOP, wysokość.
    gga_sentence = build_gga_sentence(lat, lon)

    # DPT - głębokość w metrach pod przetwornikiem (offset 0.0 m).
    dpt_sentence = build_dpt_sentence(depth_m, offset_m=0.0)

    # DBT - ta sama głębokość w stopach, metrach i sążniach.
    dbt_sentence = build_dbt_sentence(depth_m)

    return [gga_sentence, dpt_sentence, dbt_sentence]


def main(argv: list[str] | None = None) -> int:
    """Punkt wejścia skryptu z linii poleceń."""

    parser = argparse.ArgumentParser(
        description=(
            "Konwerter CSV -> zdania NMEA 0183 (GGA/DPT/DBT). Bez --csv "
            "skrypt pokazuje mapy z tools/maps/ i prosi o wybór."
        )
    )
    parser.add_argument(
        "--csv",
        metavar="PLIK",
        default=None,
        help="Ścieżka do pliku CSV (kolumny: latitude, longitude, depth_m).",
    )
    parser.add_argument(
        "--maps-dir",
        metavar="KATALOG",
        default=None,
        help=f"Folder z mapami CSV; domyślnie {DEFAULT_MAPS_DIR}.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Pokaż dostępne mapy (bez konwersji) i zakończ.",
    )
    parser.add_argument(
        "--no-header",
        action="store_true",
        help="Brak nagłówka w pliku CSV (pierwszy wiersz traktuj jako dane).",
    )
    parser.add_argument(
        "--output",
        metavar="PLIK",
        type=str,
        default=None,
        help="Zapisz wyjściowe zdania NMEA do tego pliku zamiast stdout.",
    )
    args = parser.parse_args(argv)

    maps_dir = Path(args.maps_dir) if args.maps_dir else DEFAULT_MAPS_DIR

    # Tryb --list: tylko podgląd zawartości folderu map.
    if args.list:
        files = list_map_files(maps_dir)
        if not files:
            print(
                f"Brak plików CSV w folderze map: {maps_dir}.", file=sys.stderr
            )
            return 1
        print(f"Dostępne mapy w {maps_dir}:")
        for index, path in enumerate(files, start=1):
            points = count_data_rows(path)
            points_text = f"{points} punktów" if points is not None else "?"
            print(f"  {index}) {path.name}   ({points_text})")
        return 0

    # Wybór pliku: jawna ścieżka z --csv albo interaktywny wybór z folderu.
    if args.csv:
        csv_path = Path(args.csv)
        if not csv_path.is_file():
            print(f"BŁĄD: plik CSV '{args.csv}' nie istnieje.", file=sys.stderr)
            return 1
    else:
        try:
            csv_path = choose_map_file(maps_dir)
        except FileNotFoundError as error:
            print(f"BŁĄD: {error}", file=sys.stderr)
            return 1
        except ValueError as error:
            print(f"BŁĄD: {error}", file=sys.stderr)
            return 1

    rows = load_csv_rows(csv_path, has_header=not args.no_header)
    if not rows:
        print("Brak poprawnych wierszy do przetworzenia.", file=sys.stderr)
        return 1

    # Przetwarzamy każdy wiersz i zbieramy zdania w jednej liście.
    all_sentences: list[str] = []
    for row in rows:
        all_sentences.extend(process_row(row))

    # Zdania z process_row zawierają już \r\n na końcu (dodawane przez
    # build_sentence). Zachowujemy je, aby były gotowe dla symulatora.
    sent_text = "\r\n".join(all_sentences) + "\r\n"

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(sent_text.encode("ascii"))
        print(
            f"Zapisano {len(all_sentences)} zdań NMEA do pliku: {output_path}",
            file=sys.stderr,
        )
    else:
        sys.stdout.buffer.write(sent_text.encode("ascii"))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
