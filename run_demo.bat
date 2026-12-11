@echo off
rem ============================================================================
rem Module: run_demo.bat
rem Version: 0.1.0
rem Description: Dwuklik uruchamia demonstracje NMEA w jednym terminalu.
rem Wchodzi do app/ i startuje tools/demo.py, a po zakonczeniu czeka na klawisz.
rem ============================================================================

chcp 65001 >nul
setlocal
title NMEA Telemetria - Demo

rem Katalog tego pliku (%~dp0) jest katalogiem repozytorium; demo lezy w app/.
cd /d "%~dp0app"
if errorlevel 1 goto nofolder

rem Preferujemy launcher "py -3", a gdy go nie ma - zwykle "python".
where py >nul 2>nul
if not errorlevel 1 goto use_py

where python >nul 2>nul
if not errorlevel 1 goto use_python

echo.
echo BLAD: nie znaleziono Pythona (ani "py", ani "python").
echo Zainstaluj Python 3.10+ i dodaj go do PATH.
goto end_error

:use_py
py -3 tools\demo.py %*
set "EXITCODE=%errorlevel%"
goto done

:use_python
python tools\demo.py %*
set "EXITCODE=%errorlevel%"
goto done

:done
echo.
if not "%EXITCODE%"=="0" (
    echo Demo zakonczylo sie kodem %EXITCODE%.
    echo Sprawdz komunikaty powyzej oraz logi w app\logs\.
)
echo Nacisnij dowolny klawisz, aby zamknac okno...
pause >nul
endlocal & exit /b %EXITCODE%

:nofolder
echo.
echo BLAD: nie znaleziono katalogu app obok tego pliku.
goto end_error

:end_error
echo Nacisnij dowolny klawisz, aby zamknac okno...
pause >nul
endlocal & exit /b 1
