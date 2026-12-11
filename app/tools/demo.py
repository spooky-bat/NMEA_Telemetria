"""
Module: demo.py
Version: 0.7.0
Description: Terminalowy wrapper na cały system NMEA. W jednym oknie prowadzi
użytkownika przez proces: wybór mapy CSV, nadanie nazwy pomiaru/sesji,
konwersja na zdania NMEA, wysyłka przez symulator, odbiór i zapis w odbiorniku,
na końcu podgląd bazy.

Wrapper NIE duplikuje logiki: uruchamia istniejące programy (receiver i
simulator) jako osobne procesy połączone prawdziwym TCP. Sender i receiver
działają w tle, a ich stan oraz stale odświeżaną tabelę bazy pokazujemy na
jednym ekranie.
"""

from __future__ import annotations

import argparse
import shutil
import socket
import sqlite3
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
from common.terminal import is_interactive  # noqa: E402
from storage.database_reader import (  # noqa: E402
    DatabaseNotFoundError,
    fetch_latest_measurements,
    fetch_measurements_page,
    get_diagnostics,
    open_connection,
)
from tools.csv_to_nmea import (  # noqa: E402
    DEFAULT_MAPS_DIR,
    count_data_rows,
    list_map_files,
    load_csv_rows,
    process_row,
)
from tools.database_viewer import (  # noqa: E402
    build_measurement_rows,
    build_table_header,
)

# Wersja prezentowana w nagłówku. Odpowiada wersji tego pliku.
PROGRAM_VERSION = "v0.7.0"

# Co ile sekund odświeżamy obraz w trakcie wysyłki.
REFRESH_INTERVAL_S = 0.5

# Ile ostatnich pomiarów pokazać na żywo w tabeli na dole ekranu.
LIVE_LIMIT = 8

# Ile pomiarów mieści jedna strona przeglądarki bazy w kroku 5.
PAGE_SIZE = 20

# Folder map użytkownika leży w katalogu głównym repozytorium, obok
# run_demo.bat, żeby był łatwo dostępny po pobraniu projektu.
USER_MAPS_DIR = APP_DIR.parent / "usermaps"

# Etykiety źródeł map pokazywane na liście wyboru.
LABEL_USER_MAP = "UŻYTKOWNIK"
LABEL_REFERENCE_MAP = "WZORZEC MAPY (demo)"

# Ile czekamy, aż odbiornik zacznie nasłuchiwać na porcie.
STARTUP_TIMEOUT_S = 10.0


def clear_screen() -> None:
    """Czyści terminal sekwencją ANSI, jak w podglądzie bazy.

    Dzięki temu każdy krok demonstracji zaczyna się od czystego ekranu,
    zamiast dopisywać się pod poprzednim krokiem.
    """
    print("\033[2J\033[H", end="")


