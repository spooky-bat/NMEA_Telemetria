# Plan wdrożenia prototypu systemu telemetrycznego NMEA

## 1. Cel projektu

Celem jest stworzenie prototypowego systemu w Pythonie, który umożliwia:

1. Generowanie przykładowych danych telemetrycznych zgodnych z formatem NMEA 0183.
2. Rzeczywistą transmisję tych danych przez sieć Ethernet/IP.
3. Odbieranie transmisji przez niezależny program Python.
4. Parsowanie odebranych komunikatów NMEA.
5. Normalizację danych do wspólnego formatu.
6. Zapis pomiarów w lokalnej bazie SQLite.
7. Kontrolowanie poprawności działania poszczególnych elementów za pomocą czytelnych logów i narzędzi diagnostycznych.

Nie budujemy jeszcze kompletnego systemu batymetrycznego. Na tym etapie nie tworzymy mapy dna ani zaawansowanego dashboardu.

Budujemy fundament komunikacyjny i bazodanowy, który będzie można później wykorzystać w docelowej aplikacji.

## 2. Najważniejsze założenia architektoniczne

### 2.1. Rzeczywista komunikacja

Symulator i odbiornik muszą być dwoma niezależnymi procesami.

Nie mogą przekazywać danych bezpośrednio przez funkcje Pythona, zmienne współdzielone ani lokalne API.

Symulator ma wysyłać bajty przez rzeczywisty interfejs sieciowy systemu operacyjnego, korzystając z gniazd sieciowych (socket).

Odbiornik ma nasłuchiwać na porcie sieciowym i odbierać te bajty tak, jak odbierałby je z rzeczywistego multipleksera NMEA podłączonego do sieci.

Na początku wykorzystujemy TCP/IP.

Nie tworzymy wirtualnej karty sieciowej. Do testów na jednym komputerze wykorzystujemy adres 127.0.0.1 (localhost).

### 2.2. Rozdzielenie odpowiedzialności

Każdy element ma mieć jedną określoną odpowiedzialność.

Pliki odpowiedzialne za komunikację, parsowanie, zapis i konfigurację mają być niezależnymi modułami.

Programy, które wymagają osobnego uruchomienia, mają mieć własne pliki startowe i działać w osobnych oknach terminala.

Nie należy jednak sztucznie uruchamiać każdego modułu w osobnym procesie. Parser i zapis do bazy mogą być osobnymi plikami, ale działać jako część procesu odbiornika.

### 2.3. Rozszerzalność

Architektura ma umożliwiać późniejsze dodanie:
- transmisji UDP,
- komunikacji przez port szeregowy COM,
- rzeczywistego multipleksera NMEA,
- kolejnych typów komunikatów,
- dodatkowych źródeł telemetrycznych.

Nie należy uzależniać parsera ani bazy danych od konkretnego sposobu transmisji.

## 3. Proponowana struktura katalogów

```text
nmea_prototype/
│
├── simulator/
│   ├── simulator.py
│   ├── nmea_generator.py
│   └── simulator_config.py
│
├── receiver/
│   ├── receiver.py
│   ├── tcp_server.py
│   ├── stream_framer.py
│   ├── nmea_parser.py
│   ├── normalizer.py
│   └── receiver_config.py
│
├── storage/
│   ├── init_database.py
│   ├── database_writer.py
│   ├── database_reader.py
│   ├── backup_database.py
│   └── schema.sql
│
├── tools/
│   └── database_viewer.py
│
├── config/
│   └── settings.json
│
├── data/
│   ├── bathymetry.db
│   └── backups/
│
├── logs/
│
├── requirements.txt
└── README.md
```

## 4. Opis poszczególnych elementów

### MODUŁ A — Symulator nadajnika

#### Plik: `simulator/simulator.py`

To niezależny program uruchamiany w osobnym oknie terminala.

Jego zadaniem jest generowanie transmisji i wysyłanie jej do odbiornika.

Program powinien:
- uruchamiać się niezależnie od odbiornika,
- odczytywać konfigurację połączenia,
- nawiązywać połączenie TCP z odbiornikiem,
- cyklicznie wysyłać komunikaty NMEA,
- umożliwiać zatrzymanie i wznowienie transmisji,
- wyświetlać stan połączenia i transmisji,
- reagować na zerwanie połączenia i podejmować ponowną próbę połączenia.

Na początek wystarczy jeden symulowany nadajnik.

#### Plik: `simulator/nmea_generator.py`

Odpowiada za tworzenie danych.

