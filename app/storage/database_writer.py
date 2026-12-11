"""
Module: database_writer.py
Version: 0.2.0
Description: Zapis surowych ramek NMEA i znormalizowanych pomiarów do SQLite.
Wykonuje wyłącznie operacje na bazie: nie parsuje zdań i nie zna gniazd.
Każdy zapis idzie w jednej transakcji, więc ramka i pomiar są spójne.
Potrafi też tworzyć i odnajdywać sesje/mapy (tabela surveys).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from common.records import MeasurementRecord, RawMessageRecord

# Tabele, bez których zapis nie ma sensu. Ich brak oznacza, że baza nie została
# zainicjalizowana przez init_database.py.
REQUIRED_TABLES = ("raw_messages", "measurements", "surveys")

# Wstawienie nowej sesji/mapy. Nazwa jest unikalna, więc powtórne użycie tej
# samej nazwy dopisuje pomiary do istniejącej sesji (obsługuje create_or_get).
INSERT_SURVEY_SQL = """
    INSERT INTO surveys (name, description, created_at)
    VALUES (?, ?, ?)
"""

INSERT_RAW_SQL = """
    INSERT INTO raw_messages (
        received_at, raw_text, sentence_type, checksum_ok,
        parse_status, error_detail
    ) VALUES (?, ?, ?, ?, ?, ?)
