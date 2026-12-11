"""
Module: normalizer.py
Version: 0.2.0
Description: Zamienia zdekodowane zdania NMEA na wspólny rekord pomiaru:
głębokość zawsze w metrach, współrzędne w stopniach dziesiętnych, czasy
w ISO 8601 UTC. Puste dane zostają None. Opcjonalnie przypisuje ostatnią
znaną pozycję GPS do pomiaru głębokości, zapisując czas obu pomiarów.
Przypisuje też pomiar do sesji/mapy (survey_id).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone

from common.records import (
    PARSE_STATUS_OK,
    MeasurementRecord,
    RawMessageRecord,
)
from receiver.nmea_parser import DbtData, DptData, DecodedSentence, GgaData, ParsedSentence

# Wszystkie znaczniki czasu zapisujemy w UTC, niezależnie od strefy systemu.
UTC = timezone.utc

# Pozycja z GGA jest łączona z datą odbioru. Jeśli czas z urządzenia różni się
# od chwili odbioru o więcej niż pół doby, zakładamy przejście przez północ
# i cofamy datę o jeden dzień. Bez tego zdanie o 23:59:59 odebrane o 00:00:01
# trafiłoby w przyszłość.
MIDNIGHT_TOLERANCE = timedelta(hours=12)


def format_timestamp(moment: datetime) -> str:
    """Zamienia znacznik czasu na ISO 8601 UTC, np. 2026-12-11T03:15:00.250Z.

    Taki format jest sortowalny jako tekst i czytelny w podglądzie bazy.
    Milisekundy wystarczają dla NMEA, gdzie czas ma setne sekundy.
    """
    return (
        moment.astimezone(UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def make_raw_message(
    sentence: str,
    received_at: datetime,
    sentence_type: str | None = None,
    checksum_ok: bool | None = None,
    parse_status: str = PARSE_STATUS_OK,
    error_detail: str | None = None,
) -> RawMessageRecord:
    """Buduje rekord surowej ramki do zapisu w tabeli raw_messages.

    Funkcja nie ocenia zdania - dostaje już ustalony status i szczegół błędu.
    Dzięki temu każda ścieżka odbiornika (poprawna, zła suma, nieznany typ)
    zapisuje dokładnie ten sam tekst, który przyszedł z sieci.
    """
    return RawMessageRecord(
        received_at=format_timestamp(received_at),
        raw_text=sentence,
        sentence_type=sentence_type,
        checksum_ok=checksum_ok,
        parse_status=parse_status,
        error_detail=error_detail,
    )


@dataclass(frozen=True)
class PositionFix:
    """Ostatnia poprawna pozycja GPS zapamiętana przez normalizator.

    Trzymamy zarówno czas pomiaru z GGA, jak i czas odbioru. Wiek pozycji
    liczymy od chwili odbioru, bo zegar urządzenia może się różnić od
    lokalnego, a to odbiór jest faktem w tej sesji.
    """

    latitude: float
    longitude: float
    measured_at: datetime | None
    received_at: datetime


class PositionTracker:
    """Pamięta ostatnią pozycję GPS i pilnuje jej wieku.

    max_age_s = 0 wyłącza mechanizm: pomiar głębokości nie dostanie żadnej
    pozycji. Wartość dodatnia oznacza, że pozycja starsza niż limit nie jest
    przypisywana. Dzięki temu łączenie jest kontrolowane, a nie domyślne.
    """

    def __init__(self, max_age_s: float) -> None:
        if max_age_s < 0:
            raise ValueError("max_age_s nie może być ujemne")

        self._max_age_s = max_age_s
        self._last: PositionFix | None = None

    @property
    def enabled(self) -> bool:
        """Zwraca True, gdy przypisywanie pozycji jest włączone."""
        return self._max_age_s > 0

    @property
    def last(self) -> PositionFix | None:
        """Zwraca ostatnio zapamiętaną pozycję albo None."""
        return self._last

    def update(
        self,
        latitude: float,
        longitude: float,
        measured_at: datetime | None,
        received_at: datetime,
    ) -> None:
        """Zapisuje nową poprawną pozycję GPS."""
        self._last = PositionFix(
            latitude=latitude,
            longitude=longitude,
            measured_at=measured_at,
            received_at=received_at,
        )

    def reset(self) -> None:
        """Zapomina pozycję, np. przy nowym połączeniu."""
        self._last = None

    def current(self, received_at: datetime) -> PositionFix | None:
        """Zwraca pozycję, jeśli jest włączona i nie starsza niż limit.

        Wiek liczony jest w sekundach od chwili odbioru pozycji. Ujemny wiek
        oznacza błąd zegara albo kolejność zdarzeń - takiej pozycji nie ufamy.
        """
        if not self.enabled or self._last is None:
            return None

        age_s = (received_at - self._last.received_at).total_seconds()
        if age_s < 0 or age_s > self._max_age_s:
            return None

        return self._last


class Normalizer:
    """Buduje wspólne rekordy pomiarów i prowadzi śledzenie pozycji GPS."""

    def __init__(
        self,
        source: str,
        attach_position_max_age_s: float = 0.0,
        survey_id: int | None = None,
    ) -> None:
        if not source.strip():
            raise ValueError("source nie może być pusty")

        self._source = source
        self._survey_id = survey_id
        self._tracker = PositionTracker(attach_position_max_age_s)

    @property
    def tracker(self) -> PositionTracker:
        """Zwraca tracker pozycji, żeby odbiornik mógł go wyczyścić."""
        return self._tracker

    def normalize(
        self,
        parsed: ParsedSentence,
        data: DecodedSentence,
        received_at: datetime,
    ) -> MeasurementRecord:
        """Zamienia zdekodowane zdanie na wspólny rekord pomiaru.

        GGA daje pozycję i czas urządzenia, DPT/DBT dają głębokość. Głębokość
        może dostać ostatnią pozycję GPS, ale tylko wtedy, gdy tracker jest
        włączony i pozycja jest wystarczająco świeża - w rekordzie zostaje
        wtedy osobny position_measured_at.
        """
        received = received_at.astimezone(UTC)

        if isinstance(data, GgaData):
            return self._normalize_gga(data, received)

        if isinstance(data, DptData):
            return self._normalize_depth(
                parsed.sentence_type, data.depth_m, received
            )

        if isinstance(data, DbtData):
            return self._normalize_depth(
                parsed.sentence_type, data.meters, received
            )

        raise TypeError(f"Nieobsługiwany typ danych: {type(data).__name__}")

    def _normalize_gga(
        self, data: GgaData, received_at: datetime
    ) -> MeasurementRecord:
        """Buduje rekord pozycji z GGA i aktualizuje tracker.

        Jakość fixa 0 oznacza brak pozycji - wtedy współrzędne zapisujemy jako
        None, mimo że urządzenie mogło przysłać jakąś wartość. Nie chcemy
        zapisywać nieaktualnej pozycji jako pomiaru.
        """
        measured_at = _combine_time(received_at, data.utc_time)

        has_fix = data.fix_quality != 0
        latitude = data.latitude if has_fix else None
        longitude = data.longitude if has_fix else None

        if latitude is not None and longitude is not None:
            self._tracker.update(
                latitude, longitude, measured_at, received_at
            )

        return MeasurementRecord(
            received_at=format_timestamp(received_at),
            measured_at=format_timestamp(measured_at) if measured_at else None,
            latitude=latitude,
            longitude=longitude,
            depth_m=None,
            message_type="GGA",
            source=self._source,
            position_measured_at=None,
            survey_id=self._survey_id,
        )

    def _normalize_depth(
        self, sentence_type: str, depth_m: float, received_at: datetime
    ) -> MeasurementRecord:
        """Buduje rekord głębokości, opcjonalnie z ostatnią pozycją GPS.

        Position_measured_at mówi wprost, z jakiego momentu pochodzi pozycja.
        Dzięki temu odbiorca danych widzi, że współrzędne nie są z chwili
        pomiaru głębokości, tylko z ostatniego fixa GPS.
        """
        fix = self._tracker.current(received_at)
        position_measured_at = (
            format_timestamp(fix.measured_at)
            if fix is not None and fix.measured_at is not None
            else None
        )

        return MeasurementRecord(
            received_at=format_timestamp(received_at),
            measured_at=None,
            latitude=fix.latitude if fix is not None else None,
            longitude=fix.longitude if fix is not None else None,
            depth_m=depth_m,
            message_type=sentence_type,
            source=self._source,
            position_measured_at=position_measured_at,
            survey_id=self._survey_id,
        )


def _combine_time(
    received_at: datetime, device_time: time | None
) -> datetime | None:
    """Łączy datę odbioru z czasem HHMMSS z urządzenia.

    GGA niesie tylko godzinę, więc datę bierzemy z chwili odbioru. Jeśli
    godzina wypada "w przyszłości" o więcej niż pół doby, to znaczy, że
    zdanie pochodzi sprzed północy i cofamy datę o dzień.
    """
    if device_time is None:
        return None

    candidate = datetime.combine(
        received_at.date(), device_time, tzinfo=UTC
    )

    if candidate - received_at > MIDNIGHT_TOLERANCE:
        candidate -= timedelta(days=1)

    return candidate
