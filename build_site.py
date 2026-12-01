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

# CLAUDE TRANSLATION (needs an API key: GitHub > Settings > Secrets > ANTHROPIC_API_KEY)
# Posts and stories in Russian or Ukrainian are translated into English automatically.
# Without a key, those items get a free "Translate" link instead.
# Each item is only sent to Claude once; results are saved in cache/.
CLAUDE_MODEL = "claude-haiku-5-5"
SUMMARIZE_ENGLISH = False  # True = ALSO write short summaries of English stories (costs more)
MAX_NEW_SUMMARIES = 80     # cap per hourly run, to keep costs predictable

# WEEKLY EMAIL: your Buttondown username (buttondown.com). Leave "" to hide the signup box.
BUTTONDOWN_USERNAME = ""

# ASK AI: the web address of your Cloudflare Worker (see README). Leave "" to hide the box.
ASK_AI_URL = ""

# TERRITORY MAP
# Front-line history from DeepState (Ukrainian open-source mapping group), one map per month,
# drawn over region borders from geoBoundaries (open data). Set to False to skip the map.
MAP_ENABLED = True
UKRAINE_KM2 = 603_550      # Ukraine's internationally recognized area, including Crimea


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


def is_foreign(text):
    """True if most letters are Cyrillic (Russian or Ukrainian)."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    cyrillic = sum(1 for c in letters if "Ѐ" <= c <= "ӿ")
    return cyrillic / len(letters) > 0.3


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


def ask_claude(item, api_key, mode):
    if mode == "translate":
        prompt = (
            "Translate the post or news item below into clear English for a neutral news-monitoring "
            "website about the Russia–Ukraine war. If it is longer than about 120 words, instead give a "
            "faithful 3–4 sentence English summary. Keep names, places, numbers and who-said-what exact. "
            "Do not add facts, context or opinions. Reply with the English text only.\n\n"
            f"Source: {item['source']}\nText: {item['text'][:3000] or item['title']}"
        )
    else:
        prompt = (
            "You write for a neutral news-monitoring website about the Russia–Ukraine war. "
            "In 2–3 plain English sentences, summarize the item below using ONLY the information in it. "
            "Attribute every claim to whoever makes it (for example: 'Russia's defence ministry said...'). "
            "Do not add facts, context or opinions.\n\n"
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
        print("No ANTHROPIC_API_KEY set: Russian/Ukrainian items get a Translate link instead.")
        return
    cache, new, live = load_cache(), 0, set()
    # translations first (they matter most), then optional English summaries
    for item in sorted(items, key=lambda i: not i["foreign"]):
        if item["foreign"]:
            mode, label = "translate", "Translated by Claude"
        elif SUMMARIZE_ENGLISH:
            mode, label = "summary", "Summary by Claude"
        else:
            continue
        key = mode + "|" + item["link"]
        live.add(key)
        if key not in cache and new < MAX_NEW_SUMMARIES:
            try:
                cache[key] = ask_claude(item, api_key, mode)
                new += 1
            except Exception as e:
                print("  Claude request failed:", e)
        if key in cache:
            item["summary"], item["ai"] = cache[key], label
    save_cache({k: v for k, v in cache.items() if k in live})   # drop items no longer on the site
    print(f"Claude: {new} new translations/summaries")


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
                "foreign": is_foreign(it["title"] + " " + it["text"]),
            })
    return out


def name_handle(url):
    return url.rstrip("/").rsplit("/", 1)[-1]


# =============================================================================
# 7. TERRITORY MAP: one front-line snapshot per month
# =============================================================================
# DeepState labels its map areas in Ukrainian (later also English). We sort them:
OCCUPIED_WORDS = ["окупов", "ордло", "крим", "зайнят", "захопл", "occupied", "crimea", "cadr", "calr"]
CONTESTED_WORDS = ["під питанням", "сір", "unknown", "contested", "grey", "gray"]
SKIP_WORDS = ["придністров", "transnistr", "звільн", "liberat", "зсу", "ukrainian forces", "deoccup"]

MAP_HISTORY_URL = "https://deepstatemap.live/api/history/public"
MAP_SNAPSHOT_URL = "https://deepstatemap.live/api/history/{}/geojson"
BOUNDARIES_API = "https://www.geoboundaries.org/api/current/gbOpen/UKR/ADM1/"
MAP_CACHE = os.path.join(HERE, "cache", "map")
SIMPLIFY = 0.01            # degrees (~1 km): smaller = more detail but bigger file


def simplify(points, eps=SIMPLIFY):
    """Ramer–Douglas–Peucker line simplification (drops points that barely change the shape)."""
    if len(points) < 5:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = points[a], points[b]
        dx, dy = x2 - x1, y2 - y1
        norm = (dx * dx + dy * dy) ** 0.5
        far, far_d = None, eps
        for i in range(a + 1, b):
            x, y = points[i]
            if norm < 1e-12:   # closed ring: start = end, so measure distance to that point
                d = ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
            else:
                d = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / norm
            if d > far_d:
                far, far_d = i, d
        if far is not None:
            keep[far] = True
            stack += [(a, far), (far, b)]
    return [p for p, k in zip(points, keep) if k]


def polygons_of(geom):
    """Any GeoJSON geometry -> list of polygons; polygon = list of rings; ring = [[lon, lat], ...]."""
    if not geom:
        return []
    t = geom.get("type")
    if t == "Polygon":
        return [geom["coordinates"]]
    if t == "MultiPolygon":
        return geom["coordinates"]
    if t == "GeometryCollection":
        return [p for g in geom.get("geometries", []) for p in polygons_of(g)]
    return []                                   # points and lines are ignored


def compact(polys):
    """Simplify and round to ~100 m, storing each ring as a flat list [lon, lat, lon, lat, ...]."""
    out = []
    for poly in polys:
        rings = []
        for ring in poly:
            pts = simplify([(p[0], p[1]) for p in ring])
            if len(pts) >= 4:
                rings.append([round(v, 3) for p in pts for v in p])
        if rings:
            out.append(rings)
    return out


def area_km2(polys, cell=0.02):
    """Area of the union of polygons, by filling a fine grid (handles overlaps and holes)."""
    from math import cos, radians
    filled = set()
    for poly in polys:
        ys = [poly[0][i] for i in range(1, len(poly[0]), 2)]
        for row in range(int(min(ys) / cell), int(max(ys) / cell) + 1):
            y = (row + 0.5) * cell
            xs = []
            for ring in poly:
                pts = list(zip(ring[0::2], ring[1::2]))
                for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
                    if (y1 > y) != (y2 > y):
                        xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for xa, xb in zip(xs[0::2], xs[1::2]):
                for col in range(int(xa / cell + 0.5), int(xb / cell + 0.5)):
                    filled.add((row, col))
    return sum((cell * 111.32 * cos(radians((r + 0.5) * cell))) * (cell * 110.57) for r, _ in filled)


def classify(name):
    n = (name or "").lower()
    if any(w in n for w in SKIP_WORDS):
        return None
    if any(w in n for w in CONTESTED_WORDS):
        return "con"
    if any(w in n for w in OCCUPIED_WORDS):
        return "occ"
    return None


def load_snapshot(snap_id, names_seen):
    path = os.path.join(MAP_CACHE, f"{snap_id}.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    gj = json.loads(download(MAP_SNAPSHOT_URL.format(snap_id)))
    groups = {"occ": [], "con": []}
    for feat in gj.get("features", []):
        name = (feat.get("properties") or {}).get("name", "")
        names_seen[name] = names_seen.get(name, 0) + 1
        kind = classify(name)
        if kind:
            groups[kind] += polygons_of(feat.get("geometry"))
    snap = {"occ": compact(groups["occ"]), "con": compact(groups["con"])}
    snap["km2"] = round(area_km2(snap["occ"]))
    os.makedirs(MAP_CACHE, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snap, f)
    return snap


def load_base():
    path = os.path.join(MAP_CACHE, "base.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    info = json.loads(download(BOUNDARIES_API))
    gj = json.loads(download(info["simplifiedGeometryGeoJSON"]))
    base = [{"name": (f.get("properties") or {}).get("shapeName", ""), "p": compact(polygons_of(f.get("geometry")))}
            for f in gj["features"]]
    os.makedirs(MAP_CACHE, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(base, f)
    return base


def build_map(problems):
    if not MAP_ENABLED:
        return None
    print("Building territory map...")
    try:
        base = load_base()
        history = json.loads(download(MAP_HISTORY_URL))
    except Exception as e:
        problems.append(f"Territory map: {e}")
        return None
    # keep the last update of each month
    last_of_month = {}
    for entry in sorted(history, key=lambda e: e.get("createdAt", "")):
        if entry.get("status") is False or not entry.get("createdAt"):
            continue
        last_of_month[entry["createdAt"][:7]] = entry
    frames, names_seen = [], {}
    for month, entry in sorted(last_of_month.items()):
        try:
            snap = load_snapshot(entry["id"], names_seen)
        except Exception as e:
            problems.append(f"Map snapshot {month}: {e}")
            continue
        frames.append({"m": month, "date": entry["createdAt"][:10], "km2": snap["km2"],
                       "pct": round(100 * snap["km2"] / UKRAINE_KM2, 2), "occ": snap["occ"], "con": snap["con"]})
    if names_seen:   # printed in the GitHub log so you can check which labels were counted
        print("  DeepState area labels this run:", sorted(names_seen, key=names_seen.get, reverse=True)[:25])
    print(f"  {len(frames)} monthly maps")
    return {"base": base, "frames": frames,
            "credit": [["DeepState", "https://deepstatemap.live/en"],
                       ["geoBoundaries (ODbL)", "https://www.geoboundaries.org"]]} if frames else None


def build():
    cutoff = datetime.now(timezone.utc) - timedelta(hours=HOURS_BACK)
    seen, problems = set(), []

    news = collect(NEWS_SOURCES, "news", cutoff, seen, problems)

    tg = [(side, name, "https://t.me/s/" + handle, False) for name, handle, side in TELEGRAM_CHANNELS]
    official = collect(tg, "telegram", cutoff, seen, problems)
    official += collect([(side, n, u, f) for n, u, side, f in OFFICIAL_FEEDS], "official", cutoff, seen, problems)

    add_summaries(official + news)
    territory_map = build_map(problems)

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
        "map": territory_map,      # written to its own file, map.json, because it's large
        "config": {"newsletter": BUTTONDOWN_USERNAME.strip(), "ask_url": ASK_AI_URL.strip()},
    }


def write_site(data, out_dir=os.path.join(HERE, "public")):
    with open(os.path.join(HERE, "template.html"), encoding="utf-8") as f:
        template = f.read()
    os.makedirs(out_dir, exist_ok=True)
    data = dict(data)
    territory_map = data.pop("map", None)
    data["has_map"] = bool(territory_map)
    if territory_map:
        with open(os.path.join(out_dir, "map.json"), "w", encoding="utf-8") as f:
            json.dump(territory_map, f, separators=(",", ":"))
    # "<\/" stops a headline containing "</script>" from breaking the page
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = template.replace("/*__DATA__*/null", blob)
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
