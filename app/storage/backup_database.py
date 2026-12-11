"""
Module: backup_database.py
Version: 0.1.0
Description: Tworzy spójną kopię bazy SQLite przez mechanizm backupu SQLite
(bez kopiowania pliku w trakcie zapisu). Kopia trafia do katalogu backups
z datą i godziną w nazwie, jest sprawdzana integralnością i można nią
zarządzać przez limit zachowywanych plików.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

# Dołączenie katalogu app/ do ścieżki importów - program ma działać
# uruchomiony bezpośrednio, bez instalowania pakietu.
APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from common.config import (  # noqa: E402  (import po modyfikacji sys.path)
    SettingsError,
    load_settings,
    resolve_path,
)
from common.logging_setup import setup_logging, use_utf8_output  # noqa: E402
from storage.storage_config import StorageConfig  # noqa: E402

# Ile stron bazy kopiujemy w jednym kroku mechanizmu backupu. Wartość nie ma
# wpływu na wynik, tylko na to, jak długo trzymana jest blokada zapisu.
BACKUP_PAGES = 256


class BackupError(Exception):
    """Błąd tworzenia kopii: brak bazy, błąd SQLite albo nieudana weryfikacja."""


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """Czyta argumenty wiersza poleceń.

    --output pozwala wskazać inny katalog kopii, a --keep ogranicza liczbę
    zachowywanych plików (0 = bez limitu). Bez limitu nic nie jest usuwane.
    """
    parser = argparse.ArgumentParser(
        description="Kopia zapasowa bazy SQLite prototypu NMEA."
    )
    parser.add_argument(
        "--database",
        metavar="SCIEZKA",
        help="Plik bazy do kopiowania; domyślnie database.path z konfiguracji",
    )
    parser.add_argument(
        "--output",
        metavar="KATALOG",
        help="Katalog kopii; domyślnie storage.backup_directory",
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=0,
        metavar="N",
        help="Ile najnowszych kopii zachować; 0 = wszystkie (domyślnie 0)",
    )
    return parser.parse_args(argv)


def create_backup(
    database_path: Path,
    output_dir: Path,
    keep: int = 0,
    logger=None,
    moment: datetime | None = None,
) -> tuple[Path, int, int, list[Path]]:
    """Tworzy kopię bazy i zwraca (ścieżka, pomiary, ramki, usunięte kopie).

    Wykorzystujemy sqlite3.Connection.backup, a nie kopiowanie pliku, bo baza
    może być w trakcie zapisu przez odbiornik. Mechanizm SQLite tworzy spójny
    obraz bazy bez ryzyka uszkodzonego pliku. Po wykonaniu kopii sprawdzamy
    jej integralność i liczbę rekordów; nieudana kopia jest usuwana.
    """
    moment = moment or datetime.now()
    source_path = Path(database_path)

    if not source_path.exists():
        raise BackupError(
            f"Plik bazy nie istnieje: {source_path}. "
            "Uruchom najpierw: python storage/init_database.py"
        )

    if not source_path.is_file():
        raise BackupError(f"Ścieżka bazy nie jest plikiem: {source_path}")

    if keep < 0:
        raise BackupError("--keep nie może być ujemne")

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise BackupError(
            f"Nie można utworzyć katalogu kopii {output_dir}: {error}"
        ) from error

    target_path = _unique_backup_path(output_dir, source_path.stem, moment)

    try:
        _copy_database(source_path, target_path)
        integrity_ok, integrity_text = _check_integrity(target_path)
        if not integrity_ok:
            raise BackupError(
                f"Kopia {target_path.name} nie przeszła kontroli integralności: "
                f"{integrity_text}"
            )
        measurements, raw_messages = _read_counts(target_path)
    except Exception:
        # Nieudana kopia nie może zostać w katalogu i udawać poprawnej.
        _remove_quietly(target_path)
        raise

    if logger is not None:
        logger.info(
            "Kopia zapasowa: %s (pomiary=%d, ramki=%d)",
            target_path,
            measurements,
            raw_messages,
        )

    removed = _prune_backups(output_dir, source_path.stem, keep)
    if logger is not None and removed:
        logger.info("Usunięto starych kopii: %d", len(removed))

    return target_path, measurements, raw_messages, removed


def _copy_database(source_path: Path, target_path: Path) -> None:
    """Kopiuje bazę mechanizmem backupu SQLite z obsługą błędów."""
    try:
        source = sqlite3.connect(
            f"file:{source_path.as_posix()}?mode=ro", uri=True, timeout=5.0
        )
    except sqlite3.Error as error:
        raise BackupError(
            f"Nie można otworzyć bazy {source_path}: {error}"
        ) from error

    try:
        target = sqlite3.connect(target_path, timeout=5.0)
        try:
            source.backup(target, pages=BACKUP_PAGES)
            target.commit()
        finally:
            target.close()
    except sqlite3.Error as error:
        raise BackupError(f"Kopiowanie bazy nie powiodło się: {error}") from error
    finally:
        source.close()


def _check_integrity(path: Path) -> tuple[bool, str]:
    """Uruchamia PRAGMA integrity_check na kopii i zwraca wynik."""
    try:
        connection = sqlite3.connect(path, timeout=5.0)
        try:
            row = connection.execute("PRAGMA integrity_check").fetchone()
        finally:
            connection.close()
    except sqlite3.Error as error:
        return False, str(error)

    result = row[0] if row else "brak wyniku"
    return result == "ok", result


def _read_counts(path: Path) -> tuple[int, int]:
    """Czyta liczbę pomiarów i surowych ramek z gotowej kopii.

    Gdy kopia pochodzi z bazy bez schematu, zwracamy zera - sama kopia może
    być poprawna, choć nieużyteczna.
    """
    connection = sqlite3.connect(path, timeout=5.0)
    try:
        names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        measurements = (
            connection.execute("SELECT COUNT(*) FROM measurements").fetchone()[0]
            if "measurements" in names
            else 0
        )
        raw_messages = (
            connection.execute("SELECT COUNT(*) FROM raw_messages").fetchone()[0]
            if "raw_messages" in names
            else 0
        )
    except sqlite3.Error as error:
        raise BackupError(f"Nie można odczytać kopii {path}: {error}") from error
    finally:
        connection.close()

    return int(measurements), int(raw_messages)


def _unique_backup_path(directory: Path, stem: str, moment: datetime) -> Path:
    """Buduje nazwę kopii z datą i godziną, nie nadpisując istniejącej.

    Dwie kopie w tej samej sekundzie dostają sufiks _2, _3, więc przypadkowe
    uruchomienie nie zniszczy wcześniejszego pliku.
    """
    base = f"{stem}_{moment:%Y%m%d_%H%M%S}"
    candidate = directory / f"{base}.db"
    counter = 2

    while candidate.exists():
        candidate = directory / f"{base}_{counter}.db"
        counter += 1

    return candidate


def _prune_backups(
    directory: Path, stem: str, keep: int
) -> list[Path]:
    """Usuwa najstarsze kopie ponad limit i zwraca listę usuniętych plików.

    keep = 0 oznacza brak limitu. Sortowanie po nazwie działa jak sortowanie
    po czasie, bo nazwy zaczynają się od znacznika YYYYMMDD_HHMMSS.
    """
    if keep <= 0:
        return []

    backups = sorted(directory.glob(f"{stem}_*.db"), reverse=True)
    doomed = backups[keep:]

    removed: list[Path] = []
    for path in doomed:
        if _remove_quietly(path):
            removed.append(path)

    return removed


def _remove_quietly(path: Path) -> bool:
    """Usuwa plik, zwracając False zamiast wyjątku, gdy się nie uda."""
    try:
        path.unlink()
        return True
    except OSError:
        return False


def main(argv: list[str] | None = None) -> int:
    """Punkt wejścia kopii zapasowej. Kod wyjścia 0 = sukces, 1 = błąd."""
    use_utf8_output()
    arguments = parse_arguments(argv)

    if arguments.keep < 0:
        print("BŁĄD: --keep nie może być ujemne", file=sys.stderr)
        return 1

    try:
        settings = load_settings()
    except SettingsError as error:
        print(f"BŁĄD KONFIGURACJI: {error}", file=sys.stderr)
        return 1

    logger = setup_logging(
        "backup_database", settings, console_level="WARNING"
    )

    try:
        storage_config = StorageConfig.from_settings(settings)
        database_path = (
            resolve_path(arguments.database)
            if arguments.database
            else storage_config.database_path
        )
        output_dir = (
            resolve_path(arguments.output)
            if arguments.output
            else storage_config.backup_directory
        )
        backup_path, measurements, raw_messages, removed = create_backup(
            database_path,
            output_dir,
            keep=arguments.keep,
            logger=logger,
        )
    except (BackupError, ValueError) as error:
        print(f"BŁĄD: {error}", file=sys.stderr)
        logger.error("%s", error)
        return 1

    size = backup_path.stat().st_size
    print("Kopia zapasowa utworzona.")
    print(f"  plik:      {backup_path}")
    print(f"  rozmiar:   {size} B")
    print(f"  pomiary:   {measurements}")
    print(f"  ramki:     {raw_messages}")
    print("  integralność: ok")
    if removed:
        print(f"  usunięto starych kopii: {len(removed)}")
        for path in removed:
            print(f"    - {path.name}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
