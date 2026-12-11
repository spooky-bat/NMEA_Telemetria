"""
Module: database_reader.py
Version: 0.4.0
Description: Funkcje odczytu danych z bazy SQLite. Moduł nie zna sieci, nie
parsuje NMEA i nie odpowiada za wygląd interfejsu - dostarcza tylko dane.
Odczyty pomiarów dociągają nazwę sesji/mapy z tabeli surveys.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any


class DatabaseNotFoundError(Exception):
    """Baza nie istnieje albo nie da się jej otworzyć.

    Programy takie jak viewer łapią ten wyjątek i pokazują użytkownikowi
    podpowiedź: najpierw uruchom init_database.py.
    """


def open_connection(database_path: str | Path, readonly: bool = True) -> sqlite3.Connection:
    """Otwiera połączenie z bazą i ustawia sposób zwracania wierszy.

    Domyślnie połączenie jest tylko do odczytu. To celowe: podgląd bazy nie ma
    prawa przypadkiem zmienić danych, a przy okazji nie utworzy pustego pliku,
    gdy ścieżka jest błędna - zamiast tego zgłosi DatabaseNotFoundError.
    """
    path = Path(database_path)

    if not path.exists():
        raise DatabaseNotFoundError(f"Plik bazy nie istnieje: {path}")

    try:
        connection = sqlite3.connect(
            f"file:{path.as_posix()}?mode={'ro' if readonly else 'rw'}",
            uri=True,
            timeout=5.0,
        )
    except sqlite3.Error as error:
        raise DatabaseNotFoundError(f"Nie można otworzyć bazy {path}: {error}") from error

    # row_factory = sqlite3.Row pozwala sięgać do kolumn po nazwie,
    # a nie po numerze indeksu. Kod czytający dane jest wtedy odporniejszy.
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def table_exists(connection: sqlite3.Connection, table_name: str) -> bool:
    """Sprawdza, czy tabela istnieje - używane zanim baza zostanie zainicjalizowana."""
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def is_initialized(connection: sqlite3.Connection) -> bool:
    """Mówi, czy baza ma już strukturę utworzoną przez init_database.py."""
    return table_exists(connection, "measurements") and table_exists(
        connection, "raw_messages"
    )


def count_rows(connection: sqlite3.Connection, table_name: str) -> int:
    """Zwraca liczbę rekordów w tabeli (0, gdy tabela jeszcze nie istnieje)."""
    if not table_exists(connection, table_name):
        return 0
    return connection.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]


def fetch_latest_measurements(
    connection: sqlite3.Connection, limit: int = 15
) -> list[dict[str, Any]]:
    """Zwraca najnowsze znormalizowane pomiary, od najświeższego.

    limit jest ograniczeniem twardym - chroni terminal przed zalaniem
    danymi, gdy w bazie są już tysiące rekordów.
    """
    if not table_exists(connection, "measurements"):
        return []

    # Starsza baza może nie mieć jeszcze surveys. Wtedy zwracamy survey_name
    # jako NULL, żeby podgląd działał przed uruchomieniem migracji.
    if table_exists(connection, "surveys"):
        rows = connection.execute(
            """
            SELECT m.id, m.received_at, m.measured_at, m.latitude, m.longitude,
                   m.depth_m, m.message_type, m.source, m.position_measured_at,
                   m.survey_id, s.name AS survey_name
            FROM measurements AS m
            LEFT JOIN surveys AS s ON s.id = m.survey_id
            ORDER BY m.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    rows = connection.execute(
        """
        SELECT id, received_at, measured_at, latitude, longitude, depth_m,
               message_type, source, position_measured_at,
               NULL AS survey_id, NULL AS survey_name
        FROM measurements
        ORDER BY id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def fetch_measurements_page(
    connection: sqlite3.Connection,
    limit: int = 20,
    offset: int = 0,
    newest_first: bool = False,
) -> list[dict[str, Any]]:
    """Zwraca jedną stronę pomiarów: `limit` rekordów od pozycji `offset`.

    Paginacja pozwala przeglądać całą bazę bez ładowania tysięcy rekordów
    naraz. Domyślnie porządkujemy rosnąco po id (kolejność transmisji);
    `newest_first=True` odwraca porządek. Gdy brakuje tabeli surveys,
    zwracamy survey_name jako NULL, tak jak pozostałe odczyty.
    """
    if not table_exists(connection, "measurements"):
        return []

    order = "DESC" if newest_first else "ASC"

    if table_exists(connection, "surveys"):
        rows = connection.execute(
            f"""
            SELECT m.id, m.received_at, m.measured_at, m.latitude, m.longitude,
                   m.depth_m, m.message_type, m.source, m.position_measured_at,
                   m.survey_id, s.name AS survey_name
            FROM measurements AS m
            LEFT JOIN surveys AS s ON s.id = m.survey_id
            ORDER BY m.id {order}
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()
        return [dict(row) for row in rows]

    rows = connection.execute(
        f"""
        SELECT id, received_at, measured_at, latitude, longitude, depth_m,
               message_type, source, position_measured_at,
               NULL AS survey_id, NULL AS survey_name
        FROM measurements
        ORDER BY id {order}
        LIMIT ? OFFSET ?
        """,
        (limit, offset),
    ).fetchall()
    return [dict(row) for row in rows]


def fetch_measurements_between(
    connection: sqlite3.Connection,
    start_iso: str,
    end_iso: str,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Zwraca pomiary z zakresu czasu, porządkowane od najstarszego.

    Czasy podajemy w formacie ISO 8601 (np. 2026-12-11T10:00:00Z). Ponieważ
    zapisujemy je w tym samym formacie, porównanie tekstowe działa poprawnie
    i nie wymaga konwersji w SQL.
    """
    if not table_exists(connection, "measurements"):
        return []

    if table_exists(connection, "surveys"):
        rows = connection.execute(
            """
            SELECT m.id, m.received_at, m.measured_at, m.latitude, m.longitude,
                   m.depth_m, m.message_type, m.source, m.position_measured_at,
                   m.survey_id, s.name AS survey_name
            FROM measurements AS m
            LEFT JOIN surveys AS s ON s.id = m.survey_id
            WHERE m.received_at BETWEEN ? AND ?
            ORDER BY m.received_at ASC
            LIMIT ?
            """,
            (start_iso, end_iso, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    rows = connection.execute(
        """
        SELECT id, received_at, measured_at, latitude, longitude, depth_m,
               message_type, source, position_measured_at,
               NULL AS survey_id, NULL AS survey_name
        FROM measurements
        WHERE received_at BETWEEN ? AND ?
        ORDER BY received_at ASC
        LIMIT ?
        """,
        (start_iso, end_iso, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def fetch_last_received_at(connection: sqlite3.Connection) -> str | None:
    """Zwraca czas ostatniego zapisanego pomiaru albo None, gdy baza jest pusta."""
    if not table_exists(connection, "measurements"):
        return None

    row = connection.execute("SELECT MAX(received_at) FROM measurements").fetchone()
    return row[0] if row and row[0] else None


def fetch_raw_status_counts(connection: sqlite3.Connection) -> dict[str, int]:
    """Zlicza surowe ramki według statusu parsowania.

    To najszybszy sposób, żeby zobaczyć, czy odbiornik odrzuca dane:
    dużo wpisów checksum_error oznacza problem z generatorem lub transmisją.
    """
    if not table_exists(connection, "raw_messages"):
        return {}

    rows = connection.execute(
        "SELECT parse_status, COUNT(*) FROM raw_messages GROUP BY parse_status"
    ).fetchall()
    return {row[0]: row[1] for row in rows}


def fetch_type_counts(connection: sqlite3.Connection) -> dict[str, int]:
    """Zlicza pomiary według typu komunikatu (GGA, DPT, DBT).

    Pozwala szybko ocenić, czy wszystkie trzy rodzaje danych rzeczywiście
    docierają - np. brak GGA oznacza, że pozycja nie jest zapisywana.
    """
    if not table_exists(connection, "measurements"):
        return {}

    rows = connection.execute(
        "SELECT message_type, COUNT(*) FROM measurements GROUP BY message_type"
    ).fetchall()
    return {row[0]: row[1] for row in rows}


def fetch_survey_counts(connection: sqlite3.Connection) -> dict[str, int]:
    """Zlicza pomiary w każdej sesji/mapie.

    Zwraca słownik nazwa -> liczba pomiarów. Sesje bez pomiarów też się pojawią
    (z zerem), bo LEFT JOIN zachowuje wiersze z surveys.
    """
    if not table_exists(connection, "surveys"):
        return {}

    rows = connection.execute(
        """
        SELECT s.name, COUNT(m.id)
        FROM surveys AS s
        LEFT JOIN measurements AS m ON m.survey_id = s.id
        GROUP BY s.id
        ORDER BY s.name
        """
    ).fetchall()
    return {row[0]: row[1] for row in rows}


def fetch_recent_raw_errors(
    connection: sqlite3.Connection, limit: int = 5
) -> list[dict[str, Any]]:
    """Zwraca ostatnie surowe ramki, których nie udało się przetworzyć.

    To najbardziej wartościowa część diagnostyki: pokazuje, co dokładnie
    odrzucił odbiornik i dlaczego, bez przeglądania całego logu.
    """
    if not table_exists(connection, "raw_messages"):
        return []

    rows = connection.execute(
        """
        SELECT id, received_at, sentence_type, parse_status, error_detail,
               raw_text
        FROM raw_messages
        WHERE parse_status != 'ok'
        ORDER BY id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def get_diagnostics(connection: sqlite3.Connection) -> dict[str, Any]:
    """Zbiera zbiorczy obraz stanu bazy dla narzędzi diagnostycznych.

    Zwraca słownik z liczbą pomiarów, liczbą surowych ramek, czasem ostatniego
    zapisu, rozkładem statusów parsowania, licznikami typów i ostatnimi
    błędami. Gdy baza nie ma jeszcze struktury, zwraca zera i flagę
    initialized = False zamiast rzucać wyjątek.
    """
    initialized = is_initialized(connection)
    return {
        "initialized": initialized,
        "measurements": count_rows(connection, "measurements"),
        "raw_messages": count_rows(connection, "raw_messages"),
        "surveys": count_rows(connection, "surveys"),
        "survey_counts": fetch_survey_counts(connection),
        "last_received_at": fetch_last_received_at(connection),
        "raw_status": fetch_raw_status_counts(connection),
        "types": fetch_type_counts(connection),
        "recent_errors": fetch_recent_raw_errors(connection, 3),
    }
