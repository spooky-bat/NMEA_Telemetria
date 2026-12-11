"""
Module: init_database.py
Version: 0.2.0
Description: Samodzielny program przygotowujący plik bazy SQLite. Tworzy tabele
i indeksy z schema.sql, dokłada brakujące elementy (migracja tabeli surveys
i kolumny survey_id), sprawdza zgodność istniejącej struktury i nigdy nie usuwa
zapisanych pomiarów.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

# Dołączenie katalogu app/ do ścieżki importów. Dzięki temu program działa
# uruchomiony bezpośrednio (python app/storage/init_database.py) i nie wymaga
# instalowania pakietu ani ustawiania PYTHONPATH.
APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from common.config import (  # noqa: E402  (import po modyfikacji sys.path)
    SettingsError,
    format_summary,
    get_database_path,
    get_schema_path,
    load_settings,
    resolve_path,
)
from common.logging_setup import setup_logging, use_utf8_output  # noqa: E402

# Oczekiwane kolumny w każdej tabeli. Init używa tego do sprawdzenia, czy
# istniejąca baza odpowiada aktualnemu schema.sql. Sprawdzamy nazwy kolumn,
# a nie typy, bo SQLite jest elastyczny typowo i typ nie gwarantuje poprawności.
EXPECTED_COLUMNS: dict[str, tuple[str, ...]] = {
    "surveys": ("id", "name", "description", "created_at"),
    "measurements": (
        "id",
        "received_at",
        "measured_at",
        "latitude",
        "longitude",
        "depth_m",
        "message_type",
        "source",
        "position_measured_at",
        "survey_id",
        "raw_message_id",
    ),
    "raw_messages": (
        "id",
        "received_at",
        "raw_text",
        "sentence_type",
        "checksum_ok",
        "parse_status",
        "error_detail",
    ),
    "schema_meta": ("key", "value"),
}


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """Czyta argumenty wiersza poleceń.

    --database pozwala wskazać inny plik bazy niż ten z settings.json.
    Przydaje się do testów na kopii i do przygotowania bazy w innym miejscu.
    """
    parser = argparse.ArgumentParser(
        description="Tworzy i weryfikuje strukturę bazy SQLite dla prototypu NMEA."
    )
    parser.add_argument(
        "--database",
        metavar="SCIEZKA",
        help="Ścieżka pliku bazy; domyślnie wartość z config/settings.json",
    )
    return parser.parse_args(argv)


def connect_database(database_path: Path) -> sqlite3.Connection:
    """Otwiera połączenie z bazą i ustawia parametry pracy.

    foreign_keys pilnuje powiązania pomiaru z surową ramką, a busy_timeout
    sprawia, że program poczeka chwilę, gdy inny proces właśnie pisze do bazy,
    zamiast od razu zgłaszać błąd "database is locked".
    """
    connection = sqlite3.connect(database_path, timeout=5.0)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")

    # Tryb WAL pozwala czytać bazę (viewer) w trakcie zapisu przez odbiornik.
    try:
        connection.execute("PRAGMA journal_mode = WAL")
    except sqlite3.DatabaseError:
        # Na niektórych systemach plików WAL nie jest dostępny. Baza nadal
        # działa, więc traktujemy to jako informację, nie błąd krytyczny.
        pass

    return connection


def apply_schema(connection: sqlite3.Connection, schema_path: Path) -> None:
    """Wykonuje cały schema.sql na otwartym połączeniu.

    executescript obsługuje wiele instrukcji SQL w jednym pliku. Ponieważ
    schemat używa IF NOT EXISTS, powtórne uruchomienie nic nie psuje.
    """
    if not schema_path.exists():
        raise FileNotFoundError(f"Brak pliku schematu: {schema_path}")

    schema_sql = schema_path.read_text(encoding="utf-8")
    connection.executescript(schema_sql)
    connection.commit()


def fetch_existing_tables(connection: sqlite3.Connection) -> set[str]:
    """Zwraca nazwy tabel, które już istnieją w pliku bazy."""
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {row[0] for row in rows}


def fetch_table_columns(connection: sqlite3.Connection, table_name: str) -> list[str]:
    """Zwraca listę kolumn danej tabeli w kolejności z bazy."""
    rows = connection.execute(f'PRAGMA table_info("{table_name}")').fetchall()
    return [row[1] for row in rows]


# Kopia definicji tabeli surveys z schema.sql. Potrzebna w migracji, bo przy
# starszej bazie musimy najpierw utworzyć surveys, zanim dołożymy kolumnę
# survey_id z kluczem obcym. Trzymaj ten DDL w zgodzie z schema.sql.
SURVEYS_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS surveys (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT    NOT NULL UNIQUE,
        description TEXT,
        created_at  TEXT    NOT NULL
    )
"""


