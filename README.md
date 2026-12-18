# Jarvis-Laptop

Lightweight Windows remote control server and workstation deck (`phone_server.py` + `command_router.py`), organized to work cleanly alongside **KDE Connect** on Windows 11.

- **KDE Connect** handles instant local Wi-Fi shortcuts (**Run Command** buttons), clipboard sync, notifications, and media controls.
- **Jarvis-Laptop** adds Gemini-powered voice/text commands, a low-latency WebSocket trackpad, live screenshot viewing with tap-to-click, system stats, process management, power controls, preset terminal commands, and HTTPS access via Cloudflare Tunnel.

---

## Quick Start

### 1. Sync KDE Connect Run Command Buttons
Run from PowerShell in the repo root:

```powershell
.\scripts\sync_kde_commands.ps1
```

This script automatically detects both:
- Classic installer: `%LOCALAPPDATA%\kdeconnect\<device_id>\kdeconnect_runcommand\config`
- Microsoft Store (MSIX): `%LOCALAPPDATA%\Packages\KDEe.V.KDEConnect_*\LocalCache\Local\kdeconnect\<device_id>\kdeconnect_runcommand\config`

It writes all 9 buttons (`Antigravity A1`, `Antigravity A2`, `Antigravity MNBV`, `Antigravity B2`, `Antigravity Mad`, `Chrome`, `GitHub`, `Cloudflare`, `PowerShell`) in KDE Connect's exact Qt `@ByteArray(...)` INI format and restarts KDE Connect so your paired Galaxy A26 sees them immediately.

### 2. Run Jarvis Phone Server
Ensure `.env` exists in the repo root (it is ignored by `.gitignore` — **never commit it**):

```env
GEMINI_API_KEY=your_gemini_api_key
JARVIS_API_KEY=your_secret_remote_key
```

Launch options:
- **Local / ADB:** `start_jarvis.bat` (runs `.venv\Scripts\python.exe phone_server.py` on `127.0.0.1:5000`)
- **Cloudflare Tunnel (HTTPS):** `start_jarvis_cloudflare.bat` (see [CLOUDFLARE_SETUP.md](CLOUDFLARE_SETUP.md))
- **Silent Windows auto-start:** `.\scripts\install_autostart.ps1` (add `-IncludeTunnel` for a permanent named tunnel)

Open `http://127.0.0.1:5000` (or your tunnel URL) on your phone, tap **⚙** to save your Backend URL and `X-API-Key`, and verify the pill turns **Online**.

---

## Pairing Jarvis-Laptop with KDE Connect

1. Install **KDE Connect** on Windows 11 (Microsoft Store or Winget) and on your Android phone (Samsung Galaxy A26).
2. Connect both devices to the same Wi-Fi network and pair them in KDE Connect.
3. Enable the **Run Command** plugin on both the PC and phone.
4. Run `.\scripts\sync_kde_commands.ps1` to populate all quick-launch buttons automatically.
5. Keep `phone_server.py` running for remote AI commands, wireless trackpad/screen feed, and off-network Cloudflare Tunnel access.

---

## Adding New Buttons (Chrome/Brave URLs or Desktop `.lnk`)

Edit the `$Commands` array in [`scripts/sync_kde_commands.ps1`](scripts/sync_kde_commands.ps1), then re-run the script:

### Desktop `.lnk` shortcut
```powershell
@{
    Name    = "VS Code"
    Command = 'cmd /c start "" "C:\Users\Atharv\Desktop\Visual Studio Code.lnk"'
}
```

### Chrome URL
```powershell
@{
    Name    = "YouTube"
    Command = '"C:\Program Files\Google\Chrome\Application\chrome.exe" "https://www.youtube.com"'
}
```

### Brave URL
```powershell
@{
    Name    = "ChatGPT"
    Command = '"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe" "https://chatgpt.com"'
}
```

Re-run `.\scripts\sync_kde_commands.ps1` after saving — it updates the config cleanly without creating duplicate entries and restarts KDE Connect automatically.

---

## Project Layout

```text
Jarvis-Laptop/
├── phone_server.py             # Flask + WebSocket server (CORS, X-API-Key, mouse, screen, system)
├── command_router.py           # Windows action router + Gemini 2.5 Flash fallback
├── templates/index.html        # 4-tab mobile web deck (Remote, Trackpad, Screen, System)
├── scripts/
│   ├── sync_kde_commands.ps1   # Writes Run Command buttons into KDE Connect config
│   ├── start_jarvis_bg.vbs     # Silent background server launcher
│   ├── start_tunnel_bg.vbs     # Silent Cloudflare named tunnel launcher
│   └── install_autostart.ps1   # Adds Windows Startup shortcuts
├── start_jarvis.bat            # One-click local/ADB server launcher
├── start_jarvis_cloudflare.bat # One-click server + quick Cloudflare tunnel launcher
├── CLOUDFLARE_SETUP.md         # Temporary vs. permanent tunnel setup guide
└── requirements.txt            # Python dependencies
```

---

## Security Notes
- `.env` is listed in `.gitignore` and must never be committed.
- When `JARVIS_API_KEY` is set, every command/control endpoint requires the `X-API-Key` header.
- `GET /health` always returns HTTP `200` with `{"ok": true, "auth_required": bool, "auth_ok": bool}` so clients can distinguish **Online**, **Wrong API Key**, and **Offline**.
