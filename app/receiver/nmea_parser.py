"""
Module: nmea_parser.py
Version: 0.2.0
Description: Parser pojedynczego zdania NMEA 0183. Sprawdza budowę i sumę
kontrolną, rozpoznaje talker i typ zdania, a następnie dekoduje GGA, DPT i DBT
do typowanych rekordów. Nie zna sieci, framera ani bazy danych.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import time

# Typy zdań, które parser potrafi zdekodować na wartości liczbowe.
SUPPORTED_SENTENCE_TYPES = ("GGA", "DPT", "DBT")

# Minimalna liczba pól danych wymagana przez każdy typ. Nie liczymy nazwy
# zdania, bo ta jest trzymana osobno w ParsedSentence.
MIN_FIELD_COUNTS = {"GGA": 14, "DPT": 2, "DBT": 6}


class ParseError(ValueError):
    """Błąd zdania NMEA, którego nie da się przetworzyć na dane.

    Wszystkie podklasy niosą czytelny opis po polsku, żeby odbiornik mógł go
    zalogować i pokazać w diagnostyce bez tłumaczenia kodów.
    """


class ChecksumError(ParseError):
    """Suma kontrolna w zdaniu nie zgadza się z jego treścią.

    Zdanie jest strukturalnie poprawne, ale jego zawartość mogła zostać
    uszkodzona w transmisji - takich danych nie wolno zapisywać jako pomiaru.
    """

    def __init__(self, sentence: str, expected: str, actual: str) -> None:
        super().__init__(
            f"suma kontrolna {actual} nie zgadza się z obliczoną {expected}"
        )
        self.sentence = sentence
        self.expected = expected
        self.actual = actual


class FieldError(ParseError):
    """Pole zdania ma poprawną strukturę, ale niedozwoloną wartość.

    Przykłady: głębokość nie jest liczbą, minuty współrzędnej przekraczają 60,
    litera półkuli nie pasuje do osi.
    """


class UnsupportedSentence(ParseError):
    """Zdanie jest poprawnym NMEA, ale jego typ nie jest obsługiwany."""

    def __init__(self, sentence_type: str) -> None:
        super().__init__(f"nieobsługiwany typ zdania: {sentence_type}")
        self.sentence_type = sentence_type


@dataclass(frozen=True)
class ParsedSentence:
    """Wynik rozbioru struktury zdania, jeszcze bez interpretacji pól.

    text to oryginalne zdanie bez CR LF (z '$' i sumą kontrolną). fields
    zawiera wyłącznie pola danych, z pustymi wartościami zamienionymi na None -
    dzięki temu "brak danych" nie miesza się z zerem.
    """

    text: str
    talker: str
    sentence_type: str
    fields: tuple[str | None, ...]
    checksum: str


@dataclass(frozen=True)
class GgaData:
    """Zdekodowane zdanie GGA: pozycja, jakość fixa i wysokość."""

    utc_time: time | None
    latitude: float | None
    longitude: float | None
    fix_quality: int | None
    satellites: int | None
    hdop: float | None
    altitude_m: float | None
    geoid_separation_m: float | None


@dataclass(frozen=True)
class DptData:
    """Zdekodowane zdanie DPT: głębokość i offset w metrach."""

    depth_m: float
    offset_m: float | None
    max_range_m: float | None


@dataclass(frozen=True)
class DbtData:
    """Zdekodowane zdanie DBT: ta sama głębokość w trzech jednostkach."""

    feet: float
    meters: float
    fathoms: float


DecodedSentence = GgaData | DptData | DbtData


def parse_sentence(line: str) -> ParsedSentence:
    """Rozbija jedno zdanie NMEA na talker, typ, pola i sumę kontrolną.

    Funkcja sprawdza strukturę (znak '$', gwiazdka, dwie cyfry szesnastkowe)
    oraz zgodność sumy kontrolnej. Nie interpretuje znaczenia pól - od tego są
    decode_gga, decode_dpt i decode_dbt. Zdanie może przyjść z CR LF na końcu
    albo bez, bo framer już go usuwa.
    """
    text = line.rstrip("\r\n")

    if not text:
        raise ParseError("puste zdanie")

    if not text.startswith("$"):
        raise ParseError("zdanie musi zaczynać się od znaku '$'")

    if text.count("*") != 1:
        raise ParseError("zdanie musi zawierać dokładnie jedną gwiazdkę")

    body, checksum_text = text[1:].split("*")

    if len(checksum_text) != 2 or not _is_hex_pair(checksum_text):
        raise ParseError(
            f"suma kontrolna musi być dwiema cyframi szesnastkowymi, jest {checksum_text!r}"
        )

    name = body.split(",", 1)[0]
    if len(name) != 5:
        raise ParseError(
            f"nazwa zdania musi mieć talker i typ (5 znaków), jest {name!r}"
        )

    talker = name[:2].upper()
    sentence_type = name[2:5].upper()

    if not talker.isascii() or not talker.isalpha():
        raise ParseError(f"niepoprawny talker: {talker!r}")

    if not sentence_type.isascii() or not sentence_type.isalpha():
        raise ParseError(f"niepoprawny typ zdania: {sentence_type!r}")

    expected = _calculate_checksum(body)
    if expected != checksum_text.upper():
        raise ChecksumError(text, expected, checksum_text.upper())

    raw_fields = body.split(",")[1:]
    fields = tuple(None if item == "" else item for item in raw_fields)

    return ParsedSentence(
        text=text,
        talker=talker,
        sentence_type=sentence_type,
        fields=fields,
        checksum=checksum_text.upper(),
    )


def peek_sentence_type(text: str) -> str | None:
    """Odczytuje typ zdania bez weryfikacji sumy kontrolnej.

    Potrzebne, żeby zapisać w raw_messages typ także dla zdania z błędną sumą
    kontrolną - wtedy diagnostyka widzi, czego dotyczyła uszkodzona ramka.
    Funkcja niczego nie zgłasza: gdy nazwa nie wygląda jak NMEA, zwraca None.
    """
    candidate = text.rstrip("\r\n")

    if not candidate.startswith("$"):
        return None

    name = candidate[1:].split(",", 1)[0].split("*", 1)[0]

    if len(name) != 5 or not name.isascii() or not name.isalpha():
        return None

    return name[2:5].upper()


def decode_sentence(parsed: ParsedSentence) -> DecodedSentence:
    """Wybiera dekoder właściwy dla typu zdania.

    Dzięki temu odbiornik nie musi znać nazw funkcji ani typów danych -
    dostaje gotowy rekord albo wyjątek z jasnym powodem odrzucenia.
    """
    if parsed.sentence_type == "GGA":
        return decode_gga(parsed)

    if parsed.sentence_type == "DPT":
        return decode_dpt(parsed)

    if parsed.sentence_type == "DBT":
        return decode_dbt(parsed)

    raise UnsupportedSentence(parsed.sentence_type)


def decode_gga(parsed: ParsedSentence) -> GgaData:
    """Dekoduje pola GGA na pozycję, jakość fixa i wysokość.

    Puste pola zostają jako None. Pozycja jest liczona tylko wtedy, gdy
    obecne są zarówno stopnie z minutami, jak i litera półkuli - połowa
    współrzędnej nie jest współrzędną.
    """
    _require_type(parsed, "GGA")
    fields = _require_fields(parsed, "GGA", MIN_FIELD_COUNTS["GGA"])

    utc_time = (
        _parse_utc_time(fields[0]) if fields[0] is not None else None
    )
    latitude = _coordinate_pair(fields[1], fields[2], True, "szerokość")
    longitude = _coordinate_pair(fields[3], fields[4], False, "długość")
    fix_quality = _optional_int(fields[5], "jakość fixa", 0, 8)
    satellites = _optional_int(fields[6], "liczba satelitów", 0, 99)
    hdop = _optional_float(fields[7], "HDOP", minimum=0.0)
    altitude_m = _optional_float(fields[8], "wysokość")
    _check_unit(fields[9], ("M",), "jednostka wysokości")
    geoid_separation_m = _optional_float(fields[10], "separacja geoidy")
    _check_unit(fields[11], ("M",), "jednostka separacji geoidy")

    return GgaData(
        utc_time=utc_time,
        latitude=latitude,
        longitude=longitude,
        fix_quality=fix_quality,
        satellites=satellites,
        hdop=hdop,
        altitude_m=altitude_m,
        geoid_separation_m=geoid_separation_m,
    )


def decode_dpt(parsed: ParsedSentence) -> DptData:
    """Dekoduje pola DPT na głębokość, offset i opcjonalny zakres.

    Głębokość jest wymagana i nie może być ujemna. Offset może być ujemny -
    zależy od tego, jak przetwornik jest osadzony względem linii wody.
    """
    _require_type(parsed, "DPT")
    fields = _require_fields(parsed, "DPT", MIN_FIELD_COUNTS["DPT"])

    depth_m = _required_float(fields[0], "głębokość", minimum=0.0)
    offset_m = _optional_float(fields[1], "offset")
    max_range_m = _optional_float(
        fields[2] if len(fields) > 2 else None,
        "maksymalny zakres",
        minimum=0.0,
    )

    return DptData(
        depth_m=depth_m,
        offset_m=offset_m,
        max_range_m=max_range_m,
    )


def decode_dbt(parsed: ParsedSentence) -> DbtData:
    """Dekoduje pola DBT na głębokość w stopach, metrach i sążniach.

    Wszystkie trzy wartości są wymagane przez standard, więc brak którejkolwiek
    oznacza uszkodzone zdanie. Jednostki w polach znacznikowych muszą się
    zgadzać z pozycją - inaczej nie wiadomo, co właściwie zmierzono.
    """
    _require_type(parsed, "DBT")
    fields = _require_fields(parsed, "DBT", MIN_FIELD_COUNTS["DBT"])

    _check_unit(fields[1], ("F",), "jednostka głębokości w stopach")
    _check_unit(fields[3], ("M",), "jednostka głębokości w metrach")
    _check_unit(fields[5], ("F",), "jednostka głębokości w sążniach")

    return DbtData(
        feet=_required_float(fields[0], "głębokość w stopach", minimum=0.0),
        meters=_required_float(fields[2], "głębokość w metrach", minimum=0.0),
        fathoms=_required_float(fields[4], "głębokość w sążniach", minimum=0.0),
    )


def nmea_to_decimal(value: str, hemisphere: str, latitude: bool) -> float:
    """Zamienia współrzędną NMEA (ddmm.mmmm) na stopnie dziesiętne.

    hemisphere decyduje o znaku: S i W dają wartość ujemną. Funkcja pilnuje,
    żeby litera pasowała do osi (N/S dla szerokości, E/W dla długości) oraz
    żeby minuty i stopnie mieściły się w zakresie geograficznym. Dzięki temu
    literówka w zdaniu nie trafi do bazy jako pozorna pozycja.
    """
    hemisphere = hemisphere.strip().upper()
    allowed = ("N", "S") if latitude else ("E", "W")

    if hemisphere not in allowed:
        axis = "szerokości" if latitude else "długości"
        raise FieldError(
            f"półkula {hemisphere!r} nie pasuje do {axis}; dozwolone: "
            f"{', '.join(allowed)}"
        )

    try:
        raw = float(value)
    except ValueError as error:
        axis = "szerokości" if latitude else "długości"
        raise FieldError(f"{axis} nie jest liczbą: {value!r}") from error

    if not math.isfinite(raw) or raw < 0.0:
        raise FieldError(f"współrzędna musi być nieujemna: {value!r}")

    whole, separator, fraction = value.partition(".")
    expected_digits = 4 if latitude else 5

    if (
        len(whole) != expected_digits
        or not whole.isascii()
        or not whole.isdigit()
    ):
        raise FieldError(
            f"współrzędna musi mieć {expected_digits} cyfr stopni i minut: "
            f"{value!r}"
        )

    if separator and (not fraction.isascii() or not fraction.isdigit()):
        raise FieldError(f"niepoprawna część dziesiętna współrzędnej: {value!r}")

    degrees = int(whole[:-2])
    minutes = int(whole[-2:]) + (float(f"0.{fraction}") if separator else 0.0)

    if minutes >= 60.0:
        raise FieldError(
            f"minuty współrzędnej muszą być mniejsze od 60: {value!r}"
        )

    limit = 90.0 if latitude else 180.0
    result = degrees + minutes / 60.0

    if result > limit:
        raise FieldError(
            f"współrzędna {result:.6f} przekracza zakres 0..{limit:g}"
        )

    return -result if hemisphere in ("S", "W") else result


def _calculate_checksum(body: str) -> str:
    """Liczy sumę kontrolną NMEA: XOR znaków między '$' i '*'.

    Parser ma własną kopię tej funkcji, bo działa w innym procesie i nie może
    importować warstwy symulatora. To kilka linii, a niezależność jest warta
    więcej niż wspólny moduł.
    """
    checksum = 0
    for character in body:
        checksum ^= ord(character)
    return f"{checksum:02X}"


def _is_hex_pair(text: str) -> bool:
    """Sprawdza, czy tekst to dokładnie dwie cyfry szesnastkowe."""
    return len(text) == 2 and all(
        character in "0123456789abcdefABCDEF" for character in text
    )


def _require_type(parsed: ParsedSentence, expected: str) -> None:
    """Pilnuje, żeby dekoder dostał zdanie właściwego typu."""
    if parsed.sentence_type != expected:
        raise ParseError(
            f"dekoder {expected} dostał zdanie typu {parsed.sentence_type}"
        )


def _require_fields(
    parsed: ParsedSentence, sentence_type: str, minimum: int
) -> tuple[str | None, ...]:
    """Sprawdza minimalną liczbę pól danych dla danego typu zdania."""
    if len(parsed.fields) < minimum:
        raise FieldError(
            f"{sentence_type}: oczekiwano co najmniej {minimum} pól danych, "
            f"jest {len(parsed.fields)}"
        )
    return parsed.fields


def _optional_float(
    text: str | None, label: str, minimum: float | None = None
) -> float | None:
    """Czyta opcjonalną liczbę zmiennoprzecinkową i sprawdza dolny zakres."""
    if text is None:
        return None

    try:
        value = float(text)
    except ValueError as error:
        raise FieldError(f"{label}: niepoprawna liczba {text!r}") from error

    if not math.isfinite(value):
        raise FieldError(f"{label}: wartość musi być skończona")

    if minimum is not None and value < minimum:
        raise FieldError(f"{label}: wartość musi być >= {minimum:g}")

    return value


def _required_float(
    text: str | None, label: str, minimum: float | None = None
) -> float:
    """Czyta wymaganą liczbę, zgłaszając błąd przy pustym polu."""
    if text is None:
        raise FieldError(f"{label}: brak wartości")

    value = _optional_float(text, label, minimum)
    if value is None:
        raise FieldError(f"{label}: brak wartości")
    return value


def _optional_int(
    text: str | None,
    label: str,
    minimum: int,
    maximum: int,
) -> int | None:
    """Czyta opcjonalną liczbę całkowitą i sprawdza jej zakres."""
    if text is None:
        return None

    try:
        value = int(text)
    except ValueError as error:
        raise FieldError(f"{label}: niepoprawna liczba całkowita {text!r}") from error

    if not minimum <= value <= maximum:
        raise FieldError(
            f"{label}: wartość musi mieścić się w {minimum}..{maximum}"
        )

    return value


def _check_unit(
    text: str | None, allowed: tuple[str, ...], label: str
) -> None:
    """Sprawdza znacznik jednostki, jeśli pole nie jest puste.

    Puste pole nie jest błędem samym w sobie - dopiero brak jednostki przy
    obecnej wartości byłby niejednoznaczny, ale taki przypadek wychwyci
    wcześniej sprawdzenie samej liczby.
    """
    if text is None:
        return

    if text.upper() not in allowed:
        raise FieldError(
            f"{label}: oczekiwano {'/'.join(allowed)}, jest {text!r}"
        )


def _coordinate_pair(
    value_text: str | None,
    hemisphere_text: str | None,
    latitude: bool,
    label: str,
) -> float | None:
    """Zamienia parę (współrzędna, półkula) na stopnie dziesiętne.

    Obie części muszą być obecne albo obie puste. Puste obie oznaczają brak
    pozycji i zostają jako None, a nie jako zero.
    """
    if value_text is None and hemisphere_text is None:
        return None

    if value_text is None or hemisphere_text is None:
        raise FieldError(f"{label}: brakuje wartości albo półkuli")

    return nmea_to_decimal(value_text, hemisphere_text, latitude)


def _parse_utc_time(text: str) -> time:
    """Zamienia czas NMEA HHMMSS[.sss] na obiekt datetime.time.

    Sekundy mogą mieć część dziesiętną, ale bez daty nie da się zbudować
    pełnego znacznika czasu - datę dopisze normalizator na podstawie chwili
    odbioru. Zakres godzin jest sprawdzany przez konstruktor time.
    """
    main, separator, fraction = text.partition(".")

    if len(main) != 6 or not main.isascii() or not main.isdigit():
        raise FieldError(f"czas UTC: oczekiwano HHMMSS, jest {text!r}")

    microseconds = 0
    if separator:
        if not fraction.isascii() or not fraction.isdigit() or len(fraction) > 6:
            raise FieldError(f"czas UTC: niepoprawna część dziesiętna w {text!r}")
        microseconds = int(fraction.ljust(6, "0"))

    try:
        return time(
            hour=int(main[0:2]),
            minute=int(main[2:4]),
            second=int(main[4:6]),
            microsecond=microseconds,
        )
    except ValueError as error:
        raise FieldError(f"czas UTC: niepoprawna godzina w {text!r}") from error
