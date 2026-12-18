"""Flask HTTP bridge for controlling Jarvis on the laptop via ADB or Cloudflare Tunnel."""

from __future__ import annotations

import hmac
import math
import os
import threading

import pyautogui
from flask import Flask, jsonify, render_template, request

from command_router import route_command

pyautogui.PAUSE = 0
pyautogui.FAILSAFE = False

app = Flask(__name__)

HOST = "127.0.0.1"
PORT = int(os.environ.get("JARVIS_PORT", "5000"))

MAX_MOVE_DELTA = 200.0
MAX_SCROLL_DELTA = 1200
VALID_CLICK_BUTTONS = frozenset({"left", "right", "middle", "double"})
VALID_DRAG_BUTTONS = frozenset({"left", "right", "middle"})
VALID_DRAG_STATES = frozenset({"down", "up"})

_mouse_lock = threading.Lock()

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
            return jsonify({"ok": False, "error": "Unauthorized: invalid or missing X-API-Key.", "reply": "Unauthorized: invalid or missing X-API-Key."}), 401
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
        with _mouse_lock:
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
        with _mouse_lock:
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
        with _mouse_lock:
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
        with _mouse_lock:
            if state == "down":
                pyautogui.mouseDown(button=button, _pause=False)
            else:
                pyautogui.mouseUp(button=button, _pause=False)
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
