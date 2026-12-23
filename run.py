"""Local-only interactive launcher. Secrets stay in this process."""
from getpass import getpass
import os
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

if __name__ == "__main__":
    load_dotenv(Path(__file__).with_name(".env"), interpolate=False)
    if not os.getenv("GEMINI_API_KEY", "").strip():
        os.environ["GEMINI_API_KEY"] = getpass("Gemini key (hidden, Return for offline greetings): ").strip()
    print("Open the chatbot at http://127.0.0.1:8000")
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, proxy_headers=False)
