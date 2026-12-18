@echo off
title Jarvis Remote (Cloudflare Tunnel)
cd /d "%~dp0"

set "PORT=%JARVIS_PORT%"
if "%PORT%"=="" set "PORT=5000"

if not exist ".venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment not found at ".venv\Scripts\activate.bat".
    pause
    exit /b 1
)

set "CLOUDFLARED=cloudflared"
where cloudflared >nul 2>nul
if %ERRORLEVEL% NEQ 0 (
    if exist "C:\Program Files (x86)\cloudflared\cloudflared.exe" (
        set "CLOUDFLARED=C:\Program Files (x86)\cloudflared\cloudflared.exe"
    ) else if exist "C:\Program Files\cloudflared\cloudflared.exe" (
        set "CLOUDFLARED=C:\Program Files\cloudflared\cloudflared.exe"
    ) else (
        echo [ERROR] cloudflared is not installed or not on PATH.
        echo Install it with: winget install Cloudflare.cloudflared
        pause
        exit /b 1
    )
)

call ".venv\Scripts\activate.bat"

echo Starting Jarvis Phone Server on http://127.0.0.1:%PORT% ...
start "Jarvis Phone Server" /D "%~dp0" cmd /k "call .venv\Scripts\activate.bat && python phone_server.py"

timeout /t 2 /nobreak >nul

echo.
echo Starting Cloudflare Tunnel -> http://127.0.0.1:%PORT%
echo Copy the https://*.trycloudflare.com URL printed below into your phone app.
echo Keep both windows open while controlling Jarvis remotely.
echo.

"%CLOUDFLARED%" tunnel --url http://127.0.0.1:%PORT%
pause
