"""Act Like Money - autonomous pain-to-solution content engine."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
PROMPTS = ROOT / "prompts"
SCHEMA_PATH = ROOT / "schema" / "content_payload.schema.json"
STATE = ROOT / "state"


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def settings():
    return load_json(CONFIG / "settings.json")
