"""
WOS Tracker Reddit Bot — u/WOSTrackerBot
Monitors WOS subreddits and replies when summoned with a state number.
"""

import os
import json
import re
import logging
import time
from datetime import datetime
from pathlib import Path

import praw
from dotenv import load_dotenv

from calculator import get_state_info, StateInfoError
from config import load_config

# ─── Logging ─────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ─── Paths ────────────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).parent
REPLIED_PATH = BASE_DIR / "replied.json"

# ─── Dedup store ─────────────────────────────────────────────────────────────

def load_replied() -> dict:
    if REPLIED_PATH.exists():
        try:
            raw = json.loads(REPLIED_PATH.read_text())
            return {
                "comments": set(raw.get("comments", [])),
                "posts": raw.get("posts", {}),
            }
        except Exception as e:
            log.warning(f"Could not load replied.json ({e}), starting fresh.")
    return {"comments": set(), "posts": {}}


def save_replied(replied: dict) -> None:
    REPLIED_PATH.write_text(json.dumps({
        "comments": list(replied["comments"]),
        "posts": replied["posts"],
    }, indent=2))


# ─── Trigger parsing ──────────────────────────────────────────────────────────

MENTION_RE = re.compile(r"u/WOSTrackerBot\b", re.IGNORECASE)
STATE_RE = re.compile(r"\b(\d{1,5})\b")


def parse_trigger(body: str) -> int | None:
    if not MENTION_RE.search(body):
        return None
    match = STATE_RE.search(body)
    return int(match.group(1)) if match else None


# ─── Reply formatting ─────────────────────────────────────────────────────────

USAGE_REPLY = """\
Hey! I couldn't find a state number in your message.

**Usage:** `u/WOSTrackerBot [state number]`
**Example:** `u/WOSTrackerBot 4269`

---
*I'm a bot. Summon me with* `u/WOSTrackerBot [state number]`
"""

RANGE_REPLY = """\
Hey! **{state}** doesn't look like a valid state number (must be between 1 and 9999).

---
*I'm a bot. Summon me with* `u/WOSTrackerBot [state number]`
"""

ERROR_REPLY = """\
Hey! Something went wrong looking up **State {state}**. Try the full tool directly:

[→ WOS Tracker — State {state}](https://wostracker.com/timeline?state={state})

---
*I'm a bot. Summon me with* `u/WOSTrackerBot [state number]`
"""

FALLBACK_NOTE = "\n\n> ⚠️ *Live data unavailable — bracket estimated from open date only. Hero/pet generation data not shown.*"


def _format_gen(gen: int | None, label: str) -> str:
    """Returns a formatted generation line, or empty string if data unavailable."""
    if gen is None or gen == 0:
        return ""
    return f"\n⚔️ Current {label}: **Gen {gen}**"


def _format_next_unlock(next_unlock: dict | None) -> str:
    if not next_unlock:
        return "**Next milestone:** All known milestones unlocked."
    days_away = next_unlock.get("days_away", 0)
    title = next_unlock.get("title", "Unknown")
    day_number = next_unlock.get("day_number", "?")
    return f"**Next unlock:** {title} at Day {day_number} (~{days_away} days away)"


def format_reply(state: int, info: dict) -> str:
    open_date = info["state_open_date"]
    if hasattr(open_date, "strftime"):
        open_date_str = open_date.strftime("%B %d, %Y")
    else:
        open_date_str = str(open_date)

    age_days = info["state_age_days"]
    bracket_label = info["current_bracket"]["label"]

    hero_line = _format_gen(info.get("current_hero_generation"), "Hero Generation")
    pet_line = _format_gen(info.get("current_pet_generation"), "Pet Generation")
    next_line = _format_next_unlock(info.get("next_unlock"))

    is_fallback = info.get("source") == "anchors"
    fallback_note = FALLBACK_NOTE if is_fallback else ""

    return (
        f"**State [{state}] — WOS Tracker**\n\n"
        f"📅 Estimated open date: **{open_date_str}**\n"
        f"📆 State age: **~{age_days} days**\n"
        f"🔥 Current bracket: **{bracket_label}**"
        f"{hero_line}"
        f"{pet_line}\n\n"
        f"{next_line}\n\n"
        f"[→ Full details for State {state}](https://wostracker.com/timeline?state={state})"
        f"{fallback_note}\n\n"
        f"---\n"
        f"*I'm a bot. Summon me with* `u/WOSTrackerBot [state number]`"
    )


