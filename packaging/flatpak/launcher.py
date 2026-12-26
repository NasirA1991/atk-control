"""Entry point used inside the Flatpak sandbox."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from atk_control.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