Powinien generować przykładowe zdania NMEA, np.:

- GGA — pozycja GPS i dane lokalizacyjne,
- DPT — pomiar głębokości,
- DBT — głębokość wyrażona w różnych jednostkach.

Generowane komunikaty muszą mieć prawidłową strukturę oraz poprawne sumy kontrolne, jeśli dany typ komunikatu je wykorzystuje.

Dane mogą być sztuczne, ale muszą być poprawne formalnie i spójne między komunikatami.

Przykładowo pozycja GPS może zmieniać się stopniowo, a głębokość może zmieniać się w określonym zakresie.

Generator powinien rozdzielać tworzenie komunikatu od jego wysyłania.

#### Plik: `simulator/simulator_config.py`

Przechowuje ustawienia symulatora:
- adres IP odbiornika,
- port TCP,
- częstotliwość generowania komunikatów,
- rodzaje generowanych zdań,
- parametry przykładowych pomiarów.

Na początku konfiguracja może być stała lub pobierana z pliku JSON.

#### Wizualizacja pracy symulatora

W terminalu powinny być widoczne:
- status połączenia,
- adres IP i port docelowy,
- liczba wysłanych komunikatów,
- liczba wysłanych bajtów,
- częstotliwość transmisji,
- ostatnio wysłane zdanie NMEA,
- błędy połączenia.

Przykładowy wygląd:

```text
NMEA SIMULATOR
--------------------------------
STATUS: CONNECTED
TARGET: 127.0.0.1:5000
PROTOCOL: TCP

SENT MESSAGES: 1240
SENT BYTES:    58320
RATE:          5.0 msg/s

LAST MESSAGE:
$SDDPT,12.4,0.0*XX

TRANSMISSION: RUNNING
--------------------------------
```

Suma kontrolna `XX` jest tu wyłącznie symbolem przykładowym. Program ma generować rzeczywistą sumę kontrolną.

### MODUŁ B — Odbiornik sieciowy

#### Plik: `receiver/receiver.py`

To drugi niezależny program uruchamiany w osobnym oknie terminala.

Jest głównym programem odbiorczym i koordynuje pracę pozostałych modułów.

Powinien:
1. Odczytać konfigurację.
2. Uruchomić serwer TCP.
3. Oczekiwać na połączenie z nadajnikiem.
4. Odbierać dane w postaci strumienia bajtów.
5. Przekazywać odebrane dane do modułu wyznaczającego granice komunikatów.
6. Przekazywać kompletne zdania do parsera.
7. Przekazywać poprawnie sparsowane dane do normalizatora.
8. Przekazywać znormalizowane rekordy do modułu zapisu bazy danych.

Odbiornik nie powinien samodzielnie implementować całej logiki parsowania i zapisu. Ma koordynować moduły.

#### Plik: `receiver/tcp_server.py`

Odpowiada wyłącznie za komunikację TCP.

Powinien:
- nasłuchiwać na określonym adresie IP i porcie,
- akceptować połączenia,
- odbierać dane,
- wykrywać rozłączenia,
- przekazywać odebrane bajty dalej.

Ważne: TCP jest strumieniem bajtów.

Nie wolno zakładać, że jedno wywołanie odbioru danych oznacza odebranie jednego zdania NMEA. Jedno zdanie może zostać odebrane w kilku fragmentach, a kilka zdań może przyjść w jednym fragmencie.

Dlatego potrzebny jest osobny moduł wyznaczający granice komunikatów.

#### Plik: `receiver/stream_framer.py`

Odpowiada za składanie strumienia TCP w kompletne zdania NMEA.

Wykorzystuje zakończenia komunikatów CR/LF.

Powinien:
- buforować niekompletne fragmenty,
- rozpoznawać kompletne zdania,
- przekazywać je dalej pojedynczo,
- obsługiwać kilka zdań odebranych jednocześnie,
- odrzucać lub zgłaszać nadmiernie długie i nieprawidłowe ramki.

Ten moduł jest istotny, ponieważ rozdziela mechanikę transportu TCP od interpretacji NMEA.

### MODUŁ C — Parser NMEA

#### Plik: `receiver/nmea_parser.py`

Odpowiada za interpretację odebranych zdań.

Powinien:
- rozpoznawać typ komunikatu,
- rozdzielać pola,
- sprawdzać strukturę,
- weryfikować sumę kontrolną,
- rozpoznawać nieobsługiwane typy komunikatów,
- zwracać uporządkowany wynik parsowania.