def print_step_header(number: int, title: str) -> None:
    """Rysuje wspólny nagłówek kroku, np. KROK 1: WYBÓR MAPY.

    Jeden format dla wszystkich kroków sprawia, że użytkownik od razu widzi,
    w którym miejscu procesu jest.
    """
    print("=" * 78)
    print(f" KROK {number}: {title}")
    print("=" * 78)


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
        default=1.0,
        metavar="SEK",
        help="Odstęp między punktami w sekundach (domyślnie 1.0).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        metavar="PORT",
        help="Port receivera; 0 = wybierz wolny automatycznie (domyślnie 0).",
    )
    parser.add_argument(
        "--page-size",
        type=int,
        default=PAGE_SIZE,
        metavar="N",
        help=f"Ile pomiarów na stronę w kroku 5 (domyślnie {PAGE_SIZE}).",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help=(
            "Przed startem usuń dane z wybranej bazy (pomiary, ramki, sesje). "
            "Uwaga: to destrukcyjne; nagłówek kroku 3 pokaże czyszczenie."
        ),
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


def list_demo_maps() -> list[tuple[Path, str]]:
    """Zwraca mapy z obu folderów wraz z etykietą źródła.

    Najpierw mapy użytkownika z `usermaps/` (obok run_demo.bat), potem
    wbudowana mapa wzorcowa z `app/tools/maps/`. Dzięki etykietom użytkownik
    od razu widzi, które pliki są jego, a który jest przykładem.
    """
    # Folder użytkownika tworzymy, żeby po pobraniu projektu od razu było
    # wiadomo, gdzie wrzucać własne pliki CSV.
    try:
        USER_MAPS_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        # Brak praw do utworzenia folderu nie może wywalić demo; po prostu
        # pokażemy tylko mapy wzorcowe.
        pass

    entries: list[tuple[Path, str]] = [
        (path, LABEL_USER_MAP) for path in list_map_files(USER_MAPS_DIR)
    ]
    entries.extend(
        (path, LABEL_REFERENCE_MAP) for path in list_map_files(DEFAULT_MAPS_DIR)
    )
    return entries


def choose_demo_map() -> Path:
    """Pokazuje mapy użytkownika i wzorcową, prosi o numer; zwraca ścieżkę.

    Lista jest numerowana i opisana źródłem. Jeśli użytkownik nie ma jeszcze
    własnych map, pokazujemy podpowiedź, gdzie je wrzucić, ale nadal można
    wybrać mapę wzorcową do demonstracji.
    """
    entries = list_demo_maps()
    if not entries:
        raise FileNotFoundError(
            "Brak map CSV. Wrzuć plik do usermaps/ albo do "
            f"{DEFAULT_MAPS_DIR}."
        )

    print(f" Wzorzec mapy:     {DEFAULT_MAPS_DIR}")
    print(f" Mapy użytkownika: {USER_MAPS_DIR}")
    print()
    print(" Dostępne mapy:")

    if not any(label == LABEL_USER_MAP for _, label in entries):
        print(f"  (brak map użytkownika - wrzuć CSV do {USER_MAPS_DIR})")

    for index, (path, label) in enumerate(entries, start=1):
        points = count_data_rows(path)
        points_text = f"{points} punktów" if points is not None else "?"
        print(f"  {index}) [{label}] {path.name}   ({points_text})")

    if any(label == LABEL_REFERENCE_MAP for _, label in entries):
        print()
        print(
            " Mapa [WZORZEC MAPY (demo)] to wbudowany przykład. "
            "Własne mapy wrzucaj do usermaps/."
        )

    print()
    while True:
        try:
            raw = input(f" Wybierz numer mapy [1-{len(entries)}]: ").strip()
        except EOFError as error:
            raise ValueError(
                "Brak wyboru mapy (koniec wejścia). Podaj --csv."
            ) from error

        if raw.isdigit() and 1 <= int(raw) <= len(entries):
            return entries[int(raw) - 1][0]
        print(f" Nieprawidłowy wybór. Podaj liczbę od 1 do {len(entries)}.")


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


def wipe_database(database_path: Path) -> bool:
    """Usuwa wszystkie dane z bazy: pomiary, ramki i sesje.

    Używane przez flagę --fresh. Kasujemy w kolejności od najbardziej zależnych
    rekordów, w jednej transakcji, a na końcu zerujemy liczniki AUTOINCREMENT,
    żeby nowe pomiary znów miały id od 1. VACUUM jest próbą odzyskania miejsca;
    gdy przeszkadza inny czytelnik, pomijamy je bez przerywania pracy.
    """
    try:
        connection = sqlite3.connect(database_path, timeout=10.0)
    except sqlite3.Error as error:
        print(f"BŁĄD: nie można otworzyć bazy do czyszczenia: {error}", file=sys.stderr)
        return False

    try:
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            connection.execute("DELETE FROM measurements")
            connection.execute("DELETE FROM raw_messages")
            connection.execute("DELETE FROM surveys")
            try:
                connection.execute(
                    "DELETE FROM sqlite_sequence "
                    "WHERE name IN ('measurements', 'raw_messages', 'surveys')"
                )
            except sqlite3.Error:
                # sqlite_sequence istnieje tylko dla tabel z AUTOINCREMENT.
                pass
        try:
            connection.execute("VACUUM")
        except sqlite3.Error:
            pass
        return True
    except sqlite3.Error as error:
        print(f"BŁĄD: czyszczenie bazy nie powiodło się: {error}", file=sys.stderr)
        return False
    finally:
        connection.close()


def survey_name_from_map(csv_path: Path) -> str:
    """Buduje domyślną nazwę sesji z nazwy pliku mapy (bez rozszerzenia)."""
    return csv_path.stem or f"sesja_{datetime.now():%Y%m%d_%H%M%S}"


def resolve_survey_name(csv_path: Path, argument: str | None) -> str:
    """Ustala nazwę pomiaru/sesji: flaga --survey albo pytanie w terminalu.

    To osobny, widoczny krok demonstracji - nazwa trafia do tabeli surveys
    i wszystkie pomiary tej sesji dostają ten sam survey_id. Gdy flaga jest
    podana, nie pytamy. W trybie nieinteraktywnym (testy, przekierowanie)
    używamy nazwy pliku CSV, żeby nie blokować programu.
    """
    if argument is not None:
        name = argument.strip()
        if not name:
            raise ValueError("--survey nie może być pustą nazwą")
        print(f" Nazwa pomiaru: '{name}' (z flagi --survey)")
        return name

    default_name = survey_name_from_map(csv_path)
    interactive = is_interactive() and sys.stdin is not None and sys.stdin.isatty()
    if not interactive:
        print(f" Nazwa pomiaru: '{default_name}' (domyślnie z nazwy pliku)")
        return default_name

    print(f" Mapa: {csv_path.name}")
    try:
        raw = input(f" Nazwa pomiaru [Enter = {default_name}]: ")
    except EOFError:
        return default_name

    return raw.strip() or default_name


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


def fetch_last_raw(connection) -> dict | None:
    """Zwraca ostatnią surową ramkę z bazy albo None, gdy nic jeszcze nie ma.

    Dzięki temu w sekcji RECEIVER widać dokładnie to zdanie, które właśnie
    doszło - to najlepszy dowód, że transmisja naprawdę trwa.
    """
    if connection is None:
        return None
    try:
        row = connection.execute(
            "SELECT received_at, raw_text, parse_status "
            "FROM raw_messages ORDER BY id DESC LIMIT 1"
        ).fetchone()
    except sqlite3.Error:
        return None
    return dict(row) if row is not None else None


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
    measurements: list[dict] | None = None,
    last_raw: dict | None = None,
) -> None:
    """Rysuje pojedynczy obraz: fazę, SENDER, RECEIVER i tabelę bazy na żywo.

    Funkcja tylko składa tekst z realnych liczników odczytanych z bazy.
    Nie symuluje ruchu - gdy nie ma danych, pokazuje zera i myślniki.
    Tabela na dole odświeża się razem z ekranem, więc widać, jak dochodzą
    kolejne pomiary.
    """
    diagnostics = diagnostics or {}
    measurements = measurements or []
    measurement_count = diagnostics.get("measurements", 0)
    raw_messages = diagnostics.get("raw_messages", 0)
    # Każdy punkt mapy daje trzy zdania (GGA, DPT, DBT). Postęp liczymy z
    # faktycznie odebranych ramek, więc odzwierciedla to, co doszło do bazy.
    target_sentences = frames * 3
    completed_cycles = min(frames, raw_messages // 3) if frames else 0

    last_sentence = "-"
    if last_raw is not None:
        last_sentence = (last_raw.get("raw_text") or "-")[:66]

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
        f" Pomiary w bazie:  {measurement_count}",
        f" Ramki w bazie:    {raw_messages}",
        f" Typy:             {format_type_counts(diagnostics)}",
        f" Błędy danych:     {summarize_errors(diagnostics)}",
        f" Ostatnie zdanie:  {last_sentence}",
        f" Status:           {'NASŁUCHUJE' if receiver_running else 'ZATRZYMANY'}",
        "",
        "=" * 78,
        f" OSTATNIE POMIARY W BAZIE (na żywo, max {LIVE_LIMIT}):",
        "=" * 78,
    ]

    if measurements:
        table_header, table_separator = build_table_header()
        lines.append(" " + table_header)
        lines.append(" " + table_separator)
        lines.extend(" " + row for row in build_measurement_rows(measurements))
    else:
        lines.append(" (brak pomiarów - czekam na pierwsze zdania)")

    lines.extend(
        [
            "",
            "=" * 78,
            " Ctrl+C przerywa demonstrację.",
        ]
    )

    clear_screen()
    print("\n".join(lines))


