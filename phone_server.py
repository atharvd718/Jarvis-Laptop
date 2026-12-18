"""Flask HTTP bridge for controlling Jarvis on the laptop via ADB or Cloudflare Tunnel."""

from __future__ import annotations

import hmac
import os

from flask import Flask, jsonify, request

from command_router import route_command

app = Flask(__name__)

HOST = "127.0.0.1"
PORT = int(os.environ.get("JARVIS_PORT", "5000"))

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
            return jsonify({"reply": "Unauthorized: invalid or missing X-API-Key."}), 401
        return None

    if _is_proxied_request():
        return (
            jsonify(
                {
                    "reply": (
                        "Server API key is not configured. "
                        "Set JARVIS_API_KEY in .env before exposing via Cloudflare Tunnel."
                    )
                }
            ),
            503,
        )
    return None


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
