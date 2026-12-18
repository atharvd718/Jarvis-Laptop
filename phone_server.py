"""Flask HTTP bridge for controlling Jarvis on the laptop via ADB or Cloudflare Tunnel."""

from __future__ import annotations

import ctypes
import hmac
import math
import os
import subprocess
import threading
import time

import psutil
import pyautogui
import pyperclip
from flask import Flask, jsonify, render_template, request

from command_router import route_command

pyautogui.PAUSE = 0
pyautogui.FAILSAFE = False

# Prime psutil CPU percent counter so the first /system/stats call is meaningful.
psutil.cpu_percent(interval=None)

app = Flask(__name__)

HOST = "127.0.0.1"
PORT = int(os.environ.get("JARVIS_PORT", "5000"))

MAX_MOVE_DELTA = 200.0
MAX_SCROLL_DELTA = 1200
MAX_HOTKEY_LEN = 5
MAX_TYPE_LEN = 5000
MAX_CLIPBOARD_LEN = 100000

VALID_CLICK_BUTTONS = frozenset({"left", "right", "middle", "double"})
VALID_DRAG_BUTTONS = frozenset({"left", "right", "middle"})
VALID_DRAG_STATES = frozenset({"down", "up"})
VALID_POWER_ACTIONS = frozenset({"screen_off", "lock", "sleep"})
VALID_KEYBOARD_KEYS = frozenset(pyautogui.KEYBOARD_KEYS)

_KEY_ALIASES = {
    "control": "ctrl",
    "escape": "esc",
    "windows": "win",
    "return": "enter",
    "spacebar": "space",
    "del": "delete",
    "vol_up": "volumeup",
    "vol_down": "volumedown",
    "vol_mute": "volumemute",
    "play_pause": "playpause",
}

_input_lock = threading.Lock()

_PROXY_HEADERS = (
    "Cf-Connecting-IP",
    "Cf-Ray",
    "X-Forwarded-For",
    "X-Forwarded-Host",
)


def _get_api_key() -> str:
    return os.environ.get("JARVIS_API_KEY", "").strip()


def _is_proxied_request() -> bool:
    if any(request.headers.get(header) for header in _PROXY_HEADERS):
        return True
    return request.remote_addr not in ("127.0.0.1", "::1")


def _authorize_command_request():
    """Require X-API-Key when JARVIS_API_KEY is set; otherwise restrict to direct localhost."""
    expected_key = _get_api_key()
    if expected_key:
        provided_key = request.headers.get("X-API-Key", "")
        if not provided_key or not hmac.compare_digest(provided_key, expected_key):
            msg = "Unauthorized: invalid or missing X-API-Key."
            return jsonify({"ok": False, "error": msg, "reply": msg}), 401
        return None

    if _is_proxied_request():
        msg = (
            "Server API key is not configured. "
            "Set JARVIS_API_KEY in .env before exposing via Cloudflare Tunnel."
        )
        return jsonify({"ok": False, "error": msg, "reply": msg}), 503
    return None


def _clamp(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


def _parse_finite_float(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _execute_power_action(action: str) -> None:
    if action == "screen_off":
        # HWND_BROADCAST=0xFFFF, WM_SYSCOMMAND=0x0112, SC_MONITORPOWER=0xF170, OFF=2
        ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)
    elif action == "lock":
        subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"])
    elif action == "sleep":
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])


@app.before_request
def _handle_preflight():
    if request.method == "OPTIONS":
        return ("", 204)
    return None


@app.after_request
def _add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-API-Key"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return response


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.post("/cmd")
def handle_command():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True) or {}
    command = payload.get("command", "")
    if not isinstance(command, str) or not command.strip():
        return jsonify({"reply": "Please send a non-empty command, sir."}), 400

    command = command.strip()
    print(f"[Jarvis] Command: {command}", flush=True)
    reply = route_command(command)
    print(f"[Jarvis] Reply:   {reply}", flush=True)
    return jsonify({"reply": reply})


# ---------------- Mouse / Trackpad Endpoints ----------------


@app.post("/mouse/move")
def mouse_move():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    dx = _parse_finite_float(payload.get("dx"))
    dy = _parse_finite_float(payload.get("dy"))
    if dx is None or dy is None:
        return jsonify({"ok": False, "error": "Numeric 'dx' and 'dy' are required."}), 400

    dx = _clamp(dx, MAX_MOVE_DELTA)
    dy = _clamp(dy, MAX_MOVE_DELTA)

    try:
        with _input_lock:
            pyautogui.moveRel(dx, dy, _pause=False)
        return jsonify({"ok": True})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/mouse/click")
def mouse_click():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    button = str(payload.get("button", "")).strip().lower()
    if button not in VALID_CLICK_BUTTONS:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "button must be one of: left, right, middle, double.",
                }
            ),
            400,
        )

    try:
        with _input_lock:
            if button == "double":
                pyautogui.doubleClick(_pause=False)
            else:
                pyautogui.click(button=button, _pause=False)
        return jsonify({"ok": True})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/mouse/scroll")
def mouse_scroll():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    dy_float = _parse_finite_float(payload.get("dy"))
    if dy_float is None:
        return jsonify({"ok": False, "error": "Numeric 'dy' is required."}), 400

    dy = int(round(_clamp(dy_float, float(MAX_SCROLL_DELTA))))

    try:
        with _input_lock:
            if dy != 0:
                pyautogui.scroll(dy, _pause=False)
        return jsonify({"ok": True})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/mouse/drag")
