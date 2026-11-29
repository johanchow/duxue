"""Local API entrypoint — equivalent to an npm start script.

Usage:
    python main.py
    ENV_FILE=.env.prod python main.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def main() -> None:
    if sys.prefix == sys.base_prefix:
        interpreter = Path(__file__).resolve().parent / ".venv" / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python"
        )
        if interpreter.is_file():
            os.execv(str(interpreter), [str(interpreter), *sys.argv])

    import uvicorn

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    reload = os.getenv("UVICORN_RELOAD", "true").lower() in {"1", "true", "yes"}
    uvicorn.run("app.bootstrap.app:app", host=host, port=port, reload=reload)


if __name__ == "__main__":
    main()
