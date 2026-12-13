# Calliope · Pensieve

A quiet Telegram assistant for the Pensieve Technologies team. It reads the news all day and only speaks up when something really matters to Pensieve. Each item is a headline and one short line on why it matters. No links, no clutter. Ask and it gives you the source or more detail. Costs nothing to run.

## How it behaves

- **The best story every two hours.** At 8 AM, 10 AM, noon, 2, 4, 6, 8 and 10 PM it sends the single most relevant story from the last two hours. If nothing relevant came in, it sends nothing.
- **A 10 out of 10 comes right away.** Only truly urgent news skips the wait.
- **Silent 12:30 AM to 6 AM.**
- **Ask for more.** Reply to an item with `source` for the link, or reply with a question about it. Mention `@RealCalliopeBot` with a question, like "anything new on Geopath?"
- **Teach it.** Reply "less of this" or mention it with "more ALPR law, less digital signage" and it remembers.
- **Works in a group.** In a group it only listens when spoken to: commands, replies to its messages, or mentions.

## What counts as relevant

Out-of-home advertising (Lamar, Outfront, Clear Channel, independents), audience measurement (Geopath, the Ipsos rebuild, Motionworks, StreetMetrics, CUENDE, Placer.ai), traffic and mobility data vendors (INRIX, Arity, StreetLight, TomTom, HERE, Altitude, Replica), plate-reader and location-privacy law, physical-world data deals, Georgia roads and billboard permits, SEC filings from the big three operators, and anything on the private watchlist. General tech, AI, gadgets and markets are dropped.

Sources live in `sources.py`.

## Setup

1. **Secrets.** Settings → Secrets and variables → Actions: `TELEGRAM_BOT_TOKEN` (from @BotFather) and `GROQ_API_KEY` (free at console.groq.com). Optional: `GEMINI_API_KEY` (backup AI), `SEC_USER_AGENT` (name and email for SEC), `WATCHLIST`.
2. **Start.** Actions → "terminal" → Run workflow, then message the bot "hi" in a DM. That links you as the owner.
3. **Move it to the team group.** In @BotFather: `/setprivacy` → pick the bot → Disable (so it can see mentions; it still ignores everything not aimed at it). Add the bot to the group and send `/here` from the owner's account. Only an owner can move it, so nobody else can pull it into their own chat.
4. **Private names.** The repo is public, so investors, contacts and prospects go in the `WATCHLIST` secret (comma separated) or `/watch name, name`, never in code.

## Commands

| | |
|---|---|
| `/brief` | what's waiting now |
| `/source` | links for the last message |
| `/watch a, b` `/unwatch a` | track names |
| `/briefs 9,17` | brief hours |
| `/notes` `/forget` | what it remembers |
| `/pause` `/resume` | quiet mode |
| `/status` | health and usage |
| `/here` | move Calliope to this chat (owner only) |

Tune with variables: `URGENT_SCORE` (10), `BRIEF_SCORE` (7), `BRIEF_MAX_ITEMS` (1), `BRIEF_CARRY_OVER` (0), `MAX_URGENT_PER_HOUR` (2), `QUIET_START` / `QUIET_END` (00:30 / 06:00).

## Privacy

The repo is public so GitHub Actions is free. Watchlist, notes and history live in `state.enc` on the `state` branch, encrypted with a key derived from the bot token.

## Limits

GitHub runs every 5 minutes at best, so news arrives 5 to 20 minutes after publishing. Groq's free tier allows about 200,000 tokens a day; Calliope budgets 180,000.

## Test

`python tests/test_offline.py` runs the full flow with fake feeds, fake AI and fake Telegram.