Na początek obsługujemy GGA, DPT i DBT.

Parser nie powinien zapisywać danych w bazie ani komunikować się z siecią.

Jego zadaniem jest wyłącznie zamiana tekstowego zdania NMEA na dane, z którymi może pracować dalsza część programu.

### MODUŁ D — Normalizacja danych

#### Plik: `receiver/normalizer.py`

Różne komunikaty NMEA mogą opisywać podobne informacje, ale używają innych struktur i jednostek.

Normalizator zamienia je na wspólny format danych.

Przykładowy rekord:

```python
{
    "timestamp": "...",
    "latitude": 52.123456,
    "longitude": 18.654321,
    "depth_m": 12.4,
    "source": "simulator",
    "message_type": "DPT"
}
```

To przykład logicznej struktury, nie ostateczny schemat bazy.

Normalizator powinien:
- ujednolicać nazwy pól,
- ujednolicać jednostki,
- zachowywać informację o źródłowym typie komunikatu,
- rozróżniać brak danych od wartości zerowej,
- nie tworzyć danych, których nie otrzymał.

Ważne: komunikaty GPS i echosondy mogą przychodzić niezależnie. Nie należy automatycznie zakładać, że każde zdanie DPT ma przypisaną pozycję z tego samego momentu.

Na potrzeby prototypu można zastosować kontrolowany mechanizm łączenia ostatniej znanej pozycji GPS z pomiarem głębokości, ale należy zapisać czas obu pomiarów i oznaczyć taki sposób przypisania.

### MODUŁ E — Inicjalizacja bazy danych

#### Plik: `storage/init_database.py`

Jest to niezależny program uruchamiany przed rozpoczęciem pracy systemu.

Jego zadaniem jest przygotowanie fizycznego pliku bazy SQLite.

Powinien:
- sprawdzać, czy baza istnieje,
- utworzyć plik, jeśli go brakuje,
- utworzyć wymagane tabele i indeksy,
- sprawdzić zgodność istniejącej struktury,
- nie usuwać istniejących pomiarów przy ponownym uruchomieniu.

Schemat tabel powinien być przechowywany w osobnym pliku `storage/schema.sql`.

Na tym etapie wystarczy tabela pomiarów zawierająca:
- identyfikator rekordu,
- czas odbioru,
- czas pomiaru, jeśli jest dostępny,
- szerokość geograficzną,
- długość geograficzną,
- głębokość w metrach,
- typ komunikatu,
- źródło danych.

Należy rozważyć osobną tabelę surowych komunikatów NMEA. Pozwoli ona później porównać dane wejściowe z wynikiem parsowania i diagnozować błędy.

### MODUŁ F — Zapis do bazy danych

#### Plik: `storage/database_writer.py`

Odpowiada za zapis znormalizowanych danych do SQLite.

Powinien:
- przyjmować rekordy w ustalonym formacie,
- sprawdzać wymagane pola,
- wykonywać parametryzowane zapytania SQL,
- obsługiwać błędy zapisu,
- zarządzać połączeniem z bazą,
- zapisywać dane bez blokowania odbioru sieciowego na dłuższy czas.

Nie powinien znać szczegółów komunikacji TCP ani samodzielnie parsować NMEA.

W prototypie zapis może być wykonywany synchronicznie, jeśli częstotliwość danych jest niewielka. Architektura powinna jednak umożliwiać późniejsze wprowadzenie kolejki danych między odbiornikiem a zapisem.

### MODUŁ G — Odczyt i podgląd bazy

#### Plik: `storage/database_reader.py`

Zawiera funkcje odczytu danych z bazy.

Powinien umożliwiać:
- pobieranie ostatnich pomiarów,
- pobieranie rekordów z wybranego zakresu czasu,
- pobieranie liczby rekordów,
- pobieranie informacji diagnostycznych.

Nie powinien odpowiadać za wygląd interfejsu.

#### Plik: `tools/database_viewer.py`

To niezależny program uruchamiany w osobnym terminalu.

Jego zadaniem jest czytelne prezentowanie zawartości bazy.

Powinien wyświetlać:
- liczbę zapisanych pomiarów,
- datę ostatniego zapisu,
- ostatnie kilkanaście rekordów,
- pozycję GPS,
- głębokość,
- typ komunikatu.

Może mieć tryb odświeżania co kilka sekund.

To narzędzie diagnostyczne, nie docelowy dashboard.

### MODUŁ H — Kopie zapasowe

#### Plik: `storage/backup_database.py`

