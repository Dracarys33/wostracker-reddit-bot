"""
calculator.py — State info fetcher for WOS Tracker Bot

Data source priority:
  1. WOS Tracker API (primary) — GET /api/public/state-info?state=N
  2. Local anchor interpolation (fallback) — anchors.json

The API is the single source of truth for all computed values (bracket,
hero gen, pet gen, next unlock). The fallback provides basic state age
and bracket only — hero/pet gen and next unlock are unavailable offline.
"""

import json
import os
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

# ─── Paths ───────────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).parent
ANCHORS_PATH = BASE_DIR / "anchors.json"

# ─── Bracket definitions (fallback only) ─────────────────────────────────────
# Used only when the API is unavailable. Bracket labels must match
# WOS Tracker canonical labels exactly.

BRACKETS = [
    {"key": "furnace_30", "label": "Furnace 30",      "day_start": 0,   "day_end": 59},
    {"key": "fc1_3",      "label": "Fire Crystal 1–3", "day_start": 60,  "day_end": 149},
    {"key": "fc4_5",      "label": "Fire Crystal 4–5", "day_start": 150, "day_end": 219},
    {"key": "fc6_8",      "label": "Fire Crystal 6–8", "day_start": 220, "day_end": 499},
    {"key": "fc9_10",     "label": "Fire Crystal 9–10","day_start": 500, "day_end": 679},
    {"key": "t12",        "label": "T12 / Endgame",    "day_start": 680, "day_end": None},
]


class StateInfoError(Exception):
    """Raised when state info cannot be determined by any method."""
    pass


# ─── Primary: WOS Tracker API ─────────────────────────────────────────────────

def _fetch_from_api(state: int) -> Optional[dict]:
    """
    Calls GET https://wostracker.com/api/public/state-info?state={state}
    with the GAME_DATA_API_KEY header.

    Returns a normalized info dict on success, None on any failure.
    The API response is used as-is — all computation is server-side.

    Per API spec: Cache-Control: no-store — do not cache responses.
    """
    api_key = os.environ.get("GAME_DATA_API_KEY", "").strip()
    if not api_key:
        log.warning("GAME_DATA_API_KEY not set — cannot call WOS Tracker API")
        return None

    try:
        import urllib.request
        import urllib.error

        url = f"https://wostracker.com/api/public/state-info?state={state}"
        req = urllib.request.Request(
            url,
            headers={
                "X-API-Key": api_key,
                "User-Agent": "WOSTrackerBot/1.0",
            },
        )

        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = json.loads(resp.read().decode())

        # Normalize open_date string to a date object
        raw["state_open_date"] = datetime.strptime(
            raw["state_open_date"], "%Y-%m-%d"
        ).date()
        raw["source"] = "api"
        return raw

    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode()
        except Exception:
            pass
        log.warning(f"API HTTP {e.code} for state {state}: {body} — falling back to anchors")
        return None
    except Exception as e:
        log.warning(f"API call failed for state {state}: {e} — falling back to anchors")
        return None


# ─── Fallback: local anchor interpolation ────────────────────────────────────

def _load_anchors() -> list[dict]:
    try:
        raw = json.loads(ANCHORS_PATH.read_text())
    except FileNotFoundError:
        raise StateInfoError(f"anchors.json not found at {ANCHORS_PATH}")
    except json.JSONDecodeError as e:
        raise StateInfoError(f"anchors.json is malformed: {e}")

    anchors = [
        {
            "state_number": int(entry["state_number"]),
            "open_date": datetime.strptime(entry["open_date"], "%Y-%m-%d").date(),
        }
        for entry in raw
    ]
    anchors.sort(key=lambda a: a["state_number"])
    return anchors


def _interpolate_open_date(state: int, anchors: list[dict]) -> date:
    if not anchors:
        raise StateInfoError("anchors.json is empty.")

    for a in anchors:
        if a["state_number"] == state:
            return a["open_date"]

    below = [a for a in anchors if a["state_number"] < state]
    above = [a for a in anchors if a["state_number"] > state]

    if below and above:
        lo, hi = below[-1], above[0]
        fraction = (state - lo["state_number"]) / (hi["state_number"] - lo["state_number"])
        days = round(fraction * (hi["open_date"] - lo["open_date"]).days)
        return lo["open_date"] + timedelta(days=days)

    elif below:
        lo, hi = (below[-2], below[-1]) if len(below) >= 2 else (below[-1], below[-1])
        if lo["state_number"] == hi["state_number"]:
            return hi["open_date"]
        rate = (hi["state_number"] - lo["state_number"]) / max((hi["open_date"] - lo["open_date"]).days, 1)
        return hi["open_date"] + timedelta(days=round((state - hi["state_number"]) / rate))

    else:
        lo, hi = (above[0], above[1]) if len(above) >= 2 else (above[0], above[0])
        if lo["state_number"] == hi["state_number"]:
            return lo["open_date"]
        rate = (hi["state_number"] - lo["state_number"]) / max((hi["open_date"] - lo["open_date"]).days, 1)
        return lo["open_date"] - timedelta(days=round((lo["state_number"] - state) / rate))


def _get_bracket(age_days: int) -> tuple[dict, Optional[dict]]:
    for i, b in enumerate(BRACKETS):
        if b["day_end"] is None or age_days <= b["day_end"]:
            return b, BRACKETS[i + 1] if i + 1 < len(BRACKETS) else None
    return BRACKETS[-1], None


def _calculate_from_anchors(state: int) -> dict:
    """
    Fallback when API is unavailable. Returns a minimal info dict —
    hero gen, pet gen, and next_unlock are not available offline.
    """
    anchors = _load_anchors()
    open_date = _interpolate_open_date(state, anchors)
    age_days = (date.today() - open_date).days
    current, next_b = _get_bracket(age_days)

    return {
        "state_number": state,
        "state_open_date": open_date,
        "state_age_days": age_days,
        "current_bracket": {
            "key": current["key"],
            "label": current["label"],
        },
        # Not computable offline
        "current_hero_generation": None,
        "current_pet_generation": None,
        "next_unlock": {
            "type": "bracket",
            "title": next_b["label"],
            "day_number": next_b["day_start"],
            "days_away": next_b["day_start"] - age_days,
        } if next_b else None,
        "source": "anchors",
    }


# ─── Public interface ─────────────────────────────────────────────────────────

def get_state_info(state: int) -> dict:
    """
    Returns a state info dict for use by the bot reply formatter.

    Always tries the WOS Tracker API first (requires GAME_DATA_API_KEY).
    Falls back to local anchor interpolation if the API is unavailable.

    Raises StateInfoError if neither source can produce a result.
    """
    result = _fetch_from_api(state)
    if result:
        log.debug(f"State {state} resolved via API")
        return result

    log.info(f"State {state} — using anchor fallback")
    return _calculate_from_anchors(state)
