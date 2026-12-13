#!/usr/bin/env python3
"""Calliope, the Pensieve Technologies awareness terminal.

Only news that touches Pensieve gets through. One run: read Telegram commands, pull every source, drop what was already
seen, let an LLM score what is left, push urgent items now, batch the rest
into briefs at set hours. GitHub Actions runs this every few minutes.
"""
import base64
import concurrent.futures as cf
import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

import requests
from cryptography.fernet import Fernet, InvalidToken

from sources import EDGAR_COMPANIES, EDGAR_FORMS, NEWS_QUERIES, RSS_FEEDS


def env(name, default=""):
    v = os.getenv(name)
    return v if v not in (None, "") else default


TZ = ZoneInfo(env("TIMEZONE", "America/New_York"))
STATE_PATH = env("STATE_PATH", "state/state.enc")
TOKEN_RE = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")


def _clean_token(t):
    """Pull the bare BotFather token out of whatever was pasted (spaces, "bot" prefix, full URL)."""
    m = TOKEN_RE.search(t or "")
    return m.group(0) if m else (t or "").strip()


BOT_TOKEN = _clean_token(env("TELEGRAM_BOT_TOKEN"))
BOT_USERNAME = env("BOT_USERNAME")  # filled from getMe at startup
URGENT_SCORE = int(env("URGENT_SCORE", "10"))  # only a 10 skips the two-hour wait
BRIEF_SCORE = int(env("BRIEF_SCORE", "7"))
def _minutes(v):
    """'00:30' or '6' -> minutes after midnight, local time."""
    h, _, m = str(v).partition(":")
    return int(h) * 60 + int(m or 0)


QUIET_START = _minutes(env("QUIET_START", "00:30"))   # no pushes or briefs from here...
QUIET_END = _minutes(env("QUIET_END", "06:00"))       # ...until here

MAX_URGENT_PER_HOUR = int(env("MAX_URGENT_PER_HOUR", "2"))
TRIAGE_BATCH = int(env("TRIAGE_BATCH", "25"))
TRIAGE_MAX_WAIT_MIN = int(env("TRIAGE_MAX_WAIT_MIN", "15"))
DAILY_TOKEN_BUDGET = int(env("DAILY_TOKEN_BUDGET", "180000"))
MAX_ITEM_AGE_H = int(env("MAX_ITEM_AGE_H", "36"))
BRIEF_MAX_ITEMS = int(env("BRIEF_MAX_ITEMS", "1"))
BRIEF_CARRY_OVER = env("BRIEF_CARRY_OVER", "0") == "1"  # keep runners-up for the next slot?
DEFAULT_BRIEF_HOURS = [8, 10, 12, 14, 16, 18, 20, 22]  # best story of each two hours, skipped when empty
CADENCE = "best-of-2h"  # bump to push new DEFAULT_BRIEF_HOURS onto saved state
UA = "Mozilla/5.0 (Calliope/2.0; +https://github.com/%s)" % env("GITHUB_REPOSITORY", "calliope")

DEFAULT_PROFILE = (
    "Founder of Pensieve Technologies (formerly Sieve), \"the public data company\", "
    "founded August 2026. Pensieve measures real traffic at billboards with roadside "
    "sensors, starting in Athens, Georgia, and sells measured counts to billboard "
    "operators, especially independents. Billboards are the entry point; the goal is "
    "to own unique physical-world data. Cares about: the out-of-home industry (Lamar, "
    "Outfront, Clear Channel, independents, OAAA), audience measurement (Geopath, the "
    "Ipsos rebuild, Motionworks, StreetMetrics, CUENDE, Placer.ai), traffic and "
    "mobility data vendors (INRIX, Arity, StreetLight, TomTom, HERE, Altitude, "
    "Replica), plate-reader and location-privacy law (Flock, FTC data broker orders, "
    "state ALPR laws), physical-world data deals and funding, and Georgia roads and "
    "permits. Does NOT care about general tech, AI labs, gadgets or markets."
)

STOP = set("the a an and or of to in on for with by at from as is are was be its it this that "
           "new says said after over into about how why what will can has have just more".split())

NOW = time.time()
SCOPE = "pensieve-1"  # bump to reset learned preferences when the terminal's focus changes


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- state

