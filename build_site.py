"""
RUSSIA–UKRAINE MONITOR: site builder
====================================
This program builds the whole website. Each time it runs it:

  1. Downloads news feeds (Ukrainian, Russian, neighboring countries, US/international)
  2. Downloads leaders' and officials' posts (Telegram channels, Trump's Truth Social, the Kremlin)
  3. Keeps what's recent and relevant, and tags each item (strikes, front line, diplomacy...)
  4. (Optional) asks Claude for a short, neutral summary of each item, in English
  5. Adds the hand-maintained trackers from data/trackers.json (history, casualties, territory, timeline)
  6. Puts it all into template.html and saves the finished site to public/index.html

On GitHub, a "workflow" (.github/workflows/update.yml) runs this every hour and publishes
the public/ folder as your live website. On your own computer:

    python3 build_site.py          # build the site
    python3 build_site.py --open   # build it and open it in your browser

Only Python 3 is needed: everything below is built into Python.
"""

import html
import json
import os
import re
import sys
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

HERE = os.path.dirname(os.path.abspath(__file__))


# =============================================================================
# 1. SETTINGS: the part you'll edit most
# =============================================================================

HOURS_BACK = 48           # show items from the last 48 hours
MAX_PER_SOURCE = 12       # at most this many stories per source
EXCERPT_CHARS = 300       # length of the short excerpt shown under each headline

# A story from a general news site only counts if it mentions one of these.
# (Lowercase. Short stems like "ukrain" match "Ukraine", "Ukrainian", "украин..." etc.)
KEYWORDS = [
    # places & people
    "ukrain", "kyiv", "kiev", "russia", "kremlin", "moscow", "putin", "zelensk",
    "donbas", "donetsk", "luhansk", "crimea", "kharkiv", "odesa", "odessa",
    "zaporizh", "kherson", "dnipro", "sumy", "pokrovsk", "kostiantynivka", "kupiansk",
    "lavrov", "peskov", "medvedev", "sybiha", "umerov", "syrskyi", "witkoff", "kushner",
    "belarus", "lukashenko",
    # war actions & threats
    "missile", "drone", "shahed", "air raid", "air alert", "glide bomb", "airstrike",
    "air strike", "shelling", "ballistic", "oreshnik", "nuclear", "mobiliz", "conscript",
    "prisoner exchange", "ceasefire", "peace talks", "peace plan", "sanction", "shadow fleet",
    # Russian & Ukrainian spellings
    "украин", "україн", "росси", "росі", "путин", "путін", "зеленск", "зеленськ",
    "киев", "київ", "ракет", "дрон", "бпла", "тривог", "удар",
]

# Each story gets every tag whose words appear in it. Readers filter by these on the site.
TAGS = {
    "Strikes & air raids": ["strike", "missile", "drone", "shahed", "air raid", "air alert",
                            "bomb", "attack", "shelling", "explosion", "ballistic", "oreshnik",
                            "air defen", "intercept", "refinery", "power plant", "blackout",
                            "energy facilit", "ракет", "бпла", "тривог", "удар", "атак",
                            " каб ", "бомб", "шахед", "обстріл", "обстрел", "вибух", "взрыв"],
    "Front line": ["front", "offensive", "troops", "captured", "seized", "advance", "assault",
                   "pokrovsk", "kostiantynivka", "kupiansk", "siversk", "huliaipole", "kursk",
                   "brigade", "general staff", "losses", "casualties", "killed in action",
                   "mobiliz", "фронт", "наступ"],
    "Diplomacy & meetings": ["talks", "meeting", " met ", "meets", "summit", "negotiat", "peace",
                             "ceasefire", "envoy", "witkoff", "kushner", "rubio", "umerov",
                             "phone call", "spoke with", "prisoner exchange", "security guarantee",
                             "переговор", "зустріч", "встреч"],
    "Sanctions & economy": ["sanction", "oil", " gas", "tariff", "frozen assets", "budget",
                            "price cap", "shadow fleet", "export", "economy", "loan", "aid package",
                            "санкц"],
    "Threats & nuclear": ["nuclear", "threat", "warn", "escalat", "nato", "belarus", "sabotage",
                          "airspace", "hybrid", "ядер", "загроз", "угроз"],
}


