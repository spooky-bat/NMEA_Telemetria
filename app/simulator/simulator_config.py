"""
Module: simulator_config.py
Version: 0.1.0
Description: Interpretuje wspólną konfigurację na potrzeby symulatora.
Zamienia sekcje network i simulator z settings.json na jeden, typowany obiekt,
żeby program nie grzebał w słowniku JSON w każdym miejscu.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

# Wartości domyślne, używane gdy w settings.json nie ma sekcji simulator.
# Dzięki nim program uruchomi się także ze starszą, minimalną konfiguracją.
DEFAULT_INTERVAL_MS = 1000
DEFAULT_CONNECT_TIMEOUT_S = 3.0
DEFAULT_RECONNECT_DELAY_S = 2.0


@dataclass(frozen=True)
class SimulatorConfig:
    """Komplet ustawień symulatora potrzebny do transmisji.

    host i port mówią, gdzie jest odbiornik. interval_s to odstęp między
    kolejnymi porcjami danych. Timeout i opóźnienie sterują zachowaniem przy
    braku połączenia: jak długo czekać na connect i jak długo odpocząć przed
    kolejną próbą.
    """

    host: str
    port: int
    protocol: str
    interval_s: float
    connect_timeout_s: float
    reconnect_delay_s: float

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
        )
