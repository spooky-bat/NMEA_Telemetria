"""
Module: demo.py
Version: 0.1.0
Description: Terminalowy wrapper na cały system NMEA. W jednym oknie prowadzi
użytkownika przez proces: wybór mapy CSV, konwersja na zdania NMEA, wysyłka
przez symulator, odbiór i zapis w odbiorniku, na końcu podgląd bazy.

Wrapper NIE duplikuje logiki: uruchamia istniejące programy (receiver i
simulator) jako osobne procesy połączone prawdziwym TCP. Sender i receiver
działają w tle, a ich stan pokazujemy w dwóch sekcjach na jednym ekranie.
"""

from __future__ import annotations

import argparse
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

# Dołączenie katalogu app/ do ścieżki importów, żeby wrapper działał uruchomiony
# bezpośrednio (python tools/demo.py) i mógł używać modułów projektu.
APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from common.config import (  # noqa: E402
    SettingsError,
    get_database_path,
    load_settings,
    resolve_path,
)
from common.logging_setup import use_utf8_output  # noqa: E402
from storage.database_reader import (  # noqa: E402
    DatabaseNotFoundError,
    get_diagnostics,
    open_connection,
)
from tools.csv_to_nmea import (  # noqa: E402
    DEFAULT_MAPS_DIR,
    choose_map_file,
    load_csv_rows,
    process_row,
)
from tools.database_viewer import build_report  # noqa: E402

# Wersja prezentowana w nagłówku. Odpowiada wersji tego pliku.
PROGRAM_VERSION = "v0.1.0"

# Co ile sekund odświeżamy obraz w trakcie wysyłki.
REFRESH_INTERVAL_S = 0.5

# Ile ostatnich pomiarów pokazać w końcowym podglądzie bazy.
PREVIEW_LIMIT = 10

# Ile czekamy, aż odbiornik zacznie nasłuchiwać na porcie.
STARTUP_TIMEOUT_S = 10.0


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """Czyta argumenty wiersza poleceń.

    Domyślnie działamy interaktywnie: pytamy o mapę z tools/maps/. Do testów
    i automatyzacji można podać --csv oraz pozostałe parametry jawnie.
    """
    parser = argparse.ArgumentParser(
        description=(
            "Demonstracja całego systemu NMEA w jednym terminalu: CSV -> NMEA "
            "-> symulator -> odbiornik -> SQLite -> podgląd."
        )
    )
    parser.add_argument(
        "--csv",
        metavar="PLIK",
        help="Plik CSV z mapą; bez tej flagi wrapper pyta o mapę z tools/maps/.",
    )
    parser.add_argument(
        "--database",
        metavar="SCIEZKA",
        help="Plik bazy SQLite; domyślnie database.path z config/settings.json.",
    )
    parser.add_argument(
        "--survey",
        metavar="NAZWA",
        help="Nazwa sesji/mapy; domyślnie nazwa pliku CSV bez rozszerzenia.",
    )
    parser.add_argument(
        "--frames",
        type=int,
        default=0,
        metavar="N",
        help="Ile punktów wysłać; 0 = wszystkie punkty z mapy (domyślnie 0).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.2,
        metavar="SEK",
        help="Odstęp między punktami w sekundach (domyślnie 0.2).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        metavar="PORT",
        help="Port receivera; 0 = wybierz wolny automatycznie (domyślnie 0).",
    )
    return parser.parse_args(argv)


