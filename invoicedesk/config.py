"""Paths, environment and policy loading."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
SAMPLES_DIR = ROOT / "samples"
RUNTIME_DIR = ROOT / "runtime"
CACHE_DIR = ROOT / "cache"

try:  # optional: load .env if python-dotenv is installed
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except Exception:  # pragma: no cover
    pass


def db_path() -> Path:
    RUNTIME_DIR.mkdir(exist_ok=True)
    return Path(os.environ.get("INVOICE_DESK_DB", RUNTIME_DIR / "invoice_desk.db"))


def env(name: str, default: str | None = None) -> str | None:
    """Read a setting from the environment, then from Streamlit secrets if running on Streamlit Cloud."""
    val = os.environ.get(name)
    if val:
        return val
    try:
        import streamlit as st  # local import: not needed for tests

        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:
        pass
    return default


def load_json(name: str) -> dict:
    return json.loads((CONFIG_DIR / name).read_text(encoding="utf-8"))


def base_policy() -> dict:
    return load_json("policy.json")


def routing() -> dict:
    return load_json("routing.json")


def merge_policy(base: dict, overrides: dict | None) -> dict:
    """Apply saved overrides (active profile, custom profile) on top of policy.json."""
    pol = copy.deepcopy(base)
    if overrides:
        if overrides.get("active_profile") in pol["profiles"]:
            pol["active_profile"] = overrides["active_profile"]
        if overrides.get("custom_profile"):
            pol["profiles"]["custom"] = overrides["custom_profile"]
        for key in ("high_value_approval_threshold",):
            if key in overrides:
                pol[key] = overrides[key]
    return pol


def active_profile(policy: dict) -> dict:
    return policy["profiles"][policy["active_profile"]]
