"""
calculator.py — State age interpolation for WOS Tracker Bot

Data source priority:
  1. WOS Tracker public API (when WOSTRACKER_API_URL is set and endpoint exists)
  2. Local anchors.json interpolation (fallback / MVP default)

To enable live API once wostracker.com/api/public/state-age?state=N is built:
  - Set WOSTRACKER_API_URL=https://wostracker.com in .env
  - The `get_state_info` function will prefer the API automatically.
  - No other code changes needed.
"""

import json
import os
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

# ─── Paths ──────────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).parent
ANCHORS_PATH = BASE_DIR / "anchors.json"

# ─── Bracket definitions ─────────────────────────────────────────────────────
# Source of truth: must match WOS Tracker canonical bracket keys exactly.
# day_end is None for the final bracket (open-ended).

BRACKETS = [
    {"key": "furnace_30", "name": "Furnace 30",   "day_start": 0,   "day_end": 59},
    {"key": "fc1_3",      "name": "FC1–3",         "day_start": 60,  "day_end": 149},
    {"key": "fc4_5",      "name": "FC4–5",         "day_start": 150, "day_end": 219},
    {"key": "fc6_8",      "name": "FC6–8",         "day_start": 220, "day_end": 499},
    {"key": "fc9_10",     "name": "FC9–10",        "day_start": 500, "day_end": 679},
    {"key": "t12",        "name": "T12 / Endgame", "day_start": 680, "day_end": None},
]


class StateInfoError(Exception):
    """Raised when state info cannot be calculated."""
    pass


# ─── Bracket lookup ──────────────────────────────────────────────────────────

def get_bracket(age_days: int) -> tuple[dict, Optional[dict]]:
    """
    Returns (current_bracket, next_bracket).
    next_bracket is None if the state is in the final bracket.
    """
    for i, bracket in enumerate(BRACKETS):
        end = bracket["day_end"]
        if end is None or age_days <= end:
            next_b = BRACKETS[i + 1] if i + 1 < len(BRACKETS) else None
            return bracket, next_b
    # Fallback — should never reach here given open-ended final bracket
    return BRACKETS[-1], None


# ─── Anchor interpolation ────────────────────────────────────────────────────

def load_anchors() -> list[dict]:
    """Loads and validates anchors.json."""
    try:
        raw = json.loads(ANCHORS_PATH.read_text())
    except FileNotFoundError:
        raise StateInfoError(f"anchors.json not found at {ANCHORS_PATH}")
    except json.JSONDecodeError as e:
        raise StateInfoError(f"anchors.json is malformed: {e}")

    anchors = []
    for entry in raw:
        anchors.append({
            "state_number": int(entry["state_number"]),
            "open_date": datetime.strptime(entry["open_date"], "%Y-%m-%d").date(),
        })

    # Sort by state number ascending
    anchors.sort(key=lambda a: a["state_number"])
    return anchors


def interpolate_open_date(state: int, anchors: list[dict]) -> date:
    """
    Linearly interpolates (or extrapolates) the open date for a given state
    from the anchor list.
    """
    if not anchors:
        raise StateInfoError("anchors.json is empty — cannot calculate state age.")

    # Exact match
    for a in anchors:
        if a["state_number"] == state:
            return a["open_date"]

    # Find bracketing anchors
    below = [a for a in anchors if a["state_number"] < state]
    above = [a for a in anchors if a["state_number"] > state]

    if below and above:
        lo = below[-1]
        hi = above[0]
        # Linear interpolation
        state_range = hi["state_number"] - lo["state_number"]
        date_range = (hi["open_date"] - lo["open_date"]).days
        fraction = (state - lo["state_number"]) / state_range
        estimated_days = round(fraction * date_range)
        return lo["open_date"] + timedelta(days=estimated_days)

    elif below:
        # Extrapolate forward from last two anchors
        if len(below) >= 2:
            lo, hi = below[-2], below[-1]
        else:
            lo = hi = below[-1]
        if lo["state_number"] == hi["state_number"]:
            return hi["open_date"]
        states_per_day = (hi["state_number"] - lo["state_number"]) / max((hi["open_date"] - lo["open_date"]).days, 1)
        extra_states = state - hi["state_number"]
        extra_days = round(extra_states / states_per_day)
        return hi["open_date"] + timedelta(days=extra_days)

    else:
        # Extrapolate backward from first two anchors
        if len(above) >= 2:
            lo, hi = above[0], above[1]
        else:
            lo = hi = above[0]
        if lo["state_number"] == hi["state_number"]:
            return lo["open_date"]
        states_per_day = (hi["state_number"] - lo["state_number"]) / max((hi["open_date"] - lo["open_date"]).days, 1)
        missing_states = lo["state_number"] - state
        missing_days = round(missing_states / states_per_day)
        return lo["open_date"] - timedelta(days=missing_days)


def _calculate_from_anchors(state: int) -> dict:
    anchors = load_anchors()
    open_date = interpolate_open_date(state, anchors)
    today = date.today()
    age_days = (today - open_date).days

    current, next_b = get_bracket(age_days)

    days_to_next = None
    if next_b:
        days_to_next = next_b["day_start"] - age_days

    return {
        "state": state,
        "open_date": open_date,
        "age_days": age_days,
        "bracket_key": current["key"],
        "bracket_name": current["name"],
        "bracket_start": current["day_start"],
        "bracket_end": current["day_end"],
        "next_bracket_name": next_b["name"] if next_b else None,
        "next_bracket_start": next_b["day_start"] if next_b else None,
        "days_to_next": days_to_next,
        "source": "anchors",
    }


# ─── API stub ────────────────────────────────────────────────────────────────

def _fetch_from_api(state: int, api_url: str) -> Optional[dict]:
    """
    Calls GET {api_url}/api/public/state-age?state={state}
    Returns a normalized info dict on success, None on any failure.

    Expected API response shape:
    {
      "state": 4269,
      "open_date": "2025-10-15",      // ISO date string
      "age_days": 241,
      "bracket_key": "fc6_8",
      "bracket_name": "FC6–8",
      "bracket_start": 220,
      "bracket_end": 499,
      "next_bracket_name": "FC9–10",
      "next_bracket_start": 500,
      "days_to_next": 259
    }
    """
    try:
        import urllib.request
        import urllib.error

        url = f"{api_url.rstrip('/')}/api/public/state-age?state={state}"
        req = urllib.request.Request(url, headers={"User-Agent": "WOSTrackerBot/1.0"})

        with urllib.request.urlopen(req, timeout=5) as resp:
            if resp.status != 200:
                log.warning(f"API returned HTTP {resp.status} for state {state}")
                return None
            data = json.loads(resp.read().decode())

        # Normalize open_date to a date object
        data["open_date"] = datetime.strptime(data["open_date"], "%Y-%m-%d").date()
        data["source"] = "api"
        return data

    except Exception as e:
        log.warning(f"API call failed for state {state}: {e} — falling back to anchors")
        return None


# ─── Public interface ─────────────────────────────────────────────────────────

def get_state_info(state: int) -> dict:
    """
    Returns a state info dict for use by the bot reply formatter.
    Tries WOS Tracker API first if WOSTRACKER_API_URL is set; falls back to local anchors.

    Raises StateInfoError on unrecoverable failure.
    """
    api_url = os.environ.get("WOSTRACKER_API_URL", "").strip()

    if api_url:
        result = _fetch_from_api(state, api_url)
        if result:
            log.debug(f"State {state} resolved via API")
            return result
        log.info(f"State {state} — API unavailable, using local anchors")

    return _calculate_from_anchors(state)
