"""Offline end-to-end test: fake feeds, fake LLM, fake Telegram. Run: python tests/test_offline.py"""
import json, os, sys, tempfile, datetime as dt
from email.utils import format_datetime

tmp = tempfile.mkdtemp()
os.environ.update(TELEGRAM_BOT_TOKEN="123:fake", GROQ_API_KEY="k", STATE_PATH=f"{tmp}/state.enc",
                  WATCHLIST="Example Media, Sample Co")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import terminal as T  # noqa: E402

CLOCK = {"now": dt.datetime(2026, 10, 19, 9, 3, tzinfo=T.TZ).timestamp()}
SENT, UPDATES, LLM_CALLS = [], [], []
STORIES = {"rss": [], "gnews": [], "edgar": []}


def rss(items):
    body = "".join(f"<item><title>{t}</title><link>{u}</link><description>&lt;p&gt;{d}&lt;/p&gt;</description>"
                   f"<pubDate>{format_datetime(dt.datetime.fromtimestamp(CLOCK['now'] - 600, dt.timezone.utc))}</pubDate></item>"
                   for t, u, d in items)
    return f"<?xml version='1.0'?><rss><channel><title>x</title>{body}</channel></rss>".encode()


def atom(entries):
    ts = dt.datetime.fromtimestamp(CLOCK["now"] - 300, dt.timezone.utc).isoformat().replace("+00:00", "Z")
    body = "".join(f"<entry><title>{t}</title><link rel='alternate' type='text/html' href='{u}'/>"
                   f"<summary type='html'>&lt;b&gt;Filed:&lt;/b&gt; today&lt;br&gt;Item 2.01: Completion of Acquisition&lt;br&gt;Item 9.01: Financial Statements and Exhibits</summary><updated>{ts}</updated></entry>" for t, u in entries)
    return f"<?xml version='1.0'?><feed xmlns='http://www.w3.org/2005/Atom'><title>x</title>{body}</feed>".encode()


class Resp:
    def __init__(self, content=b"", js=None, status=200, headers=None):
        self.content, self._js, self.status_code, self.headers = content, js, status, headers or {}

    def json(self):
        return self._js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise T.requests.HTTPError(response=self)


def fake_get(url, headers=None, timeout=None):
    if "sixteen-nine" in url:
        return Resp(status=503)  # one broken source
    if "billboardinsider.com" in url:
        return Resp(rss(STORIES["rss"]))
    if "news.google.com" in url:
        return Resp(rss([(t + " - Reuters", u, "") for t, u, _ in STORIES["gnews"]]) if "Example" in url else rss([]))
    if "sec.gov" in url and "CIK=1090425" in url:
        return Resp(atom(STORIES["edgar"]))
    return Resp(rss([]))


def fake_post(url, json=None, headers=None, timeout=None):
    if "chat/completions" in url:
        system, user = json["messages"][0]["content"], json["messages"][1]["content"]
        LLM_CALLS.append(system[:20])
        if system.startswith("You are the filter"):
            keep = []
            for line in user.splitlines():
                i, _, rest = line.partition(". ")
                score = (10 if "Acme" in rest else 9 if "Example" in rest else 8 if "Lamar" in rest
                         else 7 if "raises" in rest else 2)
                if score >= 7:
                    keep.append([int(i), score])
            out = {"keep": keep}
        elif system.startswith("You are Calliope"):
            out = {"answer": "Noted." if user.startswith("less") else f"Answer to: {user}",
                   "note": user if user.startswith("less") else ""}
        else:
            out = {"items": []}
            for block in user.split("### ")[1:]:
                i = int(block.split("\n")[0])
                title = block.split("title: ")[1].split("\n")[0]
                out["items"].append({"i": i, "h": title, "what": f"What: {title}.",
                                     "why": "Why it matters <to you> & more.", "more": "Extra context."})
        return Resp(js={"choices": [{"message": {"content": __import__("json").dumps(out)}}],
                        "usage": {"total_tokens": 1000}})
    method = url.rsplit("/", 1)[-1]
    if method == "getUpdates":
        res = list(UPDATES)
        UPDATES.clear()
        return Resp(js={"ok": True, "result": res})
    MID[0] += 1
    SENT.append((method, json, MID[0]))
    return Resp(js={"ok": True, "result": {"message_id": MID[0]}})


MID = [100]
T.requests.get = fake_get
T.requests.post = fake_post


def run(minutes_later=0):
    CLOCK["now"] += minutes_later * 60
    T.NOW = CLOCK["now"]
    SENT.clear()
    T.main()
    return T.load_state()


uid = [0]
JOSH, CALEB, STRANGER = 1, 2, 3
GROUP = -500


def user_msg(text, chat=42, who=JOSH, kind="private", reply_to=None):
    uid[0] += 1
    m = {"message_id": 1000 + uid[0], "chat": {"id": chat, "type": kind}, "from": {"id": who}, "text": text}
    if reply_to:
        m["reply_to_message"] = {"message_id": reply_to, "from": {"is_bot": True, "username": "RealCalliopeBot"}}
    UPDATES.append({"update_id": uid[0], "message": m})


def texts():
    return [p["text"] for m, p, _ in SENT if m == "sendMessage"]


T.BOT_USERNAME = "RealCalliopeBot"

# Run 1: Josh says hi in a DM, first run links that chat and marks existing news as seen
STORIES["rss"] = [("Old story already out", "https://bi.com/old", "old")]
user_msg("hi")
s = run()
assert s["chat_id"] == 42 and s["initialized"] and s["owners"] == [JOSH], s
assert any("Calliope is on" in t for t in texts())
print("run1 ok: linked + initialized")

