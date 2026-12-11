"""
Module: simulator.py
Version: 0.2.0
Description: Samodzielny program symulatora nadajnika. Łączy się z odbiornikiem
przez TCP, cyklicznie wysyła komplet zdań NMEA 0183 (GGA, DPT, DBT) i pokazuje
na bieżąco stan transmisji, liczbę zdań oraz ostatnią ramkę.
"""

from __future__ import annotations

import argparse
import socket
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

# Dołączenie katalogu app/ do ścieżki importów. Dzięki temu program działa
# uruchomiony bezpośrednio (python simulator/simulator.py) i nie wymaga
# instalowania pakietu ani ustawiania PYTHONPATH.
APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from common.config import SettingsError, load_settings  # noqa: E402
from common.logging_setup import setup_logging, use_utf8_output  # noqa: E402
from common.shutdown import (  # noqa: E402
    ShutdownFlag,
    install_shutdown_handlers,
    wait_interruptible,
)
from common.terminal import (  # noqa: E402
    activity_indicator,
    build_panel,
    clear_screen,
    escape_preview,
    format_bytes,
    format_count,
    format_duration,
    format_rate,
    is_interactive,
    print_panel,
)
from simulator.nmea_generator import NmeaGenerator, verify_sentence  # noqa: E402
from simulator.simulator_config import SimulatorConfig  # noqa: E402

# Wersja prezentowana w panelu programu. Odpowiada wersji tego pliku.
PROGRAM_VERSION = "v0.2.0"

# Co ile sekund rysujemy panel. Sekunda byłaby zbyt wolna, żeby zauważyć
# zmiany stanu połączenia, a kilkanaście razy na sekundę to już migotanie.
PANEL_INTERVAL_S = 0.5

# Przy wyjściu przekierowanym do pliku lub rury nie ma sensu rysować panelu
# kilka razy na sekundę - wystarczy rzadszy podgląd i panel końcowy.
REDIRECTED_PANEL_INTERVAL_S = 5.0

# Co ile sekund zapisujemy podsumowanie liczników do pliku logu.
SUMMARY_INTERVAL_S = 30.0

# Ile znaków ostatniego zdania mieści się w panelu bez rozjechania ramki.
SENTENCE_PREVIEW_CHARS = 66


@dataclass
class SimulatorMetrics:
    """Liczniki i stan jednej sesji symulatora.

    Każda liczba rośnie wyłącznie po realnym zdarzeniu: udanym połączeniu,
    wysłanym komplecie zdań, błędzie gniazda. Panel nie symuluje aktywności.
    """

    started_at: float = field(default_factory=time.monotonic)
    status: str = "CONNECTING"
    connections: int = 0
    connect_attempts: int = 0
    cycles_sent: int = 0
    sentences_sent: int = 0
    bytes_sent: int = 0
    errors: int = 0
    last_sentence: str = ""
    last_sent_at: float | None = None

    @property
    def uptime(self) -> float:
        """Zwraca czas pracy od uruchomienia programu w sekundach."""
        return time.monotonic() - self.started_at


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """Czyta argumenty wiersza poleceń.

    --frames ogranicza liczbę kompletów zdań (0 = bez limitu) i jest przydatne
    do testów oraz krótkich demonstracji. --interval nadpisuje tempo z pliku
    konfiguracji, żeby nie trzeba było go zmieniać przy każdym teście.
    """
    parser = argparse.ArgumentParser(
        description="Symulator nadajnika TCP z generatorem zdań NMEA 0183."
    )
    parser.add_argument(
        "--host",
        metavar="ADRES",
        help="Adres odbiornika; domyślnie wartość z config/settings.json",
    )
    parser.add_argument(
        "--port",
        type=int,
        metavar="PORT",
        help="Port odbiornika; domyślnie wartość z config/settings.json",
    )
    parser.add_argument(
        "--interval",
        type=float,
        metavar="SEK",
        help="Odstęp między kompletami zdań w sekundach; domyślnie z konfiguracji",
    )
    parser.add_argument(
        "--frames",
        type=int,
        default=0,
        metavar="N",
        help=(
            "Ile kompletów zdań wysłać i zakończyć; 0 = bez limitu "
            "(domyślnie 0)"
        ),
    )
    return parser.parse_args(argv)


