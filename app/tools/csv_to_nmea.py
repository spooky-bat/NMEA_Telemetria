"""
Module: csv_to_nmea.py
Version: 0.1.0
Description: Konwerter pliku CSV (szerokość, długość, głębokość) na zdania NMEA 0183
(GGA, DPT, DBT). Przydatny do wczytywania własnych danych pomiarowych i przesłania
ich przez symulator do odbiornika TCP.

Korzysta z funkcji z nmea_generator.py w ramach tego samego projektu.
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


def parse_csv_argument(value: str) -> str:
    """Sprawdza, czy plik istnieje i zwraca jego ścieżkę."""
    p = Path(value)
    if not p.is_file():
        msg = f"Plik CSV '{value}' nie istnieje"
        raise argparse.ArgumentTypeError(msg)
    return value


def load_csv_rows(csv_path: Path, has_header: bool = True) -> list[dict]:
    """Wczytuje wiersze z pliku CSV.

    Returns list of dicts with keys: latitude, longitude, depth_m.
    """
    rows: list[dict] = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f) if has_header else csv.reader(f)
        for row in reader:
            if has_header:
                # DictReader zwraca słowniki po nagłówkach
                try:
                    lat = float(row["latitude"])
                    lon = float(row["longitude"])
                    depth = float(row["depth_m"])
                except (KeyError, ValueError) as e:
                    print(
                        f"OSTRZEŻENIE: Pominięto nieprawidłowy wiersz: {row} ({e})",
                        file=sys.stderr,
                    )
                    continue
            else:
                # csv.reader zwraca listy; oczekujemy kolejności: latitude, longitude, depth_m
                try:
                    lat = float(row[0])
                    lon = float(row[1])
                    depth = float(row[2])
                except (ValueError, IndexError) as e:
                    print(
                        f"OSTRZEŻENIE: Pominięto nieprawidłowy wiersz: {row} ({e})",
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

    # 1) GGA - pozycja, jakość fixa, satelity, HDOP, wysokość.
    gga_sentence = build_gga_sentence(lat, lon)

    # 2) DPT - głębokość w metrach pod przetwornikiem (offset 0.0 m).
    dpt_sentence = build_dpt_sentence(depth_m, offset_m=0.0)

    # 3) DBT - ta sama głębokość w stopach, metrach i sążniach.
    dbt_sentence = build_dbt_sentence(depth_m)

    return [gga_sentence, dpt_sentence, dbt_sentence]


def main(argv: list[str] | None = None) -> int:
    """Punkt wejścia skryptu z linii poleceń."""

    parser = argparse.ArgumentParser(
        description="Konwerter CSV -> zdania NMEA 0183 (GGA/DPT/DBT)."
    )
    parser.add_argument(
        "--csv",
        metavar="PLIK",
        type=parse_csv_argument,
        help="Ścieżka do pliku CSV z danymi (kolumny: latitude, longitude, depth_m).",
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

    # Wczytaj dane CSV
    rows = load_csv_rows(Path(args.csv), has_header=not args.no_header)
    if not rows:
        print("Brak poprawnych wierszy do przetworzenia.", file=sys.stderr)
        return 1

    # Przetwórz każdy wiersz i zebierz zdania
    all_sentences: list[str] = []
    for row in rows:
        sentences = process_row(row)
        all_sentences.extend(sentences)

    # Wyświetl lub zapisz
    output_path: Path | None = None
    if args.output:
        output_path = Path(args.output)
        # Utwórz katalog nadrzędny, jeśli nie istnieje
        output_path.parent.mkdir(parents=True, exist_ok=True)

    # Zdania z process_row zawierają już \r\n na końcu (dodawane przez build_sentence).
    # Chcemy je zachować, aby były gotowe do natychmiastowego użycia przez symulator.
    sent_text = "\r\n".join(all_sentences) + "\r\n"

    if output_path:
        output_path.write_bytes(sent_text.encode("ascii"))
        print(
            f"Zapisano {len(all_sentences)} zdań NMEA do pliku: {output_path}",
            file=sys.stderr,
        )
    else:
        # Wyświetl na stdout gotowe zdania NMEA z kończącym się \r\n
        sys.stdout.buffer.write(sent_text.encode("ascii"))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())