def google_news(query):
    """Any Google News search can be read as a feed. `when:2d` = last 2 days."""
    return ("https://news.google.com/rss/search?q=" + quote_plus(query + " when:2d")
            + "&hl=en-US&gl=US&ceid=US:en")


# NEWS SOURCES: (group shown on the site, source name, feed address, keyword-filter?)
# filter=True  -> keep only stories matching KEYWORDS (use for general news sites)
# filter=False -> keep everything (the feed or search is already on topic)
NEWS_SOURCES = [
    ("Ukraine", "Ukrainska Pravda", "https://www.pravda.com.ua/eng/rss/", False),
    ("Ukraine", "Kyiv Independent", google_news("site:kyivindependent.com"), False),
    ("Ukraine", "Ukrinform", google_news("site:ukrinform.net"), False),

    ("Russia", "TASS (state)", "https://tass.com/rss/v2.xml", True),
    ("Russia", "RIA Novosti (state, in Russian)", "https://ria.ru/export/rss2/archive/index.xml", True),
    ("Russia", "Meduza (independent, in exile)", "https://meduza.io/rss/en/all", True),
    ("Russia", "The Moscow Times (independent)", "https://www.themoscowtimes.com/rss/news", True),

    ("Neighbors", "Notes from Poland", "https://notesfrompoland.com/feed/", True),
    ("Neighbors", "ERR News (Estonia)", "https://news.err.ee/rss", True),
    ("Neighbors", "Baltics, Moldova, Romania, Finland, Belarus",
     google_news("(Ukraine OR Russia) (Lithuania OR Latvia OR Moldova OR Romania OR Finland OR Belarus OR Hungary OR Slovakia)"), False),

    ("United States", "US government actions",
     google_news('(White House OR "State Department" OR Pentagon OR Congress OR Treasury) (Ukraine OR Russia)'), False),
    ("United States", "Trump meetings & calls",
     google_news("Trump (Putin OR Zelensky) (meeting OR call OR talks OR summit)"), False),
    ("United States", "NPR World", "https://feeds.npr.org/1004/rss.xml", True),

    ("International", "BBC Europe", "https://feeds.bbci.co.uk/news/world/europe/rss.xml", True),
    ("International", "Putin & Zelensky meetings",
     google_news("(Putin OR Zelensky) (met OR meeting OR summit OR visit)"), False),
]

# LEADERS & OFFICIALS: Telegram channels (public ones have a web preview at t.me/s/NAME)
TELEGRAM_CHANNELS = [
    # (display name, channel handle, side)
    ("Volodymyr Zelensky", "V_Zelenskiy_official", "Ukraine"),
    ("Ukrainian Air Force: air raids, missiles, drones", "kpszsu", "Ukraine"),
    ("Russian Ministry of Defence", "mod_russia", "Russia"),
    ("Dmitry Medvedev", "medvedev_telegram", "Russia"),
]

# Other official feeds: (display name, feed, side, keyword-filter?)
OFFICIAL_FEEDS = [
    ("Donald Trump, Truth Social (via trumpstruth.org archive)", "https://trumpstruth.org/feed", "United States", True),
    ("Kremlin (Putin's office)", "http://en.kremlin.ru/events/president/news/feed", "Russia", True),
    ("White House", google_news("site:whitehouse.gov (Ukraine OR Russia)"), "United States", False),
]