def connect_to_receiver(host: str, port: int, timeout_s: float) -> socket.socket:
    """Otwiera połączenie TCP z odbiornikiem i ustawia parametry gniazda.

    create_connection sam rozwiązuje adres i próbuje kolejnych wyników, więc
    działa zarówno dla 127.0.0.1, jak i dla nazwy hosta. TCP_NODELAY wyłączamy
    opóźnianie wysyłki, bo przy małych porcjach telemetrii liczy się czas.
    """
    connection = socket.create_connection((host, port), timeout=timeout_s)
    connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    connection.settimeout(timeout_s)
    return connection


def build_cycle_payload(sentences: list[str]) -> bytes:
    """Skleja zdania jednego cyklu w jedną porcję bajtów UTF-8/ASCII.

    Wysyłamy komplet jednym sendall, bo zdania opisują ten sam moment pomiaru
    i powinny trafić do strumienia razem. Odbiornik i tak traktuje TCP jako
    strumień bajtów, więc nie zakłada, że jeden recv to jeden cykl.
    """
    return "".join(sentences).encode("ascii")


def build_status_panel(
    metrics: SimulatorMetrics,
    config: SimulatorConfig,
    host: str,
    port: int,
    interval_s: float,
    frames: int,
) -> list[str]:
    """Buduje cały obraz terminala symulatora.

    Funkcja tylko składa tekst na podstawie liczników - nie wysyła danych
    i nie zmienia stanu. Dzięki temu obraz jest przewidywalny i testowalny.
    """
    uptime = metrics.uptime
    bytes_per_second = metrics.bytes_sent / uptime if uptime > 0 else 0.0
    sentences_per_second = (
        metrics.sentences_sent / uptime if uptime > 0 else 0.0
    )
    idle_seconds = (
        None
        if metrics.last_sent_at is None
        else time.monotonic() - metrics.last_sent_at
    )

    # Ostatnie zdanie pokazujemy bez kończącego CR LF - to terminator ramki,
    # a nie treść komunikatu. Reszta znaków przechodzi przez escape_preview,
    # więc żaden bajt sterujący nie rozbije panelu.
    last_sentence = metrics.last_sentence.rstrip("\r\n")
    preview = (
        escape_preview(last_sentence.encode("ascii"), SENTENCE_PREVIEW_CHARS)
        if last_sentence
        else "-"
    )

    limit_text = "bez limitu" if frames == 0 else f"{frames} kompletów"
    types_text = ", ".join(config.generator.sentence_types)

    rows: list[tuple[str, str] | str | None] = [
        ("STATUS", metrics.status),
        ("CEL", f"{host}:{port}"),
        ("PROTOKOL", config.protocol),
        ("UPTIME", format_duration(uptime)),
        ("INTERWAL", f"{interval_s:g} s | limit: {limit_text}"),
        ("ZDANIA TYPY", types_text),
        None,
        ("PROBY POLACZENIA", format_count(metrics.connect_attempts)),
        ("POLACZENIA", format_count(metrics.connections)),
        ("KOMPLETY", format_count(metrics.cycles_sent)),
        (
            "WYSLANO",
            f"{format_count(metrics.sentences_sent)} zdań / "
            f"{format_bytes(metrics.bytes_sent)}",
        ),
        (
            "TEMPO",
            f"{format_rate(sentences_per_second, 'zdań/s')} | "
            f"{format_rate(bytes_per_second, 'B/s')}",
        ),
        ("BLEDY", format_count(metrics.errors)),
        None,
        "OSTATNIE WYSLANE ZDANIE:",
        f"  {preview}",
        None,
        activity_indicator("TX", idle_seconds),
    ]

    return build_panel("NMEA TELEMETRIA - SYMULATOR", PROGRAM_VERSION, rows)


