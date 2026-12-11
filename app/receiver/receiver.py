"""
Module: receiver.py
Version: 0.2.0
Description: Samodzielny program odbiornika. Koordynuje pracę serwera TCP,
składa strumień bajtów w zdania NMEA, parsuje je i pokazuje na bieżąco stan
pracy w terminalu. Nie zapisuje jeszcze danych do bazy - to etap 6.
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
from receiver.nmea_parser import (  # noqa: E402
    ChecksumError,
    DbtData,
    DecodedSentence,
    DptData,
    FieldError,
    GgaData,
    ParseError,
    UnsupportedSentence,
    decode_sentence,
    parse_sentence,
)
from receiver.receiver_config import ReceiverConfig  # noqa: E402
from receiver.stream_framer import StreamFramer  # noqa: E402
from receiver.tcp_server import (  # noqa: E402
    TcpConnectionClosed,
    TcpServer,
    TcpTransportError,
    describe_endpoint,
)

# Wersja prezentowana w panelu programu. Odpowiada wersji tego pliku.
PROGRAM_VERSION = "v0.2.0"

# Co ile sekund zapisujemy do logu podsumowanie liczników. Panel w terminalu
# odświeża się znacznie częściej, ale plik nie powinien rosnąć bez potrzeby.
SUMMARY_INTERVAL_S = 30.0

# Gdy wyjście jest przekierowane do pliku lub rury, pełny panel co pół sekundy
# tylko zaśmiecałby log. Wtedy rysujemy go rzadziej - stan i tak widać
# w podsumowaniach oraz w panelu końcowym.
REDIRECTED_PANEL_INTERVAL_S = 5.0

# Ile znaków zdania i opisu odczytu mieści się w panelu bez rozjechania ramki.
SENTENCE_PREVIEW_CHARS = 66
READING_PREVIEW_CHARS = 62


@dataclass
class ReceiverMetrics:
    """Liczniki i stan jednej sesji odbiornika.

    Wszystkie wartości zmieniają się wyłącznie na podstawie realnych zdarzeń:
    przyjętego połączenia, odebranej porcji, złożonego zdania, błędu. Panel nie
    może pokazywać ruchu, którego nie było.
    """

    started_at: float = field(default_factory=time.monotonic)
    status: str = "LISTENING"
    peer: str = "-"
    connections: int = 0
    chunks: int = 0
    bytes_received: int = 0
    errors: int = 0
    sentences: int = 0
    gga_count: int = 0
    dpt_count: int = 0
    dbt_count: int = 0
    checksum_errors: int = 0
    field_errors: int = 0
    unsupported: int = 0
    malformed: int = 0
    stream_discarded_bytes: int = 0
    stream_oversized: int = 0
    last_chunk: bytes = b""
    last_sentence: str = ""
    last_reading: str = ""
    last_chunk_at: float | None = None

    @property
    def uptime(self) -> float:
        """Zwraca czas pracy od uruchomienia programu w sekundach."""
        return time.monotonic() - self.started_at

    @property
    def data_errors(self) -> int:
        """Zwraca sumę błędów danych: sumy kontrolnej, pól i nieznanych typów."""
        return (
            self.checksum_errors
            + self.field_errors
            + self.unsupported
            + self.malformed
        )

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
        description="Odbiornik TCP z framerem i parserem NMEA 0183."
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


def describe_reading(
    sentence_type: str, data: DecodedSentence
) -> str:
    """Buduje krótki, czytelny opis zdekodowanego zdania do panelu.

    Opis powstaje wyłącznie z wartości, które naprawdę były w zdaniu. Brak
    danych pokazujemy jako '-', żeby nie sugerować zmierzonego zera.
    """
    if isinstance(data, GgaData):
        latitude = "-" if data.latitude is None else f"{data.latitude:.6f}"
        longitude = "-" if data.longitude is None else f"{data.longitude:.6f}"
        fix = "-" if data.fix_quality is None else str(data.fix_quality)
        satellites = "-" if data.satellites is None else str(data.satellites)
        return f"{sentence_type} poz={latitude},{longitude} fix={fix} sat={satellites}"

    if isinstance(data, DptData):
        offset = "-" if data.offset_m is None else f"{data.offset_m:.2f} m"
        return f"{sentence_type} gleb={data.depth_m:.2f} m offset={offset}"

    if isinstance(data, DbtData):
        return (
            f"{sentence_type} gleb={data.meters:.2f} m "
            f"({data.feet:.1f} ft / {data.fathoms:.1f} fm)"
        )

    return sentence_type


def handle_sentence(
    sentence: str,
    metrics: ReceiverMetrics,
    logger,
) -> None:
    """Przetwarza jedno kompletne zdanie i aktualizuje liczniki.

    Wydzielone z pętli odbiornika, żeby dało się to sprawdzić w teście bez
    gniazda: funkcja nie wie, skąd przyszło zdanie, i nie wysyła nic z powrotem.
    """
    metrics.sentences += 1
    metrics.last_sentence = sentence

    try:
        parsed = parse_sentence(sentence)
    except ChecksumError as error:
        metrics.checksum_errors += 1
        logger.warning(
            "Błędna suma kontrolna (%s zamiast %s): %s",
            error.actual,
            error.expected,
            escape_preview(sentence.encode("latin-1"), 120),
        )
        return
    except ParseError as error:
        metrics.malformed += 1
        logger.warning(
            "Niepoprawne zdanie (%s): %s",
            error,
            escape_preview(sentence.encode("latin-1"), 120),
        )
        return

    try:
        data = decode_sentence(parsed)
    except UnsupportedSentence as error:
        # Nieznany typ to nie błąd transmisji, tylko zdanie spoza prototypu.
        # Logujemy na DEBUG poziomie, żeby multiplexer z RMC nie zalewał logu.
        metrics.unsupported += 1
        logger.debug("Pominięto nieobsługiwany typ %s", error.sentence_type)
        return
    except FieldError as error:
        metrics.field_errors += 1
        logger.warning(
            "Błąd pola w %s: %s", parsed.sentence_type, error
        )
        return

    if isinstance(data, GgaData):
        metrics.gga_count += 1
    elif isinstance(data, DptData):
        metrics.dpt_count += 1
    elif isinstance(data, DbtData):
        metrics.dbt_count += 1

    metrics.last_reading = describe_reading(parsed.sentence_type, data)
    logger.debug(
        "Zdanie %s z talkera %s: %s",
        parsed.sentence_type,
        parsed.talker,
        metrics.last_reading,
    )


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

    sentence_preview = (
        escape_preview(metrics.last_sentence.encode("latin-1"), SENTENCE_PREVIEW_CHARS)
        if metrics.last_sentence
        else "-"
    )
    reading_preview = (
        metrics.last_reading[:READING_PREVIEW_CHARS]
        if metrics.last_reading
        else "-"
    )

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
        (
            "ZDANIA",
            f"{format_count(metrics.sentences)} "
            f"(GGA {format_count(metrics.gga_count)} / "
            f"DPT {format_count(metrics.dpt_count)} / "
            f"DBT {format_count(metrics.dbt_count)})",
        ),
        (
            "BLEDY",
            f"{format_count(metrics.errors + metrics.data_errors)} "
            f"(suma kontrolna: {metrics.checksum_errors}, "
            f"pola: {metrics.field_errors}, "
            f"nieznane: {metrics.unsupported + metrics.malformed})",
        ),
        (
            "STRUMIEN",
            f"śmieci: {format_bytes(metrics.stream_discarded_bytes)} | "
            f"za długie zdania: {metrics.stream_oversized}",
        ),
        None,
        "OSTATNIE ZDANIE:",
        f"  {sentence_preview}",
        "OSTATNI ODCZYT:",
        f"  {reading_preview}",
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
        "Podsumowanie: status=%s polaczenia=%d porcje=%d bajty=%d zdania=%d "
        "(GGA=%d DPT=%d DBT=%d) bledy=%d [suma=%d pola=%d nieznane=%d "
        "zle_zdania=%d] smieci=%d B czas=%s",
        metrics.status,
        metrics.connections,
        metrics.chunks,
        metrics.bytes_received,
        metrics.sentences,
        metrics.gga_count,
        metrics.dpt_count,
        metrics.dbt_count,
        metrics.errors + metrics.data_errors,
        metrics.checksum_errors,
        metrics.field_errors,
        metrics.unsupported,
        metrics.malformed,
        metrics.stream_discarded_bytes,
        format_duration(metrics.uptime),
    )


def run_receiver(
    server: TcpServer,
    framer: StreamFramer,
    config: ReceiverConfig,
    metrics: ReceiverMetrics,
    stop: ShutdownFlag,
    logger,
    host: str,
    port: int,
    panel_interval_s: float,
) -> None:
    """Główna pętla odbiornika: nasłuch, odbiór, ramkowanie, parsowanie, panel.

    Pętla nie kończy się przy rozłączeniu klienta - wraca do nasłuchu, żeby
    symulator mógł połączyć się ponownie. Wyjście następuje tylko po żądaniu
    zatrzymania (Ctrl+C albo sygnał przerwania).
    """
    connection = None
    last_draw = 0.0
    last_summary = time.monotonic()

    def refresh_stream_stats() -> None:
        """Przepisuje liczniki framera do metryk widocznych w panelu."""
        stats = framer.stats
        metrics.stream_discarded_bytes = stats.discarded_bytes
        metrics.stream_oversized = stats.oversized_sentences

    try:
        while not stop.requested:
            now = time.monotonic()

            # Panel rysujemy w jednym miejscu pętli i nie częściej niż co
            # panel_interval_s. Przy szybkim strumieniu zapobiega to zalaniu
            # terminala setkami odświeżeń na sekundę.
            if now - last_draw >= panel_interval_s:
                refresh_stream_stats()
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
                # Bufor poprzedniej sesji nie może wejść w skład pierwszego
                # zdania nowego klienta.
                framer.reset_buffer()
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

            # Framer może zwrócić zero, jedno albo wiele zdań - TCP nie
            # gwarantuje, że granica odczytu pokrywa się z granicą zdania.
            for sentence in framer.feed(payload):
                handle_sentence(sentence, metrics, logger)

            refresh_stream_stats()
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
    framer = StreamFramer()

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
            framer,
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

    metrics.stream_discarded_bytes = framer.stats.discarded_bytes
    metrics.stream_oversized = framer.stats.oversized_sentences
    metrics.status = "STOPPED"
    clear_screen()
    print_panel(build_status_panel(metrics, config, bound_host, bound_port))
    print("Odbiornik zakończył pracę.")

    log_summary(logger, metrics)
    logger.info("Odbiornik zatrzymany")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
