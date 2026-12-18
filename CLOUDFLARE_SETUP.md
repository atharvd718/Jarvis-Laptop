# Cloudflare Tunnel Setup Guide (Jarvis-Laptop)

Use Cloudflare Tunnel to reach `phone_server.py` over HTTPS from your **JARVIS Laptop Remote** phone app anywhere — with **no USB cable, no ADB, and no router port forwarding**.

`phone_server.py` continues to bind strictly to `127.0.0.1:5000`, so local ADB/USB fallback (`start_jarvis.bat`) still works whenever you want.

---

## 1. Install `cloudflared`

Run in PowerShell or Command Prompt:

```powershell
winget install Cloudflare.cloudflared
```

Restart your terminal after installing so `cloudflared` is added to `PATH`, then verify:

```powershell
cloudflared --version
```

---

## 2. Configure `JARVIS_API_KEY` in `.env`

Before exposing Jarvis over the internet, add a strong random `JARVIS_API_KEY` to `.env` (which is already listed in `.gitignore` so it is never committed).

Generate one in PowerShell:

```powershell
[Convert]::ToBase64String((1..32 | ForEach-Object { Get-Random -Maximum 256 }))
```

Add it to `C:\Users\Atharv\Jarvis-Laptop\.env`:

```env
GEMINI_API_KEY=your_existing_gemini_key
JARVIS_API_KEY=your_generated_secret_key
```

How `phone_server.py` enforces authentication:
- **When `JARVIS_API_KEY` is set:** every `POST /cmd` request must include `X-API-Key: <your_key>` (returns `401` otherwise). Works for both Cloudflare Tunnel and ADB/localhost.
- **When `JARVIS_API_KEY` is not set:** direct local ADB requests (`127.0.0.1` without proxy headers) are still allowed as a fallback, while any tunneled/proxied request (`Cf-Connecting-IP`, `Cf-Ray`, `X-Forwarded-For`, etc.) is rejected with `503`.
- `GET /health` remains accessible without auth and returns `{"status": "ok"}`.

---

## 3. Option A — Quick Temporary Tunnel (`trycloudflare.com`)

Best for fast testing with zero Cloudflare account required. Note that the `https://*.trycloudflare.com` URL changes every time you restart the tunnel.

### One-click batch file
Double-click `start_jarvis_cloudflare.bat` (or run it from the repo directory). It will:
1. Activate `.venv`
2. Start `phone_server.py` in a separate window on `http://127.0.0.1:5000`
3. Start `cloudflared tunnel --url http://127.0.0.1:5000` and print your live URL, e.g.:

```text
https://random-words-here.trycloudflare.com
```

### Matching PowerShell commands
To launch manually in PowerShell instead of the `.bat` file:

**Terminal 1 (Server):**
```powershell
Set-Location "C:\Users\Atharv\Jarvis-Laptop"
.\.venv\Scripts\Activate.ps1
python phone_server.py
```

**Terminal 2 (Tunnel):**
```powershell
cloudflared tunnel --url http://127.0.0.1:5000
```

*(If you changed `JARVIS_PORT`, use that same port in `--url http://127.0.0.1:<PORT>`.)*

### Quick curl / PowerShell test
```powershell
curl.exe https://YOUR-SUBDOMAIN.trycloudflare.com/health
curl.exe -X POST https://YOUR-SUBDOMAIN.trycloudflare.com/cmd `
  -H "Content-Type: application/json" `
  -H "X-API-Key: YOUR_JARVIS_API_KEY" `
  -d "{\"command\":\"open chrome\"}"
```

---

## 4. Option B — Permanent Named Tunnel (Custom Subdomain)

Best for daily use so the URL never changes. Requires a Cloudflare account and a domain managed in Cloudflare DNS.

1. **Authenticate with Cloudflare:**
   ```powershell
   cloudflared tunnel login
   ```
2. **Create a named tunnel:**
   ```powershell
   cloudflared tunnel create jarvis-laptop
   ```
   Note the tunnel UUID and credentials JSON path printed (usually `%USERPROFILE%\.cloudflared\<UUID>.json`).
3. **Route a custom subdomain to the tunnel:**
   ```powershell
   cloudflared tunnel route dns jarvis-laptop jarvis.yourdomain.com
   ```
4. **Create `%USERPROFILE%\.cloudflared\config.yml`:**
   ```yaml
   tunnel: <YOUR-TUNNEL-UUID>
   credentials-file: C:\Users\Atharv\.cloudflared\<YOUR-TUNNEL-UUID>.json

   ingress:
     - hostname: jarvis.yourdomain.com
       service: http://127.0.0.1:5000
     - service: http_status:404
   ```
5. **Run the named tunnel (alongside `start_jarvis.bat`):**
   ```powershell
   cloudflared tunnel run jarvis-laptop
   ```

Your permanent endpoint will always be: `https://jarvis.yourdomain.com`.

*(Optional)* To auto-start the tunnel on Windows boot:
```powershell
cloudflared service install
```

---

## 5. Update Your Phone App (`JarvisRemote`)

In your Android app (`C:\Users\Atharv\JarvisRemote\app\src\main\java\com\atharv\jarvisremote\MainActivity.kt`):

1. **Update `BASE_URL`** (no trailing slash):
   - Temporary tunnel: `"https://YOUR-SUBDOMAIN.trycloudflare.com"`
   - Permanent tunnel: `"https://jarvis.yourdomain.com"`
   - Local ADB fallback: `"http://127.0.0.1:5000"`

2. **Add the `X-API-Key` header** on `POST /cmd` requests:
   ```kotlin
   setRequestProperty("Content-Type", "application/json; charset=UTF-8")
   setRequestProperty("X-API-Key", API_KEY) // matches JARVIS_API_KEY in .env
   ```

3. Rebuild and reinstall the APK after changing `BASE_URL` or `API_KEY`.

*(Tip: Do not commit a real `JARVIS_API_KEY` to any public Git repository.)*

---

## 6. Local ADB Fallback

If you are plugged in via USB and don't need Cloudflare Tunnel:
1. Run `start_jarvis.bat` in `C:\Users\Atharv\Jarvis-Laptop` (starts `.venv\Scripts\python.exe phone_server.py`).
2. Run `adb reverse tcp:5000 tcp:5000`.
3. Point the app back to `http://127.0.0.1:5000`.
