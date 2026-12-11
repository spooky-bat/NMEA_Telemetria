# Ściągawka NMEA 0183

**Dokument:** `docs/nmea_reference.md`
**Wersja:** 0.3.0
**Opis:** Elementy standardu NMEA 0183, które wykorzystuje prototyp, wraz
z mapowaniem na kod i bazę danych. Dokument dla właściciela projektu, nie
specyfikacja urządzeń.

> Ten plik opisuje **tylko to, czego używamy**: GGA, DPT, DBT, sumę kontrolną
> i format współrzędnych. Nie jest to pełny standard NMEA 0183.

---

## 1. Anatomia zdania

```text
$GPGGA,023015.25,5421.1200,N,01838.7960,E,1,09,0.9,100.0,M,40.0,M,,*60\r\n
│ │   │                                                                  │  │
│ │   └──────────────── pola rozdzielone przecinkami ───────────────────┘  │
│ └─ talker + typ zdania                                                   │
└─ znak początku                                                  suma kontrolna
                                                                    + CR LF
```

Elementy:

- `$` — początek zdania.
- Nazwa dwuczłonowa: **talker** (2 znaki, kto nadał) + **formatter** (3 znaki,
  co to jest). Przykłady: `GP` + `GGA`, `SD` + `DPT`.
- Pola oddzielone przecinkami. Pole może być **puste** (dwa przecinki obok
  siebie) — to znaczy „brak danych”, a nie zero.
- `*` + dwie cyfry szesnastkowe — suma kontrolna.
- `\r\n` (CR LF) — koniec zdania.

Standard ogranicza zdanie do 82 znaków łącznie z `$` i CR LF.

---

## 2. Suma kontrolna (checksum)

Suma kontrolna to **XOR kodów wszystkich znaków pomiędzy `$` a `*`** (bez tych
dwóch znaków). Zapisywana jako dwie cyfry szesnastkowe wielkimi literami.

Przykład zweryfikowany z dokumentacją standardu:

```text
$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47
                                                                 ^^
                                     XOR treści daje 0x47, czyli "47"
```

W naszym kodzie:

- `simulator/nmea_generator.py` → `calculate_checksum(body)` liczy sumę,
- `build_sentence(body)` dokleja `$`, `*`, sumę i CR LF,
- `verify_sentence(sentence)` sprawdza budowę i zgodność sumy — symulator używa
  jej jako kontroli własnej **przed** wysyłką.

Suma zależy od całej treści, więc zmiana jednego znaku (np. czasu) zmienia
checksum. Dlatego nie da się jej „zapamiętać” — trzeba liczyć.

---

## 3. Współrzędne geograficzne

Format w NMEA to **stopnie i minuty dziesiętne**: `(d)ddmm.mmmm`.

| Pole | Format | Przykład |
|---|---|---|
| szerokość | 2 cyfry stopni + 2 cyfry minut + `.` + 4 cyfry | `5421.1200` |
| długość | 3 cyfry stopni + 2 cyfry minut + `.` + 4 cyfry | `01838.7960` |

Stopnie są zerowane do stałej szerokości (`54`, `05`, `00`), a kierunek niesie
osobne pole z literą:

- szerokość: `N` (północ) albo `S` (południe),
- długość: `E` (wschód) albo `W` (zachód).

### Zamiana stopni dziesiętnych na NMEA

```text
54.3520  -> stopnie = 54, minuty = 0.3520 * 60 = 21.1200  -> "5421.1200", N
18.6466  -> stopnie = 18, minuty = 0.6466 * 60 = 38.7960  -> "01838.7960", E
-33.8688 -> wartość bezwzględna 33.8688 -> "3352.1280", S
```

### Zamiana NMEA na stopnie dziesiętne (etap 5, parser)

```text
54 + 21.1200 / 60 = 54.3520        (N)
18 + 38.7960 / 60 = 18.6466        (E)
minus dla S i W
```

Uwaga na zaokrąglenie: minuty mogą wyjść `60.0000` — wtedy trzeba przenieść
jedną stopień wyżej. Generator robi to w `decimal_to_nmea()`.

---

## 4. Talkery (prefiksy urządzeń)

| Prefiks | Urządzenie | Uwaga |
|---|---|---|
| `GP` | odbiornik GPS | używamy w symulatorze dla GGA |
| `GL` | GLONASS | ten sam formatter, inny system |
| `GA` | Galileo | j.w. |
| `GB` | BeiDou | j.w. |
| `GN` | odbiornik wielosystemowy | j.w. |
| `SD` | echosonda (sounder) | używamy w symulatorze dla DPT i DBT |
| `IN` | nawigacja zintegrowana | spotykane w instalacjach z multiplexerem |