def find_free_port() -> int:
    """Znajduje wolny port TCP na 127.0.0.1.

    Otwieramy tymczasowe gniazdo na porcie 0, odczytujemy przydzielony numer
    i zamykamy. Między zwolnieniem a użyciem istnieje minimalne ryzyko zajęcia
    portu, ale dla lokalnej demonstracji to wystarczające i proste.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def wait_for_receiver(process: subprocess.Popen, host: str, port: int) -> bool:
    """Czeka, aż odbiornik zacznie przyjmować połączenia albo się wyłoży.

    Zwraca True, gdy port odpowiada. False oznacza, że proces padł albo minął
    limit czasu - wtedy wrapper przerywa demonstrację z czytelnym komunikatem.
    """
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        try:
            socket.create_connection((host, port), timeout=0.2).close()
            return True
        except OSError:
            time.sleep(0.1)
    return False


def build_sentences_file(rows: list[dict], directory: Path) -> Path:
    """Zamienia wiersze CSV na plik zdań NMEA gotowy dla symulatora.

    Używamy funkcji konwertera, więc zdania mają prawdziwe sumy kontrolne
    i końcówki CR LF. Plik jest tymczasowy - po demonstracji go usuwamy.
    """
    sentences: list[str] = []
    for row in rows:
        sentences.extend(process_row(row))

    text = "\r\n".join(sentences) + "\r\n"
    path = directory / "sentencje_demo.txt"
    path.write_bytes(text.encode("ascii"))
    return path


def init_database(database_path: Path) -> bool:
    """Uruchamia init_database.py i zwraca True, gdy struktura jest gotowa.

    Wywołujemy istniejący program jako podproces, żeby wrapper nie powielał
    logiki migracji schematu. Pełne wyjście pokazujemy tylko przy błędzie.
    """
    result = subprocess.run(
        [sys.executable, "storage/init_database.py", "--database", str(database_path)],
        cwd=APP_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        print("BŁĄD: nie udało się przygotować bazy.", file=sys.stderr)
        print(result.stdout, file=sys.stderr)
        print(result.stderr, file=sys.stderr)
        return False
    return True


def survey_name_from_map(csv_path: Path) -> str:
    """Buduje domyślną nazwę sesji z nazwy pliku mapy (bez rozszerzenia)."""
    return csv_path.stem or f"sesja_{datetime.now():%Y%m%d_%H%M%S}"


def summarize_errors(diagnostics: dict) -> int:
    """Sumuje ramki, których status parsowania nie jest 'ok'."""
    return sum(
        count
        for status, count in diagnostics.get("raw_status", {}).items()
        if status != "ok"
    )


def format_type_counts(diagnostics: dict) -> str:
    """Buduje czytelny tekst rozkładu typów GGA/DPT/DBT."""
    types = diagnostics.get("types", {})
    if not types:
        return "-"
    return ", ".join(f"{name}={types[name]}" for name in sorted(types))


def render_screen(
    phase: str,
    csv_path: Path,
    database_path: Path,
    survey_name: str,
    host: str,
    port: int,
    frames: int,
    diagnostics: dict | None,
    sender_running: bool,
    receiver_running: bool,
) -> None:
    """Rysuje pojedynczy obraz: fazę, sekcję SENDER i sekcję RECEIVER.

    Funkcja tylko składa tekst z realnych liczników odczytanych z bazy.
    Nie symuluje ruchu - gdy nie ma danych, pokazuje zera i myślniki.
    """
    diagnostics = diagnostics or {}
    measurements = diagnostics.get("measurements", 0)
    raw_messages = diagnostics.get("raw_messages", 0)
    # Każdy punkt mapy daje trzy zdania (GGA, DPT, DBT). Postęp liczymy z
    # faktycznie odebranych ramek, więc odzwierciedla to, co doszło do bazy.
    target_sentences = frames * 3
    completed_cycles = min(frames, raw_messages // 3) if frames else 0

    lines: list[str] = [
        "=" * 78,
        " NMEA TELEMETRIA - DEMONSTRACJA (wrapper)",
        f" Wersja: {PROGRAM_VERSION}",
        "=" * 78,
        f" Mapa:   {csv_path.name}",
        f" Baza:   {database_path}",
        f" Faza:   {phase}",
        "",
        "=" * 78,
        " SENDER (SYMULATOR NMEA)",
        "=" * 78,
        f" Cel:              {host}:{port}",
        f" Sesja/mapa:       {survey_name}",
        f" Komplety:         {completed_cycles}/{frames}",
        f" Zdania (ramki):   {raw_messages}/{target_sentences}",
        f" Status:           {'WYSYŁA' if sender_running else 'ZAKOŃCZONY'}",
        "",
        "=" * 78,
        " RECEIVER (ODBIORNIK -> SQLITE)",
        "=" * 78,
        f" Nasłuch:          {host}:{port}",
        f" Pomiary w bazie:  {measurements}",
        f" Ramki w bazie:    {raw_messages}",
        f" Typy:             {format_type_counts(diagnostics)}",
        f" Błędy danych:     {summarize_errors(diagnostics)}",
        f" Status:           {'NASŁUCHUJE' if receiver_running else 'ZATRZYMANY'}",
        "",
        "=" * 78,
        " Ctrl+C przerywa demonstrację.",
    ]

    print("\033[2J\033[H", end="")
    print("\n".join(lines))


def main(argv: list[str] | None = None) -> int:
    """Punkt wejścia wrappera. Kod wyjścia 0 = sukces."""
    use_utf8_output()
    arguments = parse_arguments(argv)

    if arguments.frames < 0:
        print("BŁĄD: --frames nie może być ujemne", file=sys.stderr)
        return 1
    if arguments.interval <= 0:
        print("BŁĄD: --interval musi być większy od zera", file=sys.stderr)
        return 1

    # Ścieżka bazy: jawna flaga albo wartość z konfiguracji.
    try:
        settings = load_settings()
        default_database = get_database_path(settings)
    except SettingsError as error:
        print(f"BŁĄD KONFIGURACJI: {error}", file=sys.stderr)
        return 1
    database_path = (
        resolve_path(arguments.database)
        if arguments.database
        else default_database
    )

    # Wybór mapy: jawna ścieżka albo interaktywna lista z tools/maps/.
    if arguments.csv:
        csv_path = Path(arguments.csv)
        if not csv_path.is_file():
            print(f"BŁĄD: plik CSV '{arguments.csv}' nie istnieje.", file=sys.stderr)
            return 1
    else:
        try:
            csv_path = choose_map_file(DEFAULT_MAPS_DIR)
        except (FileNotFoundError, ValueError) as error:
            print(f"BŁĄD: {error}", file=sys.stderr)
            return 1

    # Faza 1: wczytanie i konwersja CSV.
    rows = load_csv_rows(csv_path)
    if not rows:
        print("BŁĄD: brak poprawnych wierszy w pliku CSV.", file=sys.stderr)
        return 1

    frames = arguments.frames or len(rows)
    if frames > len(rows) and arguments.frames:
        # Symulator zawija plik, ale dla czytelnej demonstracji ograniczamy
        # do liczby punktów, chyba że użytkownik świadomie podał mniej.
        frames = min(frames, len(rows))

    survey_name = arguments.survey or survey_name_from_map(csv_path)
    workdir = Path(tempfile.mkdtemp(prefix="nmea_demo_"))
    sentences_path = build_sentences_file(rows, workdir)

    if not init_database(database_path):
        shutil.rmtree(workdir, ignore_errors=True)
        return 1

    port = arguments.port or find_free_port()
    host = "127.0.0.1"

    receiver = None
    simulator = None
    connection = None
    sender_running = False
    receiver_running = False
    try:
        # Faza 2: odbiornik w tle. Uruchamiamy go jako osobny proces, bo
        # symulator i odbiornik muszą rozmawiać prawdziwym TCP.
        receiver = subprocess.Popen(
            [
                sys.executable,
                "receiver/receiver.py",
                "--host",
                host,
                "--port",
                str(port),
                "--database",
                str(database_path),
                "--survey",
                survey_name,
            ],
            cwd=APP_DIR,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if not wait_for_receiver(receiver, host, port):
            print(
                "BŁĄD: odbiornik nie wystartował na "
                f"{host}:{port}. Sprawdź logi w app/logs/.",
                file=sys.stderr,
            )
            return 1
        receiver_running = True

        # Symulator w tle - wysyła zdania z pliku, cykl po cyklu.
        simulator = subprocess.Popen(
            [
                sys.executable,
                "simulator/simulator.py",
                "--host",
                host,
                "--port",
                str(port),
                "--data-file",
                str(sentences_path),
                "--frames",
                str(frames),
                "--interval",
                str(arguments.interval),
            ],
            cwd=APP_DIR,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        sender_running = True

        # Faza 3: podgląd na żywo. Odczytujemy bazę, a nie panele procesów,
        # bo baza jest wspólnym, prawdziwym źródłem prawdy.
        try:
            connection = open_connection(database_path)
        except DatabaseNotFoundError as error:
            print(f"BŁĄD: {error}", file=sys.stderr)
            return 1

        while simulator.poll() is None:
            diagnostics = get_diagnostics(connection)
            render_screen(
                "WYSYŁKA I ODBIÓR",
                csv_path,
                database_path,
                survey_name,
                host,
                port,
                frames,
                diagnostics,
                sender_running,
                receiver_running,
            )
            time.sleep(REFRESH_INTERVAL_S)

        sender_running = False
        # Krótka chwila, żeby odbiornik zapisał ostatnie ramki.
        time.sleep(0.5)
        diagnostics = get_diagnostics(connection)
        render_screen(
            "ZAKOŃCZONO WYSYŁKĘ",
            csv_path,
            database_path,
            survey_name,
            host,
            port,
            frames,
            diagnostics,
            sender_running,
            receiver_running,
        )
    except KeyboardInterrupt:
        print("\nPrzerwano przez użytkownika.")
    finally:
        # Sprzątanie procesów i połączeń. Receiver kończymy po symulatorze,
        # żeby nie zgubić ostatnich zapisów.
        if simulator is not None and simulator.poll() is None:
            simulator.terminate()
            try:
                simulator.wait(timeout=5)
            except subprocess.TimeoutExpired:
                simulator.kill()
        if receiver is not None and receiver.poll() is None:
            receiver.terminate()
            try:
                receiver.wait(timeout=5)
            except subprocess.TimeoutExpired:
                receiver.kill()
        if connection is not None:
            connection.close()
        shutil.rmtree(workdir, ignore_errors=True)

    # Faza 4: końcowy podgląd bazy tym samym narzędziem co na co dzień.
    print("\n")
    lines, exit_code = build_report(database_path, PREVIEW_LIMIT, 0.0)
    print("\n".join(lines))
    print(" DEMONSTRACJA ZAKOŃCZONA.")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
