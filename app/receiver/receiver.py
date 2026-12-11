"""
Module: receiver.py
Version: 0.1.0
Description: Samodzielny program odbiornika. Koordynuje pracę serwera TCP,
odbiera strumień bajtów, zlicza ruch i pokazuje na bieżąco stan pracy
w terminalu. Na tym etapie nie parsuje jeszcze NMEA - robi to etap 5.
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

# Dołączenie katalogu app/ do ścieżki importów. Dzięki temu program działa
# uruchomiony bezpośrednio (python receiver/receiver.py) i nie wymaga
# instalowania pakietu ani ustawiania PYTHONPATH.
APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from common.config import SettingsError, load_settings  # noqa: E402
from common.logging_setup import setup_logging, use_utf8_output  # noqa: E402
from common.shutdown import (  # noqa: E402
    ShutdownFlag,
    install_shutdown_handlers,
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
from receiver.receiver_config import ReceiverConfig  # noqa: E402
from receiver.tcp_server import (  # noqa: E402
    TcpConnectionClosed,
    TcpServer,
    TcpTransportError,
    describe_endpoint,
)

# Wersja prezentowana w panelu programu. Odpowiada wersji tego pliku.
PROGRAM_VERSION = "v0.1.0"

# Co ile sekund zapisujemy do logu podsumowanie liczników. Panel w terminalu
# odświeża się znacznie częściej, ale plik nie powinien rosnąć bez potrzeby.
SUMMARY_INTERVAL_S = 30.0

# Gdy wyjście jest przekierowane do pliku lub rury, pełny panel co pół sekundy
# tylko zaśmiecałby log. Wtedy rysujemy go rzadziej - stan i tak widać
# w podsumowaniach oraz w panelu końcowym.
REDIRECTED_PANEL_INTERVAL_S = 5.0


@dataclass
class ReceiverMetrics:
    """Liczniki i stan jednej sesji odbiornika.

    Wszystkie wartości zmieniają się wyłącznie na podstawie realnych zdarzeń:
    przyjętego połączenia, odebranej porcji, błędu gniazda. Panel nie może
    pokazywać ruchu, którego nie było.
    """

    started_at: float = field(default_factory=time.monotonic)
    status: str = "LISTENING"
    peer: str = "-"
    connections: int = 0
    chunks: int = 0
    bytes_received: int = 0
    errors: int = 0
    last_chunk: bytes = b""
    last_chunk_at: float | None = None

    @property
    def uptime(self) -> float:
        """Zwraca czas pracy od uruchomienia programu w sekundach."""
        return time.monotonic() - self.started_at

    def mark_connected(self, peer_address: tuple) -> None:
        """Rejestruje przyjęcie nowego połączenia i czyści podgląd poprzedniej sesji."""
        self.status = "CONNECTED"
        self.peer = describe_endpoint(peer_address)
        self.connections += 1
        self.last_chunk = b""
        self.last_chunk_at = None

    def mark_disconnected(self) -> None:
        """Przywraca stan nasłuchu po zakończeniu sesji z klientem."""
        self.status = "LISTENING"
        self.peer = "-"

    def add_chunk(self, payload: bytes) -> None:
        """Dolicza odebraną porcję danych i zapamiętuje ją do podglądu."""
        self.chunks += 1
        self.bytes_received += len(payload)
        self.last_chunk = payload
        self.last_chunk_at = time.monotonic()


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """Czyta argumenty wiersza poleceń.

    --host i --port pozwalają uruchomić odbiornik na innym porcie niż
    zapisany w settings.json, np. gdy port 5000 jest już zajęty albo gdy
    chcemy puścić obok siebie dwie instancje testowe.
    """
    parser = argparse.ArgumentParser(
        description="Odbiornik TCP dla prototypu telemetrii NMEA."
    )
    parser.add_argument(
        "--host",
        metavar="ADRES",
        help="Adres nasłuchu; domyślnie wartość z config/settings.json",
    )
    parser.add_argument(
        "--port",
        type=int,
        metavar="PORT",
        help="Port nasłuchu; domyślnie wartość z config/settings.json",
    )
    return parser.parse_args(argv)


def build_status_panel(
    metrics: ReceiverMetrics,
    config: ReceiverConfig,
    host: str,
    port: int,
) -> list[str]:
    """Buduje cały obraz terminala na podstawie aktualnych liczników.

    Funkcja nie zmienia stanu ani nie dotyka sieci - tylko składa gotowe
    linie do wypisania. Dzięki temu obraz można łatwo sprawdzić w teście.
    """
    uptime = metrics.uptime
    bytes_per_second = metrics.bytes_received / uptime if uptime > 0 else 0.0
    chunks_per_second = metrics.chunks / uptime if uptime > 0 else 0.0
    idle_seconds = (
        None
        if metrics.last_chunk_at is None
        else time.monotonic() - metrics.last_chunk_at
    )

    preview = escape_preview(metrics.last_chunk, 60) if metrics.last_chunk else "-"

    rows: list[tuple[str, str] | str | None] = [
        ("STATUS", metrics.status),
        ("UPTIME", format_duration(uptime)),
        ("PROTOKOL", config.protocol),
        ("NASLUCH", f"{host}:{port}"),
        ("KLIENT", metrics.peer),
        None,
        ("POLACZENIA", format_count(metrics.connections)),
        (
            "ODEBRANO",
            f"{format_count(metrics.chunks)} porcji / "
            f"{format_bytes(metrics.bytes_received)}",
        ),
        (
            "TEMPO",
            f"{format_rate(bytes_per_second, 'B/s')} | "
            f"{format_rate(chunks_per_second, 'porcji/s')}",
        ),
        ("BLEDY", format_count(metrics.errors)),
        None,
        "OSTATNIA ODEBRANA PORCJA:",
        f"  {preview}",
        None,
        activity_indicator("RX", idle_seconds),
    ]

    return build_panel(
        "NMEA TELEMETRIA - ODBIORNIK", PROGRAM_VERSION, rows
    )


def log_summary(logger, metrics: ReceiverMetrics) -> None:
    """Zapisuje do pliku okresowy stan liczników.

    Dzięki temu po fakcie można sprawdzić, czy transmisja rzeczywiście
    trwała, nawet gdy nikt nie patrzył na terminal.
    """
    logger.info(
        "Podsumowanie: status=%s polaczenia=%d porcje=%d bajty=%d bledy=%d czas=%s",
        metrics.status,
        metrics.connections,
        metrics.chunks,
        metrics.bytes_received,
        metrics.errors,
        format_duration(metrics.uptime),
    )


def run_receiver(
    server: TcpServer,
    config: ReceiverConfig,
    metrics: ReceiverMetrics,
    stop: ShutdownFlag,
    logger,
    host: str,
    port: int,
    panel_interval_s: float,
) -> None:
    """Główna pętla odbiornika: nasłuch, odbiór porcji, odświeżanie panelu.

    Pętla nie kończy się przy rozłączeniu klienta - wraca do nasłuchu, żeby
    symulator mógł połączyć się ponownie. Wyjście następuje tylko po żądaniu
    zatrzymania (Ctrl+C albo sygnał przerwania).
    """
    connection = None
    last_draw = 0.0
    last_summary = time.monotonic()

    try:
        while not stop.requested:
            now = time.monotonic()

            # Panel rysujemy w jednym miejscu pętli i nie częściej niż co
            # panel_interval_s. Przy szybkim strumieniu zapobiega to zalaniu
            # terminala setkami odświeżeń na sekundę.
            if now - last_draw >= panel_interval_s:
                clear_screen()
                print_panel(build_status_panel(metrics, config, host, port))
                last_draw = now

            if now - last_summary >= SUMMARY_INTERVAL_S:
                log_summary(logger, metrics)
                last_summary = now

            if connection is None:
                accepted = server.accept(config.socket_timeout_s)
                if accepted is None:
                    continue

                connection, peer_address = accepted
                metrics.mark_connected(peer_address)
                logger.info("Połączenie przyjęte od %s", metrics.peer)
                continue

            try:
                payload = server.receive_chunk(
                    connection, config.socket_timeout_s
                )
            except TcpConnectionClosed as error:
                logger.info("Koniec połączenia z %s: %s", metrics.peer, error)
                server.close_connection(connection)
                connection = None
                metrics.mark_disconnected()
                continue
            except TcpTransportError as error:
                metrics.errors += 1
                logger.error("Błąd transportu: %s", error)
                server.close_connection(connection)
                connection = None
                metrics.mark_disconnected()
                continue

            if payload is None:
                continue

            metrics.add_chunk(payload)
            logger.debug(
                "Odebrano %d B od %s: %s",
                len(payload),
                metrics.peer,
                escape_preview(payload, 120),
            )
    finally:
        # Sprzątanie musi wykonać się także przy wyjątku, żeby nie zostawić
        # otwartego gniazda i nie blokować portu przy ponownym uruchomieniu.
        if connection is not None:
            server.close_connection(connection)
        server.stop()


def main(argv: list[str] | None = None) -> int:
    """Punkt wejścia odbiornika. Kod wyjścia 0 = poprawne zakończenie."""
    use_utf8_output()
    arguments = parse_arguments(argv)

    try:
        settings = load_settings()
    except SettingsError as error:
        print(f"BŁĄD KONFIGURACJI: {error}", file=sys.stderr)
        return 1

    logger = setup_logging(
        "receiver", settings, console_level="WARNING"
    )

    try:
        config = ReceiverConfig.from_settings(settings)
    except (KeyError, TypeError, ValueError) as error:
        logger.error("Niepoprawna konfiguracja odbiornika: %s", error)
        return 1

    host = arguments.host or config.host
    port = arguments.port if arguments.port is not None else config.port

    stop = ShutdownFlag()
    install_shutdown_handlers(stop)

    server = TcpServer(host, port, chunk_size=config.chunk_size)
    try:
        bound_host, bound_port = server.start()
    except OSError as error:
        # Logger konsoli ma próg WARNING, więc ten komunikat trafi też na ekran.
        # Nie dublujemy go osobnym printem - jeden czytelny błąd wystarczy.
        logger.error(
            "Nie można otworzyć portu %s:%s - %s", host, port, error
        )
        return 1

    logger.info(
        "Odbiornik nasłuchuje na %s:%s (protokół %s)",
        bound_host,
        bound_port,
        config.protocol,
    )

    metrics = ReceiverMetrics()

    # W prawdziwym terminalu panel może migać co pół sekundy. Przy wyjściu
    # przekierowanym do pliku lub rury zwalniamy tempo, żeby nie produkować
    # setek kilobajtów tekstu bez potrzeby.
    panel_interval_s = (
        config.panel_interval_s
        if is_interactive()
        else max(config.panel_interval_s, REDIRECTED_PANEL_INTERVAL_S)
    )

    try:
        run_receiver(
            server,
            config,
            metrics,
            stop,
            logger,
            bound_host,
            bound_port,
            panel_interval_s,
        )
    except KeyboardInterrupt:
        # Zabezpieczenie na wypadek, gdyby handler sygnału nie zdążył zadziałać.
        stop.request()

    metrics.status = "STOPPED"
    clear_screen()
    print_panel(build_status_panel(metrics, config, bound_host, bound_port))
    print("Odbiornik zakończył pracę.")

    log_summary(logger, metrics)
    logger.info("Odbiornik zatrzymany")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
