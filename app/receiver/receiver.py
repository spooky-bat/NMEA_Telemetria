"""
Module: receiver.py
Version: 0.5.0
Description: Samodzielny program odbiornika. Koordynuje serwer TCP, framer,
parser, normalizator i zapis do SQLite, a na bieżąco pokazuje stan pracy
i liczniki transmisji oraz przetwarzania. Przy starcie ustala nazwę sesji/mapy
(survey) i przypisuje do niej wszystkie zapisane pomiary. Nie tworzy żadnych
danych samodzielnie - zapisuje tylko to, co przyszło z sieci.
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

# Dołączenie katalogu app/ do ścieżki importów. Dzięki temu program działa
# uruchomiony bezpośrednio (python receiver/receiver.py) i nie wymaga
# instalowania pakietu ani ustawiania PYTHONPATH.
APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from common.config import SettingsError, load_settings  # noqa: E402
from common.logging_setup import setup_logging, use_utf8_output  # noqa: E402
from common.records import (  # noqa: E402
    PARSE_STATUS_CHECKSUM_ERROR,
    PARSE_STATUS_MALFORMED,
    PARSE_STATUS_OK,
    PARSE_STATUS_UNSUPPORTED,
    MeasurementRecord,
)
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
    peek_sentence_type,
)
from receiver.normalizer import Normalizer, make_raw_message  # noqa: E402
from receiver.receiver_config import ReceiverConfig  # noqa: E402
from receiver.stream_framer import StreamFramer  # noqa: E402
from receiver.tcp_server import (  # noqa: E402
    TcpConnectionClosed,
    TcpServer,
    TcpTransportError,
    describe_endpoint,
)
from storage.database_writer import (  # noqa: E402
    DatabaseWriter,
    StorageError,
)
from storage.storage_config import StorageConfig  # noqa: E402

# Wersja prezentowana w panelu programu. Odpowiada wersji tego pliku.
PROGRAM_VERSION = "v0.5.0"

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
    przyjętego połączenia, odebranej porcji, złożonego zdania, udanego zapisu.
    Panel nie może pokazywać ruchu, którego nie było.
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
    storage_enabled: bool = False
    survey_name: str = "-"
    raw_saved: int = 0
    measurements_saved: int = 0
    store_errors: int = 0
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
        """Zwraca sumę błędów danych: sumy kontrolnej, pól, nieznanych typów."""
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
    zapisany w settings.json. --database wskazuje inny plik bazy, co jest
    przydatne w testach, żeby nie mieszać danych z codzienną bazą.
    """
    parser = argparse.ArgumentParser(
        description="Odbiornik TCP z framerem, parserem i zapisem do SQLite."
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
    parser.add_argument(
        "--database",
        metavar="SCIEZKA",
        help="Plik bazy SQLite; domyślnie database.path z config/settings.json",
    )
    parser.add_argument(
        "--survey",
        metavar="NAZWA",
        help=(
            "Nazwa sesji/mapy, do której trafią pomiary. Bez tej flagi "
            "odbiornik zapyta o nazwę w terminalu, a przy braku interakcji "
            "użyje nazwy z datą i godziną."
        ),
    )
    return parser.parse_args(argv)


def resolve_survey_name(argument: str | None) -> str:
    """Ustala nazwę sesji/mapy przed startem zapisu.

    Priorytet ma jawna flaga --survey. Bez niej pytamy w terminalu tylko wtedy,
    gdy praca jest interaktywna; przy przekierowanym wyjściu lub w testach
    generujemy nazwę z datą i godziną, żeby nie blokować programu. Dzięki temu
    każdy pomiar ma sesję, a użytkownik nie musi nic wpisywać.
    """
    if argument is not None:
        name = argument.strip()
        if not name:
            raise ValueError("--survey nie może być pustą nazwą")
        return name

    default_name = f"sesja_{datetime.now():%Y%m%d_%H%M%S}"
    interactive = is_interactive() and sys.stdin is not None and sys.stdin.isatty()
    if not interactive:
        return default_name

    try:
        raw = input(f"Nazwa sesji/mapy [Enter = {default_name}]: ")
    except EOFError:
        return default_name

    return raw.strip() or default_name


def describe_reading(sentence_type: str, data: DecodedSentence) -> str:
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
    received_at: datetime | None = None,
    normalizer: Normalizer | None = None,
    writer: DatabaseWriter | None = None,
) -> None:
    """Przetwarza jedno kompletne zdanie, aktualizuje liczniki i zapisuje je.

    Każde zdanie - także błędne - trafia do raw_messages, żeby dało się później
    porównać surowy tekst z wynikiem parsowania. Pomiar do measurements idzie
    tylko wtedy, gdy zdanie jest poprawne i obsługiwane. Writer i normalizer są
    opcjonalne, dzięki czemu funkcję można testować bez bazy.
    """
    if received_at is None:
        received_at = datetime.now(timezone.utc)

    metrics.sentences += 1
    metrics.last_sentence = sentence

    sentence_type = peek_sentence_type(sentence)
    checksum_ok: bool | None = None
    status = PARSE_STATUS_OK
    detail: str | None = None
    measurement: MeasurementRecord | None = None

    try:
        parsed = parse_sentence(sentence)
    except ChecksumError as error:
        metrics.checksum_errors += 1
        status = PARSE_STATUS_CHECKSUM_ERROR
        checksum_ok = False
        detail = str(error)
        logger.warning(
            "Błędna suma kontrolna (%s zamiast %s): %s",
            error.actual,
            error.expected,
            escape_preview(sentence.encode("latin-1"), 120),
        )
    except ParseError as error:
        metrics.malformed += 1
        status = PARSE_STATUS_MALFORMED
        detail = str(error)
        logger.warning(
            "Niepoprawne zdanie (%s): %s",
            error,
            escape_preview(sentence.encode("latin-1"), 120),
        )
    else:
        sentence_type = parsed.sentence_type
        checksum_ok = True

        try:
            data = decode_sentence(parsed)
        except UnsupportedSentence as error:
            # Nieznany typ to nie błąd transmisji, tylko zdanie spoza prototypu.
            metrics.unsupported += 1
            status = PARSE_STATUS_UNSUPPORTED
            detail = str(error)
            logger.debug("Pominięto nieobsługiwany typ %s", error.sentence_type)
        except FieldError as error:
            metrics.field_errors += 1
            status = PARSE_STATUS_MALFORMED
            detail = str(error)
            logger.warning("Błąd pola w %s: %s", parsed.sentence_type, error)
        else:
            _count_decoded(data, metrics)
            metrics.last_reading = describe_reading(
                parsed.sentence_type, data
            )
            logger.debug(
                "Zdanie %s z talkera %s: %s",
                parsed.sentence_type,
                parsed.talker,
                metrics.last_reading,
            )

            if normalizer is not None:
                measurement = normalizer.normalize(parsed, data, received_at)

    if writer is None:
        return

    raw = make_raw_message(
        sentence=sentence,
        received_at=received_at,
        sentence_type=sentence_type,
        checksum_ok=checksum_ok,
        parse_status=status,
        error_detail=detail,
    )

    try:
        writer.save(raw, measurement)
    except StorageError as error:
        metrics.store_errors += 1
        logger.error("Nie udało się zapisać zdania do bazy: %s", error)
        return

    metrics.raw_saved += 1
    if measurement is not None:
        metrics.measurements_saved += 1


