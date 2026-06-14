"""
WOS Tracker Reddit Bot — u/WOSTracker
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

# ─── Logging ────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ─── Paths ──────────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).parent
REPLIED_PATH = BASE_DIR / "replied.json"

# ─── Dedup store ────────────────────────────────────────────────────────────

def load_replied() -> dict:
    """
    Returns { "comments": set(...), "posts": set(...) }
    Loads from replied.json; creates an empty store if missing.
    """
    if REPLIED_PATH.exists():
        try:
            raw = json.loads(REPLIED_PATH.read_text())
            return {
                "comments": set(raw.get("comments", [])),
                "posts": set(raw.get("posts", [])),
            }
        except Exception as e:
            log.warning(f"Could not load replied.json ({e}), starting fresh.")
    return {"comments": set(), "posts": set()}


def save_replied(replied: dict) -> None:
    REPLIED_PATH.write_text(json.dumps({
        "comments": list(replied["comments"]),
        "posts": list(replied["posts"]),
    }, indent=2))


# ─── Trigger parsing ─────────────────────────────────────────────────────────

# Matches u/WOSTracker (case-insensitive) anywhere in the comment body
MENTION_RE = re.compile(r"u/WOSTracker\b", re.IGNORECASE)
# First 1–5 digit integer found anywhere in the comment
STATE_RE = re.compile(r"\b(\d{1,5})\b")

def parse_trigger(body: str) -> int | None:
    """
    Returns the state number if the comment is a valid summon, else None.
    """
    if not MENTION_RE.search(body):
        return None
    match = STATE_RE.search(body)
    if not match:
        return None
    return int(match.group(1))


# ─── Reply formatting ────────────────────────────────────────────────────────

USAGE_REPLY = """\
Hey! I couldn't find a state number in your message.

**Usage:** `u/WOSTracker [state number]`
**Example:** `u/WOSTracker 4269`

---
*I'm a bot. Summon me with* `u/WOSTracker [state number]`
"""

ERROR_REPLY = """\
Hey! Something went wrong calculating the state age for **State {state}**.