"""

INSERT_MEASUREMENT_SQL = """
    INSERT INTO measurements (
        received_at, measured_at, latitude, longitude, depth_m,
        message_type, source, position_measured_at, survey_id, raw_message_id
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


class StorageError(Exception):
    """Błąd zapisu do bazy: brak połączenia, błąd SQL, problem z plikiem."""


class DatabaseNotInitializedError(StorageError):
    """Plik bazy nie istnieje albo nie ma wymaganych tabel.

    Odbiornik nie tworzy schematu samodzielnie - od tego jest osobny program
    init_database.py. Dzięki temu brak inicjalizacji jest głośnym błędem,
    a nie cichym utworzeniem pustej bazy w złym miejscu.
    """


class DatabaseWriter:
    """Prowadzi jedno połączenie SQLite i zapisuje rekordy w transakcjach.

    Klasa jest przystosowana do pracy w pętli odbiornika: połączenie otwiera
    się raz, a każdy save() jest krótką transakcją. Zamknięcie jest wymagane,
    żeby SQLite zwolnił plik i nie zostawił niezatwierdzonych zmian.
    """

    def __init__(self, database_path: str | Path) -> None:
        self._path = Path(database_path)
        self._connection: sqlite3.Connection | None = None

    @property
    def database_path(self) -> Path:
        """Zwraca ścieżkę pliku bazy, z którą pracuje writer."""
        return self._path

    def __enter__(self) -> "DatabaseWriter":
        """Otwiera bazę przy wejściu do bloku with."""
        self.open()
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        """Zamyka bazę przy wyjściu z bloku with, także po błędzie."""
        self.close()

    def open(self) -> None:
        """Otwiera połączenie i sprawdza, czy schemat jest przygotowany.

        Najpierw sprawdzamy istnienie pliku, bo sqlite3.connect sam tworzy
        pusty plik. Bez tego odbiornik utworzyłby bazę bez tabel i dopiero
        przy pierwszym zapisie zgłosił niezrozumiały błąd SQL.
        """
        if self._connection is not None:
            return

        if not self._path.exists():
            raise DatabaseNotInitializedError(
                f"Nie znaleziono pliku bazy {self._path}. "
                "Uruchom najpierw: python storage/init_database.py"
            )

        try:
            connection = sqlite3.connect(self._path, timeout=5.0)
        except sqlite3.Error as error:
            raise StorageError(
                f"Nie można otworzyć bazy {self._path}: {error}"
            ) from error

        try:
            connection.execute("PRAGMA foreign_keys = ON")
            missing = self._missing_tables(connection)
            if missing:
                raise DatabaseNotInitializedError(
                    f"W bazie {self._path} brakuje tabel: "
                    f"{', '.join(missing)}. Uruchom: python storage/init_database.py"
                )
        except Exception:
            connection.close()
            raise

        self._connection = connection

    def close(self) -> None:
        """Zamyka połączenie, jeśli jest otwarte."""
        if self._connection is not None:
            try:
                self._connection.close()
            finally:
                self._connection = None

    def create_or_get_survey(
        self,
        name: str,
        description: str | None = None,
    ) -> int:
        """Zwraca id sesji o podanej nazwie, tworząc ją, gdy jeszcze nie istnieje.

        Nazwa jest unikalna w tabeli. Dzięki temu ponowne uruchomienie z tą
        samą nazwą dopisuje pomiary do istniejącej sesji, zamiast tworzyć
        duplikat. Pustej nazwy nie przyjmujemy - sesja bez nazwy nie ma sensu.
        """
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("Nazwa sesji nie może być pusta")

        connection = self._require_open()
        try:
            with connection:
                row = connection.execute(
                    "SELECT id FROM surveys WHERE name = ?", (cleaned,)
                ).fetchone()
                if row is not None:
                    return int(row[0])

                cursor = connection.execute(
                    INSERT_SURVEY_SQL,
                    (cleaned, description, _utc_now_iso()),
                )
                return int(cursor.lastrowid)
        except sqlite3.Error as error:
            raise StorageError(
                f"Nie można utworzyć sesji '{cleaned}' w {self._path}: {error}"
            ) from error

    def save(
        self,
        raw: RawMessageRecord,
        measurement: MeasurementRecord | None = None,
    ) -> int | None:
        """Zapisuje surową ramkę i opcjonalnie pomiar w jednej transakcji.

        Zwraca identyfikator zapisanego pomiaru albo None, gdy pomiaru nie ma
        (np. zdanie miało złą sumę kontrolną). Surowa ramka jest zapisywana
        zawsze, bo właśnie do diagnostyki błędów powstała tabela raw_messages.
        """
        connection = self._require_open()

        try:
            with connection:
                cursor = connection.execute(
                    INSERT_RAW_SQL,
                    (
                        raw.received_at,
                        raw.raw_text,
                        raw.sentence_type,
                        _checksum_value(raw.checksum_ok),
                        raw.parse_status,
                        raw.error_detail,
                    ),
                )
                raw_id = cursor.lastrowid

                if measurement is None:
                    return None

                cursor = connection.execute(
                    INSERT_MEASUREMENT_SQL,
                    (
                        measurement.received_at,
                        measurement.measured_at,
                        measurement.latitude,
                        measurement.longitude,
                        measurement.depth_m,
                        measurement.message_type,
                        measurement.source,
                        measurement.position_measured_at,
                        measurement.survey_id,
                        raw_id,
                    ),
                )
                return cursor.lastrowid
        except sqlite3.Error as error:
            raise StorageError(
                f"Zapis do bazy {self._path} nie powiódł się: {error}"
            ) from error

    def count_measurements(self) -> int:
        """Zwraca liczbę rekordów w tabeli measurements.

        Przydatne w diagnostyce i testach: pozwala sprawdzić, czy zapis
        rzeczywiście się odbywa, bez zaglądania do pliku bazy.
        """
        connection = self._require_open()
        try:
            row = connection.execute(
                "SELECT COUNT(*) FROM measurements"
            ).fetchone()
        except sqlite3.Error as error:
            raise StorageError(f"Nie można policzyć pomiarów: {error}") from error

        return int(row[0])

    def _require_open(self) -> sqlite3.Connection:
        """Zwraca połączenie albo zgłasza czytelny błąd, gdy baza jest zamknięta."""
        if self._connection is None:
            raise StorageError("Baza nie jest otwarta - wywołaj open()")
        return self._connection

    @staticmethod
    def _missing_tables(connection: sqlite3.Connection) -> list[str]:
        """Zwraca nazwy wymaganych tabel, których brakuje w pliku bazy."""
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        existing = {row[0] for row in rows}
        return [name for name in REQUIRED_TABLES if name not in existing]


def _utc_now_iso() -> str:
    """Zwraca bieżący czas UTC w ISO 8601, spójny z zapisem pomiarów."""
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _checksum_value(checksum_ok: bool | None) -> int | None:
    """Zamienia trójstanową poprawność sumy na wartość dla SQLite.

    True -> 1, False -> 0, None -> NULL. Nie używamy bool bezpośrednio, żeby
    intencja w bazie była jednoznaczna także dla osób czytających plik.
    """
    if checksum_ok is None:
        return None
    return 1 if checksum_ok else 0
