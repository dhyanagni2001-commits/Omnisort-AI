# User settings and application paths. Everything the app writes lives in one data folder.

import os
import sys
import threading

import yaml

APP_NAME = "OmniSort"

# Sensitive types that send a file to Sensitive/. Users can switch these off one by one.
SENSITIVE_ROUTING_TYPES = [
    "payment_card", "pin_or_password", "passport", "visa", "ssn", "aadhaar", "pan",
    "driving_licence", "national_id", "iban", "secret_key", "ai_flagged",
]

DEFAULTS = {
    "setup_complete": False,
    "paused": False,
    "watch_folders": [],
    "output_folder": "~/Downloads/OmniSort",
    "instructions": [],
    "sensitive_route_types": SENSITIVE_ROUTING_TYPES,
    "rename_unclear": True,
    "reminders": True,
    "answer_questions": True,
    "model": "auto",
    "ocr_max_pages": 10,
    "file_ready_timeout": 30,
    "tesseract_path": "",
}

_lock = threading.RLock()


def resource_path(*parts):
    """Path of a file shipped with the app, both from source and inside the frozen build."""
    base = getattr(sys, "_MEIPASS", None) or os.path.join(os.path.dirname(__file__), "../..")
    return os.path.abspath(os.path.join(base, *parts))


def data_dir():
    """Folder for settings, database, logs and models. Created on first use."""
    path = os.environ.get("OMNISORT_DATA_DIR")
    if not path:
        if sys.platform == "darwin":
            path = f"~/Library/Application Support/{APP_NAME}"
        else:
            path = os.path.join(os.environ.get("XDG_DATA_HOME", "~/.local/share"), "omnisort")
    path = os.path.abspath(os.path.expanduser(path))
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def settings_path():
    return os.path.join(data_dir(), "settings.yaml")


def convert_custom_rules(rules):
    """Turn keyword rules from version 1 into plain-language instructions for the model."""
    result = []
    for rule in rules or []:
        folder = str(rule.get("folder", "")).strip()
        words = ", ".join(str(k) for k in rule.get("keywords", []))
        if folder and words:
            result.append(f'Use the folder "{folder}" for files about: {words}.')
    return result


def _read_yaml(path):
    try:
        with open(path, encoding="utf-8") as f:
            value = yaml.safe_load(f)
        return value if isinstance(value, dict) else {}
    except FileNotFoundError:
        return {}
    except yaml.YAMLError:
        # Keep the damaged file for inspection and continue with defaults.
        os.replace(path, path + ".damaged")
        return {}


def load_settings():
    """Defaults, then the shipped file, then the user's file, then environment overrides."""
    with _lock:
        config = dict(DEFAULTS)
        for path in (resource_path("configs/settings.yaml"), settings_path()):
            values = _read_yaml(path)
            legacy = convert_custom_rules(values.pop("custom_rules", None))
            config.update({k: v for k, v in values.items() if k in DEFAULTS and v is not None})
            if legacy:
                config["instructions"] = list(config["instructions"]) + legacy
    if os.environ.get("OMNISORT_WATCH_FOLDER"):
        config["watch_folders"] = [os.environ["OMNISORT_WATCH_FOLDER"]]
        config["setup_complete"] = True
    if os.environ.get("OMNISORT_OUTPUT_FOLDER"):
        config["output_folder"] = os.environ["OMNISORT_OUTPUT_FOLDER"]
    if os.environ.get("OMNISORT_MODEL"):
        config["model"] = os.environ["OMNISORT_MODEL"]
    return config


def save_settings(changes):
    """Merge known keys into the user's file and replace it atomically."""
    with _lock:
        current = _read_yaml(settings_path())
        current["instructions"] = (current.get("instructions") or []) + convert_custom_rules(
            current.pop("custom_rules", None))
        current.update({k: v for k, v in changes.items() if k in DEFAULTS})
        temp = settings_path() + ".tmp"
        with open(temp, "w", encoding="utf-8") as f:
            yaml.safe_dump(current, f, sort_keys=False, allow_unicode=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, settings_path())
    return load_settings()
