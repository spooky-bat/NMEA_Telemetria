NMEA TELEMETRIA - DEMO (run_demo.bat)
=====================================

Wymaganie: Python 3.10+ ("py" albo "python" w PATH).

KROKI
-----
1. Dwuklik run_demo.bat
   - otwiera terminal, wchodzi do app/ i uruchamia tools/demo.py.

2. KROK 1: WYBÓR MAPY
   - pokazuje pliki CSV z app/tools/maps/; wpisz numer mapy.

3. KROK 2: NAZWA POMIARU / SESJI
   - podaj nazwę mapy/sesji; Enter = nazwa pliku CSV.

4. KROK 3: PRZYGOTOWANIE BAZY
   - TU inicjuje się baza: jeśli brak app/data/bathymetry.db,
     init_database.py tworzy plik, tabele i indeksy.
   - Kolejne uruchomienia NIE czyszczą bazy - dopisują nowe pomiary.

5. KROK 4: WYSYŁKA I ODBIÓR
   - odbiornik i symulator działają w tle po TCP; dane zapisują się na żywo.

6. KROK 5: PODGLĄD BAZY
   - przeglądarka ze stronami po 20 pomiarów.
   - wpisz numer strony, n = następna, p = poprzednia, q = wyjście.

7. Koniec: okno czeka na klawisz, żeby nie zniknęło.

GDZIE CO JEST
-------------
- baza:  app/data/bathymetry.db
- logi:  app/logs/
- mapy:  app/tools/maps/

ŚWIEŻA BAZA ZA KAŻDYM RAZEM
---------------------------
- usuń app/data/bathymetry.db przed uruchomieniem, albo
- uruchom: run_demo.bat --database data\nowa_baza.db

GDY COŚ NIE DZIAŁA
------------------
- "nie znaleziono Pythona" - zainstaluj Python 3.10+ i dodaj do PATH.
- plik pobrany z internetu może być zablokowany: Właściwości -> Odblokuj.