Odpowiada za tworzenie kopii bazy SQLite.

Powinien:
- korzystać z mechanizmu backupu SQLite,
- tworzyć kopię w katalogu `data/backups/`,
- dodawać datę i godzinę do nazwy kopii,
- zgłaszać błędy,
- nie nadpisywać przypadkowo wcześniejszych kopii.

Na tym etapie wystarczy możliwość ręcznego uruchomienia skryptu.

Automatyczne wykonywanie kopii w określonych odstępach czasu można dodać później.

## 5. Konfiguracja

#### Plik: `config/settings.json`

Powinien zawierać wspólne ustawienia systemu, np.:

```json
{
  "network": {
    "protocol": "tcp",
    "host": "127.0.0.1",
    "port": 5000
  },
  "database": {
    "path": "data/bathymetry.db"
  },
  "logging": {
    "level": "INFO"
  }
}
```

Nie należy wpisywać adresów IP, portów i ścieżek do baz danych na stałe w wielu różnych plikach.

Wszystkie moduły powinny korzystać ze wspólnej konfiguracji.

## 6. System logowania i wizualizacji transmisji

Każdy uruchamiany program powinien mieć czytelny interfejs tekstowy w terminalu.

Nie potrzebujemy na tym etapie dodatkowego GUI.

Wykorzystujemy bibliotekę `logging` Pythona oraz czytelne formatowanie komunikatów.

Każdy program powinien prezentować:
- aktualny stan działania,
- liczbę przetworzonych komunikatów,
- liczbę błędów,
- ostatnie zdarzenie,
- czas pracy.

Logi powinny również trafiać do katalogu `logs/`.

Warto rozróżnić:
- INFO — prawidłowa praca,
- WARNING — nieprawidłowe lub nieobsługiwane dane,
- ERROR — błąd działania.

Nie należy wypisywać całego strumienia bajtów bez przerwy. Zamiast tego terminal powinien prezentować licznik transmisji, ostatni komunikat i okresowe podsumowania. Dzięki temu monitoring pozostanie czytelny.

## 7. Przepływ danych w całym systemie

```text
TERMINAL 1
simulator.py
     |
     v
nmea_generator.py
     |
     v
TCP CLIENT
     |
     |  RZECZYWISTA TRANSMISJA TCP/IP
     |
     v
TCP SERVER
     |
     v
TERMINAL 2
receiver.py
     |
     v
stream_framer.py
     |
     v
nmea_parser.py
     |
     v
normalizer.py
     |
     v
database_writer.py
     |
     v
bathymetry.db
     |
     +----------------------+
     |                      |
     v                      v
database_viewer.py     backup_database.py
```

`init_database.py` jest uruchamiany wcześniej, aby przygotować bazę.

Parser, normalizator i writer są osobnymi modułami, ale w pierwszej wersji działają wewnątrz procesu `receiver.py`.

## 8. Kolejność wdrażania

Agent nie powinien tworzyć wszystkich elementów jednocześnie.

Należy wdrażać i testować je etapami.

### Etap 1 — Przygotowanie projektu
- Utworzenie struktury katalogów.
- Przygotowanie konfiguracji.
- Utworzenie środowiska zależności.
- Przygotowanie systemu logowania.

Warunek ukończenia: projekt uruchamia się i odczytuje konfigurację.

### Etap 2 — Baza danych
- Utworzenie `schema.sql`.
- Implementacja `init_database.py`.
- Implementacja podstawowego połączenia SQLite.
- Implementacja `database_reader.py`.
- Implementacja `database_viewer.py`.

Warunek ukończenia: baza zostaje utworzona, a viewer potrafi ją odczytać.

### Etap 3 — Rzeczywista transmisja TCP
- Implementacja `tcp_server.py`.
- Implementacja podstawowego klienta TCP w symulatorze.
- Uruchomienie nadajnika i odbiornika w dwóch osobnych terminalach.
- Przesłanie przykładowych bajtów przez localhost.

Warunek ukończenia: odbiornik otrzymuje dane przesłane przez sieć i pokazuje je w terminalu.

Na tym etapie nie jest jeszcze potrzebny parser NMEA.

### Etap 4 — Generator NMEA
- Implementacja `nmea_generator.py`.
- Generowanie poprawnych zdań GGA, DPT i DBT.
- Weryfikacja poprawności składni i sum kontrolnych.
- Wysyłanie danych przez TCP.

Warunek ukończenia: odbiornik widzi rzeczywiste transmisje poprawnych komunikatów NMEA.

