"""
Module: logging_setup.py
Version: 0.2.0
Description: Wspólna konfiguracja logowania. Każdy program dostaje logger,
który pisze jednocześnie do terminala i do pliku w katalogu logs/. Programy
z panelem statusu mogą podnieść próg logów konsoli, żeby nie zasypywać panelu.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from common.config import get_log_directory

# Format konsoli jest celowo krótki - w terminalu liczy się głównie godzina
# i treść komunikatu, bo pełna data i nazwa programu zajmują za dużo miejsca.
CONSOLE_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"
CONSOLE_DATE_FORMAT = "%H:%M:%S"

# Format pliku zawiera pełną datę i nazwę loggera, żeby po fakcie dało się
# ustalić, który moduł wygenerował dany wpis.
FILE_FORMAT = "%(asctime)s %(levelname)-7s [%(name)s] %(message)s"
FILE_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def use_utf8_output() -> None:
    """Przełącza stdout i stderr na UTF-8, jeśli to możliwe.

    Windows domyślnie używa strony kodowej cp1252 i wtedy polskie znaki
    w przekierowanym wyjściu (do pliku, do innego programu) zamieniają się
    w krzaki. Ta funkcja usuwa problem bez zmiany ustawień systemu.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            # Strumień może nie wspierać reconfigure (np. podstawiony obiekt
            # w testach) - wtedy po prostu zostawiamy domyślne kodowanie.
            pass


def setup_logging(
    program_name: str,
    settings: dict[str, Any] | None = None,
    level: str | None = None,
    log_dir: str | Path | None = None,
    console_level: str | None = None,
) -> logging.Logger:
    """Tworzy i zwraca logger dla jednego programu.

    program_name trafia do nazwy pliku logu (np. logs/init_database.log),
    więc każdy program ma osobny plik i nie miesza się z pozostałymi.
    Poziom logowania pochodzi z argumentu, a gdy go brak - z settings.json.

    console_level pozwala podnieść próg tylko dla konsoli. Programy z panelem
    statusu ustawiają tu WARNING, żeby zwykłe komunikaty INFO trafiały do pliku
    i nie rozbijały rysowanego panelu. Do pliku zawsze idzie poziom DEBUG.

    Powtórne wywołanie z tą samą nazwą czyści poprzednie handlery. Dzięki temu
    program uruchamiany w pętli nie dubluje wpisów w konsoli i w pliku.
    """
    if level is None:
        level = settings["logging"]["level"] if settings else "INFO"

    terminal_level = console_level or level

    if log_dir is None:
        log_dir = get_log_directory(settings) if settings else Path("logs")
    directory = Path(log_dir)
    directory.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(program_name)
    logger.setLevel(logging.DEBUG)  # decydują handlery, nie sam logger
    logger.propagate = False

    # Usunięcie starych handlerów zapobiega podwójnym wpisom po ponownej
    # konfiguracji w obrębie tego samego procesu.
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    # Handler konsoli pisze na stdout, a nie na stderr. Dzięki temu wpisy logu
    # i wydruki programu trafiają do tego samego strumienia i zachowują kolejność
    # w terminalu - bez przeskakiwania banera nad komunikatami.
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(terminal_level.upper())
    console_handler.setFormatter(logging.Formatter(CONSOLE_FORMAT, CONSOLE_DATE_FORMAT))
    logger.addHandler(console_handler)

    file_handler = logging.FileHandler(
        directory / f"{program_name}.log", encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)  # do pliku zawsze pełny obraz sytuacji
    file_handler.setFormatter(logging.Formatter(FILE_FORMAT, FILE_DATE_FORMAT))
    logger.addHandler(file_handler)

    return logger
