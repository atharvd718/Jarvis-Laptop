"""Command router for Jarvis phone-to-laptop remote control."""

from __future__ import annotations

import os
import re
import subprocess
import webbrowser
from pathlib import Path
from typing import Callable

from google import genai
from google.genai import types
from google.genai.errors import APIError

REPO_DIR = Path(__file__).resolve().parent
ENV_PATH = REPO_DIR / ".env"
GITHUB_URL = "https://github.com/atharvd718"

CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)

ANTIGRAVITY_PROFILES = {
    "1": (
        "Antigravity A1",
        r"C:\AntigravityIDEProfiles\Profile_1\launch.vbs",
    ),
    "2": (
        "Antigravity A2",
        r"C:\AntigravityIDEProfiles\Profile_2\launch.vbs",
    ),
    "3": (
        "Antigravity MNBV",
        r"C:\AntigravityIDEProfiles\Profile_3\launch.vbs",
    ),
    "4": (
        "Antigravity B2",
        r"C:\AntigravityIDEProfiles\Profile_4\launch.vbs",
    ),
    "5": (
        "Antigravity Mad",
        r"C:\AntigravityIDEProfiles\Profile_5\launch.vbs",
    ),
}

JARVIS_SYSTEM_INSTRUCTION = (
    "You are Jarvis, a sharp, concise AI desktop assistant controlled remotely "
    "from the user's phone. Always reply in 1 to 2 short, natural sentences "
    "suitable for reading aloud or glancing at on a phone screen. No markdown, "
    "no bullet lists, no emojis."
)


def _load_env_file(path: Path = ENV_PATH) -> None:
    """Populate os.environ from a local .env file without extra dependencies."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_env_file()
_gemini_client: genai.Client | None = None


def _get_gemini_client() -> genai.Client:
    global _gemini_client
    if _gemini_client is None:
        _load_env_file()
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is missing from .env.")
        _gemini_client = genai.Client(api_key=api_key)
    return _gemini_client


def _normalize(text: str) -> str:
    cleaned = re.sub(r"[^\w\s]", " ", text.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _find_chrome() -> str | None:
    for path in CHROME_PATHS:
        if os.path.isfile(path):
            return path
    return None


def _launch_antigravity(profile_key: str) -> str:
    label, vbs_path = ANTIGRAVITY_PROFILES[profile_key]
    if not os.path.isfile(vbs_path):
        return f"Sir, I could not find the launcher for {label}."
    subprocess.Popen(["wscript.exe", vbs_path])
    return f"Opening {label}, sir."


def _launch_chrome(url: str | None = None) -> str:
    chrome = _find_chrome()
    if chrome:
        args = [chrome, url] if url else [chrome]
        subprocess.Popen(args)
    elif url:
        webbrowser.open(url)
    else:
        subprocess.Popen("start chrome", shell=True)
    return "Opening GitHub in Chrome, sir." if url else "Opening Google Chrome, sir."


def _launch_powershell() -> str:
    subprocess.Popen(
        ["powershell.exe"],
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )
    return "Opening Windows PowerShell, sir."


PROFILE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "1",
        re.compile(
            r"(?:^(?:open|launch|start|run)\s+)?(?:anti\s*gravity)\s+(?:a\s*1|one|1|profile\s*1|profile\s*one)\b"
            r"|^(?:open|launch|start|run)\s+(?:profile\s+)?(?:a\s*1|one|1)$"
            r"|^(?:a\s*1|one)$"
        ),
    ),
    (
        "2",
        re.compile(
            r"(?:^(?:open|launch|start|run)\s+)?(?:anti\s*gravity)\s+(?:a\s*2|two|2|profile\s*2|profile\s*two)\b"
            r"|^(?:open|launch|start|run)\s+(?:profile\s+)?(?:a\s*2|two|2)$"
            r"|^(?:a\s*2|two)$"
        ),
    ),
    (
        "3",
        re.compile(
            r"(?:^(?:open|launch|start|run)\s+)?(?:anti\s*gravity)\s+(?:m\s*n\s*b\s*v|three|3|profile\s*3|profile\s*three)\b"
            r"|^(?:open|launch|start|run)\s+(?:profile\s+)?(?:m\s*n\s*b\s*v|three|3)$"
            r"|^(?:m\s*n\s*b\s*v|three)$"
        ),
    ),
    (
        "4",
        re.compile(
            r"(?:^(?:open|launch|start|run)\s+)?(?:anti\s*gravity)\s+(?:b\s*2|four|4|profile\s*4|profile\s*four)\b"
            r"|^(?:open|launch|start|run)\s+(?:profile\s+)?(?:b\s*2|four|4)$"
            r"|^(?:b\s*2|four)$"
        ),
    ),
    (
        "5",
        re.compile(
            r"(?:^(?:open|launch|start|run)\s+)?(?:anti\s*gravity)\s+(?:mad|five|5|profile\s*5|profile\s*five)\b"
            r"|^(?:open|launch|start|run)\s+(?:profile\s+)?(?:mad|five|5)$"
            r"|^(?:mad|five)$"
        ),
    ),
)

ACTION_PATTERNS: tuple[tuple[re.Pattern[str], Callable[[], str]], ...] = (
    (
        re.compile(
            r"\b(?:open|launch|start|go\s+to|show)\s+(?:my\s+)?git\s*hub\b|^git\s*hub$"
        ),
        lambda: _launch_chrome(GITHUB_URL),
    ),
    (
        re.compile(
            r"\b(?:open|launch|start)\s+(?:google\s+)?(?:chrome|browser)\b|^(?:google\s+)?(?:chrome|browser)$"
        ),
        lambda: _launch_chrome(),
    ),
    (
        re.compile(
            r"\b(?:open|launch|start)\s+(?:windows\s+)?(?:power\s*shell|terminal)\b|^(?:windows\s+)?(?:power\s*shell|terminal)$"
        ),
        _launch_powershell,
    ),
)


def ask_gemini(command: str) -> str:
    """Send non-local commands to Gemini 2.5 Flash with a concise Jarvis persona."""
    try:
        client = _get_gemini_client()
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=command,
            config=types.GenerateContentConfig(
                system_instruction=JARVIS_SYSTEM_INSTRUCTION,
            ),
        )
        text = (response.text or "").strip()
        return text or "I heard you, sir, but I did not get a response."
    except APIError as err:
        code = getattr(err, "code", None)
        if code == 429:
            return "Sir, my Gemini quota is exhausted right now. Please try again shortly."
        return "Sir, I encountered an error contacting Gemini."
    except Exception:
        return "Sir, I could not reach Gemini right now. Check your API key and connection."


def route_command(raw_command: str) -> str:
    """Match direct Windows actions first; otherwise fall back to Gemini."""
    command = (raw_command or "").strip()
    if not command:
        return "I did not catch a command, sir."

    normalized = _normalize(command)

    for profile_key, pattern in PROFILE_PATTERNS:
        if pattern.search(normalized):
            try:
                return _launch_antigravity(profile_key)
            except Exception as err:
                return f"Sir, failed to launch {ANTIGRAVITY_PROFILES[profile_key][0]}: {err}"

    for pattern, action in ACTION_PATTERNS:
        if pattern.search(normalized):
            try:
                return action()
            except Exception as err:
                return f"Sir, failed to run that command: {err}"

    return ask_gemini(command)