def mouse_drag():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    state = str(payload.get("state", "")).strip().lower()
    button = str(payload.get("button", "left")).strip().lower()

    if state not in VALID_DRAG_STATES:
        return jsonify({"ok": False, "error": "state must be 'down' or 'up'."}), 400
    if button not in VALID_DRAG_BUTTONS:
        return (
            jsonify({"ok": False, "error": "button must be one of: left, right, middle."}),
            400,
        )

    try:
        with _input_lock:
            if state == "down":
                pyautogui.mouseDown(button=button, _pause=False)
            else:
                pyautogui.mouseUp(button=button, _pause=False)
        return jsonify({"ok": True})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


# ---------------- Keyboard Endpoints ----------------


@app.post("/keyboard/type")
def keyboard_type():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    text = payload.get("text", "")
    enter = bool(payload.get("enter", False))
    if not isinstance(text, str):
        return jsonify({"ok": False, "error": "'text' must be a string."}), 400
    if len(text) > MAX_TYPE_LEN:
        return jsonify({"ok": False, "error": f"'text' exceeds {MAX_TYPE_LEN} characters."}), 400
    if not text and not enter:
        return jsonify({"ok": False, "error": "Provide non-empty 'text' or enter=true."}), 400

    try:
        with _input_lock:
            if text:
                try:
                    pyperclip.copy(text)
                    time.sleep(0.03)
                    pyautogui.hotkey("ctrl", "v", _pause=False)
                except Exception:
                    pyautogui.write(text, interval=0.0, _pause=False)
            if enter:
                pyautogui.press("enter", _pause=False)
        return jsonify({"ok": True})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/keyboard/hotkey")
def keyboard_hotkey():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    raw_keys = payload.get("keys")
    if not isinstance(raw_keys, list) or not (1 <= len(raw_keys) <= MAX_HOTKEY_LEN):
        return (
            jsonify(
                {
                    "ok": False,
                    "error": f"'keys' must be a list of 1 to {MAX_HOTKEY_LEN} key names.",
                }
            ),
            400,
        )

    keys: list[str] = []
    for item in raw_keys:
        if not isinstance(item, str):
            return jsonify({"ok": False, "error": "All keys must be strings."}), 400
        key = item.strip().lower()
        key = _KEY_ALIASES.get(key, key)
        if key not in VALID_KEYBOARD_KEYS:
            return jsonify({"ok": False, "error": f"Unsupported key: {item}"}), 400
        keys.append(key)

    try:
        with _input_lock:
            if len(keys) == 1:
                pyautogui.press(keys[0], _pause=False)
            else:
                pyautogui.hotkey(*keys, _pause=False)
        return jsonify({"ok": True})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


# ---------------- System & Clipboard Endpoints ----------------


@app.get("/system/stats")
def system_stats():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    try:
        cpu_percent = round(float(psutil.cpu_percent(interval=None)), 1)
        ram_percent = round(float(psutil.virtual_memory().percent), 1)
        battery = psutil.sensors_battery()
        if battery is not None:
            battery_percent = round(float(battery.percent), 1)
            plugged_in = bool(battery.power_plugged)
        else:
            battery_percent = None
            plugged_in = None

        return jsonify(
            {
                "ok": True,
                "cpu_percent": cpu_percent,
                "ram_percent": ram_percent,
                "battery_percent": battery_percent,
                "plugged_in": plugged_in,
            }
        )
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/system/power")
def system_power():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    action = str(payload.get("action", "")).strip().lower()
    if action not in VALID_POWER_ACTIONS:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "action must be one of: screen_off, lock, sleep.",
                }
            ),
            400,
        )

    try:
        # Defer slightly so the HTTP response reaches the phone before screen off / sleep.
        timer = threading.Timer(0.2, _execute_power_action, args=(action,))
        timer.daemon = True
        timer.start()
        return jsonify({"ok": True, "action": action})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.get("/clipboard")
def clipboard_get():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    try:
        text = pyperclip.paste()
        return jsonify({"ok": True, "text": text if isinstance(text, str) else str(text)})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/clipboard")
def clipboard_set():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    text = payload.get("text")
    if not isinstance(text, str):
        return jsonify({"ok": False, "error": "'text' must be a string."}), 400
    if len(text) > MAX_CLIPBOARD_LEN:
        return (
            jsonify({"ok": False, "error": f"'text' exceeds {MAX_CLIPBOARD_LEN} characters."}),
            400,
        )

    try:
        pyperclip.copy(text)
        return jsonify({"ok": True})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


if __name__ == "__main__":
    print(f"Jarvis Phone Server listening on http://{HOST}:{PORT}", flush=True)
    if _get_api_key():
        print("[Jarvis] X-API-Key authentication: ENABLED", flush=True)
    else:
        print(
            "[Jarvis] WARNING: JARVIS_API_KEY is not set in .env. "
            "Direct localhost/ADB requests are allowed, but tunneled/proxied "
            "requests will be rejected (503) until you set JARVIS_API_KEY.",
            flush=True,
        )
    app.run(host=HOST, port=PORT, debug=False, threaded=True)
