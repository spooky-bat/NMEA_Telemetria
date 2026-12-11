"""
Module: database_viewer.py
Version: 0.3.0
Description: Samodzielne narzędzie diagnostyczne do podglądu zawartości bazy
w terminalu. Pokazuje liczniki pomiarów i ramek, rozkład typów i statusów,
sesje/mapy, ostatni zapis, ostatnie rekordy oraz ostatnie błędy parsowania.
Nie zapisuje nic do bazy i nie zna sieci.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

# Dołączenie katalogu app/ do ścieżki importów - program ma działać
# uruchomiony bezpośrednio, bez instalowania pakietu.
APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from common.config import (  # noqa: E402  (import po modyfikacji sys.path)
    SettingsError,
    get_database_path,
    load_settings,
    resolve_path,
)
from common.logging_setup import use_utf8_output  # noqa: E402
from storage.database_reader import (  # noqa: E402
    DatabaseNotFoundError,
    fetch_latest_measurements,
    get_diagnostics,
    open_connection,
)

# Definicja kolumn tabeli pomiarów: nazwa nagłówka, szerokość i wyrównanie.
# Trzymane w jednym miejscu, żeby nagłówek i wiersze danych zawsze się zgadzały.
COLUMNS: tuple[tuple[str, int, str], ...] = (
    ("id", 4, ">"),
    ("czas odbioru", 20, "<"),
    ("typ", 5, "<"),
    ("głęb. [m]", 10, ">"),
    ("szer. geogr.", 13, ">"),
    ("dl. geogr.", 13, ">"),
    ("źródło", 10, "<"),
    ("sesja", 16, "<"),
)


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """Czyta argumenty wiersza poleceń.

    --interval przestawia narzędzie w tryb odświeżania; bez niego program
    rysuje jeden obraz i kończy pracę, co jest wygodne przy sprawdzaniu bazy
    z ręki albo w skryptach.
    """
    parser = argparse.ArgumentParser(
        description="Podgląd bazy pomiarów NMEA w terminalu."
    )
    parser.add_argument(
        "--database",
        metavar="SCIEZKA",
        help="Ścieżka pliku bazy; domyślnie wartość z config/settings.json",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=12,
        metavar="N",
        help="Ile ostatnich pomiarów pokazać (domyślnie 12)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.0,
        metavar="SEK",
        help="Odświeżanie co ile sekund; 0 = jeden raz i wyjście (domyślnie 0)",
    )
    return parser.parse_args(argv)


def format_number(value: Any, pattern: str, empty: str = "-") -> str:
    """Formatuje liczbę do kolumny tabeli; None pokazuje jako myślnik.

    Puste pole w NMEA trafia do bazy jako NULL i musi pozostać rozróżnialne
    od zera, dlatego None ma własne oznaczenie.
    """
    if value is None:
        return empty
    try:
        return format(float(value), pattern)
    except (TypeError, ValueError):
        return empty


def build_table_header() -> tuple[str, str]:
    """Buduje nagłówek tabeli i linię separatora z definicji COLUMNS.

    Dzięki wspólnemu źródłu szerokości nagłówek nie rozjedzie się z danymi,
    nawet gdy później zmienimy nazwę lub szerokość którejś kolumny.
    """
    header = " ".join(f"{name:{align}{width}}" for name, width, align in COLUMNS)
    separator = " ".join("-" * width for _, width, _ in COLUMNS)
    return header, separator


def build_measurement_rows(measurements: list[dict[str, Any]]) -> list[str]:
    """Zamienia rekordy z bazy na gotowe wiersze tekstowe tabeli."""
    rows: list[str] = []
    for record in measurements:
        rows.append(
            " ".join(
                (
                    f"{record['id']:>4}",
                    f"{record['received_at'][:20]:<20}",
                    f"{record['message_type']:<5}",
                    f"{format_number(record['depth_m'], '.2f'):>10}",
                    f"{format_number(record['latitude'], '.6f'):>13}",
                    f"{format_number(record['longitude'], '.6f'):>13}",
                    f"{(record['source'] or '-'):<10}",
                    f"{(record.get('survey_name') or '-'):<16}",
                )
            )
        )
    return rows


def build_error_lines(errors: list[dict[str, Any]]) -> list[str]:
    """Zamienia ostatnie błędne ramki na czytelne linie diagnostyczne.

    Pokazujemy identyfikator, czas, typ, status i skrócony opis błędu.
    Pełny tekst ramki zostaje w pliku logu - tutaj liczy się szybka diagnoza.
    """
    lines: list[str] = []
    for record in errors:
        detail = (record["error_detail"] or "-").replace("\r", " ").replace("\n", " ")[:48]
        lines.append(
            f" #{record['id']:<5} {record['received_at'][:19]} "
            f"{(record['sentence_type'] or '-'):<5} "
            f"{record['parse_status']:<14} {detail}"
        )
    return lines


def build_report(
    database_path: Path, limit: int, interval: float
) -> tuple[list[str], int]:
    """Buduje cały obraz terminala i zwraca go wraz z kodem wyjścia.

    Funkcja otwiera połączenie tylko do odczytu i zamyka je przed wyjściem,
    więc nie zostawia otwartego pliku, gdy użytkownik przerwie pętlę.
    """
    header = [
        "=" * 100,
        " NMEA TELEMETRIA - PODGLĄD BAZY",
        f" Baza: {database_path}",
        f" Godzina: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "=" * 100,
    ]

    try:
        connection = open_connection(database_path)
    except DatabaseNotFoundError as error:
        return header + [f" {error}", " Uruchom najpierw: python storage/init_database.py"], 1

    try:
        diagnostics = get_diagnostics(connection)
        measurements = fetch_latest_measurements(connection, limit)
    finally:
        connection.close()

    if not diagnostics["initialized"]:
        return header + [
            " Baza istnieje, ale nie ma struktury tabel.",
            " Uruchom: python storage/init_database.py",
        ], 1

    status_text = ", ".join(
        f"{status}={count}" for status, count in sorted(diagnostics["raw_status"].items())
    ) or "-"

    types_text = ", ".join(
        f"{sentence_type}={count}"
        for sentence_type, count in sorted(diagnostics["types"].items())
    ) or "-"

    surveys_text = ", ".join(
        f"{name}={count}"
        for name, count in diagnostics.get("survey_counts", {}).items()
    ) or "-"

    summary = [
        f" Pomiary: {diagnostics['measurements']:<8} "
        f"Surowe ramki: {diagnostics['raw_messages']:<8} "
        f"Status ramek: {status_text}",
        f" Typy pomiarów: {types_text}",
        f" Sesje (mapy): {surveys_text}",
        f" Ostatni zapis: {diagnostics['last_received_at'] or '-'}",
    ]

    if interval > 0:
        summary.append(f" Odświeżanie: {interval:g} s (Ctrl+C kończy podgląd)")
    else:
        summary.append(" Tryb jednorazowy")

    table_header, table_separator = build_table_header()

    lines: list[str] = header + summary + [""]
    lines.append(f" OSTATNIE POMIARY (limit {limit}):")
    lines.append(" " + table_header)
    lines.append(" " + table_separator)

    rows = build_measurement_rows(measurements)
    if rows:
        lines.extend(" " + row for row in rows)
    else:
        lines.append(" (brak pomiarów - uruchom odbiornik i symulator)")

    lines.append("")
    lines.append(" OSTATNIE BŁĘDY (max 3):")
    if diagnostics["recent_errors"]:
        lines.extend(build_error_lines(diagnostics["recent_errors"]))
    else:
        lines.append(" (brak błędów)")

    lines.append("=" * 100)
    return lines, 0


def clear_screen() -> None:
    """Czyści terminal przed kolejną ramką odświeżania.

    Używamy sekwencji ANSI, bo działa w Windows Terminal, PowerShellu
    i w terminalach Linuksa, bez zależności od zewnętrznych bibliotek.
    """
    print("\033[2J\033[H", end="")


def main(argv: list[str] | None = None) -> int:
    """Punkt wejścia programu. Kod wyjścia 0 = sukces, 1 = problem z bazą."""
    use_utf8_output()
    arguments = parse_arguments(argv)

    try:
        settings = load_settings()
    except SettingsError as error:
        print(f"BŁĄD KONFIGURACJI: {error}", file=sys.stderr)
        return 1

    database_path = (
        resolve_path(arguments.database)
        if arguments.database
        else get_database_path(settings)
    )

    # Tryb jednorazowy: jeden obraz i koniec, kod wyjścia przekazany dalej.
    if arguments.interval <= 0:
        lines, exit_code = build_report(database_path, arguments.limit, 0.0)
        print("\n".join(lines))
        return exit_code

    # Tryb odświeżania: obraz jest rysowany w pętli, a błąd (np. brak bazy)
    # nie kończy programu - po uruchomieniu init_database.py podgląd sam
    # zacznie pokazywać dane bez restartu.
    try:
        while True:
            lines, _ = build_report(database_path, arguments.limit, arguments.interval)
            clear_screen()
            print("\n".join(lines))
            time.sleep(arguments.interval)
    except KeyboardInterrupt:
        print("\nPodgląd zakończony.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
