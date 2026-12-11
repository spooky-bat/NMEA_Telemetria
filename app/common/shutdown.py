"""
Module: shutdown.py
Version: 0.1.0
Description: Wspólna obsługa zatrzymania programów. Zamienia Ctrl+C oraz
sygnał przerwania na flagę, którą pętle sprawdzają w kontrolowanych miejscach.
"""

from __future__ import annotations

import signal
import threading
import time
from types import FrameType


class ShutdownFlag:
    """Bezpieczna flaga żądania zatrzymania programu.

    Używamy threading.Event, bo jest to standardowy, wątkowo bezpieczny
    mechanizm. Nie uruchamiamy wątków - chodzi tylko o to, żeby handler
    sygnału mógł ustawić stan, a pętla główna mogła go odczytać.
    """

    def __init__(self) -> None:
        self._event = threading.Event()

    def request(self) -> None:
        """Zgłasza prośbę o zakończenie pracy (wywoływane przez handler sygnału)."""
        self._event.set()

    @property
    def requested(self) -> bool:
        """Mówi, czy program powinien już zakończyć pętlę."""
        return self._event.is_set()


def install_shutdown_handlers(flag: ShutdownFlag) -> None:
    """Podpina sygnały przerwania pod wspólną flagę.

    Obsługujemy Ctrl+C (SIGINT), SIGTERM na systemach, które go wysyłają,
    oraz SIGBREAK, którego używa Windows przy przerwaniu procesu z konsoli.
    Dzięki temu testy i zwykłe uruchomienie kończą się tak samo: pętla
    wychodzi, połączenia są zamykane, a log dostaje wpis o zakończeniu.
    """

    def handler(signum: int, frame: FrameType | None) -> None:
        flag.request()

    signal.signal(signal.SIGINT, handler)

    if hasattr(signal, "SIGTERM"):
        try:
            signal.signal(signal.SIGTERM, handler)
        except (ValueError, OSError):
            # Nie każdy system pozwala przejąć SIGTERM - brak tej zdolności
            # nie może blokować uruchomienia programu.
            pass

    if hasattr(signal, "SIGBREAK"):
        try:
            signal.signal(signal.SIGBREAK, handler)
        except (ValueError, OSError):
            pass


def wait_interruptible(
    seconds: float, flag: ShutdownFlag, slice_seconds: float = 0.1
) -> bool:
    """Czeka podany czas, ale w krótkich odcinkach sprawdza flagę zatrzymania.

    Zwraca True, gdy w trakcie czekania pojawiło się żądanie zakończenia.
    Dzięki temu program nie czeka np. pełnej sekundy po Ctrl+C, tylko kończy
    pracę niemal natychmiast.
    """
    deadline = time.monotonic() + max(0.0, seconds)

    while True:
        if flag.requested:
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(slice_seconds, remaining))
