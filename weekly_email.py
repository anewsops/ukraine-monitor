"""
WEEKLY EMAIL BRIEFING
=====================
Run by GitHub every Monday (.github/workflows/weekly.yml). It:
  1. collects the past 7 days of stories and official posts (using build_site.py)
  2. asks Claude to write a neutral briefing from them, with links (or, with no API key,
     makes a plain list of the week's top headlines by topic)
  3. adds the latest tracker figures from data/trackers.json
  4. sends it to your subscribers through Buttondown

SAFETY SWITCH: while SEND_MODE is "draft", the email is saved as a draft in Buttondown
so you can read and edit it before clicking Send. Change it to "send" once you trust it.

Needs GitHub secrets: BUTTONDOWN_API_KEY (required), ANTHROPIC_API_KEY (recommended).
Test it on your computer without sending anything:  python3 weekly_email.py --preview
"""

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

import build_site as site

SEND_MODE = "draft"        # "draft" = you review and send it yourself in Buttondown; "send" = goes out automatically
DAYS = 7


def collect_week():
    site.HOURS_BACK = 24 * DAYS
    site.MAX_PER_SOURCE = 40
    cutoff = datetime.now(timezone.utc) - timedelta(days=DAYS)
    seen, problems = set(), []
    news = site.collect(site.NEWS_SOURCES, "news", cutoff, seen, problems)
    tg = [(side, name, "https://t.me/s/" + handle, False) for name, handle, side in site.TELEGRAM_CHANNELS]
    official = site.collect(tg, "telegram", cutoff, seen, problems)
    official += site.collect([(s, n, u, f) for n, u, s, f in site.OFFICIAL_FEEDS], "official", cutoff, seen, problems)
    return news, official


def tracker_block(t):
    c, r = t["casualties"], t["territory"]
    lines = ["**By the numbers**", "",
             f"- Civilians killed (UN-verified): {c['civilians']['headline']}, as of {c['civilians']['asof']} ([source]({c['civilians']['source'][1]}))"]
    for side, label in (("russia", "Russian military"), ("ukraine", "Ukrainian military")):
        for e in c[side]:
            lines.append(f"- {label}: {e['value']} {e['what']}, per {e['who']}, {e['asof']} ([source]({e['url']}))")
    lines.append(f"- Territory under Russian control: about {r['headline_pct']}%, {r['asof']} ([source]({r['source'][1]}))")
    return "\n".join(lines)


def item_line(i):
    text = i.get("summary") or i.get("excerpt") or ""
    return f"- [{(i['date'] or '')[:10]}] {i['source']}: {i['title']} | {text[:400]} ({i['link']})"


def write_with_claude(news, official, trackers, api_key):
    prompt = (
        "Write this week's email briefing for subscribers of the Russia–Ukraine Monitor, a neutral news-tracking site. "
        "Use ONLY the stories and posts below. Structure, in Markdown:\n"
        "1. A one-paragraph 'The week in brief'.\n"
        "2. Sections '## Diplomacy and meetings', '## Strikes and the front line', '## Sanctions, aid and politics' "
        "(skip a section if nothing happened), each with 3–6 short bullet points.\n"
        "Every bullet must say who reported or claimed it and end with a Markdown link to the source, e.g. ([Reuters](url)). "
        "Treat governments', militaries' and state media's statements as claims, attributed to them. "
        "Translate anything in Russian or Ukrainian. No opinions, predictions or facts that aren't in the material. "
        "Do not include a subject line, greeting or sign-off. Under 600 words.\n\n"
        "STORIES:\n" + "\n".join(item_line(i) for i in news[:250]) +
        "\n\nOFFICIAL POSTS:\n" + "\n".join(item_line(i) for i in official[:80])
    )
    body = json.dumps({"model": site.CLAUDE_MODEL, "max_tokens": 2000,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        out = json.loads(r.read())
    return "".join(p.get("text", "") for p in out.get("content", [])).strip()


def plain_digest(news, official):
    parts = ["Here are the week's most-covered developments, grouped by topic."]
    for tag in site.TAGS:
        hits = [n for n in news if tag in n["tags"]][:6]
        if hits:
            parts.append(f"\n## {tag}\n" + "\n".join(f"- {n['source']}: [{n['title']}]({n['link']})" for n in hits))
    return "\n".join(parts)


def send(subject, body, api_key):
    headers = {"Authorization": f"Token {api_key}", "Content-Type": "application/json"}
    payload = {"subject": subject, "body": body, "status": "draft"}
    if SEND_MODE == "send":
        payload["status"] = "about_to_send"
        headers["X-Buttondown-Live-Dangerously"] = "true"   # Buttondown requires this to send by API
    req = urllib.request.Request("https://api.buttondown.com/v1/emails",
                                 data=json.dumps(payload).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status


def main():
    with open(os.path.join(site.HERE, "data", "trackers.json"), encoding="utf-8") as f:
        trackers = json.load(f)
    news, official = collect_week()
    print(f"Collected {len(news)} stories and {len(official)} official posts from the past {DAYS} days")

    claude_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    main_text = write_with_claude(news, official, trackers, claude_key) if claude_key else plain_digest(news, official)

    site_url = os.environ.get("SITE_URL", "").strip()
    week = datetime.now(timezone.utc).strftime("%b %-d, %Y")
    subject = f"Russia–Ukraine Monitor: the week to {week}"
    body = (main_text + "\n\n" + tracker_block(trackers) + "\n\n---\n\n" +
            (f"Follow it hour by hour at [{site_url}]({site_url}). " if site_url else "") +
            ("This briefing was drafted with AI (Claude) from the linked reporting; check the sources for detail. "
             if claude_key else "") +
            "Casualty and territory figures are contested; each is labeled with who reports it and when.")

    if "--preview" in sys.argv:
        print("\n" + subject + "\n\n" + body)
        return
    key = os.environ.get("BUTTONDOWN_API_KEY", "").strip()
    if not key:
        sys.exit("BUTTONDOWN_API_KEY is not set: add it under GitHub > Settings > Secrets > Actions.")
    print("Buttondown replied", send(subject, body, key), "-", "saved as a draft" if SEND_MODE != "send" else "sending")


if __name__ == "__main__":
    main()
