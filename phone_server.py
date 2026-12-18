"""Flask + WebSocket HTTP bridge for controlling Jarvis on Windows remotely."""

from __future__ import annotations

import ctypes
import hmac
import io
import json
import math
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import mss
import psutil
import pyautogui
import pyperclip
from flask import Flask, Response, jsonify, render_template, request
from flask_cors import CORS
from flask_sock import Sock
from PIL import Image

from command_router import route_command

pyautogui.PAUSE = 0
pyautogui.FAILSAFE = False

# Prime psutil CPU percent counter so the first stats read is meaningful.
psutil.cpu_percent(interval=None)

REPO_DIR = Path(__file__).resolve().parent

app = Flask(__name__)
CORS(
    app,
    resources={r"/*": {"origins": "*"}},
    allow_headers=["Content-Type", "X-API-Key"],
    methods=["GET", "POST", "OPTIONS"],
)
sock = Sock(app)

HOST = "127.0.0.1"
PORT = int(os.environ.get("JARVIS_PORT", "5000"))

MAX_MOVE_DELTA = 200.0
MAX_SCROLL_DELTA = 1200
MAX_HOTKEY_LEN = 5
MAX_TYPE_LEN = 5000
MAX_CLIPBOARD_LEN = 100000
SCREEN_MAX_WIDTH = 960
SCREEN_JPEG_QUALITY = 60
WS_STATS_INTERVAL_SEC = 3.0
TERMINAL_TIMEOUT_SEC = 10
TERMINAL_MAX_OUTPUT = 8000

VALID_CLICK_BUTTONS = frozenset({"left", "right", "middle", "double"})
VALID_DRAG_BUTTONS = frozenset({"left", "right", "middle"})
VALID_DRAG_STATES = frozenset({"down", "up"})
VALID_POWER_ACTIONS = frozenset({"screen_off", "lock", "sleep"})
VALID_KEYBOARD_KEYS = frozenset(pyautogui.KEYBOARD_KEYS)

PROTECTED_PROCESS_NAMES = frozenset(
    {
        "system",
        "system idle process",
        "registry",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "services.exe",
        "lsass.exe",
        "winlogon.exe",
        "svchost.exe",
        "dwm.exe",
        "fontdrvhost.exe",
        "lsaiso.exe",
        "explorer.exe",
        "secure system",
        "memory compression",
    }
)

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


def _collect_stats() -> dict:
    cpu_percent = round(float(psutil.cpu_percent(interval=None)), 1)
    ram_percent = round(float(psutil.virtual_memory().percent), 1)
    battery = psutil.sensors_battery()
    if battery is not None:
        battery_percent = round(float(battery.percent), 1)
        plugged_in = bool(battery.power_plugged)
    else:
        battery_percent = None
        plugged_in = None
    return {
        "cpu_percent": cpu_percent,
        "ram_percent": ram_percent,
        "battery_percent": battery_percent,
        "plugged_in": plugged_in,
    }


def _apply_mouse_move(dx: float, dy: float) -> None:
    clamped_dx = _clamp(dx, MAX_MOVE_DELTA)
    clamped_dy = _clamp(dy, MAX_MOVE_DELTA)
    with _input_lock:
        pyautogui.moveRel(clamped_dx, clamped_dy, _pause=False)


def _apply_mouse_click(button: str) -> None:
    with _input_lock:
        if button == "double":
            pyautogui.doubleClick(_pause=False)
        else:
            pyautogui.click(button=button, _pause=False)


def _apply_mouse_scroll(dy: int) -> None:
    clamped = int(round(_clamp(float(dy), float(MAX_SCROLL_DELTA))))
    if clamped == 0:
        return
    with _input_lock:
        pyautogui.scroll(clamped, _pause=False)


def _apply_mouse_drag(state: str, button: str = "left") -> None:
    with _input_lock:
        if state == "down":
            pyautogui.mouseDown(button=button, _pause=False)
        else:
            pyautogui.mouseUp(button=button, _pause=False)


