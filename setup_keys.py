"""Interactive local credential setup. No secrets in command arguments or logs."""
import os
import re
import sys
import tempfile
from getpass import getpass
from pathlib import Path

from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parent


def configure(path, prompt=getpass):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Use a regular .env file in the project folder.")
    existing = dotenv_values(path, interpolate=False)
    values = {}
    for name in ("GEMINI_API_KEY", "TAVILY_API_KEY"):
        old = existing.get(name)
        hint = ", Return keeps saved key" if old else ""
        value = prompt(f"{name} (hidden{hint}): ").strip() or old
        if not value or not re.fullmatch(r"[A-Za-z0-9_.-]+", value):
            raise ValueError(f"Enter only the {name} value. Existing settings were left unchanged.")
        values[name] = value
    if values["GEMINI_API_KEY"] == values["TAVILY_API_KEY"]:
        raise ValueError("Gemini and Tavily require different keys.")
    values["ENABLE_WEB"] = "true"
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".env.") as tmp:
        staged = Path(tmp) / ".env"
        staged.write_bytes(path.read_bytes() if path.exists() else b"")
        for name, value in values.items():
            set_key(str(staged), name, value, quote_mode="never")
        if any(dotenv_values(staged, interpolate=False).get(k) != v for k,v in values.items()):
            raise ValueError("Cannot verify .env settings. Original file kept.")
        staged.chmod(0o600)
        os.replace(staged, path)


if __name__ == "__main__":
    if not sys.stdin.isatty():
        raise SystemExit("Run this command in an interactive Terminal.")
    try:
        configure(ROOT / ".env")
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Setup cancelled.") from None
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    print("Saved local .env with owner-only access. Keys are stored as plain text.")