def build_db_page_lines(
    connection,
    database_path: Path,
    page: int,
    page_size: int,
) -> tuple[list[str], int, int, int]:
    """Buduje obraz jednej strony przeglądarki bazy.

    Zwraca (linie, aktualna_strona, liczba_stron, liczba_pomiarów). Stronę
    przycinamy do poprawnego zakresu, więc wywołujący nie musi tego pilnować.
    """
    diagnostics = get_diagnostics(connection)
    total = diagnostics.get("measurements", 0)
    pages = max(1, (total + page_size - 1) // page_size)
    page = max(1, min(page, pages))

    rows = fetch_measurements_page(
        connection,
        limit=page_size,
        offset=(page - 1) * page_size,
        newest_first=False,
    )

    surveys_text = ", ".join(
        f"{name}={count}"
        for name, count in diagnostics.get("survey_counts", {}).items()
    ) or "-"

    lines: list[str] = [
        "=" * 78,
        " KROK 5: PODGLĄD BAZY",
        "=" * 78,
        f" Baza:     {database_path}",
        f" Pomiary:  {total} | Ramki: {diagnostics.get('raw_messages', 0)}",
        f" Sesje:    {surveys_text}",
        f" Strona:   {page}/{pages} (po {page_size} pomiarów)",
        "",
        "=" * 78,
        " POMIARY (od najstarszego):",
        "=" * 78,
    ]

    if rows:
        table_header, table_separator = build_table_header()
        lines.append(" " + table_header)
        lines.append(" " + table_separator)
        lines.extend(" " + row for row in build_measurement_rows(rows))
    else:
        lines.append(" (baza jest pusta)")

    lines.extend(
        [
            "",
            "=" * 78,
            " Komendy: numer strony | n = następna | p = poprzednia | q = wyjście",
        ]
    )
    return lines, page, pages, total


def browse_database(database_path: Path, page_size: int) -> int:
    """Przeglądarka bazy w kroku 5: strony zmieniane komendami z klawiatury.

    Po każdej komendzie ekran jest czyszczony i rysowany od nowa, więc krok 5
    pozostaje widoczny i aktualny. Przy braku interaktywnego terminala
    pokazujemy pierwszą stronę i kończymy, żeby nie blokować testów.
    """
    try:
        connection = open_connection(database_path)
    except DatabaseNotFoundError as error:
        print(f"BŁĄD: {error}", file=sys.stderr)
        return 1

    page = 1
    try:
        while True:
            lines, page, pages, _total = build_db_page_lines(
                connection, database_path, page, page_size
            )
            clear_screen()
            print("\n".join(lines))

            interactive = (
                is_interactive() and sys.stdin is not None and sys.stdin.isatty()
            )
            if not interactive:
                break

            try:
                raw = input(" Strona [numer/n/p/q]: ").strip().lower()
            except EOFError:
                break

            if raw in {"q", "quit", "exit"}:
                break
            if raw in {"", "n", "next"}:
                page = min(pages, page + 1)
                continue
            if raw in {"p", "prev"}:
                page = max(1, page - 1)
                continue
            if raw.isdigit():
                page = int(raw)
                continue
            # Nieznana komenda: po prostu rysujemy tę samą stronę ponownie.
    except KeyboardInterrupt:
        pass
    finally:
        connection.close()

    return 0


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
    if arguments.page_size <= 0:
        print("BŁĄD: --page-size musi być większe od zera", file=sys.stderr)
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

    # KROK 1: wybór mapy. Zaczynamy od czystego ekranu, żeby kroki nie
    # nakładały się na wcześniejsze wyjście terminala.
    clear_screen()
    print_step_header(1, "WYBÓR MAPY")
    if arguments.csv:
        csv_path = Path(arguments.csv)
        if not csv_path.is_file():
            print(f"BŁĄD: plik CSV '{arguments.csv}' nie istnieje.", file=sys.stderr)
            return 1
        print(f" Mapa: {csv_path.name} (z flagi --csv)")
    else:
        try:
            csv_path = choose_demo_map()
        except (FileNotFoundError, ValueError) as error:
            print(f"BŁĄD: {error}", file=sys.stderr)
            return 1
        print(f" Wybrano: {csv_path.name}")

    # Wczytanie i walidacja punktów należy jeszcze do kroku 1.
    rows = load_csv_rows(csv_path)
    if not rows:
        print("BŁĄD: brak poprawnych wierszy w pliku CSV.", file=sys.stderr)
        return 1

    frames = arguments.frames or len(rows)
    if frames > len(rows) and arguments.frames:
        # Symulator zawija plik, ale dla czytelnej demonstracji ograniczamy
        # do liczby punktów, chyba że użytkownik świadomie podał mniej.
        frames = min(frames, len(rows))

    # KROK 2: nazwa pomiaru/sesji. Jawna flaga albo pytanie w terminalu.
    clear_screen()
    print_step_header(2, "NAZWA POMIARU / SESJI")
    try:
        survey_name = resolve_survey_name(csv_path, arguments.survey)
    except ValueError as error:
        print(f"BŁĄD: {error}", file=sys.stderr)
        return 1

    # KROK 3: przygotowanie bazy i pliku zdań NMEA.
    clear_screen()
    print_step_header(3, "PRZYGOTOWANIE BAZY")
    print(f" Baza:            {database_path}")
    print(f" Mapa:            {csv_path.name}")
    print(f" Sesja/mapa:      {survey_name}")
    print(f" Punktów w pliku: {len(rows)} | do wysłania: {frames}")

    workdir = Path(tempfile.mkdtemp(prefix="nmea_demo_"))
    sentences_path = build_sentences_file(rows, workdir)

    if not init_database(database_path):
        shutil.rmtree(workdir, ignore_errors=True)
        return 1
    print(" Baza gotowa.")

    # --fresh: czyścimy dane po upewnieniu się, że struktura istnieje.
    if arguments.fresh:
        print(" Czyszczenie bazy (--fresh): pomiary, ramki i sesje...")
        if not wipe_database(database_path):
            shutil.rmtree(workdir, ignore_errors=True)
            return 1
        print(" Baza wyczyszczona do zera.")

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
            live_measurements = fetch_latest_measurements(connection, LIVE_LIMIT)
            render_screen(
                "KROK 4: WYSYŁKA I ODBIÓR",
                csv_path,
                database_path,
                survey_name,
                host,
                port,
                frames,
                diagnostics,
                sender_running,
                receiver_running,
                measurements=live_measurements,
                last_raw=fetch_last_raw(connection),
            )
            time.sleep(REFRESH_INTERVAL_S)

        sender_running = False
        # Krótka chwila, żeby odbiornik zapisał ostatnie ramki.
        time.sleep(0.5)
        diagnostics = get_diagnostics(connection)
        render_screen(
            "KROK 4: ZAKOŃCZONO WYSYŁKĘ",
            csv_path,
            database_path,
            survey_name,
            host,
            port,
            frames,
            diagnostics,
            sender_running,
            receiver_running,
            measurements=fetch_latest_measurements(connection, LIVE_LIMIT),
            last_raw=fetch_last_raw(connection),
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

    # KROK 5: przeglądarka bazy ze stronami. Ekran odświeża się po każdej
    # komendzie, więc podgląd cały czas pozostaje widoczny.
    exit_code = browse_database(database_path, arguments.page_size)
    print("\n DEMONSTRACJA ZAKOŃCZONA.")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