def _fernet():
    # The "founder-terminal:" salt is kept from the old name so saved state still opens.
    key = hashlib.sha256(("founder-terminal:" + BOT_TOKEN).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def load_state():
    """State lives encrypted on a public branch, keyed off the bot token."""
    try:
        with open(STATE_PATH, "rb") as f:
            return json.loads(_fernet().decrypt(f.read()))
    except FileNotFoundError:
        return {}
    except (InvalidToken, ValueError):
        log("state unreadable (bot token changed?), starting fresh")
        return {}


def save_state(s):
    os.makedirs(os.path.dirname(STATE_PATH) or ".", exist_ok=True)
    with open(STATE_PATH, "wb") as f:
        f.write(_fernet().encrypt(json.dumps(s, separators=(",", ":")).encode()))


def fresh_state():
    return {
        "initialized": False, "chat_id": env("TELEGRAM_CHAT_ID") or None, "offset": 0,
        "seen": {}, "recent_titles": [], "pending": [], "queue": [], "sent": [],
        "feedback": [], "notes": [], "watch": [], "profile": "",
        "brief_hours": DEFAULT_BRIEF_HOURS, "last_brief_slot": "", "paused": False,
        "tokens": {"date": "", "used": 0}, "health": {}, "urgent_log": [],
        "force_brief": False, "stats": {"date": "", "fetched": 0, "scored": 0, "pushed": 0},
    }


# ---------------------------------------------------------------- text helpers

def clean(text, limit=None):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] if limit else text


def norm_url(u):
    try:
        p = urllib.parse.urlsplit(u.strip())
        q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query)
             if not k.lower().startswith(("utm_", "ref", "fbclid", "gclid", "mc_"))]
        return urllib.parse.urlunsplit((p.scheme, p.netloc.lower(), p.path.rstrip("/"),
                                        urllib.parse.urlencode(q), ""))
    except Exception:
        return u


def item_id(url, title):
    return hashlib.sha1((norm_url(url) or title).encode()).hexdigest()[:12]


def tokens(title):
    words = re.findall(r"[a-z0-9$]+", title.lower())
    return sorted({w for w in words if len(w) > 2 and w not in STOP})


def similar(a, b):
    a, b = set(a), set(b)
    if not a or not b:
        return False
    return len(a & b) / len(a | b) >= 0.55


def esc(s):
    return html.escape(str(s or ""), quote=False)


# ---------------------------------------------------------------- fetching

def http_get(url, headers=None, timeout=15):
    h = {"User-Agent": UA}
    h.update(headers or {})
    r = requests.get(url, headers=h, timeout=timeout)
    r.raise_for_status()
    return r


def parse_date(s):
    s = (s or "").strip()
    if not s:
        return NOW
    try:
        return email.utils.parsedate_to_datetime(s).timestamp()
    except Exception:
        pass
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.timestamp()
    except Exception:
        return NOW


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def parse_feed(content):
    """Parse RSS 2.0, RSS 1.0 (RDF) or Atom into simple dicts."""
    root = ET.fromstring(content)
    out = []
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        e = {"title": "", "link": "", "summary": "", "date": ""}
        for c in el:
            t = _local(c.tag)
            text = "".join(c.itertext()) if len(c) else (c.text or "")
            if t == "title":
                e["title"] = text
            elif t == "link":
                href = c.get("href")
                if href and (c.get("rel") in (None, "alternate")):
                    e["link"] = e["link"] or href
                elif text.strip():
                    e["link"] = e["link"] or text.strip()
            elif t in ("description", "summary") or (t in ("content", "encoded") and not e["summary"]):
                e["summary"] = e["summary"] or text
            elif t in ("pubdate", "published", "date", "updated") and not e["date"]:
                e["date"] = text
        out.append(e)
    return out


def fetch_feed(name, url, headers=None):
    out = []
    for e in parse_feed(http_get(url, headers=headers).content)[:60]:
        title = clean(e["title"])
        if not title:
            continue
        out.append({"title": title, "url": e["link"], "source": name,
                    "summary": clean(e["summary"], 500), "published": parse_date(e["date"])})
    return out


def fetch_gnews(query):
    q = urllib.parse.quote(query + " when:1d")
    url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    items = fetch_feed("Google News", url)
    for it in items:
        # "Headline - Publisher"
        if " - " in it["title"]:
            head, pub = it["title"].rsplit(" - ", 1)
            it["title"], it["source"] = head.strip(), pub.strip()
        it["summary"] = ""  # Google News summaries just repeat the title
    return items


