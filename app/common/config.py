"""
Module: config.py
Version: 0.5.0
Description: Wspólny loader konfiguracji. Czyta config/settings.json, sprawdza
poprawność wartości, w tym opcjonalnych sekcji simulator (z parametrami
generatora NMEA), receiver i storage (z katalogiem kopii zapasowych),
oraz rozwiązuje ścieżki względne na katalog aplikacji.
"""

from __future__ import annotations

import json
import math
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

# Typy zdań NMEA, które symulator potrafi wygenerować. Lista jest powtórzona
# względem nmea_generator.py celowo: walidator konfiguracji nie powinien
# importować warstwy symulatora, a generator pozostaje samodzielny.
ALLOWED_SENTENCE_TYPES = ("GGA", "DPT", "DBT")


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

    # Sekcje simulator i receiver są opcjonalne. Gdy ich nie ma, programy
    # korzystają z wartości domyślnych zapisanych w swoich modułach _config.
    if "simulator" in raw:
        _validate_simulator(raw["simulator"], path)
    if "receiver" in raw:
        _validate_receiver(raw["receiver"], path)
    if "storage" in raw:
        _validate_storage(raw["storage"], path)


def _validate_simulator(section: Any, path: Path) -> None:
    """Sprawdza opcjonalne ustawienia symulatora.

    interval_ms decyduje o tempie transmisji, a wartości timeoutów o tym, jak
    szybko program zauważy brak odbiornika i podejmie ponowną próbę.
    """
    if not isinstance(section, dict):
        raise SettingsError(f"{path}: sekcja 'simulator' musi być obiektem JSON")

    _check_number(section, "interval_ms", path, "simulator", minimum=1, allow_equal=True)
    _check_number(
        section, "connect_timeout_s", path, "simulator", minimum=0, allow_equal=False
    )
    _check_number(
        section, "reconnect_delay_s", path, "simulator", minimum=0, allow_equal=True
    )

    # Parametry generatora NMEA. Zakresy geograficzne są twarde, a głębokości
    # muszą być nieujemne. Spójność depth_min/depth_max sprawdza dodatkowo
    # GeneratorConfig, bo dopiero on zna wartości domyślne brakujących kluczy.
    _check_sentence_types(section, path)
    _check_number(
        section, "start_latitude", path, "simulator", minimum=-90, maximum=90
    )
    _check_number(
        section, "start_longitude", path, "simulator", minimum=-180, maximum=180
    )
    _check_number(section, "latitude_step", path, "simulator")
    _check_number(section, "longitude_step", path, "simulator")
    _check_number(section, "depth_start_m", path, "simulator", minimum=0)
    _check_number(section, "depth_min_m", path, "simulator", minimum=0)
    _check_number(section, "depth_max_m", path, "simulator", minimum=0)
    _check_number(
        section, "depth_step_m", path, "simulator", minimum=0, allow_equal=False
    )
    _check_number(section, "depth_offset_m", path, "simulator")


def _validate_receiver(section: Any, path: Path) -> None:
    """Sprawdza opcjonalne ustawienia odbiornika.

    chunk_size ogranicza rozmiar jednej porcji odczytu, a socket_timeout_s
    jest zarazem tempem odświeżania panelu, gdy nie płyną żadne dane.
    """
    if not isinstance(section, dict):
        raise SettingsError(f"{path}: sekcja 'receiver' musi być obiektem JSON")

    _check_integer(section, "chunk_size", path, "receiver", minimum=1)
    _check_number(
        section, "socket_timeout_s", path, "receiver", minimum=0, allow_equal=False
    )
    _check_number(
        section, "panel_interval_s", path, "receiver", minimum=0, allow_equal=False
    )


