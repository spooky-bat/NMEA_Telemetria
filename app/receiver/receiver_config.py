"""
Module: receiver_config.py
Version: 0.1.0
Description: Interpretuje wspólną konfigurację na potrzeby odbiornika.
Zamienia sekcje network i receiver z settings.json na jeden, typowany obiekt.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

# Wartości domyślne dla starszej konfiguracji bez sekcji receiver.
DEFAULT_CHUNK_SIZE = 4096
DEFAULT_SOCKET_TIMEOUT_S = 0.5
DEFAULT_PANEL_INTERVAL_S = 0.5


@dataclass(frozen=True)
class ReceiverConfig:
    """Komplet ustawień odbiornika potrzebny do pracy serwera TCP.

    socket_timeout_s jest jednocześnie maksymalnym czasem oczekiwania na dane
    i tempem odświeżania panelu - dzięki temu status "LISTENING" żyje nawet
    wtedy, gdy nic się nie dzieje.
    """

    host: str
    port: int
    protocol: str
    chunk_size: int
    socket_timeout_s: float
    panel_interval_s: float

    @classmethod
    def from_settings(cls, settings: Mapping[str, Any]) -> "ReceiverConfig":
        """Buduje konfigurację z całego słownika settings.json.

        Brak sekcji receiver oznacza użycie wartości domyślnych. Wartości
        liczbowe są rzutowane na właściwe typy, bo JSON nie odróżnia liczby
        całkowitej od zmiennoprzecinkowej.
        """
        network = settings["network"]
        receiver = settings.get("receiver", {})

        chunk_size = int(receiver.get("chunk_size", DEFAULT_CHUNK_SIZE))
        if chunk_size <= 0:
            raise ValueError("receiver.chunk_size musi być większe od zera")

        return cls(
            host=str(network["host"]),
            port=int(network["port"]),
            protocol=str(network["protocol"]).upper(),
            chunk_size=chunk_size,
            socket_timeout_s=float(
                receiver.get("socket_timeout_s", DEFAULT_SOCKET_TIMEOUT_S)
            ),
            panel_interval_s=float(
                receiver.get("panel_interval_s", DEFAULT_PANEL_INTERVAL_S)
            ),
        )