**Zasada w kodzie:** parser rozpoznaje zdanie po **ostatnich trzech znakach**
(`GGA`, `DPT`, `DBT`), a nie po talkerze. Ten sam typ może przyjść jako
`GPGGA`, `GNGGA` czy `GLGGA` — to wciąż raport pozycji.

---

## 5. GGA — pozycja GPS

Pełna nazwa: *Global Positioning System Fix Data*. Przykład z naszego
symulatora:

```text
$GPGGA,023015.25,5421.1200,N,01838.7960,E,1,09,0.9,100.0,M,40.0,M,,*60
```

| Nr | Pole | Znaczenie | Jednostka / format |
|---:|---|---|---|
| 1 | `023015.25` | czas UTC pomiaru | `hhmmss.ss` |
| 2 | `5421.1200` | szerokość | `ddmm.mmmm` |
| 3 | `N` | półkula szerokości | `N` / `S` |
| 4 | `01838.7960` | długość | `dddmm.mmmm` |
| 5 | `E` | półkula długości | `E` / `W` |
| 6 | `1` | jakość fixa | patrz tabela niżej |
| 7 | `09` | liczba satelitów | 2 cyfry |
| 8 | `0.9` | HDOP (rozmycie poziome) | bezwymiarowe |
| 9 | `100.0` | wysokość nad poziomem morza | metry |
| 10 | `M` | jednostka wysokości | zawsze `M` |
| 11 | `40.0` | separacja geoidy | metry |
| 12 | `M` | jednostka separacji | zawsze `M` |
| 13 | *(puste)* | wiek danych DGPS | sekundy, puste bez DGPS |
| 14 | *(puste)* | ID stacji referencyjnej | `0000`–`1023`, puste bez DGPS |

Jakość fixa (pole 6):

| Wartość | Znaczenie |
|---:|---|
| 0 | brak fixa |
| 1 | fix GPS (SPS) |
| 2 | fix DGPS |
| 3 | fix PPS |
| 4 | RTK (stały) |
| 5 | RTK (pływający) |
| 6 | pozycja szacowana |
| 7 | tryb ręczny |
| 8 | tryb symulacji |

Nasz symulator zawsze wysyła `1` (poprawny fix), `09` satelitów, HDOP `0.9`,
wysokość `100.0 m`, geoidę `40.0 m`, a pola DGPS puste.

---

## 6. DPT — głębokość w metrach

Pełna nazwa: *Depth*. Przykład:

```text
$SDDPT,12.40,0.00*60
```

| Nr | Pole | Znaczenie | Jednostka |
|---:|---|---|---|
| 1 | `12.40` | głębokość pod przetwornikiem | metry |
| 2 | `0.00` | offset przetwornika względem linii wody | metry |
| 3 | *(opcjonalne)* | maksymalny zakres echosondy | metry |

Trzecie pole jest opcjonalne — nasz generator je pomija, bo nie modeluje zakresu
echosondy. Offset przenosimy do rekordu bez interpretacji: to montaż
przetwornika, nie głębokość.

---

## 7. DBT — głębokość w trzech jednostkach

Pełna nazwa: *Depth Below Transducer*. Przykład:

```text
$SDDBT,40.7,f,12.40,M,6.8,F*3C
```

| Nr | Pole | Znaczenie | Jednostka |
|---:|---|---|---|
| 1 | `40.7` | głębokość | stopy |
| 2 | `f` | znacznik jednostki | `f` |
| 3 | `12.40` | głębokość | metry |
| 4 | `M` | znacznik jednostki | `M` |
| 5 | `6.8` | głębokość | sążnie |
| 6 | `F` | znacznik jednostki | `F` |

Przeliczniki użyte w generatorze (`nmea_generator.py`):

```text
1 metr = 3.280839895 stopy
1 metr = 0.5468066492 sążnia   (1 sążeń = 1.8288 m)
```

Wszystkie trzy wartości liczymy z **jednej** liczby metrów, więc DBT jest
wewnętrznie spójne, a metry zgadzają się z DPT z tego samego cyklu.

---

## 8. Puste pole ≠ zero

To najważniejsza zasada normalizacji:

- `,,` w NMEA oznacza **brak danych** → w bazie `NULL`,
- `,0.0,` oznacza **zmierzone zero** → w bazie `0.0`.

