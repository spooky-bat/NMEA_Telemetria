-- Module: schema.sql
-- Version: 0.2.0
-- Description: Struktura bazy SQLite dla prototypu telemetrii NMEA.
--
-- Skrypt jest idempotentny: używa IF NOT EXISTS, więc można go uruchamiać
-- wielokrotnie bez ryzyka utraty danych. Wykonuje go init_database.py.

-- Tabela surowych komunikatów NMEA.
-- Zapisujemy tu dokładnie ten tekst, który przyszedł z sieci, wraz ze statusem
-- parsowania. Dzięki temu można później porównać dane wejściowe z wynikiem
-- parsowania i diagnozować błędy bez zgadywania.
CREATE TABLE IF NOT EXISTS raw_messages (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at   TEXT    NOT NULL,  -- czas odbioru ramki, ISO 8601 UTC
    raw_text      TEXT    NOT NULL,  -- pełne zdanie wraz z sumą kontrolną
    sentence_type TEXT,              -- np. GGA, DPT, DBT (NULL gdy nierozpoznane)
    checksum_ok   INTEGER,           -- 1 = suma poprawna, 0 = błędna, NULL = brak
    parse_status  TEXT    NOT NULL,  -- ok / checksum_error / unsupported / malformed
    error_detail  TEXT               -- opis problemu, gdy parse_status != ok
);

-- Tabela sesji pomiarowych (map dna). Pozwala zgrupować pomiary pod nazwą,
-- np. "Zatoka_2026". Jeden wpis to jedna sesja; pomiary wskazują ją przez
-- survey_id. Nazwa jest unikalna, więc powtórne uruchomienie z tą samą nazwą
-- dopisuje pomiary do istniejącej sesji, zamiast tworzyć duplikat.
CREATE TABLE IF NOT EXISTS surveys (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL UNIQUE,  -- nazwa sesji/mapy
    description TEXT,                     -- opcjonalny opis
    created_at  TEXT    NOT NULL          -- czas utworzenia, ISO 8601 UTC
);

-- Tabela znormalizowanych pomiarów.
-- Tu trafiają dane już po parsowaniu i normalizacji: wspólne nazwy pól,
-- wspólne jednostki (głębokość zawsze w metrach, współrzędne w stopniach
-- dziesiętnych). Puste pole w NMEA zostaje jako NULL, nie jako zero.
CREATE TABLE IF NOT EXISTS measurements (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at          TEXT    NOT NULL,  -- czas odbioru przez odbiornik
    measured_at          TEXT,              -- czas pomiaru z urządzenia (jeśli był)
    latitude             REAL,              -- szerokość geograficzna, stopnie dziesiętne
    longitude            REAL,              -- długość geograficzna, stopnie dziesiętne
    depth_m              REAL,              -- głębokość w metrach
    message_type         TEXT    NOT NULL,  -- typ źródłowego zdania: GGA, DPT, DBT
    source               TEXT    NOT NULL,  -- źródło danych, np. simulator
    position_measured_at TEXT,              -- czas GPS użytego do przypisania pozycji
    survey_id            INTEGER,           -- sesja/mapa, do której należy pomiar
    raw_message_id       INTEGER,           -- powiązanie z surową ramką (diagnostyka)
    FOREIGN KEY (survey_id) REFERENCES surveys (id) ON DELETE SET NULL,
    FOREIGN KEY (raw_message_id) REFERENCES raw_messages (id) ON DELETE SET NULL
);

-- Metadane schematu. Pozwalają w przyszłości sprawdzić wersję struktury
-- i wykonać migrację bez zaglądania do kodu programu.
CREATE TABLE IF NOT EXISTS schema_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Indeksy pod najczęstsze zapytania: "ostatnie pomiary", "pomiary po typie"
-- oraz porządkowanie surowych ramek po czasie odbioru.
CREATE INDEX IF NOT EXISTS idx_measurements_received_at ON measurements (received_at);
CREATE INDEX IF NOT EXISTS idx_measurements_message_type ON measurements (message_type);
CREATE INDEX IF NOT EXISTS idx_measurements_survey_id ON measurements (survey_id);
CREATE INDEX IF NOT EXISTS idx_raw_messages_received_at ON raw_messages (received_at);

-- Wersja schematu zapisywana raz, przy pierwszym uruchomieniu.
INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('schema_version', '1');
