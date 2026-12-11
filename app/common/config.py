"""
Module: config.py
Version: 0.1.0
Description: Wspólny loader konfiguracji. Czyta config/settings.json, sprawdza
poprawność wartości i rozwiązuje ścieżki względne na katalog aplikacji.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# Katalog główny aplikacji (app/). Względne ścieżki z settings.json są liczone
# właśnie od tego miejsca, dzięki czemu cały projekt działa po przeniesieniu
# w dowolne miejsce na dysku lub po sklonowaniu na innym komputerze.
APP_DIR = Path(__file__).resolve().parents[1]

# Domyślna lokalizacja pliku konfiguracji używana, gdy nikt nie poda innej.
DEFAULT_SETTINGS_PATH = APP_DIR / "config" / "settings.json"

# Protokoły dopuszczone w konfiguracji. UDP jest przewidziane na później,
# ale walidacja już je akceptuje, żeby nie blokować przyszłej rozbudowy.
ALLOWED_PROTOCOLS = ("tcp", "udp")

# Poziomy logowania akceptowane w settings.json (logging.level).
ALLOWED_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class SettingsError(Exception):
    """Błąd konfiguracji: brak pliku, błędny JSON albo niepoprawna wartość.

    Osobny wyjątek zamiast ValueError pozwala programom odróżnić problem
    z konfiguracją od błędu działania programu i pokazać czytelny komunikat.
    """


def load_settings(settings_path: str | Path | None = None) -> dict[str, Any]:
    """Wczytuje settings.json i zwraca zwalidowany słownik ustawień.

    Parametr settings_path jest opcjonalny - bez niego używany jest plik
    config/settings.json w katalogu aplikacji. Funkcja nie cache'uje wyniku,
    żeby każdy program czytał aktualny stan pliku.
    """
    path = Path(settings_path) if settings_path is not None else DEFAULT_SETTINGS_PATH

    if not path.exists():
        raise SettingsError(f"Nie znaleziono pliku konfiguracji: {path}")

    try:
        with path.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except json.JSONDecodeError as exc:
        raise SettingsError(f"Plik {path} nie jest poprawnym JSON-em: {exc}") from exc
    except OSError as exc:
        raise SettingsError(f"Nie można odczytać pliku {path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise SettingsError(f"Plik {path} musi zawierać obiekt JSON na najwyższym poziomie")

    _validate(raw, path)

    # Poziom logowania normalizujemy do wielkich liter, żeby wpis "info"
    # w pliku działał tak samo jak "INFO".
    raw["logging"]["level"] = raw["logging"]["level"].upper()
    return raw


def resolve_path(value: str | Path) -> Path:
    """Zamienia ścieżkę z konfiguracji na ścieżkę bezwzględną.

    Ścieżki względne (np. "data/bathymetry.db") są liczone od katalogu app/,
    a nie od katalogu, z którego uruchomiono program. Dzięki temu viewer,
    odbiornik i symulator zawsze patrzą na ten sam plik bazy.
    """
    path = Path(value)
    return path if path.is_absolute() else (APP_DIR / path)


def get_database_path(settings: dict[str, Any]) -> Path:
    """Zwraca bezwzględną ścieżkę pliku bazy SQLite z sekcji database."""
    return resolve_path(settings["database"]["path"])


def get_log_directory(settings: dict[str, Any]) -> Path:
    """Zwraca bezwzględną ścieżkę katalogu logów z sekcji logging."""
    return resolve_path(settings["logging"].get("directory", "logs"))


def get_schema_path() -> Path:
    """Zwraca ścieżkę pliku schema.sql z warstwy storage.

    Trzymamy ją tutaj, bo init_database.py oraz przyszłe migracje powinny
    korzystać z jednego, wspólnego miejsca ze schematem.
    """
    return APP_DIR / "storage" / "schema.sql"


def format_summary(settings: dict[str, Any]) -> list[str]:
    """Buduje listę czytelnych linii opisujących aktywne ustawienia.

    Programy wypisują ten opis przy starcie, żeby w terminalu od razu było
    widać, z jakim adresem, portem i plikiem bazy pracują.
    """
    network = settings["network"]
    return [
        f"protokol:   {network['protocol'].upper()}",
        f"adres:      {network['host']}:{network['port']}",
        f"baza:       {get_database_path(settings)}",
        f"logi:       {get_log_directory(settings)}",
        f"poziom log: {settings['logging']['level']}",
    ]


def _validate(raw: dict[str, Any], path: Path) -> None:
    """Sprawdza obecność i typy wszystkich wymaganych sekcji konfiguracji.

    Walidacja jest celowo prosta i czytelna: chodzi o szybkie wychwycenie
    literówki w kluczu albo tekstu wpisanego tam, gdzie ma być liczba.
    """
    network = _require_section(raw, "network", path)
    database = _require_section(raw, "database", path)
    logging_section = _require_section(raw, "logging", path)

    if not isinstance(network.get("host"), str) or not network["host"].strip():
        raise SettingsError(f"{path}: network.host musi być niepustym tekstem")

    port = network.get("port")
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise SettingsError(f"{path}: network.port musi być liczbą całkowitą 1-65535")

    protocol = network.get("protocol")
    if not isinstance(protocol, str) or protocol.lower() not in ALLOWED_PROTOCOLS:
        raise SettingsError(
            f"{path}: network.protocol musi być jednym z: {', '.join(ALLOWED_PROTOCOLS)}"
        )

    if not isinstance(database.get("path"), str) or not database["path"].strip():
        raise SettingsError(f"{path}: database.path musi być niepustym tekstem")

    level = logging_section.get("level")
    if not isinstance(level, str) or level.upper() not in ALLOWED_LOG_LEVELS:
        raise SettingsError(
            f"{path}: logging.level musi być jednym z: {', '.join(ALLOWED_LOG_LEVELS)}"
        )

    directory = logging_section.get("directory", "logs")
    if not isinstance(directory, str) or not directory.strip():
        raise SettingsError(f"{path}: logging.directory musi być niepustym tekstem")


def _require_section(raw: dict[str, Any], name: str, path: Path) -> dict[str, Any]:
    """Zwraca sekcję konfiguracji albo zgłasza czytelny błąd, gdy jej brakuje."""
    section = raw.get(name)
    if not isinstance(section, dict):
        raise SettingsError(f"{path}: brakuje sekcji '{name}' albo nie jest obiektem JSON")
    return section