def fetch_edgar(cik, company):
    """Recent filings for one watched public company (Lamar, Outfront, ...)."""
    ua = env("SEC_USER_AGENT", UA)
    url = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK="
           f"{urllib.parse.quote(cik)}&type=&dateb=&owner=include&count=20&output=atom")
    out = []
    for e in fetch_feed("SEC EDGAR", url, headers={"User-Agent": ua}):
        # "8-K - Current report"; skip amendments like 8-K/A and forms we do not track
        form = e["title"].split(" - ", 1)[0].strip()
        if form not in EDGAR_FORMS:
            continue
        items = re.findall(r"Item \d+\.\d+: ([^<]+?)(?=Item \d|$)", e["summary"])
        items = [i.strip() for i in items if not i.startswith("Financial Statements and Exhibits")]
        e["title"] = f"{company} {EDGAR_FORMS[form]}" + (f": {'; '.join(items)[:140]}" if items else "")
        e["source"] = "SEC EDGAR"
        e["summary"] = e["summary"][:300]
        out.append(e)
    return out


def fetch_all(state):
    jobs = [(f"rss:{n}", fetch_feed, (n, u)) for n, u in RSS_FEEDS]
    queries = list(NEWS_QUERIES) + [f'"{w}"' for w in all_watch(state)]
    jobs += [(f"gnews:{i}", fetch_gnews, (q,)) for i, q in enumerate(queries)]
    jobs += [(f"edgar:{n}", fetch_edgar, (c, n)) for c, n in EDGAR_COMPANIES]
    items, health = [], state.setdefault("health", {})
    with cf.ThreadPoolExecutor(max_workers=16) as ex:
        futs = {ex.submit(fn, *args): key for key, fn, args in jobs}
        for fut in cf.as_completed(futs):
            key = futs[fut]
            try:
                got = fut.result()
                items += got
                health[key] = {"ok": NOW, "fails": 0, "err": ""}
            except Exception as e:
                h = health.setdefault(key, {"ok": 0, "fails": 0, "err": ""})
                h["fails"] += 1
                h["err"] = type(e).__name__
                log(f"source failed: {key} ({type(e).__name__})")
    # forget health for sources that no longer exist
    live = {k for k, _, _ in jobs}
    for k in list(health):
        if k not in live:
            del health[k]
    return items


def all_watch(state):
    env_watch = [w.strip() for w in env("WATCHLIST").split(",") if w.strip()]
    return list(dict.fromkeys(env_watch + state.get("watch", [])))


# ---------------------------------------------------------------- dedupe

def dedupe(items, state):
    seen, recent = state["seen"], state["recent_titles"]
    fresh = []
    for it in items:
        if NOW - it["published"] > MAX_ITEM_AGE_H * 3600:
            continue
        iid = item_id(it["url"], it["title"])
        if iid in seen:
            continue
        seen[iid] = NOW
        tk = tokens(it["title"])
        if any(similar(tk, r[0]) for r in recent):
            continue
        recent.append([tk, NOW])
        it["id"] = iid
        fresh.append(it)
    state["seen"] = {k: v for k, v in seen.items() if NOW - v < 5 * 86400}
    state["recent_titles"] = [r for r in recent if NOW - r[1] < 48 * 3600][-3000:]
    return fresh


# ---------------------------------------------------------------- LLM

def providers():
    out = []
    groq = env("LLM_API_KEY") or env("GROQ_API_KEY")
    if groq:
        out.append((env("LLM_BASE_URL", "https://api.groq.com/openai/v1"), groq,
                    env("LLM_MODEL", "openai/gpt-oss-120b")))
    if env("GEMINI_API_KEY"):
        out.append(("https://generativelanguage.googleapis.com/v1beta/openai", env("GEMINI_API_KEY"),
                    env("GEMINI_MODEL", "gemini-flash-latest")))
    return out


def parse_json(text):
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text or "", re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                pass
    return None


