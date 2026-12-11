"""
Module: storage_config.py
Version: 0.2.0
Description: Interpretuje wspólną konfigurację na potrzeby zapisu do bazy
i kopii zapasowych. Łączy ścieżkę pliku SQLite, katalog kopii oraz opcjonalne
ustawienia storage (nazwa źródła i wiek pozycji przypisywanej do głębokości).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from common.config import get_database_path, resolve_path

# Domyślne pochodzenie danych. Prototyp odbiera dane przez sieć, więc "tcp"
# jest uczciwsze niż wpisywanie z góry "simulator" - odbiornik nie wie,
# kto podłączył się do gniazda.
DEFAULT_SOURCE = "tcp"

# Domyślnie przypisujemy ostatnią pozycję GPS do pomiaru głębokości, jeśli
# nie jest starsza niż 5 sekund. 0 wyłącza mechanizm całkowicie.
DEFAULT_ATTACH_POSITION_MAX_AGE_S = 5.0

# Katalog kopii zapasowych liczony od katalogu app/, tak samo jak baza.
DEFAULT_BACKUP_DIRECTORY = "data/backups"


@dataclass(frozen=True)
class StorageConfig:
    """Komplet ustawień zapisu: baza, źródło, wiek pozycji i katalog kopii.

    database_path i backup_directory są już ścieżkami bezwzględnymi.
    attach_position_max_age_s steruje kontrolowanym łączeniem pozycji GPS
    z pomiarem głębokości.
    """

    database_path: Path
    source: str
    attach_position_max_age_s: float
    backup_directory: Path

    @classmethod
    def from_settings(cls, settings: Mapping[str, Any]) -> "StorageConfig":
        """Buduje konfigurację z całego słownika settings.json.

        Sekcja database jest wymagana przez walidator. Sekcja storage jest
        opcjonalna - brak kluczy oznacza wartości domyślne. Wartość ujemna
        wieku pozycji jest błędem konfiguracji, bo nie ma sensu.
        """
        storage = settings.get("storage", {})

        source = str(storage.get("source", DEFAULT_SOURCE)).strip()
        if not source:
            raise ValueError("storage.source nie może być pusty")

        max_age = float(
            storage.get(
                "attach_position_max_age_s", DEFAULT_ATTACH_POSITION_MAX_AGE_S
            )
        )
        if max_age < 0:
            raise ValueError(
                "storage.attach_position_max_age_s nie może być ujemne"
            )

        backup_directory = str(
            storage.get("backup_directory", DEFAULT_BACKUP_DIRECTORY)
        ).strip()
        if not backup_directory:
            raise ValueError("storage.backup_directory nie może być pusty")

        return cls(
            database_path=get_database_path(settings),
            source=source,
            attach_position_max_age_s=max_age,
            backup_directory=resolve_path(backup_directory),
        )