def log_summary(logger, metrics: SimulatorMetrics) -> None:
    """Zapisuje do pliku okresowy stan liczników symulatora."""
    logger.info(
        "Podsumowanie: status=%s proby=%d polaczenia=%d komplety=%d "
        "zdania=%d bajty=%d bledy=%d czas=%s",
        metrics.status,
        metrics.connect_attempts,
        metrics.connections,
        metrics.cycles_sent,
        metrics.sentences_sent,
        metrics.bytes_sent,
        metrics.errors,
        format_duration(metrics.uptime),
    )


def run_simulator(
    config: SimulatorConfig,
    generator: NmeaGenerator,
    metrics: SimulatorMetrics,
    stop: ShutdownFlag,
    logger,
    host: str,
    port: int,
    interval_s: float,
    frames: int,
) -> None:
    """Główna pętla symulatora: łączenie, wysyłka, ponowne łączenie.

    Pętla kończy się po wysłaniu limitu kompletów albo po żądaniu zatrzymania.
    Każde zerwanie połączenia wraca do stanu RETRY i podejmuje kolejną próbę
    po reconnect_delay_s, więc symulator przeżywa restart odbiornika.
    """
    connection: socket.socket | None = None
    last_draw = 0.0
    last_summary = time.monotonic()
    next_send_at = 0.0
    panel_interval_s = (
        PANEL_INTERVAL_S if is_interactive() else REDIRECTED_PANEL_INTERVAL_S
    )

    try:
        while not stop.requested and (
            frames == 0 or metrics.cycles_sent < frames
        ):
            now = time.monotonic()

            # Panel odświeżamy rzadko i zawsze w jednym miejscu pętli.
            if now - last_draw >= panel_interval_s:
                clear_screen()
                print_panel(
                    build_status_panel(
                        metrics, config, host, port, interval_s, frames
                    )
                )
                last_draw = now

            if now - last_summary >= SUMMARY_INTERVAL_S:
                log_summary(logger, metrics)
                last_summary = now

            if connection is None:
                metrics.status = (
                    "CONNECTING" if metrics.connect_attempts == 0 else "RETRY"
                )
                # Rysujemy stan przed próbą połączenia, bo connect może
                # blokować się do connect_timeout_s i użytkownik ma widzieć,
                # że program pracuje, a nie zawiesił się.
                clear_screen()
                print_panel(
                    build_status_panel(
                        metrics, config, host, port, interval_s, frames
                    )
                )
                last_draw = time.monotonic()

                metrics.connect_attempts += 1
                logger.info("Łączenie z %s:%s", host, port)
                try:
                    connection = connect_to_receiver(
                        host, port, config.connect_timeout_s
                    )
                except OSError as error:
                    metrics.errors += 1
                    metrics.status = "RETRY"
                    logger.warning(
                        "Nie udało się połączyć z %s:%s: %s", host, port, error
                    )
                    if wait_interruptible(config.reconnect_delay_s, stop):
                        break
                    continue

                metrics.connections += 1
                metrics.status = "CONNECTED"
                next_send_at = time.monotonic()
                logger.info("Połączono z %s:%s", host, port)
                continue

            now = time.monotonic()
            if now >= next_send_at:
                try:
                    sentences = generator.next_cycle()
                except ValueError as error:
                    # Generator sprawdził konfigurację przy starcie, więc ten
                    # błąd oznacza niespójny stan wewnętrzny. Zatrzymujemy
                    # pracę głośno, zamiast wysyłać dane, którym nie ufamy.
                    metrics.errors += 1
                    metrics.status = "ERROR"
                    logger.error("Generator NMEA zgłosił błąd: %s", error)
                    break

                # Kontrola własna: każde wygenerowane zdanie musi mieć sumę
                # kontrolną zgodną z treścią. Wykrywa to błąd w generatorze
                # jeszcze przed wysłaniem czegokolwiek do odbiornika.
                invalid = [item for item in sentences if not verify_sentence(item)]
                if invalid:
                    metrics.errors += 1
                    metrics.status = "ERROR"
                    logger.error(
                        "Niepoprawna suma kontrolna w zdaniu: %s",
                        escape_preview(invalid[0].encode("ascii"), 120),
                    )
                    break

                payload = build_cycle_payload(sentences)
                try:
                    connection.sendall(payload)
                except OSError as error:
                    metrics.errors += 1
                    logger.warning("Błąd wysyłania: %s", error)
                    try:
                        connection.close()
                    except OSError:
                        pass
                    connection = None
                    metrics.status = "RETRY"
                    continue

                metrics.cycles_sent += 1
                metrics.sentences_sent += len(sentences)
                metrics.bytes_sent += len(payload)
                metrics.last_sentence = sentences[-1]
                metrics.last_sent_at = time.monotonic()

                logger.debug(
                    "Wysłano komplet %d: %d zdań, %d B, ostatnie: %s",
                    metrics.cycles_sent,
                    len(sentences),
                    len(payload),
                    escape_preview(
                        sentences[-1].rstrip("\r\n").encode("ascii"), 120
                    ),
                )

                next_send_at = time.monotonic() + interval_s

                if frames and metrics.cycles_sent >= frames:
                    break

            # Krótkie, przerywalne czekanie zamiast time.sleep, żeby Ctrl+C
            # działał natychmiast także przy długim interwale transmisji.
            pause = min(0.1, max(0.0, next_send_at - time.monotonic()))
            if wait_interruptible(pause, stop):
                break
    finally:
        if connection is not None:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                connection.close()
            except OSError:
                pass