def _execute_power_action(action: str) -> None:
    if action == "screen_off":
        # HWND_BROADCAST=0xFFFF, WM_SYSCOMMAND=0x0112, SC_MONITORPOWER=0xF170, OFF=2
        ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)
    elif action == "lock":
        subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"])
    elif action == "sleep":
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])


def _find_adb_path() -> str:
    found = shutil.which("adb")
    if found:
        return found
    sdk_adb = Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "platform-tools" / "adb.exe"
    if sdk_adb.is_file():
        return str(sdk_adb)
    return "adb"


def _get_terminal_presets() -> dict[str, list[str]]:
    return {
        "git_status": ["git", "status", "--short", "--branch"],
        "ip_info": ["ipconfig"],
        "adb_devices": [_find_adb_path(), "devices", "-l"],
    }


def _is_protected_process(pid: int, name: str) -> bool:
    if pid <= 4 or pid == os.getpid():
        return True
    return (name or "").strip().lower() in PROTECTED_PROCESS_NAMES


@app.before_request
def _handle_preflight():
    if request.method == "OPTIONS":
        return ("", 204)
    return None


def _health_payload():
    expected_key = _get_api_key()
    auth_required = bool(expected_key)
    provided_key = request.headers.get("X-API-Key", "")

    if auth_required and provided_key:
        if not hmac.compare_digest(provided_key, expected_key):
            return (
                jsonify(
                    {
                        "ok": False,
                        "status": "unauthorized",
                        "service": "Jarvis Phone Server",
                        "auth_required": True,
                        "auth_ok": False,
                        "error": "Invalid X-API-Key.",
                    }
                ),
                401,
            )
        auth_ok = True
    else:
        auth_ok = not auth_required

    return (
        jsonify(
            {
                "status": "ok",
                "ok": True,
                "service": "Jarvis Phone Server",
                "auth_required": auth_required,
                "auth_ok": auth_ok,
            }
        ),
        200,
    )


@app.get("/")
def index():
    wants_json = (
        request.args.get("format", "").lower() == "json"
        or (
            "application/json" in request.headers.get("Accept", "")
            and "text/html" not in request.headers.get("Accept", "")
        )
    )
    if wants_json:
        return _health_payload()
    return render_template("index.html")


@app.get("/health")
def health():
    return _health_payload()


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


# ---------------- Live Screen Capture ----------------