You can look it up directly here: [WOS Tracker — State {state}](https://wostracker.com/timeline?state={state})

---
*I'm a bot. Summon me with* `u/WOSTracker [state number]`
"""

RANGE_REPLY = """\
Hey! **{state}** doesn't look like a valid state number (must be between 1 and 9999).

---
*I'm a bot. Summon me with* `u/WOSTracker [state number]`
"""

def format_reply(state: int, info: dict) -> str:
    """
    Builds the full reply string from state info dict returned by calculator.
    info keys: open_date, age_days, bracket_name, bracket_start, bracket_end,
               next_bracket_name, next_bracket_start, days_to_next
    """
    open_date_str = info["open_date"].strftime("%B %d, %Y")

    if info["next_bracket_name"]:
        next_line = (
            f"**Next milestone:** {info['next_bracket_name']} unlocks at "
            f"Day {info['next_bracket_start']} "
            f"(~{info['days_to_next']} days away)"
        )
    else:
        next_line = "**Next milestone:** This is the final bracket — full endgame."

    bracket_range = (
        f"Day {info['bracket_start']}–{info['bracket_end']}"
        if info["bracket_end"] is not None
        else f"Day {info['bracket_start']}+"
    )

    return f"""\
**State [{state}] — WOS Tracker**

📅 Estimated open date: **{open_date_str}**
📆 State age: **~{info['age_days']} days**
🔥 Current bracket: **{info['bracket_name']}** ({bracket_range})

{next_line}

[→ Full timeline for State {state}](https://wostracker.com/timeline?state={state})

---
*I'm a bot. Summon me with* `u/WOSTracker [state number]`"""


# ─── Main loop ───────────────────────────────────────────────────────────────

def build_reddit(cfg: dict) -> praw.Reddit:
    return praw.Reddit(
        client_id=os.environ["REDDIT_CLIENT_ID"],
        client_secret=os.environ["REDDIT_CLIENT_SECRET"],
        username=os.environ["REDDIT_USERNAME"],
        password=os.environ["REDDIT_PASSWORD"],
        user_agent=os.environ["REDDIT_USER_AGENT"],
    )


def process_comment(
    comment,
    replied: dict,
    cfg: dict,
) -> bool:
    """
    Evaluates a single comment. Replies if appropriate.
    Returns True if a reply was posted.
    """
    comment_id = comment.id
    post_id = comment.submission.id

    # Skip if we've already replied to this exact comment
    if comment_id in replied["comments"]:
        return False

    # Skip if we've already hit the per-post reply cap
    post_reply_limit = cfg["limits"]["max_replies_per_post"]
    post_key = f"{post_id}"
    post_count = replied["posts"].get(post_key, 0) if isinstance(replied["posts"], dict) else (1 if post_id in replied["posts"] else 0)

    if isinstance(replied["posts"], set):
        # Legacy format: plain set of post IDs → treat as "1 reply already"
        if post_id in replied["posts"] and post_reply_limit <= 1:
            log.info(f"Skipping comment {comment_id} — already replied in post {post_id}")
            return False
    else:
        if post_count >= post_reply_limit:
            log.info(f"Skipping comment {comment_id} — post {post_id} hit reply cap ({post_reply_limit})")
            return False

    body = comment.body
    state = parse_trigger(body)

    # Mentioned but no state number found → post usage hint
    if MENTION_RE.search(body) and state is None:
        try:
            comment.reply(USAGE_REPLY)
            _record_reply(replied, comment_id, post_id, cfg)
            log.info(f"[USAGE HINT] comment={comment_id} post={post_id} sub=r/{comment.subreddit.display_name}")
            return True
        except Exception as e:
            log.error(f"Failed to post usage hint on {comment_id}: {e}")
            return False

    if state is None:
        return False

    # Validate range
    if state < 1 or state > 9999:
        try:
            comment.reply(RANGE_REPLY.format(state=state))
            _record_reply(replied, comment_id, post_id, cfg)
            log.info(f"[RANGE ERROR] state={state} comment={comment_id}")
            return True
        except Exception as e:
            log.error(f"Failed to post range error on {comment_id}: {e}")
            return False

    # Calculate state info
    try:
        info = get_state_info(state)
    except StateInfoError as e:
        log.error(f"StateInfoError for state {state}: {e}")
        try:
            comment.reply(ERROR_REPLY.format(state=state))
            _record_reply(replied, comment_id, post_id, cfg)
        except Exception as post_err:
            log.error(f"Failed to post error reply on {comment_id}: {post_err}")
        return False
    except Exception as e:
        log.error(f"Unexpected error calculating state {state}: {e}")
        try:
            comment.reply(ERROR_REPLY.format(state=state))
            _record_reply(replied, comment_id, post_id, cfg)
        except Exception as post_err:
            log.error(f"Failed to post error reply on {comment_id}: {post_err}")
        return False

    # Post the reply
    reply_text = format_reply(state, info)
    try:
        comment.reply(reply_text)
        _record_reply(replied, comment_id, post_id, cfg)
        log.info(
            f"[REPLY] comment={comment_id} post={post_id} "
            f"sub=r/{comment.subreddit.display_name} state={state} "
            f"age={info['age_days']}d bracket={info['bracket_name']}"
        )
        return True
    except Exception as e:
        log.error(f"Failed to post reply on {comment_id}: {e}")
        return False


def _record_reply(replied: dict, comment_id: str, post_id: str, cfg: dict) -> None:
    """Records a reply in the dedup store and persists to disk."""
    replied["comments"].add(comment_id)

    # Upgrade posts store to dict-of-counts if it's still a legacy set
    if isinstance(replied["posts"], set):
        counts = {pid: 1 for pid in replied["posts"]}
        replied["posts"] = counts

    replied["posts"][post_id] = replied["posts"].get(post_id, 0) + 1
    save_replied(replied)


def main():
    load_dotenv()
    cfg = load_config()

    subreddits = cfg.get("subreddits", [])
    if not subreddits:
        log.error("No subreddits configured. Add SUBREDDIT_LIST to .env and try again.")
        return

    subreddit_str = "+".join(subreddits)
    log.info(f"Starting WOS Tracker Bot — monitoring: r/{subreddit_str}")

    reddit = build_reddit(cfg)
    replied = load_replied()

    # Upgrade legacy replied format on first load
    if isinstance(replied["posts"], set):
        replied["posts"] = {pid: 1 for pid in replied["posts"]}
        save_replied(replied)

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