# OPTIONAL CLAUDE SUMMARIES
# If an Anthropic API key is set (on GitHub: Settings > Secrets > ANTHROPIC_API_KEY),
# each new item gets a 2–3 sentence neutral summary, translated into English.
# Summaries are saved in cache/ so each item is only summarized once.
CLAUDE_MODEL = "claude-haiku-5-5"
MAX_NEW_SUMMARIES = 60    # cap per run, to keep costs predictable


# =============================================================================
# 2. DOWNLOADING
# =============================================================================

def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (RussiaUkraineMonitor)"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read()


# =============================================================================
# 3. READING FEEDS AND TELEGRAM PAGES
# =============================================================================

def parse_date(text):
    if not text:
        return None
    text = text.strip()
    try:
        d = parsedate_to_datetime(text)                          # RSS style
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))  # Atom/ISO style
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def clean_text(raw):
    """Removes HTML tags and extra spaces from a feed's description."""
    text = re.sub(r"<br\s*/?>", " ", raw or "")
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def shorten(text, limit=EXCERPT_CHARS):
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "…"


def parse_feed(raw):
    """RSS or Atom -> list of {title, link, date, text, outlet}."""
    root = ET.fromstring(raw)
    items = []
    for it in root.iter("item"):                                  # RSS
        items.append({
            "title": clean_text(it.findtext("title")),
            "link": (it.findtext("link") or "").strip(),
            "date": parse_date(it.findtext("pubDate")),
            "text": clean_text(it.findtext("description")),
            "outlet": (it.findtext("source") or "").strip(),     # Google News names the real outlet here
        })
    atom = "{http://www.w3.org/2005/Atom}"
    for e in root.iter(atom + "entry"):                           # Atom
        link = e.find(atom + "link")
        items.append({
            "title": clean_text(e.findtext(atom + "title")),
            "link": link.get("href", "") if link is not None else "",
            "date": parse_date(e.findtext(atom + "published") or e.findtext(atom + "updated")),
            "text": clean_text(e.findtext(atom + "summary") or e.findtext(atom + "content")),
            "outlet": "",
        })
    return items


def parse_telegram(page_html, handle):
    """Reads posts from a public channel's web preview (https://t.me/s/HANDLE)."""
    posts = []
    for chunk in page_html.split('data-post="')[1:]:
        post_id = chunk.split('"', 1)[0]                           # e.g. "kpszsu/90701"
        m = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', chunk, re.S)
        if not m:
            continue                                               # photo/video with no caption
        text = clean_text(m.group(1))
        t = re.search(r'<time[^>]*datetime="([^"]+)"', chunk)
        posts.append({
            "title": shorten(text, 140),
            "link": "https://t.me/" + post_id,
            "date": parse_date(t.group(1)) if t else None,
            "text": text,
            "outlet": "@" + handle,
        })
    return posts


# =============================================================================
# 4. FILTERING AND TAGGING
# =============================================================================

def matches(item, words):
    blob = " " + (item["title"] + " " + item["text"]).lower() + " "
    return any(w in blob for w in words)


def tags_for(item):
    return [tag for tag, words in TAGS.items() if matches(item, words)]


def is_recent(item, cutoff):
    return item["date"] is None or item["date"] >= cutoff


# =============================================================================
# 5. OPTIONAL: CLAUDE SUMMARIES
# =============================================================================

CACHE_FILE = os.path.join(HERE, "cache", "summaries.json")


def load_cache():
    try:
        with open(CACHE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_cache(cache):
    os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)


