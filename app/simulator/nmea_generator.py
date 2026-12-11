"""
Module: nmea_generator.py
Version: 0.3.0
Description: Generator zdań NMEA 0183 dla symulatora. Tworzy formalnie poprawne
GGA, DPT i DBT z rzeczywistą sumą kontrolną. Moduł nie zna sieci, parsera ani
bazy danych - tylko buduje tekst zdań i prowadzi stan symulowanych pomiarów.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

# Typy zdań obsługiwane przez generator i akceptowane w konfiguracji.
SUPPORTED_SENTENCE_TYPES = ("GGA", "DPT", "DBT")

# Przeliczniki jednostek używane w DBT. Wartości są dokładne na tyle, na ile
# pozwala standard: 1 metr = 3.280839895 stopy = 0.5468066492 sążnia.
METERS_TO_FEET = 3.280839895
METERS_TO_FATHOMS = 0.5468066492


@dataclass(frozen=True)
class GeneratorConfig:
    """Parametry generatora: typy zdań, trasa i zakres głębokości.

    Wszystkie wartości pochodzą z settings.json i są sprawdzane w chwili
    tworzenia obiektu. Dzięki temu generator nie musi w każdym cyklu sprawdzać,
    czy dane wejściowe mają sens.
    """

    sentence_types: tuple[str, ...]
    start_latitude: float
    start_longitude: float
    latitude_step: float
    longitude_step: float
    depth_start_m: float
    depth_min_m: float
    depth_max_m: float
    depth_step_m: float
    depth_offset_m: float = 0.0

    def __post_init__(self) -> None:
        """Sprawdza spójność parametrów symulacji.

        Traktujemy to jako ostatnią linię obrony: nawet jeśli konfiguracja
        powstała z pominięciem walidatora settings.json, generator nie zacznie
        pracy z zakresem głębokości, który nie ma sensu.
        """
        if not self.sentence_types:
            raise ValueError("Trzeba wybrać co najmniej jeden typ zdania NMEA")

        unknown = sorted(set(self.sentence_types) - set(SUPPORTED_SENTENCE_TYPES))
        if unknown:
            raise ValueError(
                f"Nieobsługiwane typy zdań: {', '.join(unknown)}; "
                f"dozwolone: {', '.join(SUPPORTED_SENTENCE_TYPES)}"
            )

        if len(set(self.sentence_types)) != len(self.sentence_types):
            raise ValueError("Lista typów zdań nie może zawierać duplikatów")

        if not -90.0 <= self.start_latitude <= 90.0:
            raise ValueError("start_latitude musi mieścić się w zakresie -90..90")

        if not -180.0 <= self.start_longitude <= 180.0:
            raise ValueError("start_longitude musi mieścić się w zakresie -180..180")

        if self.depth_min_m < 0.0:
            raise ValueError("depth_min_m nie może być ujemne")

        if self.depth_max_m <= self.depth_min_m:
            raise ValueError("depth_max_m musi być większe od depth_min_m")

        if not self.depth_min_m <= self.depth_start_m <= self.depth_max_m:
            raise ValueError(
                "depth_start_m musi mieścić się między depth_min_m i depth_max_m"
            )

        if self.depth_step_m <= 0.0:
            raise ValueError("depth_step_m musi być większe od zera")


def calculate_checksum(body: str) -> str:
    """Liczy sumę kontrolną NMEA dla treści zdania bez znaku '$' i '*'.

    Suma to XOR kodów wszystkich znaków pomiędzy '$' i '*'. Zwracamy dwie
    cyfry szesnastkowe wielkimi literami, dokładnie tak, jak wymaga standard.
    """
    checksum = 0
    for character in body:
        checksum ^= ord(character)
    return f"{checksum:02X}"


def build_sentence(body: str) -> str:
    """Opakowuje treść zdania w '$', gwiazdkę, sumę kontrolną i CR LF.

    Potrzebujemy jednego miejsca, które gwarantuje, że każde wygenerowane
    zdanie ma prawdziwą sumę kontrolną - nigdy placeholder w rodzaju 'XX'.
    """
    return f"${body}*{calculate_checksum(body)}\r\n"


def verify_sentence(sentence: str) -> bool:
    """Sprawdza, czy zdanie ma poprawną budowę i zgodną sumę kontrolną.

    Funkcja służy do kontroli własnej generatora i do testów: wyłapuje literówkę
    w treści albo rozjechaną sumę kontrolną, zanim zdanie opuści symulator.
    Zdanie musi zaczynać się od '$', kończyć CR LF i mieć dokładnie dwie cyfry
    szesnastkowe po gwiazdce. Przy porównaniu wielkość liter nie ma znaczenia -
    standard wymaga wielkich, ale diagnostyka może być pobłażliwa.
    """
    if not sentence.startswith("$") or not sentence.endswith("\r\n"):
        return False

    body_and_checksum = sentence[1:-2]
    if body_and_checksum.count("*") != 1:
        return False

    body, checksum_text = body_and_checksum.split("*")
    if len(checksum_text) != 2:
        return False

    try:
        int(checksum_text, 16)
    except ValueError:
        return False

    return calculate_checksum(body) == checksum_text.upper()


def format_utc_time(moment: datetime | None = None) -> str:
    """Zwraca czas UTC w formacie NMEA: HHMMSS.ss.

    GGA wymaga czasu z dokładnością do setnych sekundy. Gdy nie podano
    momentu, używamy bieżącego czasu UTC, bo symulator nie ma zegara GPS.
    """
    value = moment or datetime.now(timezone.utc)
    return f"{value:%H%M%S}.{value.microsecond // 10000:02d}"


def decimal_to_nmea(value: float, latitude: bool) -> tuple[str, str]:
    """Zamienia stopnie dziesiętne na format NMEA ddmm.mmmm / dddmm.mmmm.

    Zwraca parę (tekst współrzędnej bez znaku, półkula N/S albo E/W).
    Minuty mają cztery miejsca po przecinku. Obsługujemy zaokrąglenie minut
    do 60, żeby nie wygenerować niepoprawnej współrzędnej typu 5260.0000.
    Wartość spoza zakresu -90..90 lub -180..180 jest błędem, a nie daną do
    wysłania: lepiej zatrzymać symulator, niż wysłać nieistniejącą pozycję.
    """
    limit = 90.0 if latitude else 180.0
    if not -limit <= value <= limit:
        raise ValueError(
            f"Współrzędna {value} spoza zakresu -{limit:g}..{limit:g}"
        )

    if latitude:
        hemisphere = "N" if value >= 0 else "S"
    else:
        hemisphere = "E" if value >= 0 else "W"

    absolute = abs(value)

    degrees = int(absolute)
    minutes = round((absolute - degrees) * 60.0, 4)

    if minutes >= 60.0:
        degrees += 1
        minutes = 0.0

    width = 2 if latitude else 3
    return f"{degrees:0{width}d}{minutes:07.4f}", hemisphere


def build_gga_sentence(
    latitude: float,
    longitude: float,
    timestamp: datetime | None = None,
    *,
    fix_quality: int = 1,
    satellites: int = 9,
    hdop: float = 0.9,
    altitude_m: float = 100.0,
    geoid_separation_m: float = 40.0,
) -> str:
    """Buduje zdanie GGA z pozycją, jakością fixa, satelitami i wysokością.

    Domyślnie symulujemy poprawny fix GPS (quality 1), dziewięć satelitów
    i typowe HDOP. Pola wieku danych różnicowych i identyfikatora stacji
    zostawiamy puste, bo symulator nie korzysta z DGPS.
    """
    latitude_text, north_south = decimal_to_nmea(latitude, latitude=True)
    longitude_text, east_west = decimal_to_nmea(longitude, latitude=False)
    time_text = format_utc_time(timestamp)

    body = (
        f"GPGGA,{time_text},{latitude_text},{north_south},"
        f"{longitude_text},{east_west},{fix_quality},{satellites:02d},"
        f"{hdop:.1f},{altitude_m:.1f},M,{geoid_separation_m:.1f},M,,"
    )
    return build_sentence(body)


def build_dpt_sentence(depth_m: float, offset_m: float = 0.0) -> str:
    """Buduje zdanie DPT: głębokość pod przetwornikiem i offset w metrach.

    Offset mówi, jak przetwornik jest osadzony względem linii wody. Trzecie
    pole (maksymalny zakres) pomijamy - standard pozwala je opuścić, a symulator
    nie modeluje zakresu echosondy.
    """
    if depth_m < 0:
        raise ValueError("Głębokość w DPT nie może być ujemna")

    body = f"SDDPT,{depth_m:.2f},{offset_m:.2f}"
    return build_sentence(body)


def build_dbt_sentence(depth_m: float) -> str:
    """Buduje zdanie DBT z tą samą głębokością w stopach, metrach i sążniach.

    Wszystkie trzy wartości liczymy z jednej liczby metrów, więc są spójne
    wewnątrz zdania. Format metrów jest taki sam jak w DPT, żeby późniejsza
    normalizacja mogła porównać oba komunikaty bez zaokrągleń.
    """
    if depth_m < 0:
        raise ValueError("Głębokość w DBT nie może być ujemna")

    feet = depth_m * METERS_TO_FEET
    fathoms = depth_m * METERS_TO_FATHOMS
    body = f"SDDBT,{feet:.1f},f,{depth_m:.2f},M,{fathoms:.1f},F"
    return build_sentence(body)


class NmeaGenerator:
    """Prowadzi stan symulowanej łodzi i zwraca kolejne cykle zdań NMEA.

    Klasa jest niezależna od sieci. Symulator pyta ją o komplet zdań na jeden
    cykl transmisji, a wysyłką zajmuje się już sam program. Dzięki temu ten
    sam generator można później podłączyć do UDP albo portu COM bez zmian.
    """

    def __init__(
        self,
        config: GeneratorConfig,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._config = config
        self._clock = clock or (lambda: datetime.now(timezone.utc))

        self._latitude = config.start_latitude
        self._longitude = config.start_longitude
        self._depth_m = config.depth_start_m

        # Gdy startujemy na maksymalnej głębokości, pierwszy krok musi iść
        # w dół zakresu. W pozostałych przypadkach zaczynamy od schodzenia.
        self._depth_direction = (
            -1.0 if self._depth_m >= config.depth_max_m else 1.0
        )

    @property
    def latitude(self) -> float:
        """Zwraca aktualną szerokość geograficzną symulowanej pozycji."""
        return self._latitude

    @property
    def longitude(self) -> float:
        """Zwraca aktualną długość geograficzną symulowanej pozycji."""
        return self._longitude

    @property
    def depth_m(self) -> float:
        """Zwraca aktualną symulowaną głębokość w metrach."""
        return self._depth_m

    def next_cycle(self) -> list[str]:
        """Zwraca komplet zdań na jeden cykl i przesuwa stan symulacji.

        Kolejność zdań wynika z konfiguracji. Wszystkie zdania w cyklu używają
        tej samej pozycji i tej samej głębokości, więc GGA, DPT i DBT są ze sobą
        spójne. Po zbudowaniu kompletu pozycja i głębokość przesuwają się o krok.
        """
        timestamp = self._clock()
        cycle: list[str] = []

        for sentence_type in self._config.sentence_types:
            if sentence_type == "GGA":
                cycle.append(
                    build_gga_sentence(
                        self._latitude,
                        self._longitude,
                        timestamp=timestamp,
                    )
                )
            elif sentence_type == "DPT":
                cycle.append(
                    build_dpt_sentence(
                        self._depth_m, self._config.depth_offset_m
                    )
                )
            elif sentence_type == "DBT":
                cycle.append(build_dbt_sentence(self._depth_m))

        self._advance()
        return cycle

    def _advance(self) -> None:
        """Przesuwa pozycję i głębokość o jeden krok symulacji.

        Głębokość porusza się między depth_min_m i depth_max_m, a po dotarciu
        do granicy zawraca. Dzięki temu wartości zmieniają się w realistycznym
        zakresie, zamiast rosnąć w nieskończoność.
        """
        self._latitude += self._config.latitude_step
        self._longitude += self._config.longitude_step

        next_depth = (
            self._depth_m + self._depth_direction * self._config.depth_step_m
        )

        if next_depth >= self._config.depth_max_m:
            next_depth = self._config.depth_max_m
            self._depth_direction = -1.0
        elif next_depth <= self._config.depth_min_m:
            next_depth = self._config.depth_min_m
            self._depth_direction = 1.0

        self._depth_m = next_depth
