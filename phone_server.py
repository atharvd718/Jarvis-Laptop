"""Flask HTTP bridge for controlling Jarvis on the laptop from an Android phone."""

from __future__ import annotations

from flask import Flask, jsonify, request

from command_router import route_command

app = Flask(__name__)


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.post("/cmd")
def handle_command():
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
    print("Jarvis Phone Server listening on http://127.0.0.1:5000", flush=True)
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