# A stranger adds the bot to their group and tries /here: ignored
user_msg("/here", chat=-999, who=STRANGER, kind="group")
# Josh moves Calliope into the group with Caleb
user_msg("/here@RealCalliopeBot", chat=GROUP, who=JOSH, kind="group")
# group chatter not aimed at the bot is ignored
user_msg("lunch at 1?", chat=GROUP, who=CALEB, kind="group")
STORIES["rss"] = [("Old story already out", "https://bi.com/old", "old"),
                  ("Acme Traffic Data buys billboard measurement firm", "https://bi.com/acme", "Acme bought a rival"),
                  ("Roadside sensor startup raises $5M seed", "https://bi.com/fin", "raised"),
                  ("Best headphones of 2026", "https://bi.com/hp", "review")]
STORIES["edgar"] = [("8-K - Current report", "https://sec.gov/lamar8k"),
                    ("8-K/A - Current report", "https://sec.gov/lamar8ka"),
                    ("SC 13G - Beneficial ownership", "https://sec.gov/13g")]
STORIES["gnews"] = [("Example Media buys digital billboard network", "https://reuters.com/example", "")]
s = run(5)
assert s["chat_id"] == GROUP, s["chat_id"]
assert all(p["chat_id"] == GROUP for m, p, _ in SENT if m == "sendMessage")
assert not s["notes"]
assert len(s["pending"]) > 0
print("run2 ok: moved to group, stranger and chatter ignored")

# Run 3: 16 minutes later, triage fires. Only Acme (10) pushes now; Example (9), the Lamar 8-K (8)
# and the seed round (7) wait for the next two-hour slot; headphones are dropped.
s = run(16)
pushes = texts()
txt = "\n---\n".join(pushes)
print(txt)
assert any(t.startswith("🔴") and "Acme" in t for t in pushes)
assert not any("Example" in t for t in pushes)
assert "&amp; more" in txt and "<to you>" not in txt  # escaped
assert "What:" not in txt and "Extra context" not in txt and "href" not in txt  # brief: no body, no links
assert not any("headphones" in t for t in pushes)
assert {q["h"] for q in s["queue"]} == {"Example Media buys digital billboard network",
                                         "Lamar files an 8-K: Completion of Acquisition",
                                         "Roadside sensor startup raises $5M seed"}, s["queue"]
assert not any(p.get("reply_markup") for m, p, _ in SENT)
assert s["health"]["rss:Sixteen:Nine"]["fails"] == 3
acme_msg = next(mid for m, p, mid in SENT if "Acme" in p.get("text", ""))
print("run3 ok: only the 10 pushed, short, no links")

# Run 4: 9 AM next day -> the one daily brief. Caleb asks for the source on Acme and a question.
user_msg("source", chat=GROUP, who=CALEB, kind="group", reply_to=acme_msg)
user_msg("@RealCalliopeBot anything on Geopath?", chat=GROUP, who=CALEB, kind="group")
user_msg("less SEC filings please", chat=GROUP, who=CALEB, kind="group", reply_to=None)  # not aimed at bot
CLOCK["now"] = dt.datetime(2026, 10, 20, 9, 2, tzinfo=T.TZ).timestamp()
s = run()
out = texts()
print("\n---\n".join(out))
assert any('href="https://bi.com/acme"' in t for t in out), out
assert any("Answer to: anything on Geopath?" in t for t in out), out
brief = [t for t in out if "Example" in t]
assert brief and "Lamar" not in brief[0] and "Roadside" not in brief[0] and "href" not in brief[0]
assert not any("Lamar" in t for t in out)  # runners-up are dropped, only the best of the window
assert not s["queue"] and not s["notes"]
print("run4 ok: source on request, question answered, daily brief sent")

# Run 5: a reply to the brief with feedback becomes a standing instruction; /sources gives brief links
brief_mid = next(mid for m, p, mid in SENT if "Example" in p.get("text", ""))
user_msg("less SEC filings please", chat=GROUP, who=JOSH, kind="group", reply_to=brief_mid)
user_msg("/watch Placeholder Inc, Demo Labs", chat=GROUP, who=JOSH, kind="group")
user_msg("/status", chat=GROUP, who=JOSH, kind="group")
s = run(5)
out = texts()
print("\n".join(out))
assert "Placeholder Inc" in s["watch"]
assert any("AI use today" in o for o in out)
assert s["notes"][0]["t"] == "less SEC filings please", s["notes"]
print("run5 ok")

# State file is encrypted
raw = open(f"{tmp}/state.enc", "rb").read()
assert b"Acme" not in raw and b"Placeholder" not in raw

# Scope migration: a state saved by the old tech terminal gets its tech
# preferences cleared once, keeps its watchlist, moves to one daily brief, and says so.
old = T.load_state()
old.pop("scope", None)
old["profile"] = "tech founder"
old["notes"] = [{"t": "more AI chips", "ts": 0}]
old["brief_hours"] = [8, 10, 12, 14, 16, 18, 20, 22]
old["queue"] = [{"h": "old tech story", "ts": CLOCK["now"], "score": 6}]
old["owners"] = []
old["chat_id"] = 42
T.save_state(old)
user_msg("/here", chat=GROUP, who=42, kind="group")  # old DM user (id 42) can still move it
s = run(5)
assert s["chat_id"] == GROUP and s["owners"] == [42], (s["chat_id"], s["owners"])
out = texts()
assert s["scope"] == T.SCOPE and not s["notes"] and not s["queue"] and s["profile"] == ""
assert s["brief_hours"] == T.DEFAULT_BRIEF_HOURS and "Placeholder Inc" in s["watch"]
assert any("only speaks up" in o for o in out), out
s = run(5)
assert not any("only speaks up" in t for t in texts())
print("run6 ok: scope migration")

print("\nALL TESTS PASSED")
