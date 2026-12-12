# Calliope · Pensieve

The awareness terminal for Pensieve Technologies. One Telegram chat with only the news that touches Pensieve: headline, what happened, what it means for Pensieve. Urgent news arrives the moment it is found. Everything else lands in short briefs every two hours from 8 AM to 10 PM. Costs nothing to run.

## What it watches

- Out-of-home advertising: Lamar, Outfront, Clear Channel, independents, OAAA, digital billboard rules
- Audience measurement: Geopath, the Ipsos rebuild, Motionworks, StreetMetrics, CUENDE, Placer.ai
- Traffic and mobility data vendors: INRIX, Arity, StreetLight, TomTom, HERE, Altitude, Replica, Miovision, Iteris, Rekor
- Plate readers and location privacy: ALPR laws and lawsuits, Flock, FTC data broker orders, precise-location sale bans
- Physical-world and alternative data deals and funding
- Georgia: Athens traffic and billboards, GDOT counts and permits
- SEC filings (8-K, 10-Q, 10-K) from Lamar, Outfront and Clear Channel Outdoor
- Anything on your private watchlist (investors, contacts, prospects)

General tech, AI labs, gadgets and markets are filtered out.

## How it works

Every 5 minutes GitHub runs `terminal.py`:

1. Reads your Telegram commands and 👍/👎 votes.
2. Pulls OOH and traffic trade press (Billboard Insider, Sixteen:Nine, DailyDOOH, Traffic Technology Today, Biometric Update), about 20 Google News searches on the topics above, SEC filings for the big three operators, and a search for each watchlist name. Edit `sources.py` to change them.
3. Drops anything already seen, and the same story told by a second outlet.
4. A free AI model (Groq) scores each headline 0 to 10 for how much it matters to Pensieve, using your watchlist, standing instructions and past votes.
5. Scores 8+ push instantly (🔴 = 10, 🟠 = 8 to 9). Scores 5 to 7 wait for the next brief. Below 5 is dropped.

Tap "more" (the collapsed quote) on any item for extra context without opening the article.

## Setup (about 5 minutes)

1. **Telegram bot.** In Telegram, message `@BotFather`, send `/newbot`, pick a name. Copy the token. Open your new bot and send it "hi".
2. **Free AI key.** Sign in at console.groq.com, go to API Keys, create one.
3. **Secrets.** In this repo: Settings → Secrets and variables → Actions → New repository secret.
   - `TELEGRAM_BOT_TOKEN` = the BotFather token
   - `GROQ_API_KEY` = the Groq key
4. **Start.** Actions tab → enable workflows if asked → "terminal" → Run workflow. Your bot replies within a minute. After that it runs on its own.
5. **Private names.** The repo is public, so investors, contacts and prospects go in the `WATCHLIST` secret (comma separated) or in the bot with `/watch name, name`. `/profile ...` adds extra detail about Pensieve on top of the built-in profile.

Optional secrets: `GEMINI_API_KEY` (backup AI if Groq is down), `SEC_USER_AGENT` (your name and email, which SEC asks for), `TELEGRAM_CHAT_ID`.

## Commands

| | |
|---|---|
| `/brief` | brief now |
| `/profile text` | extra detail about you and Pensieve |
| `/watch a, b` | track companies or topics |
| `/unwatch a` | stop tracking |
| `/briefs 8,12,18` | brief hours |
| `/pause` `/resume` | quiet mode |
| `/status` | health, broken sources, AI usage |
| any text | standing instruction, like "less digital signage, more ALPR law" |

Quiet hours are 12:30 AM to 6 AM. Nothing is sent, not even a 10. It all waits for the morning brief. Change with the QUIET_START and QUIET_END variables, like 00:30 and 06:00.

## Privacy

The repo is public so GitHub Actions is free. Your profile, watchlist, notes and votes live in `state.enc` on the `state` branch, encrypted with a key derived from your bot token. Nobody can read it without the token.

## Limits of the free version

- GitHub runs the schedule every 5 minutes at best and sometimes later under load. Expect news within roughly 5 to 20 minutes of publishing.
- Groq's free tier allows about 200,000 tokens a day. The terminal budgets 180,000 and gets stricter if it runs out.
- No X/Twitter. The X API is paid. Most stories that blow up on X hit Techmeme and Google News within minutes.

## Test

`python tests/test_offline.py` runs the full flow with fake feeds, fake AI and fake Telegram.