def ask_claude(item, api_key):
    prompt = (
        "You write for a neutral news-monitoring website about the Russia–Ukraine war. "
        "In 2–3 plain English sentences, summarize the item below using ONLY the information in it. "
        "Attribute every claim to whoever makes it (for example: 'Russia's defence ministry said...'). "
        "Translate if it is not in English. Do not add facts, context or opinions.\n\n"
        f"Source: {item['source']}\nTitle: {item['title']}\nText: {item['text'][:2500]}"
    )
    body = json.dumps({"model": CLAUDE_MODEL, "max_tokens": 250,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        reply = json.loads(r.read())
    return "".join(part.get("text", "") for part in reply.get("content", [])).strip()


def add_summaries(items):
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        return
    cache, new = load_cache(), 0
    for item in items:
        key = item["link"]
        if key in cache:
            item["summary"] = cache[key]
        elif new < MAX_NEW_SUMMARIES:
            try:
                item["summary"] = cache[key] = ask_claude(item, api_key)
                new += 1
            except Exception as e:
                print("  summary failed:", e)
    # keep the cache from growing forever: only keep items still on the site
    live = {i["link"] for i in items}
    save_cache({k: v for k, v in cache.items() if k in live})
    print(f"Claude summaries: {new} new")


# =============================================================================
# 6. COLLECT EVERYTHING
# =============================================================================

def collect(sources, kind, cutoff, seen, problems):
    """Downloads a list of sources and returns cleaned, filtered, tagged items."""
    out = []
    for group, name, url, use_filter in sources:
        print(f"Checking {name}...")
        try:
            if kind == "telegram":
                items = parse_telegram(download(url).decode("utf-8", "replace"), name_handle(url))
            else:
                items = parse_feed(download(url))
        except Exception as e:                 # one broken source never stops the build
            problems.append(f"{name}: {e}")
            continue
        kept = []
        for it in items:
            key = re.sub(r"\W+", "", it["title"].lower())[:70]
            if not it["title"] or key in seen or not is_recent(it, cutoff):
                continue
            if use_filter and not matches(it, KEYWORDS):
                continue
            seen.add(key)
            kept.append(it)
        kept.sort(key=lambda i: i["date"].timestamp() if i["date"] else 0, reverse=True)
        for it in kept[:MAX_PER_SOURCE]:
            out.append({
                "group": group,
                "source": it["outlet"] if it["outlet"] and kind == "news" else name,
                "via": name if it["outlet"] and kind == "news" else "",
                "title": it["title"],
                "link": it["link"],
                "date": it["date"].isoformat() if it["date"] else None,
                "text": it["text"],
                "excerpt": shorten(it["text"]) if it["text"] != it["title"] else "",
                "tags": tags_for(it),
            })
    return out


def name_handle(url):
    return url.rstrip("/").rsplit("/", 1)[-1]


def build():
    cutoff = datetime.now(timezone.utc) - timedelta(hours=HOURS_BACK)
    seen, problems = set(), []

    news = collect(NEWS_SOURCES, "news", cutoff, seen, problems)

    tg = [(side, name, "https://t.me/s/" + handle, False) for name, handle, side in TELEGRAM_CHANNELS]
    official = collect(tg, "telegram", cutoff, seen, problems)
    official += collect([(side, n, u, f) for n, u, side, f in OFFICIAL_FEEDS], "official", cutoff, seen, problems)

    add_summaries(official + news)

    by_time = lambda i: i["date"] or ""
    news.sort(key=by_time, reverse=True)
    official.sort(key=by_time, reverse=True)
    for item in news + official:
        item.pop("text", None)                 # full text was only needed for summaries

    with open(os.path.join(HERE, "data", "trackers.json"), encoding="utf-8") as f:
        trackers = json.load(f)

    return {
        "generated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "trackers": trackers,
        "news": news,
        "official": official,
        "problems": problems,
    }


def write_site(data, out_dir=os.path.join(HERE, "public")):
    with open(os.path.join(HERE, "template.html"), encoding="utf-8") as f:
        template = f.read()
    # "<\/" stops a headline containing "</script>" from breaking the page
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = template.replace("/*__DATA__*/null", blob)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    with open(os.path.join(out_dir, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return path


if __name__ == "__main__":
    site = build()
    path = write_site(site)
    print(f"\nBuilt {path}: {len(site['news'])} stories, {len(site['official'])} official posts, "
          f"{len(site['problems'])} sources failed")
    if "--open" in sys.argv:
        webbrowser.open("file://" + path)
