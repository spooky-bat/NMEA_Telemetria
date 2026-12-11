"""
Module: records.py
Version: 0.2.0
Description: Wspólny kontrakt danych między normalizatorem (odbiornik)
a zapisem do bazy (storage). Rekordy są już gotowe do zapisu: czasy w ISO 8601
UTC, puste wartości jako None. Dzięki temu warstwy nie muszą się importować.
Rekord pomiaru niesie opcjonalny survey_id (sesja/mapa).
"""

from __future__ import annotations

from dataclasses import dataclass

# Statusy zapisywane w raw_messages.parse_status. Trzymamy je w jednym miejscu,
# żeby odbiornik i przyszłe narzędzia diagnostyczne używały tych samych nazw.
PARSE_STATUS_OK = "ok"
PARSE_STATUS_CHECKSUM_ERROR = "checksum_error"
PARSE_STATUS_UNSUPPORTED = "unsupported"
PARSE_STATUS_MALFORMED = "malformed"


@dataclass(frozen=True)
class RawMessageRecord:
    """Surowa ramka NMEA przygotowana do zapisu w tabeli raw_messages.

    raw_text to tekst zdania bez kończącego CR LF - framer już go usunął.
    checksum_ok jest trójstanowe: True (poprawna), False (błędna), None (nie
    dało się sprawdzić, np. zdanie nie miało sumy kontrolnej).
    """

    received_at: str
    raw_text: str
    sentence_type: str | None = None
    checksum_ok: bool | None = None
    parse_status: str = PARSE_STATUS_OK
    error_detail: str | None = None


@dataclass(frozen=True)
class MeasurementRecord:
    """Znormalizowany pomiar przygotowany do zapisu w tabeli measurements.

    Głębokość jest zawsze w metrach, współrzędne w stopniach dziesiętnych.
    measured_at to czas z urządzenia (np. GGA), a position_measured_at to czas
    pozycji GPS przypisanej do pomiaru głębokości. Oba mogą być None i wtedy
    znaczą "brak danych", a nie zero.
    """

    received_at: str
    measured_at: str | None
    latitude: float | None
    longitude: float | None
    depth_m: float | None
    message_type: str
    source: str
    position_measured_at: str | None = None
    survey_id: int | None = None
