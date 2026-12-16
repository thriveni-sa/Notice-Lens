@echo off
setlocal
set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=dev"

set "HOST_VAL=%HOST%"
if "%HOST_VAL%"=="" set "HOST_VAL=127.0.0.1"

set "PORT_VAL=%PORT%"
if "%PORT_VAL%"=="" set "PORT_VAL=5082"

if /I "%TARGET%"=="dev" (
    python dev.py --host "%HOST_VAL%" --port "%PORT_VAL%" %2 %3 %4
    exit /b %ERRORLEVEL%
)
if /I "%TARGET%"=="dev-waitress" (
    python dev.py --host "%HOST_VAL%" --port "%PORT_VAL%" --waitress %2 %3 %4
    exit /b %ERRORLEVEL%
)
if /I "%TARGET%"=="test" (
    python dev.py --test
    exit /b %ERRORLEVEL%
)
if /I "%TARGET%"=="init-db" (
    python dev.py --init-db
    exit /b %ERRORLEVEL%
)
if /I "%TARGET%"=="health" (
    python dev.py --health --host "%HOST_VAL%" --port "%PORT_VAL%"
    exit /b %ERRORLEVEL%
)

echo Unknown target: %TARGET%
echo Usage: make ^<dev^|dev-waitress^|test^|init-db^|health^>
exit /b 1
