@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo   TicketPilot launcher
echo ============================================
echo.

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Python virtual environment .venv not found.
  echo.
  echo Run these commands in the project root first:
  echo   python -m venv .venv
  echo   .venv\Scripts\python.exe -m pip install -e ".[dev]"
  echo.
  pause
  exit /b 1
)

if not exist "web\dist\index.html" (
  echo [WARN] web\dist not found. Admin UI will be unavailable.
  echo        API and /widget.js will still work.
  echo        To build the admin UI: cd web ^&^& pnpm install ^&^& pnpm build
  echo.
)

if not exist "data\ticketpilot.db" (
  echo [SETUP] First start: running migrations and creating demo data...
  .venv\Scripts\python.exe scripts\seed_demo.py
  if errorlevel 1 (
    echo.
    echo [ERROR] Demo data setup failed. See the log above.
    pause
    exit /b 1
  )
  echo.
) else (
  echo [SETUP] Applying database migrations...
  .venv\Scripts\alembic.exe upgrade head
  if errorlevel 1 (
    echo.
    echo [ERROR] Database migration failed.
    echo         This usually means data\ticketpilot.db was created by an older
    echo         seed script without alembic_version. Back it up and delete it,
    echo         then run start.bat again to rebuild the demo database.
    pause
    exit /b 1
  )
  echo.
)

if "%TP_ENV%"=="" set "TP_ENV=dev"
set "HOST=127.0.0.1"
set "PORT=8000"

echo Admin UI:   http://%HOST%:%PORT%/admin/
echo API docs:   http://%HOST%:%PORT%/docs
echo Demo login: owner@acme-demo.com / Demo12345!
echo Press Ctrl+C to stop.
echo.

if /I not "%~1"=="nobrowser" (
  start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 3; Start-Process 'http://%HOST%:%PORT%/admin/'"
)

.venv\Scripts\uvicorn.exe app.main:app --host %HOST% --port %PORT%
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
  echo.
  echo [ERROR] Server exited with code %EXIT_CODE%.
  echo         If port 8000 is busy, close the other process and retry.
  pause
)

endlocal & exit /b %EXIT_CODE%