Dlatego w `schema.sql` kolumny `latitude`, `longitude`, `depth_m`
i `position_measured_at` są opcjonalne (`NULL`), a nie `NOT NULL DEFAULT 0`.
Podmiana braku danych na zero byłaby fikcją pomiaru.

---

## 9. Co obsługujemy, a czego nie

Obsługiwane w prototypie:

- `GGA` — pozycja, jakość fixa, satelity, HDOP, wysokość,
- `DPT` — głębokość i offset w metrach,
- `DBT` — głębokość w stopach, metrach i sążniach.

Świadomie **nie** obsługujemy (na tym etapie): `RMC`, `VTG`, `GLL`, `GSA`,
`GSV`, `ZDA`, `HDT`, `MWV`, a także zdań AIS (`VDM`/`VDO`). Architektura
pozwala dopisać kolejny typ bez przebudowy: nowa funkcja w generatorze, nowy
przypadek w parserze, mapowanie w normalizatorze.

---

## 10. Gdzie to jest w kodzie

| Element standardu | Plik / funkcja | Status |
|---|---|---|
| liczenie sumy kontrolnej | `simulator/nmea_generator.py` → `calculate_checksum` | gotowe |
| składanie zdania | `nmea_generator.py` → `build_sentence` | gotowe |
| kontrola sumy | `nmea_generator.py` → `verify_sentence` | gotowe |
| współrzędne | `nmea_generator.py` → `decimal_to_nmea` | gotowe |
| budowa GGA | `nmea_generator.py` → `build_gga_sentence` | gotowe |
| budowa DPT / DBT | `nmea_generator.py` → `build_dpt_sentence`, `build_dbt_sentence` | gotowe |
| ruch i głębokość symulacji | `nmea_generator.py` → `NmeaGenerator` | gotowe |
| dzielenie strumienia na zdania | `receiver/stream_framer.py` → `StreamFramer` | gotowe |
| tekst zdania → pola | `receiver/nmea_parser.py` → `parse_sentence` | gotowe |
| pola → wartości liczbowe | `receiver/nmea_parser.py` → `decode_sentence` | gotowe |
| pola → wspólny rekord | `receiver/normalizer.py` → `Normalizer` | gotowe |
| zapis rekordu | `storage/database_writer.py` → `DatabaseWriter` | gotowe |

Mapowanie na bazę (`storage/schema.sql`):

| Pole NMEA | Kolumna `measurements` |
|---|---|
| czas z GGA | `measured_at` |
| szerokość + półkula | `latitude` (stopnie dziesiętne, minus dla S) |
| długość + półkula | `longitude` (stopnie dziesiętne, minus dla W) |
| głębokość z DPT/DBT | `depth_m` (zawsze metry) |
| typ zdania | `message_type` (`GGA` / `DPT` / `DBT`) |
| czas przypisanej pozycji | `position_measured_at` |
| pełny tekst zdania | `raw_messages.raw_text` |

Pole `survey_id` nie pochodzi ze zdania NMEA - nadaje je odbiornik przy starcie
(nazwa sesji/mapy). Łączy pomiar z tabelą `surveys`, dzięki czemu można
grupować punkty pod nazwą, np. „Zatoka_2026".

Zdania `DPT`/`DBT` nie niosą czasu urządzenia, więc `measured_at` jest w nich
`NULL`. Gdy odbiornik przypisze do głębokości ostatnią pozycję GPS (domyślnie
nie starszą niż 5 s), wpisze jej czas do `position_measured_at` - dzięki temu
widać, że współrzędne nie są z chwili pomiaru głębokości. Ustawienie
`storage.attach_position_max_age_s = 0` wyłącza przypisywanie.

---

## 11. Szybka diagnoza zdania

Kolejność sprawdzania przy nietypowym zdaniu:

1. Czy zaczyna się od `$` i kończy `\r\n`?
2. Czy jest dokładnie jedna `*` i dwie cyfry szesnastkowe po niej?
3. Czy `verify_sentence()` zwraca `True`?
4. Czy liczba pól zgadza się z tabelą (GGA 14, DPT 2–3, DBT 6)?
5. Czy puste pola są obsłużone jako `NULL`, a nie `0`?
6. Czy półkula (`N/S/E/W`) ma poprawny znak przy współrzędnej?

Przykład w Pythonie z katalogu `app/`:

```python
from simulator.nmea_generator import calculate_checksum, verify_sentence

line = "$GPGGA,023015.25,5421.1200,N,01838.7960,E,1,09,0.9,100.0,M,40.0,M,,*60\r\n"
print(verify_sentence(line))              # True
print(calculate_checksum("GPGGA,1,2"))    # suma dla dowolnej treści
```