def main(argv: list[str] | None = None) -> int:
    """Punkt wejścia symulatora. Kod wyjścia 0 = poprawne zakończenie."""
    use_utf8_output()
    arguments = parse_arguments(argv)

    if arguments.frames < 0:
        print("BŁĄD: --frames nie może być ujemne", file=sys.stderr)
        return 1

    try:
        settings = load_settings()
    except SettingsError as error:
        print(f"BŁĄD KONFIGURACJI: {error}", file=sys.stderr)
        return 1

    logger = setup_logging(
        "simulator", settings, console_level="WARNING"
    )

    try:
        config = SimulatorConfig.from_settings(settings)
    except (KeyError, TypeError, ValueError) as error:
        logger.error("Niepoprawna konfiguracja symulatora: %s", error)
        return 1

    host = arguments.host or config.host
    port = arguments.port if arguments.port is not None else config.port
    interval_s = (
        arguments.interval
        if arguments.interval is not None
        else config.interval_s
    )

    if interval_s <= 0:
        print("BŁĄD: --interval musi być większy od zera", file=sys.stderr)
        return 1

    stop = ShutdownFlag()
    install_shutdown_handlers(stop)

    generator = NmeaGenerator(config.generator)
    metrics = SimulatorMetrics()

    try:
        run_simulator(
            config,
            generator,
            metrics,
            stop,
            logger,
            host,
            port,
            interval_s,
            arguments.frames,
        )
    except KeyboardInterrupt:
        # Zabezpieczenie, gdyby handler sygnału nie zdążył zadziałać.
        stop.request()

    if metrics.status != "ERROR":
        metrics.status = "STOPPED" if stop.requested else "FINISHED"

    clear_screen()
    print_panel(
        build_status_panel(metrics, config, host, port, interval_s, arguments.frames)
    )
    print("Symulator zakończył pracę.")

    log_summary(logger, metrics)
    logger.info("Symulator zatrzymany")
    return 1 if metrics.status == "ERROR" else 0


if __name__ == "__main__":
    raise SystemExit(main())
