"""
Module: simulator_config.py
Version: 0.2.0
Description: Interpretuje wspólną konfigurację na potrzeby symulatora.
Zamienia sekcje network i simulator z settings.json na typowany obiekt,
w tym komplet parametrów generatora NMEA.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from simulator.nmea_generator import (
    SUPPORTED_SENTENCE_TYPES,
    GeneratorConfig,
)

# Wartości domyślne, używane gdy w settings.json nie ma sekcji simulator.
# Dzięki nim program uruchomi się także ze starszą, minimalną konfiguracją.
DEFAULT_INTERVAL_MS = 1000
DEFAULT_CONNECT_TIMEOUT_S = 3.0
DEFAULT_RECONNECT_DELAY_S = 2.0
DEFAULT_SENTENCE_TYPES = ("GGA", "DPT", "DBT")

# Domyślna trasa: Gdańsk, powolny ruch na północny wschód. Krok 0.00005 stopnia
# szerokości to około 5,5 metra na cykl, a 0.00008 stopnia długości to około
# 5 metrów na tej szerokości geograficznej.
DEFAULT_START_LATITUDE = 54.3520
DEFAULT_START_LONGITUDE = 18.6466
DEFAULT_LATITUDE_STEP = 0.00005
DEFAULT_LONGITUDE_STEP = 0.00008

# Domyślna głębokość: 12 m, zmieniająca się w zakresie 5-30 m o 0.4 m na cykl.
DEFAULT_DEPTH_START_M = 12.0
DEFAULT_DEPTH_MIN_M = 5.0
DEFAULT_DEPTH_MAX_M = 30.0
DEFAULT_DEPTH_STEP_M = 0.4
DEFAULT_DEPTH_OFFSET_M = 0.0


@dataclass(frozen=True)
class SimulatorConfig:
    """Komplet ustawień symulatora: transport, tempo i generator NMEA.

    host i port mówią, gdzie jest odbiornik. interval_s to odstęp między
    cyklami transmisji, a generator przechowuje parametry symulowanych
    pomiarów. Timeout i opóźnienie sterują zachowaniem przy braku połączenia.
    """

    host: str
    port: int
    protocol: str
    interval_s: float
    connect_timeout_s: float
    reconnect_delay_s: float
    generator: GeneratorConfig

    @classmethod
    def from_settings(cls, settings: Mapping[str, Any]) -> "SimulatorConfig":
        """Buduje konfigurację z całego słownika settings.json.

        Sekcja network jest wymagana przez walidator, więc istnieje zawsze.
        Sekcja simulator jest opcjonalna - brakujące klucze zastępujemy
        wartościami domyślnymi, a milisekundy przeliczamy na sekundy.
        """
        network = settings["network"]
        simulator = settings.get("simulator", {})

        interval_ms = float(simulator.get("interval_ms", DEFAULT_INTERVAL_MS))
        if interval_ms <= 0:
            raise ValueError("simulator.interval_ms musi być większe od zera")

        sentence_types = _parse_sentence_types(simulator)

        generator = GeneratorConfig(
            sentence_types=sentence_types,
            start_latitude=float(
                simulator.get("start_latitude", DEFAULT_START_LATITUDE)
            ),
            start_longitude=float(
                simulator.get("start_longitude", DEFAULT_START_LONGITUDE)
            ),
            latitude_step=float(
                simulator.get("latitude_step", DEFAULT_LATITUDE_STEP)
            ),
            longitude_step=float(
                simulator.get("longitude_step", DEFAULT_LONGITUDE_STEP)
            ),
            depth_start_m=float(
                simulator.get("depth_start_m", DEFAULT_DEPTH_START_M)
            ),
            depth_min_m=float(simulator.get("depth_min_m", DEFAULT_DEPTH_MIN_M)),
            depth_max_m=float(simulator.get("depth_max_m", DEFAULT_DEPTH_MAX_M)),
            depth_step_m=float(
                simulator.get("depth_step_m", DEFAULT_DEPTH_STEP_M)
            ),
            depth_offset_m=float(
                simulator.get("depth_offset_m", DEFAULT_DEPTH_OFFSET_M)
            ),
        )

        return cls(
            host=str(network["host"]),
            port=int(network["port"]),
            protocol=str(network["protocol"]).upper(),
            interval_s=interval_ms / 1000.0,
            connect_timeout_s=float(
                simulator.get("connect_timeout_s", DEFAULT_CONNECT_TIMEOUT_S)
            ),
            reconnect_delay_s=float(
                simulator.get("reconnect_delay_s", DEFAULT_RECONNECT_DELAY_S)
            ),
            generator=generator,
        )


def _parse_sentence_types(simulator: Mapping[str, Any]) -> tuple[str, ...]:
    """Czyta listę typów zdań i normalizuje ją do wielkich liter.

    Dopuszczamy wpisy małymi literami, bo to naturalny odruch przy ręcznej
    edycji JSON-a. Odrzucamy natomiast nieznane typy i duplikaty - wysyłanie
    dwóch takich samych zdań w jednym cyklu byłoby błędem konfiguracji.
    """
    raw_types = simulator.get("sentence_types", list(DEFAULT_SENTENCE_TYPES))

    if not isinstance(raw_types, (list, tuple)) or not raw_types:
        raise ValueError("simulator.sentence_types musi być niepustą listą")

    normalized = tuple(str(item).upper() for item in raw_types)

    unknown = sorted(set(normalized) - set(SUPPORTED_SENTENCE_TYPES))
    if unknown:
        raise ValueError(
            f"Nieobsługiwane typy zdań: {', '.join(unknown)}; "
            f"dozwolone: {', '.join(SUPPORTED_SENTENCE_TYPES)}"
        )

    if len(set(normalized)) != len(normalized):
        raise ValueError("simulator.sentence_types nie może zawierać duplikatów")

    return normalized
