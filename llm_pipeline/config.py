"""Load settings: configs/default.yaml, then an optional system file on top."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_config(*extra_files: str, **overrides) -> dict:
    """Read default.yaml, then each extra YAML file, then keyword overrides."""
    cfg = yaml.safe_load((ROOT / "configs" / "default.yaml").read_text())
    for name in extra_files:
        if name:
            cfg.update(yaml.safe_load(Path(name).read_text()) or {})
    cfg.update({k: v for k, v in overrides.items() if v is not None})
    return cfg


def config_hash(cfg: dict) -> str:
    """Short fingerprint of the settings, stored with every result."""
    text = json.dumps(cfg, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def resolve(path: str) -> Path:
    """Paths in the config are relative to the project root."""
    p = Path(path)
    return p if p.is_absolute() else ROOT / p
