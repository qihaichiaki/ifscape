"""Source and dependency roots shared by the CLI, desktop tools and build scripts."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
LOCAL = ROOT / ".local"
TOOLS = LOCAL / "tools"
DEPENDENCIES = LOCAL / "dependencies"