### Etap 5 — Ramkowanie i parser
- Implementacja `stream_framer.py`.
- Obsługa fragmentów i wielu zdań w jednym odbiorze TCP.
- Implementacja `nmea_parser.py`.
- Testy poprawnych i błędnych komunikatów.

Warunek ukończenia: odbiornik potrafi odtworzyć kompletne zdania, rozpoznać ich typ i odczytać pola.

### Etap 6 — Normalizacja i zapis
- Implementacja `normalizer.py`.
- Ustalenie wspólnego formatu rekordu.
- Implementacja `database_writer.py`.
- Integracja parsera, normalizatora i zapisu z odbiornikiem.

Warunek ukończenia: dane przesłane przez symulator są poprawnie interpretowane i zapisywane w SQLite.

### Etap 7 — Diagnostyka i backup
- Uzupełnienie logów.
- Dodanie liczników transmisji i przetwarzania.
- Dodanie podglądu ostatnich pomiarów.
- Implementacja `backup_database.py`.
- Sprawdzenie działania kopii zapasowej.

Warunek ukończenia: można uruchomić cały prototyp, obserwować transmisję, odbiór i zapis oraz sprawdzić dane w bazie.

## 9. Test końcowy

Test powinien przebiegać w następujący sposób:

1. Uruchomienie `init_database.py`.
2. Uruchomienie `receiver.py` w pierwszym terminalu.
3. Uruchomienie `simulator.py` w drugim terminalu.
4. Obserwacja wysyłanych komunikatów.
5. Obserwacja odbieranych komunikatów.
6. Obserwacja wyników parsowania.
7. Uruchomienie `database_viewer.py` w trzecim terminalu.
8. Sprawdzenie, czy nowe rekordy pojawiają się w bazie.
9. Uruchomienie `backup_database.py`.
10. Sprawdzenie, czy kopia bazy została utworzona.

Dodatkowo należy przetestować:
- wyłączenie odbiornika podczas transmisji,
- ponowne uruchomienie odbiornika,
- utratę połączenia,
- błędne zdanie NMEA,
- brak sumy kontrolnej lub nieprawidłową sumę,
- rozdzielenie jednego zdania na kilka fragmentów TCP,
- przesłanie kilku zdań w jednym fragmencie TCP.

## 10. Zasady pracy agenta kodującego

1. Trzymaj się opisanej struktury katalogów i odpowiedzialności modułów.
2. Nie twórz jednego dużego skryptu zawierającego całą logikę.
3. Nie łącz bezpośrednio symulatora z parserem ani bazą danych.
4. Symulator i odbiornik muszą być niezależnymi procesami.
5. Komunikacja między nimi musi odbywać się przez prawdziwe gniazda TCP/IP.
6. Nie zastępuj transmisji sieciowej wywołaniami funkcji, kolejkami lokalnymi ani sztucznym API.
7. Nie zakładaj, że jedno odebranie TCP odpowiada jednemu zdaniu NMEA.
8. Oddziel transport, ramkowanie, parsowanie, normalizację i zapis.
9. Nie twórz fikcyjnych danych po stronie odbiornika. Dane testowe generuje wyłącznie symulator.
10. Każdy etap zakończ testem przed przejściem do następnego.
11. Dodawaj komentarze wyjaśniające odpowiedzialność modułów i ważniejsze decyzje techniczne. Komentarze mają pomagać człowiekowi zrozumieć kod, nie opisywać oczywistości.
12. Nie dodawaj na tym etapie Qt, React, przeglądarkowego dashboardu ani mapy batymetrycznej.
13. Nie wprowadzaj niepotrzebnych frameworków i rozbudowanych mechanizmów asynchronicznych, jeśli prostsze rozwiązanie jest wystarczające.
14. Dokumentuj sposób uruchamiania każdego programu i wymagane parametry.

## 11. Kryterium ukończenia prototypu

Prototyp uznajemy za działający, gdy dwa niezależne programy Pythona komunikują się przez TCP/IP, odbiornik rozpoznaje przesłane komunikaty NMEA, przetwarza je i zapisuje wyniki w rzeczywistym pliku SQLite.

Całość musi być możliwa do uruchomienia i obserwowania z osobnych okien terminala.

To jest fundament pod przyszły system batymetryczny. W kolejnych etapach będzie można podłączyć rzeczywisty multiplekser, dodać kolejne protokoły transmisji i zbudować aplikację desktopową w Qt, która będzie korzystać z zapisanych danych.