def migrate_survey_structure(connection: sqlite3.Connection) -> bool:
    """Dokłada tabelę surveys i kolumnę survey_id w starszych bazach.

    Nowa baza dostaje wszystko z schema.sql. Istniejąca baza sprzed etapu
    surveys wymaga migracji: najpierw tabela surveys, potem kolumna w
    measurements z kluczem obcym. Zwraca True, gdy kolumna została dodana,
    żeby raport mógł pokazać, że wykonano migrację. Dane nie są ruszane.
    """
    connection.execute(SURVEYS_TABLE_SQL)

    columns = fetch_table_columns(connection, "measurements")
    added_column = False
    if columns and "survey_id" not in columns:
        connection.execute(
            "ALTER TABLE measurements ADD COLUMN survey_id INTEGER "
            "REFERENCES surveys (id) ON DELETE SET NULL"
        )
        added_column = True

    connection.commit()
    return added_column


def verify_structure(connection: sqlite3.Connection) -> list[str]:
    """Porównuje istniejące tabele z oczekiwanym schematem.

    Zwraca listę problemów. Pusta lista oznacza, że struktura jest zgodna.
    Brak kolumny to błąd, bo dane mogłyby trafiać w niewłaściwe miejsce.
    Nadmiarowa kolumna to tylko ostrzeżenie - nie przeszkadza w zapisie.
    """
    problems: list[str] = []

    for table_name, expected in EXPECTED_COLUMNS.items():
        actual = fetch_table_columns(connection, table_name)

        if not actual:
            problems.append(f"brak tabeli '{table_name}'")
            continue

        missing = [column for column in expected if column not in actual]
        if missing:
            problems.append(
                f"tabela '{table_name}' nie ma kolumn: {', '.join(missing)}"
            )

    return problems


def collect_counts(connection: sqlite3.Connection) -> dict[str, int]:
    """Zlicza rekordy w tabelach danych, żeby pokazać stan bazy po inicjalizacji."""
    counts: dict[str, int] = {}
    for table_name in ("surveys", "measurements", "raw_messages"):
        try:
            counts[table_name] = connection.execute(
                f'SELECT COUNT(*) FROM "{table_name}"'
            ).fetchone()[0]
        except sqlite3.DatabaseError:
            counts[table_name] = 0
    return counts


def main(argv: list[str] | None = None) -> int:
    """Punkt wejścia programu. Zwraca kod wyjścia: 0 = sukces, 1 = problem."""
    use_utf8_output()
    arguments = parse_arguments(argv)

    try:
        settings = load_settings()
    except SettingsError as error:
        print(f"BŁĄD KONFIGURACJI: {error}", file=sys.stderr)
        return 1

    logger = setup_logging("init_database", settings)

    # Ścieżka z argumentu ma pierwszeństwo przed settings.json.
    if arguments.database:
        database_path = resolve_path(arguments.database)
    else:
        database_path = get_database_path(settings)

    schema_path = get_schema_path()

    print("=" * 58)
    print(" NMEA TELEMETRIA - INICJALIZACJA BAZY DANYCH")
    print("=" * 58)
    for line in format_summary(settings):
        print(f" {line}")
    print("=" * 58)

    logger.info("Start inicjalizacji bazy: %s", database_path)

    try:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        existed_before = database_path.exists()

        connection = connect_database(database_path)
        try:
            # Zapisujemy listę tabel sprzed zmian, żeby w raporcie odróżnić
            # tabele utworzone teraz od tych, które były już wcześniej.
            tables_before = fetch_existing_tables(connection)

            # Migracja musi wyprzedzać apply_schema: schema.sql tworzy indeks
            # na measurements.survey_id, a w starej bazie ta kolumna jeszcze
            # nie istnieje. Migracja dokłada ją przed wykonaniem indeksów.
            migrated = migrate_survey_structure(connection)

            apply_schema(connection, schema_path)

            tables_after = fetch_existing_tables(connection)
            counts = collect_counts(connection)
            problems = verify_structure(connection)
        finally:
            connection.close()
    except (sqlite3.DatabaseError, OSError, FileNotFoundError) as error:
        logger.error("Nie udało się przygotować bazy: %s", error)
        return 1

    created = sorted(tables_after - tables_before)
    existing = sorted(tables_after & tables_before)

    print(f" Plik bazy:            {database_path}")
    print(f" Plik istniał wcześniej: {'tak' if existed_before else 'nie'}")
    print(f" Tabele utworzone:     {', '.join(created) if created else '-'}")
    print(f" Tabele już istniały:  {', '.join(existing) if existing else '-'}")
    print(f" Migracja survey_id:   {'dodano kolumnę' if migrated else 'bez zmian'}")
    print(f" Rekordy surveys:      {counts['surveys']}")
    print(f" Rekordy measurements: {counts['measurements']}")
    print(f" Rekordy raw_messages: {counts['raw_messages']}")
    print("=" * 58)

    if problems:
        for problem in problems:
            logger.error("Niezgodność struktury: %s", problem)
        print(" STRUKTURA: BŁĄD - popraw schemat ręcznie, dane nie zostały ruszane.")
        print("=" * 58)
        return 1

    print(" STRUKTURA: OK")
    print("=" * 58)
    logger.info(
        "Baza gotowa (surveys: %d, pomiary: %d, surowe ramki: %d)",
        counts["surveys"],
        counts["measurements"],
        counts["raw_messages"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
