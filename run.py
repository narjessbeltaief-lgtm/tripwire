"""Start Tripwire:  python run.py   ->   opens http://127.0.0.1:8000

If the dependencies were installed in the project venv, re-launch there so
`python run.py` works even when the venv is not activated.
"""
import os, sys, threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_PY = ROOT / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

# System Python -> restart with the venv Python (once only).
if sys.prefix == sys.base_prefix and VENV_PY.exists():
    os.execv(str(VENV_PY), [str(VENV_PY), str(ROOT / "run.py"), *sys.argv[1:]])

import uvicorn


def webbrowser_open(port):
    try:
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{port}")
    except Exception:
        pass


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    threading.Timer(1.5, lambda: webbrowser_open(port)).start()
    uvicorn.run("app.main:app", host="127.0.0.1", port=port)