def llm(state, system, user):
    for base, key, model in providers():
        body = {"model": model, "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}]}
        if "gpt-oss" in model:
            body["reasoning_effort"] = "low"
        for attempt in range(2):
            try:
                r = requests.post(base.rstrip("/") + "/chat/completions", json=body, timeout=90,
                                  headers={"Authorization": f"Bearer {key}"})
                if r.status_code == 429 and attempt == 0:
                    wait = float(r.headers.get("retry-after", "20") or 20)
                    if wait <= 40:
                        time.sleep(wait)
                        continue
                if r.status_code == 400 and attempt == 0:
                    # some models reject json mode or reasoning settings; retry plain
                    log(f"llm {model}: 400, retrying without extras")
                    body.pop("response_format", None)
                    body.pop("reasoning_effort", None)
                    continue
                r.raise_for_status()
                data = r.json()
                used = (data.get("usage") or {}).get("total_tokens", 0)
                state["tokens"]["used"] += used
                out = parse_json(data["choices"][0]["message"]["content"])
                if out is not None:
                    return out
                log(f"llm {model}: unparseable reply")
                break
            except Exception as e:
                log(f"llm {model} failed: {type(e).__name__} {getattr(getattr(e, 'response', None), 'status_code', '')}")
                break
    return None


def reader_context(state):
    parts = [f"Reader profile: {DEFAULT_PROFILE}"]
    extra = state.get("profile") or env("PROFILE")
    if extra:
        parts.append(f"More from the reader about themselves: {extra}")
    watch = all_watch(state)
    if watch:
        parts.append("Reader's watchlist (anything touching these matters a lot): " + ", ".join(watch))
    if state["notes"]:
        parts.append("Standing instructions from the reader:\n- " + "\n- ".join(n["t"] for n in state["notes"]))
    likes = [f["h"] for f in state["feedback"] if f["v"] == "+"][-12:]
    dislikes = [f["h"] for f in state["feedback"] if f["v"] == "-"][-12:]
    if likes:
        parts.append("Reader liked items like:\n- " + "\n- ".join(likes))
    if dislikes:
        parts.append("Reader did NOT want items like:\n- " + "\n- ".join(dislikes))
    return "\n\n".join(parts)


TRIAGE_RULES = """You are the filter for Calliope, the news assistant of Pensieve Technologies. Pensieve measures real traffic at billboards with roadside sensors, starting in Athens, Georgia. The founders only want to be bothered by news that really matters to Pensieve. Be strict: most headlines score 0, and most days only a few stories score 7 or more.
10 = must know within the hour: Pensieve itself in the news; a deal, acquisition, funding round or launch by a direct rival in billboard or traffic measurement (Geopath, Ipsos OOH, Motionworks, StreetMetrics, CUENDE, Placer.ai and similar); a major Lamar, Outfront or Clear Channel move on measurement, data or sensors; a new law, ban, ruling or FTC action on plate readers, roadside cameras or location data in the US; anything about the reader's watchlist.
9 = important today and directly about Pensieve's market.
7-8 = clearly relevant: OOH industry deals and earnings, traffic or mobility data vendor deals (INRIX, Arity, StreetLight, TomTom, HERE, Altitude, Replica), physical-world data funding, Georgia DOT or billboard permit changes, Athens GA billboard news.
0-6 = give it 0: anything only loosely related, general tech, AI, gadgets, consumer apps, crypto, stock moves without news, opinion, how-tos, ad campaigns that only happen to use billboards, digital signage for stores, smart city fluff, foreign news with no US impact.
When several headlines are the same story, score only the most informative one and give the others 0.
Give 0 to stories already sent (listed below).
Return json: {"keep": [[index, score], ...]} with only items scoring 7 or more."""

WRITE_RULES = """Write entries for Calliope, the Pensieve Technologies news terminal. For each item return:
"h": headline, at most 70 characters, plain and specific, no hype.
"what": one sentence on what happened, using only facts in the item.
"why": what it means for Pensieve, at most 15 words. Concrete, not generic. Leave it empty if the headline says it all.
"more": 2 to 3 sentences of extra context with key numbers and details from the item. Only shown if someone asks.
Never invent numbers, names or facts. Use simple words. Avoid dashes and semicolons.
Return json: {"items": [{"i": index, "h": "...", "what": "...", "why": "...", "more": "..."}]}"""


def triage(state, batch):
    sent = [s["h"] for s in state["sent"][-40:]]
    system = TRIAGE_RULES + "\n\n" + reader_context(state) + \
        ("\n\nAlready sent:\n- " + "\n- ".join(sent) if sent else "")
    user = "\n".join(f"{i}. [{it['source']}] {it['title']}" for i, it in enumerate(batch))
    out = llm(state, system, user)
    if out is None:
        return None
    scores = {}
    for pair in out.get("keep", []):
        try:
            i, s = int(pair[0]), int(pair[1])
            if 0 <= i < len(batch) and s >= BRIEF_SCORE:
                scores[i] = s
        except Exception:
            continue
    return scores


def write(state, items):
    system = WRITE_RULES + "\n\n" + reader_context(state)
    user = "\n\n".join(f"### {i}\nsource: {it['source']}\ntitle: {it['title']}\ntext: {it['summary'] or '(none)'}"
                       for i, it in enumerate(items))
    out = llm(state, system, user) or {}
    written = {}
    for w in out.get("items", []):
        try:
            i = int(w["i"])
            if 0 <= i < len(items) and w.get("h") and w.get("what"):
                written[i] = w
        except Exception:
            continue
    return written


# ---------------------------------------------------------------- telegram

def tg(method, **params):
    if not BOT_TOKEN:
        log(f"[dry run] telegram.{method}: {json.dumps(params)[:300]}")
        return {"ok": True, "result": {"message_id": 0}}
    try:
        r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", json=params, timeout=20)
        data = r.json()
        if not data.get("ok"):
            log(f"telegram {method} error: {data.get('description')}")
        return data
    except Exception as e:
        log(f"telegram {method} failed: {type(e).__name__}")
        return {"ok": False}


def send(state, text, reply_to=None, item_ids=None):
    if not state.get("chat_id"):
        return None
    params = {"chat_id": state["chat_id"], "text": text, "parse_mode": "HTML",
              "link_preview_options": {"is_disabled": True}}
    if reply_to:
        params["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
    out = tg("sendMessage", **params)
    mid = ((out or {}).get("result") or {}).get("message_id")
    if mid and item_ids:
        # remember which stories a message carried, so a reply to it can ask about them
        state["msgs"] = (state.get("msgs", []) + [[mid, item_ids]])[-150:]
    return out


HELP = """<b>Calliope</b> only speaks up for news that really matters to Pensieve.

Reply to any item with <i>source</i> for the link, or ask a question about it.
Mention me with a question, like "anything new on Geopath?"
Tell me what to see less or more of and I'll remember.

/brief  best story waiting now
/watch a, b  /unwatch a  track names
/pause  /resume
/status"""


def _strip_mention(text):
    if BOT_USERNAME:
        text = re.sub(rf"@{re.escape(BOT_USERNAME)}\b", "", text, flags=re.I)
    return text.strip()


def handle_updates(state):
    data = tg("getUpdates", offset=state["offset"], timeout=0,
              allowed_updates=["message", "callback_query"])
    if not BOT_TOKEN or not data.get("ok"):
        return
    owners = state.setdefault("owners", [])
    if not owners and str(state.get("chat_id") or "").isdigit():
        owners.append(int(state["chat_id"]))  # a private chat's id is the person's user id
    for u in data.get("result", []):
        state["offset"] = u["update_id"] + 1
        if "callback_query" in u:  # buttons on old messages
            tg("answerCallbackQuery", callback_query_id=u["callback_query"]["id"])
            continue
        msg = u.get("message") or {}
        chat = msg.get("chat") or {}
        sender = (msg.get("from") or {}).get("id")
        raw = (msg.get("text") or "").strip()
        text = _strip_mention(raw)
        is_group = chat.get("type") in ("group", "supergroup")
        cmd = text.split(" ", 1)[0].lower().split("@")[0] if text.startswith("/") else ""

        # group upgraded to supergroup: follow it
        if msg.get("migrate_to_chat_id") and str(chat.get("id")) == str(state.get("chat_id")):
            state["chat_id"] = msg["migrate_to_chat_id"]
            continue

        # first contact links the chat; the person who links it becomes an owner
        if not state.get("chat_id") and (chat.get("type") == "private" or cmd in ("/start", "/here")):
            state["chat_id"] = chat["id"]
            if sender and sender not in owners:
                owners.append(sender)
            send(state, "✅ Calliope is on in this chat.\n\n" + HELP)
            log("linked chat")
            continue

        # an owner can move Calliope into a group (or back) with /here
        if cmd == "/here":
            if sender in owners or (not owners and str(chat.get("id")) == str(state.get("chat_id"))):
                state["chat_id"] = chat["id"]
                send(state, "✅ Calliope lives here now.\n\n" + HELP)
                log("moved chat")
            continue

        if str(chat.get("id")) != str(state.get("chat_id")) or not text:
            continue
        if sender and not owners and chat.get("type") == "private":
            owners.append(sender)

        reply = msg.get("reply_to_message") or {}
        to_bot = (reply.get("from") or {}).get("is_bot") and \
            (not BOT_USERNAME or (reply.get("from") or {}).get("username", "").lower() == BOT_USERNAME.lower())
        mentioned = bool(BOT_USERNAME) and f"@{BOT_USERNAME.lower()}" in raw.lower()
        # in a group, only listen when spoken to
        if is_group and not (cmd or to_bot or mentioned):
            continue
        handle_message(state, text, msg.get("message_id"), reply.get("message_id") if to_bot else None)


def items_for(state, message_id):
    ids = next((m[1] for m in state.get("msgs", []) if m[0] == message_id), [])
    return [s for s in state["sent"] if s["id"] in ids]


SOURCE_WORDS = {"source", "sources", "link", "links", "src", "url"}
QUESTION_RE = re.compile(r"\?\s*$|^(what|who|why|how|when|where|which|is|are|was|did|does|do|any|anything|can|should|tell)\b", re.I)


def handle_message(state, text, msg_id, replied_to):
    if text.startswith("/"):
        handle_command(state, text, msg_id)
        return
    about = items_for(state, replied_to) if replied_to else []
    if re.sub(r"[^a-z ]", "", text.lower()).strip() in SOURCE_WORDS:
        about = about or items_for(state, (state.get("msgs") or [[0, []]])[-1][0])
        if not about:
            send(state, "No link for that one.", reply_to=msg_id)
            return
        lines = [f"<a href=\"{html.escape(s['url'], quote=True)}\">{esc(s.get('src') or 'link')}</a> · {esc(s['h'])}"
                 for s in about if s.get("url")]
        send(state, "\n".join(lines) or "No link for that one.", reply_to=msg_id)
        return
    if about or QUESTION_RE.search(text):
        send(state, esc(answer(state, text, about)), reply_to=msg_id)
        return
    note = text[:300] + (f" (said about: {about[0]['h']})" if about else "")
    state["notes"] = (state["notes"] + [{"t": note, "ts": NOW}])[-20:]
    send(state, "Noted.", reply_to=msg_id)


ANSWER_RULES = """You are Calliope, the news assistant inside a Telegram chat for the founders of Pensieve Technologies. Answer in at most two short sentences, plain words, no dashes. Use only the stories below and widely known background. If the stories do not cover it, say you have not seen anything on that. If the message is feedback about what they want to see, say "Noted." and set note to a short standing instruction.
Return json: {"answer": "...", "note": "" }"""


def answer(state, text, about):
    stories = about or state["sent"][-40:]
    ctx = "\n\n".join(f"- {s['h']}\n  {s.get('what', '')} {s.get('why', '')} {s.get('more', '')}".rstrip()
                      for s in stories)
    out = llm(state, ANSWER_RULES + "\n\n" + reader_context(state) + "\n\nStories:\n" + (ctx or "(none yet)"), text)
    if not out:
        return "I can't think right now. Try again in a few minutes."
    if out.get("note"):
        state["notes"] = (state["notes"] + [{"t": clean(out["note"], 300), "ts": NOW}])[-20:]
    return clean(out.get("answer") or "Noted.", 500)


def handle_command(state, text, msg_id=None):
    cmd, _, arg = text.partition(" ")
    cmd = cmd.lower().split("@")[0]
    arg = arg.strip()
    if cmd in ("/start", "/help"):
        send(state, HELP)
    elif cmd == "/brief":
        state["force_brief"] = True
    elif cmd == "/pause":
        state["paused"] = True
        send(state, "Paused. /resume to restart.")
    elif cmd == "/resume":
        state["paused"] = False
        send(state, "Back on.")
    elif cmd in ("/source", "/sources"):
        handle_message(state, "source", msg_id, None)
    elif cmd == "/profile":
        if arg:
            state["profile"] = arg[:1500]
            send(state, "Saved.")
        else:
            send(state, "<b>Profile</b>\n" + esc(DEFAULT_PROFILE + "\n\n" + (state.get("profile") or env("PROFILE") or "(no extra detail)")))
    elif cmd == "/watch":
        new = [w.strip() for w in arg.split(",") if w.strip()]
        state["watch"] = list(dict.fromkeys(state["watch"] + new))[:40]
        send(state, "Watching: " + esc(", ".join(all_watch(state)) or "nothing yet"))
    elif cmd == "/unwatch":
        drop = {w.strip().lower() for w in arg.split(",")}
        state["watch"] = [w for w in state["watch"] if w.lower() not in drop]
        send(state, "Watching: " + esc(", ".join(all_watch(state)) or "nothing"))
    elif cmd == "/watching":
        send(state, "Watching: " + esc(", ".join(all_watch(state)) or "nothing yet. Use /watch a, b, c"))
    elif cmd == "/briefs":
        hours = sorted({int(h) for h in re.findall(r"\d+", arg) if 0 <= int(h) <= 23})
        if hours:
            state["brief_hours"] = hours
        send(state, "Brief at: " + ", ".join(fmt_hour(h) for h in state["brief_hours"]))
    elif cmd == "/notes":
        notes = "\n".join(f"• {esc(n['t'])}" for n in state["notes"]) or "None yet."
        send(state, "<b>What I remember</b>\n" + notes)
    elif cmd == "/forget":
        state["notes"] = []
        send(state, "Forgotten.")
    elif cmd == "/status":
        send(state, status_text(state))
    else:
        send(state, HELP)


def fmt_hour(h):
    return f"{h % 12 or 12} {'AM' if h < 12 else 'PM'}"


def status_text(state):
    broken = [k for k, h in state.get("health", {}).items() if h.get("fails", 0) >= 3]
    st = state["stats"]
    lines = [
        "<b>Status</b>",
        f"Paused: {'yes' if state['paused'] else 'no'}",
        f"Today: {st['fetched']} stories read, {st['scored']} relevant, {st['pushed']} sent",
        f"Waiting for the brief: {len(state['queue'])}",
        f"AI use today: {state['tokens']['used']:,} of {DAILY_TOKEN_BUDGET:,} tokens",
        f"Sources: {len(state.get('health', {})) - len(broken)} working"
        + (f", broken: {esc(', '.join(broken))}" if broken else ""),
        "Brief at: " + ", ".join(fmt_hour(h) for h in state["brief_hours"]),
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- delivery

def render(it, icon=""):
    out = f"{icon}<b>{esc(it['h'])}</b>"
    if it.get("why"):
        out += f"\n{esc(it['why'])}"
    return out


def push_urgent(state, it):
    send(state, render(it, icon="🔴 " if it["score"] >= 10 else ""), item_ids=[it["id"]])
    mark_sent(state, it)
    state["urgent_log"].append(NOW)


def mark_sent(state, it):
    keep = {k: it.get(k, "") for k in ("id", "h", "what", "why", "more", "url")}
    keep.update(src=it.get("source", ""), ts=NOW)
    state["sent"] = (state["sent"] + [keep])[-200:]
    state["stats"]["pushed"] += 1


def quiet(local):
    now = local.hour * 60 + local.minute
    if QUIET_START <= QUIET_END:
        return QUIET_START <= now < QUIET_END
    return now >= QUIET_START or now < QUIET_END


def send_brief(state, local, label=None):
    queue = sorted(state["queue"], key=lambda x: (-x["score"], -x["ts"]))
    take, rest = queue[:BRIEF_MAX_ITEMS], queue[BRIEF_MAX_ITEMS:]
    state["queue"] = [q for q in rest if NOW - q["ts"] < 24 * 3600] if BRIEF_CARRY_OVER else []
    if not take:
        return False
    body = "\n\n".join(render(it) for it in take)
    send(state, (f"<i>{esc(label)}</i>\n\n" if label else "") + body, item_ids=[it["id"] for it in take])
    for it in take:
        mark_sent(state, it)
    return True


def maybe_brief(state, local):
    if state.pop("force_brief", False):
        if not send_brief(state, local):
            send(state, "Nothing new worth your time.")
        return
    if quiet(local):
        return
    slots = [h for h in state["brief_hours"] if h <= local.hour]
    if not slots:
        return
    slot = f"{local:%Y-%m-%d} {slots[-1]:02d}"
    if slot == state["last_brief_slot"]:
        return
    state["last_brief_slot"] = slot
    if local.hour - slots[-1] <= 2 and not state["paused"]:
        send_brief(state, local.replace(hour=slots[-1]))


# ---------------------------------------------------------------- main

def process_pending(state, local, force=False):
    pending = state["pending"]
    if not pending or not providers():
        return
    over_budget = state["tokens"]["used"] >= DAILY_TOKEN_BUDGET
    oldest = min(p["added"] for p in pending)
    wait = 60 if over_budget else TRIAGE_MAX_WAIT_MIN
    if not force and len(pending) < TRIAGE_BATCH and NOW - oldest < wait * 60:
        return
    for _ in range(3):  # at most 3 batches per run
        batch, state["pending"] = state["pending"][:80], state["pending"][80:]
        if not batch:
            break
        scores = triage(state, batch)
        if scores is None:  # LLM down: put back and try next run
            state["pending"] = batch + state["pending"]
            break
        keep = sorted(scores.items(), key=lambda kv: -kv[1])
        if over_budget:
            keep = [kv for kv in keep if kv[1] >= URGENT_SCORE]
        keep = keep[:10]
        state["stats"]["scored"] += len(keep)
        if not keep:
            continue
        chosen = [dict(batch[i], score=s) for i, s in keep]
        written = write(state, chosen)
        for i, it in enumerate(chosen):
            w = written.get(i)
            if not w:
                continue
            it.update(h=clean(w["h"], 120), what=clean(w["what"], 400),
                      why=clean(w.get("why"), 400), more=clean(w.get("more"), 900), ts=NOW)
            it.pop("summary", None)
            route(state, it, local)


def route(state, it, local):
    state["urgent_log"] = [t for t in state["urgent_log"] if NOW - t < 3600]
    urgent = it["score"] >= URGENT_SCORE
    can_push = (not state["paused"]
                and not quiet(local)
                and len(state["urgent_log"]) < MAX_URGENT_PER_HOUR)
    if urgent and can_push:
        push_urgent(state, it)
    else:
        state["queue"].append(it)


def main():
    state = fresh_state() | load_state()
    local = dt.datetime.fromtimestamp(NOW, TZ)
    today = f"{local:%Y-%m-%d}"
    if state["tokens"]["date"] != today:
        state["tokens"] = {"date": today, "used": 0}
    if state["stats"]["date"] != today:
        state["stats"] = {"date": today, "fetched": 0, "scored": 0, "pushed": 0}

    if state.get("cadence") != CADENCE:
        state["cadence"] = CADENCE
        state["brief_hours"] = DEFAULT_BRIEF_HOURS

    handle_updates(state)

    items = fetch_all(state)
    fresh = dedupe(items, state)
    log(f"fetched {len(items)} items, {len(fresh)} new")

    if state["initialized"] and state.get("scope") != SCOPE:
        # Focus changed (general tech -> Pensieve). Old votes, notes and queued
        # tech stories would pull the filter the wrong way, so drop them, and
        # count what the new sources already show as seen.
        state.update(scope=SCOPE, profile="", notes=[], feedback=[], queue=[], pending=[],
                     brief_hours=DEFAULT_BRIEF_HOURS)
        save_state(state)
        watch = ", ".join(state.get("watch", [])) or "nothing"
        send(state, "Calliope now only speaks up for news that really matters to Pensieve. "
                    "Old tech preferences are cleared. Still watching: "
                    f"{esc(watch)}.\n\n" + HELP)
        log("scope changed to " + SCOPE)
        return

    if not state["initialized"]:
        # First run: everything currently out there counts as seen, so you
        # are not flooded with yesterday's news.
        state["initialized"] = True
        state["scope"] = SCOPE
        save_state(state)
        if state.get("chat_id"):
            send(state, "✅ Calliope is on. You'll only hear from me when it matters.")
        log("initialized")
        return

    state["stats"]["fetched"] += len(fresh)
    for it in fresh:
        it["added"] = NOW
    state["pending"] = (state["pending"] + fresh)[-400:]
    state["queue"] = [q for q in state["queue"] if NOW - q["ts"] < 24 * 3600]

    process_pending(state, local, force=bool(state.get("force_brief")))
    maybe_brief(state, local)

    save_state(state)
    log(f"done. pending {len(state['pending'])}, queue {len(state['queue'])}, "
        f"tokens today {state['tokens']['used']}")


if __name__ == "__main__":
    if not providers():
        log("No AI key set (GROQ_API_KEY or GEMINI_API_KEY). Items will be collected but not scored.")
    if not BOT_TOKEN:
        log("No TELEGRAM_BOT_TOKEN set. Running dry.")
    else:
        raw = env("TELEGRAM_BOT_TOKEN")
        me = tg("getMe")
        BOT_USERNAME = BOT_USERNAME or (me.get("result") or {}).get("username", "")
        log(f"telegram token check: pasted len {len(raw)}, cleaned len {len(BOT_TOKEN)}, "
            f"format ok {bool(TOKEN_RE.fullmatch(BOT_TOKEN))}, "
            f"getMe ok {me.get('ok')} {(me.get('result') or {}).get('username', '')}")
    main()
    sys.exit(0)