def _validate_storage(section: Any, path: Path) -> None:
    """Sprawdza opcjonalne ustawienia zapisu do bazy.

    source trafia do kolumny measurements.source i opisuje pochodzenie danych.
    attach_position_max_age_s = 0 wyłącza przypisywanie ostatniej pozycji GPS
    do pomiaru głębokości; wartość dodatnia to maksymalny wiek pozycji
    w sekundach. backup_directory wskazuje katalog kopii zapasowych.
    """
    if not isinstance(section, dict):
        raise SettingsError(f"{path}: sekcja 'storage' musi być obiektem JSON")

    if "source" in section:
        source = section["source"]
        if not isinstance(source, str) or not source.strip():
            raise SettingsError(
                f"{path}: storage.source musi być niepustym tekstem"
            )

    if "backup_directory" in section:
        directory = section["backup_directory"]
        if not isinstance(directory, str) or not directory.strip():
            raise SettingsError(
                f"{path}: storage.backup_directory musi być niepustym tekstem"
            )

    _check_number(
        section,
        "attach_position_max_age_s",
        path,
        "storage",
        minimum=0,
    )


def _check_integer(
    section: dict[str, Any],
    key: str,
    path: Path,
    section_name: str,
    minimum: int,
) -> None:
    """Sprawdza, czy opcjonalny klucz jest liczbą całkowitą z dolnym zakresem.

    chunk_size trafia bezpośrednio do recv, więc wartość zmiennoprzecinkowa
    byłaby cichym zaokrągleniem - lepiej odrzucić ją na etapie konfiguracji.
    Brak klucza jest poprawny: program użyje wtedy wartości domyślnej.
    """
    if key not in section:
        return

    value = section[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise SettingsError(
            f"{path}: {section_name}.{key} musi być liczbą całkowitą"
        )
    if value < minimum:
        raise SettingsError(
            f"{path}: {section_name}.{key} musi być >= {minimum}"
        )


def _check_sentence_types(section: dict[str, Any], path: Path) -> None:
    """Sprawdza listę typów zdań wybranych do generowania.

    Dozwolone są wyłącznie znane typy, bez duplikatów. Puste lista też jest
    błędem - symulator nie miałby czego wysyłać.
    """
    if "sentence_types" not in section:
        return

    value = section["sentence_types"]
    if not isinstance(value, list) or not value:
        raise SettingsError(
            f"{path}: simulator.sentence_types musi być niepustą listą"
        )

    normalized: list[str] = []
    for item in value:
        if not isinstance(item, str) or item.upper() not in ALLOWED_SENTENCE_TYPES:
            raise SettingsError(
                f"{path}: simulator.sentence_types może zawierać tylko: "
                f"{', '.join(ALLOWED_SENTENCE_TYPES)}"
            )
        normalized.append(item.upper())

    if len(set(normalized)) != len(normalized):
        raise SettingsError(
            f"{path}: simulator.sentence_types nie może zawierać duplikatów"
        )


def _check_number(
    section: dict[str, Any],
    key: str,
    path: Path,
    section_name: str,
    minimum: float | None = None,
    maximum: float | None = None,
    allow_equal: bool = True,
) -> None:
    """Sprawdza, czy opcjonalny klucz liczbowy ma poprawną wartość.

    Wartość bool jest w Pythonie podtypem int, dlatego odrzucamy ją jawnie -
    wpis "true" w polu liczbowym to zawsze pomyłka w konfiguracji. Odrzucamy
    również NaN i nieskończoność, bo takie liczby rozsypują późniejsze
    obliczenia i formatowanie. Brak klucza oznacza użycie wartości domyślnej.
    """
    if key not in section:
        return

    value = section[key]
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        raise SettingsError(f"{path}: {section_name}.{key} musi być liczbą")

    if minimum is not None:
        if allow_equal:
            valid = value >= minimum
        else:
            valid = value > minimum

        if not valid:
            operator = ">=" if allow_equal else ">"
            raise SettingsError(
                f"{path}: {section_name}.{key} musi być {operator} {minimum:g}"
            )

    if maximum is not None and value > maximum:
        raise SettingsError(
            f"{path}: {section_name}.{key} musi być <= {maximum:g}"
        )


def _require_section(raw: dict[str, Any], name: str, path: Path) -> dict[str, Any]:
    """Zwraca sekcję konfiguracji albo zgłasza czytelny błąd, gdy jej brakuje."""
    section = raw.get(name)
    if not isinstance(section, dict):
        raise SettingsError(f"{path}: brakuje sekcji '{name}' albo nie jest obiektem JSON")
    return section
