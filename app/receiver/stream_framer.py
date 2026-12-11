"""
Module: stream_framer.py
Version: 0.1.0
Description: Dzieli strumień bajtów TCP na kompletne zdania NMEA. Radzi sobie
z jednym zdaniem rozłożonym na kilka odczytów, kilkoma zdaniami w jednym
odczycie oraz ze śmieciami przed znakiem '$'. Nie parsuje pól i nie zna bazy.
"""

from __future__ import annotations

from dataclasses import dataclass

# Maksymalna długość zdania wg NMEA 0183: 82 znaki łącznie z '$' i CR LF.
# Zdrowe zdania GGA/DPT/DBT mają ok. 20-80 znaków.
MAX_SENTENCE_BYTES = 82

# Twardy limit bufora. Jeśli przez dłuższy czas nie ma końca linii, strumień
# jest uszkodzony i nie wolno pozwolić, żeby bufor rósł w pamięci bez końca.
MAX_BUFFER_BYTES = 4096

# Bajt końca linii. Standard wymaga CR LF, ale sam LF wystarcza do podziału;
# CR jest tylko usuwany z końca zdania.
LINE_END = b"\n"


@dataclass
class FramerStats:
    """Liczniki pracy framera widoczne dla odbiornika.

    Wszystkie wartości rosną wyłącznie przy realnych zdarzeniach: podaniu
    bajtów, wycięciu zdania, odrzuceniu śmieci. Panel nie może pokazywać
    ruchu, którego nie było.
    """

    bytes_fed: int = 0
    sentences: int = 0
    discarded_bytes: int = 0
    oversized_sentences: int = 0
    empty_lines: int = 0


class StreamFramer:
    """Składa bajty w kompletne zdania NMEA i zwraca je pojedynczo.

    Framer jest celowo niezależny od gniazda: dostaje kawałki strumienia
    w dowolnych granicach, a zwraca tylko zdania zakończone LF. Dzięki temu
    ta sama klasa zadziała później dla UDP (jedna porcja = jeden wywołanie)
    i dla portu COM (jedna porcja = jeden odczyt z bufora).
    """

    def __init__(
        self,
        max_sentence_bytes: int = MAX_SENTENCE_BYTES,
        max_buffer_bytes: int = MAX_BUFFER_BYTES,
    ) -> None:
        if max_sentence_bytes < 10:
            raise ValueError("max_sentence_bytes musi być >= 10")

        if max_buffer_bytes < max_sentence_bytes:
            raise ValueError(
                "max_buffer_bytes musi być >= max_sentence_bytes"
            )

        self._max_sentence = max_sentence_bytes
        self._max_buffer = max_buffer_bytes
        self._buffer = bytearray()
        self._stats = FramerStats()

    @property
    def stats(self) -> FramerStats:
        """Zwraca liczniki framera (obiekt żywy, nie kopię)."""
        return self._stats

    @property
    def buffered_bytes(self) -> int:
        """Zwraca liczbę bajtów czekających na koniec linii."""
        return len(self._buffer)

    def feed(self, data: bytes) -> list[str]:
        """Dokłada bajty do bufora i zwraca wszystkie kompletne zdania.

        Każde zwrócone zdanie jest tekstem bez kończącego CR LF, zaczyna się
        od '$' i ma co najwyżej max_sentence_bytes znaków. Zdania za długie
        oraz fragmenty przed pierwszym '$' są odrzucane i liczone w statystykach,
        bo to sygnał uszkodzonego strumienia, a nie poprawna telemetria.
        """
        if data:
            self._stats.bytes_fed += len(data)
            self._buffer.extend(data)

        sentences: list[str] = []

        while True:
            line_end = self._buffer.find(LINE_END)
            if line_end < 0:
                # Brak końca linii. Jeśli bufor urósł ponad rozsądny rozmiar,
                # zatrzymujemy tylko ostatni fragment od '$' - reszta to śmieci.
                self._trim_runaway_buffer()
                break

            raw_line = bytes(self._buffer[:line_end])
            del self._buffer[: line_end + 1]
            sentence = self._extract_sentence(raw_line)
            if sentence is not None:
                sentences.append(sentence)

        return sentences

    def reset_buffer(self) -> None:
        """Czyści tylko bufor, zostawiając liczniki pracy framera.

        Odbiornik wywołuje to przy nowym połączeniu: resztki poprzedniej sesji
        nie mogą dokleić się do pierwszego zdania nowego klienta, ale statystyki
        całego programu powinny dalej rosnąć.
        """
        self._buffer.clear()

    def reset(self) -> None:
        """Czyści bufor i liczniki - pełny powrót do stanu początkowego."""
        self._buffer.clear()
        self._stats = FramerStats()

    def _extract_sentence(self, raw_line: bytes) -> str | None:
        """Wycina z jednej linii poprawne zdanie albo zwraca None.

        Kolejność jest ważna: najpierw usuwamy CR i śmieci przed '$', dopiero
        potem sprawdzamy długość. Inaczej 100 bajtów śmieci przed poprawnym
        zdaniem kazałoby odrzucić samo zdanie.
        """
        line = raw_line.rstrip(b"\r")

        if not line:
            self._stats.empty_lines += 1
            return None

        start = line.find(b"$")
        if start < 0:
            # Cała linia bez znaku początku zdania - to nie jest NMEA.
            self._stats.discarded_bytes += len(line)
            return None

        if start > 0:
            # Śmieci przed zdaniem: odrzucamy, ale zdanie zostaje.
            self._stats.discarded_bytes += start
            line = line[start:]

        # +2, bo do limitu standardu wliczamy CR LF, którego tu już nie ma.
        if len(line) + 2 > self._max_sentence:
            self._stats.oversized_sentences += 1
            self._stats.discarded_bytes += len(line)
            return None

        # Latin-1 nigdy nie zawodzi i zachowuje bajty 1:1, więc parser zobaczy
        # dokładnie to, co przyszło z sieci - nawet jeśli to nie jest ASCII.
        self._stats.sentences += 1
        return line.decode("latin-1")

    def _trim_runaway_buffer(self) -> None:
        """Ratuje bufor, gdy przez długi czas nie pojawił się koniec linii.

        Zostawiamy tylko ostatni fragment zaczynający się od '$', bo to
        jedyny kandydat na początek zdania. Wszystko wcześniej jest śmieciem.
        """
        if len(self._buffer) <= self._max_buffer:
            return

        last_start = self._buffer.rfind(b"$")
        if last_start < 0:
            self._stats.discarded_bytes += len(self._buffer)
            self._buffer.clear()
            return

        self._stats.discarded_bytes += last_start
        del self._buffer[:last_start]

        if len(self._buffer) > self._max_buffer:
            # Nawet fragment od '$' jest absurdalnie długi - nie ma czego ratować.
            self._stats.oversized_sentences += 1
            self._stats.discarded_bytes += len(self._buffer)
            self._buffer.clear()
