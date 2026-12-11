"""
Module: tcp_server.py
Version: 0.1.0
Description: Wyłącznie warstwa transportu TCP po stronie odbiornika.
Nasłuchuje na wskazanym adresie, przyjmuje połączenia i wydaje odebrane
fragmenty strumienia. Nie wie nic o NMEA, parserze ani bazie danych.
"""

from __future__ import annotations

import socket
from typing import Optional

# Domyślny rozmiar jednej porcji odczytu. TCP i tak decyduje sam, ile bajtów
# dotrze w jednym recv - ta wartość jest tylko górnym limitem bufora.
DEFAULT_CHUNK_SIZE = 4096


class TcpTransportError(Exception):
    """Błąd transportu TCP, którego nie da się przypisać do zwykłego rozłączenia."""


class TcpConnectionClosed(TcpTransportError):
    """Połączenie zostało zamknięte przez klienta albo zerwane przez sieć.

    Odbiornik traktuje ten wyjątek jako normalne zakończenie sesji i wraca
    do nasłuchu, a nie jako błąd krytyczny programu.
    """


def describe_endpoint(address: tuple[str, int] | tuple) -> str:
    """Zamienia adres zwrócony przez socket na czytelny tekst host:port."""
    if not address:
        return "-"
    return f"{address[0]}:{address[1]}"


class TcpServer:
    """Serwer TCP obsługujący jedno połączenie naraz.

    Prototyp nie potrzebuje wielu równoczesnych nadajników, dlatego serwer
    przyjmuje jedno połączenie, a po jego zakończeniu wraca do nasłuchu.
    Cała wiedza o gniazdach i timeoutach zostaje w tej klasie - odbiornik
    dostaje tylko gotowe porcje bajtów.
    """

    def __init__(
        self,
        host: str,
        port: int,
        backlog: int = 1,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> None:
        self._host = host
        self._port = port
        self._backlog = backlog
        self._chunk_size = chunk_size
        self._listener: Optional[socket.socket] = None
        self._bound_address: Optional[tuple[str, int]] = None

    @property
    def bound_address(self) -> tuple[str, int]:
        """Zwraca faktyczny adres nasłuchu (przydatny, gdy port wybrał system)."""
        if self._bound_address is None:
            raise TcpTransportError("Serwer nie został jeszcze uruchomiony")
        return self._bound_address

    def start(self) -> tuple[str, int]:
        """Tworzy gniazdo nasłuchujące i zwraca adres, na którym słucha.

        Na systemach POSIX używamy SO_REUSEADDR, żeby szybko uruchomić odbiornik
        ponownie po restarcie, bez czekania na zwolnienie portu. Windows ma
        jednak inną semantykę: SO_REUSEADDR pozwala dwóm procesom nasłuchiwać
        na tym samym porcie i ruch trafia wtedy losowo. Dlatego na Windows
        korzystamy z SO_EXCLUSIVEADDRUSE, który drugi bind odrzuca czytelnym
        błędem. Błąd zajętego portu leci dalej jako OSError.
        """
        if self._listener is not None:
            raise TcpTransportError("Serwer już działa")

        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(
                socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1
            )
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        try:
            listener.bind((self._host, self._port))
            listener.listen(self._backlog)
        except OSError:
            listener.close()
            raise

        self._listener = listener
        # getsockname zwraca realnie przypisany adres i port. Gdy w konfiguracji
        # jest port 0, system wybiera wolny port i tu go zobaczymy.
        self._bound_address = listener.getsockname()
        return self._bound_address

    def accept(self, timeout_s: float) -> Optional[tuple[socket.socket, tuple]]:
        """Czeka na nowe połączenie przez podany czas.

        Zwraca (gniazdo klienta, adres klienta) albo None, gdy w limicie czasu
        nikt się nie zgłosił. Timeout jest potrzebny, żeby odbiornik mógł
        odświeżać panel statusu i reagować na Ctrl+C.
        """
        self._require_started()

        if timeout_s < 0:
            raise ValueError("timeout_s nie może być ujemny")

        self._listener.settimeout(timeout_s)
        try:
            connection, address = self._listener.accept()
        except (socket.timeout, TimeoutError):
            return None

        # Dla małych, cyklicznych porcji telemetrii wyłączamy algorytm Nagle'a.
        # Bez tego system może przez ułamek sekundy wstrzymywać wysyłkę,
        # zanim zbierze większy pakiet, co psuje płynność podglądu.
        try:
            connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            # Brak możliwości ustawienia opcji nie jest błędem krytycznym.
            pass

        return connection, address

    def receive_chunk(
        self, connection: socket.socket, timeout_s: float
    ) -> Optional[bytes]:
        """Odbiera jedną porcję bajtów z aktywnego połączenia.

        Zwraca bajty albo None, gdy w limicie czasu nic nie przyszło.
        Pusty wynik recv oznacza zamknięcie połączenia przez klienta i jest
        zgłaszany jako TcpConnectionClosed. To rozróżnienie jest istotne:
        timeout to cisza w transmisji, a nie koniec połączenia.

        TCP jest strumieniem, więc zwrócona porcja nie ma nic wspólnego
        z granicami zdań NMEA - ramkowaniem zajmie się osobny moduł.
        """
        if timeout_s <= 0:
            raise ValueError("timeout_s musi być większe od zera")

        connection.settimeout(timeout_s)
        try:
            data = connection.recv(self._chunk_size)
        except (socket.timeout, TimeoutError):
            return None
        except (ConnectionResetError, ConnectionAbortedError) as error:
            raise TcpConnectionClosed(
                f"połączenie przerwane przez klienta: {error}"
            ) from error
        except OSError as error:
            raise TcpTransportError(f"błąd odczytu z gniazda: {error}") from error

        if not data:
            raise TcpConnectionClosed("klient zamknął połączenie")

        return data

    def close_connection(self, connection: socket.socket) -> None:
        """Zamyka połączenie z klientem, ignorując błędy stanu gniazda.

        Zamknięcie następuje po rozłączeniu, więc gniazdo może być już
        unieważnione. Nie chcemy, żeby porządkowanie psuło pętlę programu.
        """
        try:
            connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

        try:
            connection.close()
        except OSError:
            pass

    def stop(self) -> None:
        """Zamyka gniazdo nasłuchujące i zwalnia port."""
        if self._listener is not None:
            try:
                self._listener.close()
            finally:
                self._listener = None

    def _require_started(self) -> None:
        """Pilnuje, żeby nikt nie wywołał accept przed start()."""
        if self._listener is None:
            raise TcpTransportError("Serwer nie został uruchomiony")