# ─── Reply logic ──────────────────────────────────────────────────────────────

def _record_reply(replied: dict, comment_id: str, post_id: str) -> None:
    replied["comments"].add(comment_id)
    replied["posts"][post_id] = replied["posts"].get(post_id, 0) + 1
    save_replied(replied)


def process_comment(comment, replied: dict, cfg: dict) -> bool:
    comment_id = comment.id
    post_id = comment.submission.id

    if comment_id in replied["comments"]:
        return False

    post_reply_limit = cfg["limits"]["max_replies_per_post"]
    post_count = replied["posts"].get(post_id, 0)
    if post_reply_limit > 0 and post_count >= post_reply_limit:
        log.info(f"Skipping {comment_id} — post {post_id} hit reply cap ({post_reply_limit})")
        return False

    body = comment.body
    state = parse_trigger(body)

    # Mentioned but no state number
    if MENTION_RE.search(body) and state is None:
        try:
            comment.reply(USAGE_REPLY)
            _record_reply(replied, comment_id, post_id)
            log.info(f"[USAGE HINT] comment={comment_id} sub=r/{comment.subreddit.display_name}")
            return True
        except Exception as e:
            log.error(f"Failed to post usage hint on {comment_id}: {e}")
            return False

    if state is None:
        return False

    if state < 1 or state > 9999:
        try:
            comment.reply(RANGE_REPLY.format(state=state))
            _record_reply(replied, comment_id, post_id)
            log.info(f"[RANGE ERROR] state={state} comment={comment_id}")
            return True
        except Exception as e:
            log.error(f"Failed to post range error on {comment_id}: {e}")
            return False

    try:
        info = get_state_info(state)
    except StateInfoError as e:
        log.error(f"StateInfoError for state {state}: {e}")
        try:
            comment.reply(ERROR_REPLY.format(state=state))
            _record_reply(replied, comment_id, post_id)
        except Exception as post_err:
            log.error(f"Failed to post error reply: {post_err}")
        return False
    except Exception as e:
        log.error(f"Unexpected error for state {state}: {e}")
        try:
            comment.reply(ERROR_REPLY.format(state=state))
            _record_reply(replied, comment_id, post_id)
        except Exception as post_err:
            log.error(f"Failed to post error reply: {post_err}")
        return False

    reply_text = format_reply(state, info)
    try:
        comment.reply(reply_text)
        _record_reply(replied, comment_id, post_id)
        log.info(
            f"[REPLY] comment={comment_id} post={post_id} "
            f"sub=r/{comment.subreddit.display_name} state={state} "
            f"age={info['state_age_days']}d bracket={info['current_bracket']['label']} "
            f"source={info.get('source','?')}"
        )
        return True
    except Exception as e:
        log.error(f"Failed to post reply on {comment_id}: {e}")
        return False


# ─── Main loop ────────────────────────────────────────────────────────────────

def main():
    load_dotenv()
    cfg = load_config()

    subreddits = cfg.get("subreddits", [])
    if not subreddits:
        log.error("No subreddits configured. Add SUBREDDIT_LIST to .env and try again.")
        return

    subreddit_str = "+".join(subreddits)
    log.info(f"Starting WOS Tracker Bot — monitoring: r/{subreddit_str}")

    reddit = praw.Reddit(
        client_id=os.environ["REDDIT_CLIENT_ID"],
        client_secret=os.environ["REDDIT_CLIENT_SECRET"],
        username=os.environ["REDDIT_USERNAME"],
        password=os.environ["REDDIT_PASSWORD"],
        user_agent=os.environ["REDDIT_USER_AGENT"],
    )

    replied = load_replied()
    sub = reddit.subreddit(subreddit_str)

    while True:
        try:
            for comment in sub.stream.comments(skip_existing=True):
                process_comment(comment, replied, cfg)
        except KeyboardInterrupt:
            log.info("Shutting down.")
            break
        except Exception as e:
            log.error(f"Stream error: {e} — reconnecting in 30s")
            time.sleep(30)


if __name__ == "__main__":
    main()
