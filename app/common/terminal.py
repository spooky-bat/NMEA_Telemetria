"""
Module: terminal.py
Version: 0.1.0
Description: Pomocnik terminala dla programów z panelem statusu. Buduje ramki
ASCII, formatuje liczniki, podgląd bajtów i wskaźnik aktywności transmisji.
"""

from __future__ import annotations

import sys
from typing import Sequence

# Szerokość panelu w znakach. Wszystkie programy używają tej samej wartości,
# żeby okna w dwóch terminalach wyglądały spójnie.
PANEL_WIDTH = 74

# Po ilu sekundach bez ruchu uznajemy transmisję za bezczynną. Wskaźnik nie
# może udawać aktywności, której nie ma, więc po tym czasie gaśnie.
IDLE_AFTER_SECONDS = 2.0


def clear_screen() -> None:
    """Czyści terminal i ustawia kursor w lewym górnym rogu.

    Używamy sekwencji ANSI, bo działa w Windows Terminal, PowerShellu oraz
    terminalach Linuksa i nie wymaga żadnej zewnętrznej biblioteki.
    """
    print("\033[2J\033[H", end="", flush=True)


def print_panel(lines: Sequence[str]) -> None:
    """Wypisuje gotowy panel jednym wydrukiem i od razu opróżnia bufor.

    Jedno wywołanie print zamiast wielu zapobiega migotaniu terminala przy
    odświeżaniu kilka razy na sekundę.
    """
    print("\n".join(lines), flush=True)


def fit(text: str, width: int) -> str:
    """Skraca tekst do podanej szerokości, dodając wielokropek.

    Panel ma stałą szerokość, więc każda zbyt długa wartość (np. ścieżka albo
    podgląd porcji danych) musi zostać przycięta, inaczej ramka się rozjedzie.
    """
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return text[: width - 3] + "..."


def format_count(value: int) -> str:
    """Formatuje liczbę z separatorem tysięcy w stylu polskim (spacja).

    Liczniki bajtów rosną szybko, więc czytelny podział na tysiące pomaga
    ocenić skalę transmisji bez liczenia cyfr w głowie.
    """
    return f"{value:,}".replace(",", " ")


def format_bytes(count: int) -> str:
    """Zwraca liczbę bajtów wraz z jednostką, np. '58 320 B'."""
    return f"{format_count(count)} B"


def format_duration(seconds: float) -> str:
    """Zamienia czas pracy w sekundach na czytelny format HH:MM:SS."""
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_rate(value: float, unit: str) -> str:
    """Formatuje tempo transmisji z odpowiednią liczbą miejsc po przecinku.

    Małe wartości pokazujemy dokładniej, duże zaokrąglamy - inaczej panel
    pełen cyfr po przecinku byłby nieczytelny.
    """
    if value >= 100:
        return f"{value:.0f} {unit}"
    if value >= 10:
        return f"{value:.1f} {unit}"
    return f"{value:.2f} {unit}"


def escape_preview(payload: bytes, max_chars: int = 64) -> str:
    """Buduje bezpieczny podgląd bajtów do jednej linii panelu.

    Bajty sterujące zamieniamy na czytelne oznaczenia (\\r, \\n, \\xNN), żeby
    podgląd nie rozbił ramki i nie wyglądał jak przypadkowe znaki. Treść
    zawsze pochodzi z realnie odebranych lub wysłanych danych.
    """
    text = payload.decode("ascii", errors="replace")
    pieces: list[str] = []
    used = 0

    for char in text:
        if char == "\r":
            piece = "\\r"
        elif char == "\n":
            piece = "\\n"
        elif char == "\t":
            piece = "\\t"
        elif ord(char) < 32 or ord(char) == 127:
            piece = f"\\x{ord(char):02x}"
        else:
            piece = char

        if used + len(piece) > max_chars:
            pieces.append("...")
            break
        pieces.append(piece)
        used += len(piece)

    return "".join(pieces)


def activity_indicator(
    direction: str, idle_seconds: float, width: int = 18
) -> str:
    """Rysuje wskaźnik kierunku transmisji zależny od czasu od ostatniego ruchu.

    Gdy dane płyną, pasek jest wypełniony i zmniejsza się w miarę upływu czasu
    od ostatniej porcji. Po IDLE_AFTER_SECONDS gaśnie całkowicie - wskaźnik
    nigdy nie pokazuje ruchu, którego w rzeczywistości nie było.
    """
    symbol = ">" if direction == "TX" else "<"

    if idle_seconds is None or idle_seconds > IDLE_AFTER_SECONDS:
        return f"{direction} {'-' * width} bezczynny"

    remaining = max(0.0, 1.0 - idle_seconds / IDLE_AFTER_SECONDS)
    filled = max(1, min(width, round(width * remaining)))
    return f"{direction} {symbol * filled}{'.' * (width - filled)}"


def build_panel(
    title: str,
    version: str,
    rows: Sequence[tuple[str, str] | str | None],
    width: int = PANEL_WIDTH,
) -> list[str]:
    """Składa kompletną ramkę panelu statusu.

    rows przyjmuje trzy rodzaje elementów:
    - (etykieta, wartość) - wiersz z wyrównaną etykietą,
    - tekst - dowolna linia, np. nagłówek sekcji,
    - None - linia separatora.

    Funkcja zwraca listę linii gotowych do wypisania, dzięki czemu program
    może najpierw zbudować cały obraz, a potem pokazać go jednym wydrukiem.
    """
    inner = width - 4
    if inner < 10:
        raise ValueError("Panel jest za wąski - minimum 14 znaków")

    label_width = max(
        (len(row[0]) for row in rows if isinstance(row, tuple)), default=0
    )

    # Nagłówek: tytuł po lewej, wersja programu po prawej.
    title_space = max(0, inner - len(version) - 1)
    header = f"{fit(title, title_space):<{title_space}} {version}"
    top = "+" + "=" * (width - 2) + "+"

    lines = [top, "| " + fit(header, inner).ljust(inner) + " |", top]

    for row in rows:
        if row is None:
            text = "-" * inner
        elif isinstance(row, tuple):
            label, value = row
            text = f"{label:<{label_width}}: {value}"
        else:
            text = row
        lines.append("| " + fit(text, inner).ljust(inner) + " |")

    lines.append(top)
    return lines


def is_interactive() -> bool:
    """Sprawdza, czy wyjście jest prawdziwym terminalem.

    Gdy program piszemy do pliku lub rury (np. w teście), czyszczenie ekranu
    i animowane odświeżanie nie mają sensu - programy mogą to wykorzystać do
    rzadszego rysowania panelu.
    """
    return sys.stdout.isatty()
