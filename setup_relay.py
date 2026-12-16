"""Single setup command, run inside the repository."""
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    if sys.version_info < (3, 11):
        raise SystemExit("Use Python 3.11 or newer")
    root = Path(__file__).resolve().parent
    subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"], cwd=root, check=True)
    subprocess.run([sys.executable, "ingest.py"], cwd=root, check=True)
