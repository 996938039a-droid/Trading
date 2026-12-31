"""Loads the trading rules. Rules live in config/*.yaml, never in code."""

import hashlib
from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
FILES = ("rules", "costs", "universe", "data", "collect", "search_terms", "backtest", "experiments", "paper", "simulator", "intraday", "strategies")


def load(directory: Path = CONFIG_DIR) -> dict:
    """Return the three config files plus a version stamp for the audit log."""
    config, digest = {}, hashlib.sha256()
    for name in FILES:
        raw = (directory / f"{name}.yaml").read_bytes().replace(b"\r\n", b"\n")
        digest.update(raw)
        config[name] = yaml.safe_load(raw)
    config["version"] = digest.hexdigest()[:12]
    return config
