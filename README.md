# WOS Tracker Bot (`u/WOSTrackerBot`)

A summon-style Reddit bot for the [Whiteout Survival](https://www.whiteoutsurvival.com/) gaming community. Replies with state age information when mentioned in a comment.

---

## What It Does

Players in WOS subreddits frequently ask when a specific game server ("state") opened and how old it is. This bot answers on demand.

**Summon it in any comment:**
```
u/WOSTrackerBot 4269
```

**The bot replies with:**
```
**State [4269] — WOS Tracker**

📅 Estimated open date: **October 30, 2025**
📆 State age: **~227 days**
🔥 Current bracket: **FC6–8** (Day 220–499)

**Next milestone:** FC9–10 unlocks at Day 500 (~273 days away)

→ Full timeline for State 4269 (https://wostracker.com/timeline?state=4269)

---
*I'm a bot. Summon me with* `u/WOSTrackerBot [state number]`
```

---

## Behavior & Safety

- **Never posts unsolicited.** Only replies when explicitly summoned via username mention.
- **One reply per comment.** Dedup log persists across restarts.
- **Configurable per-post reply cap.** Defaults to 1 reply per thread.
- **PRAW handles all rate limiting** automatically per Reddit API guidelines.
- **No Reddit user data is collected, stored, or transmitted.**
- **Bot identity disclosed** in every reply footer.

---

## Progression Brackets

State age determines a player's progression bracket in Whiteout Survival:

| Bracket | Day Range |
|---------|-----------|
| Furnace 30 | Day 0–59 |
| FC1–3 | Day 60–149 |
| FC4–5 | Day 150–219 |
| FC6–8 | Day 220–499 |
| FC9–10 | Day 500–679 |
| T12 / Endgame | Day 680+ |

---

## Technical Overview

- **Language:** Python 3
- **Reddit library:** [PRAW](https://praw.readthedocs.io/) (Python Reddit API Wrapper)
- **Runtime:** Long-running systemd service on a private VPS
- **State age calculation:** Linear interpolation between known anchor dates in `anchors.json`
- **Future:** Will call the [WOS Tracker](https://wostracker.com) public API once the endpoint is available, replacing local interpolation with live data

---

## File Structure

```
├── bot.py              # Main loop — PRAW stream, parse, reply
├── calculator.py       # State age interpolation + API stub
├── config.py           # Runtime config loaded from environment
├── anchors.json        # Known state open dates (owner-maintained)
├── requirements.txt    # Python dependencies
├── .env.example        # Environment variable template (no secrets)
├── .gitignore          # Excludes .env, venv/, replied.json, logs
└── wos-reddit-bot.service  # systemd unit file
```

---

## Environment Variables

All secrets are stored in a `.env` file on the VPS only — never committed to this repository.

| Variable | Description |
|----------|-------------|
| `REDDIT_CLIENT_ID` | Script app client ID from reddit.com/prefs/apps |
| `REDDIT_CLIENT_SECRET` | Script app client secret |
| `REDDIT_USERNAME` | Bot account username (`WOSTrackerBot`) |
| `REDDIT_PASSWORD` | Bot account password |
| `REDDIT_USER_AGENT` | User agent string identifying the bot and developer |
| `SUBREDDIT_LIST` | Comma-separated subreddits to monitor |
| `MAX_REPLIES_PER_POST` | Max bot replies per thread (default: 1) |
| `MAX_REPLIES_PER_USER_PER_POST` | Max replies to a single user per thread (default: 1) |
| `WOSTRACKER_API_URL` | Optional: wostracker.com API base URL (leave blank to use local anchors) |

See `.env.example` for the full template.

---

## Target Subreddits

- `r/WhiteoutSurvival`
- `r/WhiteoutSurvivalGame`

Deployment to each subreddit is pending mod approval.

---

## Related

- **WOS Tracker:** [wostracker.com](https://wostracker.com) — free state age and pack value analysis tool for Whiteout Survival players
- **Bot account:** [u/WOSTrackerBot](https://www.reddit.com/user/WOSTrackerBot)
