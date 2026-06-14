"""
config.py — Runtime configuration for WOS Tracker Reddit Bot

All tunables live in .env so they can be changed without touching code.
"""

import os
import logging
from dotenv import load_dotenv

log = logging.getLogger(__name__)


# ─── Defaults ────────────────────────────────────────────────────────────────

DEFAULTS = {
    "limits": {
        # Max number of bot replies per Reddit post (submission).
        # Set to 0 to disable the per-post cap entirely.
        "max_replies_per_post": 1,

        # Max number of replies per unique commenter per post.
        # Set to 0 to disable.
        "max_replies_per_user_per_post": 1,
    }
}


def load_config() -> dict:
    """
    Loads runtime config from environment variables.

    Subreddits: SUBREDDIT_LIST is a comma-separated list of subreddit names
    (no r/ prefix). Lines starting with # in the env file are ignored by
    dotenv, so comment out subreddits by prefixing with #.

    Example .env entries:
        SUBREDDIT_LIST=WhiteoutSurvivalGame,WhiteoutSurvival
        MAX_REPLIES_PER_POST=1
        MAX_REPLIES_PER_USER_PER_POST=1
    """
    load_dotenv()

    # ── Subreddits ────────────────────────────────────────────────────────────
    raw_list = os.environ.get("SUBREDDIT_LIST", "").strip()
    subreddits = [s.strip() for s in raw_list.split(",") if s.strip()] if raw_list else []

    if not subreddits:
        log.warning(
            "SUBREDDIT_LIST is empty or not set. "
            "Add subreddit names (comma-separated, no r/ prefix) to .env."
        )

    # ── Limits ────────────────────────────────────────────────────────────────
    def _int_env(key: str, default: int) -> int:
        val = os.environ.get(key, "").strip()
        if val == "":
            return default
        try:
            return int(val)
        except ValueError:
            log.warning(f"Config: {key}={val!r} is not an integer — using default {default}")
            return default

    limits = {
        "max_replies_per_post": _int_env("MAX_REPLIES_PER_POST", DEFAULTS["limits"]["max_replies_per_post"]),
        "max_replies_per_user_per_post": _int_env("MAX_REPLIES_PER_USER_PER_POST", DEFAULTS["limits"]["max_replies_per_user_per_post"]),
    }

    cfg = {
        "subreddits": subreddits,
        "limits": limits,
    }

    log.info(f"Config loaded — subreddits={subreddits} limits={limits}")
    return cfg