@app.get("/screen/frame")
def screen_frame():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    tap_x_raw = request.args.get("tap_x")
    tap_y_raw = request.args.get("tap_y")
    tap_button = str(request.args.get("button", "left")).strip().lower()
    if tap_button not in VALID_CLICK_BUTTONS:
        tap_button = "left"

    tap_coords: tuple[float, float] | None = None
    if tap_x_raw is not None and tap_y_raw is not None:
        tx = _parse_finite_float(tap_x_raw)
        ty = _parse_finite_float(tap_y_raw)
        if tx is None or ty is None or not (0.0 <= tx <= 1.0 and 0.0 <= ty <= 1.0):
            return jsonify({"ok": False, "error": "tap_x and tap_y must be between 0.0 and 1.0."}), 400
        tap_coords = (tx, ty)

    try:
        with mss.mss() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]

            if tap_coords is not None:
                tx, ty = tap_coords
                abs_x = monitor["left"] + int(round(tx * max(1, monitor["width"] - 1)))
                abs_y = monitor["top"] + int(round(ty * max(1, monitor["height"] - 1)))
                with _input_lock:
                    if tap_button == "double":
                        pyautogui.doubleClick(abs_x, abs_y, _pause=False)
                    else:
                        pyautogui.click(abs_x, abs_y, button=tap_button, _pause=False)

            shot = sct.grab(monitor)

        image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        if image.width > SCREEN_MAX_WIDTH:
            new_height = max(1, int(round(image.height * (SCREEN_MAX_WIDTH / image.width))))
            image = image.resize((SCREEN_MAX_WIDTH, new_height), Image.Resampling.BILINEAR)

        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=SCREEN_JPEG_QUALITY, optimize=False)
        resp = Response(buffer.getvalue(), mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return resp
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


# ---------------- Low-Latency WebSocket Control ----------------


@sock.route("/ws/control")
def ws_control(ws):
    expected_key = _get_api_key()
    ws_lock = threading.Lock()
    stop_event = threading.Event()

    def send_json(data: dict) -> bool:
        try:
            with ws_lock:
                ws.send(json.dumps(data))
            return True
        except Exception:
            return False

    # Enforce auth: header match OR first {"type":"auth","key":"..."} message (never in URL).
    if expected_key:
        header_key = request.headers.get("X-API-Key", "")
        authenticated = bool(header_key) and hmac.compare_digest(header_key, expected_key)
    else:
        if _is_proxied_request():
            send_json({"type": "error", "error": "Set JARVIS_API_KEY in .env before using tunnels."})
            return
        authenticated = True

    def stats_loop() -> None:
        while not stop_event.wait(WS_STATS_INTERVAL_SEC):
            if not authenticated:
                continue
            stats = _collect_stats()
            ok = send_json(
                {
                    "type": "stats",
                    "cpu": stats["cpu_percent"],
                    "ram": stats["ram_percent"],
                    "battery": stats["battery_percent"],
                    "charging": stats["plugged_in"],
                }
            )
            if not ok:
                break

    stats_thread = threading.Thread(target=stats_loop, daemon=True)
    stats_thread.start()

    try:
        if authenticated:
            stats = _collect_stats()
            send_json(
                {
                    "type": "stats",
                    "cpu": stats["cpu_percent"],
                    "ram": stats["ram_percent"],
                    "battery": stats["battery_percent"],
                    "charging": stats["plugged_in"],
                }
            )

        while True:
            raw = ws.receive()
            if raw is None:
                break

            try:
                msg = json.loads(raw)
            except (TypeError, ValueError):
                send_json({"type": "error", "error": "Invalid JSON message."})
                continue

            if not isinstance(msg, dict):
                continue

            msg_type = str(msg.get("type", "")).strip().lower()

            if msg_type == "auth":
                provided = str(msg.get("key", ""))
                if not expected_key or (provided and hmac.compare_digest(provided, expected_key)):
                    authenticated = True
                    stats = _collect_stats()
                    send_json({"type": "auth_ok"})
                    send_json(
                        {
                            "type": "stats",
                            "cpu": stats["cpu_percent"],
                            "ram": stats["ram_percent"],
                            "battery": stats["battery_percent"],
                            "charging": stats["plugged_in"],
                        }
                    )
                else:
                    send_json({"type": "error", "error": "Unauthorized: invalid X-API-Key."})
                    break
                continue

            if not authenticated:
                send_json({"type": "error", "error": "Authentication required."})
                break

            if msg_type == "move":
                dx = _parse_finite_float(msg.get("dx"))
                dy = _parse_finite_float(msg.get("dy"))
                if dx is not None and dy is not None:
                    _apply_mouse_move(dx, dy)
            elif msg_type == "click":
                button = str(msg.get("button", "left")).strip().lower()
                if button in VALID_CLICK_BUTTONS:
                    _apply_mouse_click(button)
                    send_json({"type": "ack", "action": "click"})
            elif msg_type == "scroll":
                dy = _parse_finite_float(msg.get("dy"))
                if dy is not None:
                    _apply_mouse_scroll(int(round(dy)))
            elif msg_type == "drag":
                state = str(msg.get("state", "")).strip().lower()
                button = str(msg.get("button", "left")).strip().lower()
                if state in VALID_DRAG_STATES and button in VALID_DRAG_BUTTONS:
                    _apply_mouse_drag(state, button)
                    send_json({"type": "ack", "action": "drag"})
            elif msg_type == "ping":
                send_json({"type": "pong"})
    except Exception:
        pass
    finally:
        stop_event.set()


# ---------------- Mouse / Trackpad HTTP Endpoints (Fallback) ----------------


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

    try:
        _apply_mouse_move(dx, dy)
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
        _apply_mouse_click(button)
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

    try:
        _apply_mouse_scroll(int(round(dy_float)))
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
        _apply_mouse_drag(state, button)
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


# ---------------- System, Process Manager & Power ----------------


@app.get("/system/stats")
def system_stats():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    try:
        return jsonify({"ok": True, **_collect_stats()})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.get("/system/processes")
def system_processes():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    try:
        items = []
        for proc in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent"]):
            try:
                info = proc.info
                pid = int(info.get("pid") or 0)
                name = str(info.get("name") or "")
                mem_info = info.get("memory_info")
                mem_mb = round((mem_info.rss / (1024 * 1024)) if mem_info else 0.0, 1)
                cpu = round(float(info.get("cpu_percent") or 0.0), 1)
                items.append(
                    {
                        "pid": pid,
                        "name": name or f"PID {pid}",
                        "memory_mb": mem_mb,
                        "cpu_percent": cpu,
                        "protected": _is_protected_process(pid, name),
                    }
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        items.sort(key=lambda p: (p["memory_mb"], p["cpu_percent"]), reverse=True)
        return jsonify({"ok": True, "processes": items[:12]})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/system/kill")
def system_kill():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    raw_pid = payload.get("pid")
    if isinstance(raw_pid, bool) or not isinstance(raw_pid, int):
        try:
            if isinstance(raw_pid, str) and raw_pid.strip().isdigit():
                raw_pid = int(raw_pid.strip())
            else:
                return jsonify({"ok": False, "error": "Integer 'pid' is required."}), 400
        except ValueError:
            return jsonify({"ok": False, "error": "Integer 'pid' is required."}), 400

    pid = raw_pid
    if pid <= 4 or pid == os.getpid():
        return jsonify({"ok": False, "error": "Refusing to kill protected system/server PID."}), 403

    try:
        proc = psutil.Process(pid)
        proc_name = proc.name()
        if _is_protected_process(pid, proc_name):
            return (
                jsonify({"ok": False, "error": f"Refusing to kill protected process: {proc_name}"}),
                403,
            )
        proc.terminate()
        return jsonify({"ok": True, "pid": pid, "name": proc_name})
    except psutil.NoSuchProcess:
        return jsonify({"ok": False, "error": f"Process {pid} not found."}), 404
    except psutil.AccessDenied:
        return jsonify({"ok": False, "error": f"Access denied killing PID {pid}."}), 403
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
        timer = threading.Timer(0.2, _execute_power_action, args=(action,))
        timer.daemon = True
        timer.start()
        return jsonify({"ok": True, "action": action})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


# ---------------- 2-Way Clipboard ----------------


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


# ---------------- Quick Terminal Runner ----------------


@app.post("/terminal/run")
def terminal_run():
    auth_error = _authorize_command_request()
    if auth_error is not None:
        return auth_error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    preset = str(payload.get("preset", "")).strip().lower()
    presets = _get_terminal_presets()
    cmd = presets.get(preset)
    if not cmd:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": f"Unknown preset. Allowed: {', '.join(sorted(presets))}.",
                }
            ),
            400,
        )

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(REPO_DIR),
            capture_output=True,
            text=True,
            timeout=TERMINAL_TIMEOUT_SEC,
            shell=False,
        )
        stdout = (proc.stdout or "")[:TERMINAL_MAX_OUTPUT]
        stderr = (proc.stderr or "")[:TERMINAL_MAX_OUTPUT]
        return jsonify(
            {
                "ok": True,
                "preset": preset,
                "returncode": proc.returncode,
                "stdout": stdout,
                "stderr": stderr,
            }
        )
    except subprocess.TimeoutExpired:
        return jsonify({"ok": False, "error": f"Preset '{preset}' timed out."}), 504
    except FileNotFoundError:
        return jsonify({"ok": False, "error": f"Command for '{preset}' not found on PATH."}), 500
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