def _count_decoded(data: DecodedSentence, metrics: ReceiverMetrics) -> None:
    """Zwiększa licznik właściwego typu na podstawie zdekodowanego rekordu."""
    if isinstance(data, GgaData):
        metrics.gga_count += 1
    elif isinstance(data, DptData):
        metrics.dpt_count += 1
    elif isinstance(data, DbtData):
        metrics.dbt_count += 1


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
    sentences_per_second = metrics.sentences / uptime if uptime > 0 else 0.0
    idle_seconds = (
        None
        if metrics.last_chunk_at is None
        else time.monotonic() - metrics.last_chunk_at
    )

    sentence_preview = (
        escape_preview(
            metrics.last_sentence.encode("latin-1"), SENTENCE_PREVIEW_CHARS
        )
        if metrics.last_sentence
        else "-"
    )
    reading_preview = (
        metrics.last_reading[:READING_PREVIEW_CHARS]
        if metrics.last_reading
        else "-"
    )

    if metrics.storage_enabled:
        storage_text = (
            f"{format_count(metrics.measurements_saved)} pomiarów / "
            f"{format_count(metrics.raw_saved)} ramek "
            f"(błędy: {format_count(metrics.store_errors)})"
        )
    else:
        storage_text = "wyłączony"

    rows: list[tuple[str, str] | str | None] = [
        ("STATUS", metrics.status),
        ("UPTIME", format_duration(uptime)),
        ("PROTOKOL", config.protocol),
        ("SESJA", metrics.survey_name),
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
            f"{format_rate(chunks_per_second, 'porcji/s')} | "
            f"{format_rate(sentences_per_second, 'zdań/s')}",
        ),
        (
            "ZDANIA",
            f"{format_count(metrics.sentences)} "
            f"(GGA {format_count(metrics.gga_count)} / "
            f"DPT {format_count(metrics.dpt_count)} / "
            f"DBT {format_count(metrics.dbt_count)})",
        ),
        ("ZAPIS", storage_text),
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

    Dzięki temu po fakcie można sprawdzić, czy transmisja i zapis rzeczywiście
    trwały, nawet gdy nikt nie patrzył na terminal.
    """
    logger.info(
        "Podsumowanie: status=%s sesja=%s polaczenia=%d porcje=%d bajty=%d "
        "zdania=%d (GGA=%d DPT=%d DBT=%d) zdania_s=%.2f bledy=%d [suma=%d "
        "pola=%d nieznane=%d zle_zdania=%d] smieci=%d B zapis=%d pomiarow/%d "
        "ramek bledy_zapisu=%d czas=%s",
        metrics.status,
        metrics.survey_name,
        metrics.connections,
        metrics.chunks,
        metrics.bytes_received,
        metrics.sentences,
        metrics.gga_count,
        metrics.dpt_count,
        metrics.dbt_count,
        metrics.sentences / metrics.uptime if metrics.uptime > 0 else 0.0,
        metrics.errors + metrics.data_errors,
        metrics.checksum_errors,
        metrics.field_errors,
        metrics.unsupported,
        metrics.malformed,
        metrics.stream_discarded_bytes,
        metrics.measurements_saved,
        metrics.raw_saved,
        metrics.store_errors,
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
    normalizer: Normalizer | None = None,
    writer: DatabaseWriter | None = None,
) -> None:
    """Główna pętla odbiornika: nasłuch, odbiór, parsowanie, zapis, panel.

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
                # Bufor i pozycja poprzedniej sesji nie mogą wejść w skład
                # danych nowego klienta.
                framer.reset_buffer()
                if normalizer is not None:
                    normalizer.tracker.reset()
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
                handle_sentence(
                    sentence,
                    metrics,
                    logger,
                    received_at=datetime.now(timezone.utc),
                    normalizer=normalizer,
                    writer=writer,
                )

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
        storage_config = StorageConfig.from_settings(settings)
    except (KeyError, TypeError, ValueError) as error:
        logger.error("Niepoprawna konfiguracja odbiornika: %s", error)
        return 1

    database_path = (
        Path(arguments.database)
        if arguments.database
        else storage_config.database_path
    )

    host = arguments.host or config.host
    port = arguments.port if arguments.port is not None else config.port

    stop = ShutdownFlag()
    install_shutdown_handlers(stop)

    # Najpierw otwieramy bazę, bo dopiero w niej powstaje sesja/mapa.
    writer = DatabaseWriter(database_path)
    try:
        writer.open()
    except StorageError as error:
        logger.error("%s", error)
        return 1

    # Ustalamy nazwę sesji i tworzymy (lub odnajdujemy) jej wpis. Wszystkie
    # pomiary tej sesji dostaną ten sam survey_id.
    try:
        survey_name = resolve_survey_name(arguments.survey)
        survey_id = writer.create_or_get_survey(survey_name)
    except (ValueError, StorageError) as error:
        logger.error("Nie można ustalić sesji zapisu: %s", error)
        writer.close()
        return 1

    normalizer = Normalizer(
        storage_config.source,
        storage_config.attach_position_max_age_s,
        survey_id=survey_id,
    )

    server = TcpServer(host, port, chunk_size=config.chunk_size)
    try:
        try:
            bound_host, bound_port = server.start()
        except OSError as error:
            # Logger konsoli ma próg WARNING, więc komunikat trafi też na ekran.
            logger.error(
                "Nie można otworzyć portu %s:%s - %s", host, port, error
            )
            return 1

        logger.info(
            "Odbiornik nasłuchuje na %s:%s (protokół %s), zapis do %s",
            bound_host,
            bound_port,
            config.protocol,
            database_path,
        )
        logger.info(
            "Diagnostyka zapisu: source=%s, przypisywanie pozycji=%s",
            storage_config.source,
            (
                f"do {storage_config.attach_position_max_age_s:g} s"
                if storage_config.attach_position_max_age_s > 0
                else "wyłączone"
            ),
        )
        logger.info(
            "Sesja zapisu: '%s' (survey_id=%d). Pomiary trafią do tej sesji.",
            survey_name,
            survey_id,
        )

        metrics = ReceiverMetrics(storage_enabled=True, survey_name=survey_name)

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
                StreamFramer(),
                config,
                metrics,
                stop,
                logger,
                bound_host,
                bound_port,
                panel_interval_s,
                normalizer=normalizer,
                writer=writer,
            )
        except KeyboardInterrupt:
            # Zabezpieczenie, gdyby handler sygnału nie zdążył zadziałać.
            stop.request()

        metrics.status = "STOPPED"
        clear_screen()
        print_panel(
            build_status_panel(metrics, config, bound_host, bound_port)
        )
        print("Odbiornik zakończył pracę.")

        log_summary(logger, metrics)
        logger.info("Odbiornik zatrzymany")
        return 0
    finally:
        writer.close()


if __name__ == "__main__":
    raise SystemExit(main())
