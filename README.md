# Russia–Ukraine Monitor

A public website that updates itself every hour with:

- **News wire**: Ukrainian, Russian (state and independent), neighboring-country, US and international coverage, tagged by topic (strikes & air raids, front line, diplomacy & meetings, sanctions & economy, threats & nuclear)
- **Leaders & officials**: Zelensky's Telegram, the Ukrainian Air Force's air-raid and missile alerts, Russia's defense ministry, Medvedev, Trump's Truth Social, the Kremlin and the White House
- **Trackers** you update by hand: quick history, casualties, territory and a timeline

It costs nothing to host. The optional AI summaries cost a small amount on your Anthropic API account.

---

## What each file does

| File | What it is | How often you'll touch it |
|---|---|---|
| `build_site.py` | The program. It collects feeds and posts, filters and tags them, and builds the page | When you add sources or keywords (section 1, "SETTINGS") |
| `template.html` | The page's design and layout (HTML + CSS + a little JavaScript) | When you want to change the look |
| `data/trackers.json` | Casualty numbers, territory, history, timeline and the "where things stand" line | Weekly, or when big news breaks |
| `.github/workflows/update.yml` | Tells GitHub to run the program every hour and publish the result | Never |
| `public/` | The finished website (created by the program; don't edit by hand) | Never |

---

## Put it online (about 15 minutes, once)

1. **Make a GitHub account** at github.com if you don't have one.
2. **Create a repository**: click **+ → New repository**, name it (for example `ukraine-monitor`), set it to **Public**, and click **Create**.
3. **Upload the files**: on the new repo's page click **uploading an existing file**, drag in everything from this folder, *including the `.github` folder*, and click **Commit changes**.
   - On a Mac, folders that start with a dot are hidden. Press **Cmd + Shift + .** in Finder to show them.
4. **Turn on the website**: go to **Settings → Pages**, and under "Build and deployment" set **Source = GitHub Actions**.
5. **Run it the first time**: go to the **Actions** tab → **Update site** → **Run workflow**. After a minute or two you'll see a green check.
6. **Your site is live** at `https://YOUR-USERNAME.github.io/ukraine-monitor/`. It rebuilds itself every hour from then on.

### Optional: add Claude summaries
Without them, each story shows the publisher's own short excerpt. With them, each story and post gets a neutral 2–3 sentence summary in English, including translations of Russian and Ukrainian posts.

1. Get an API key at console.anthropic.com.
2. In your repo: **Settings → Secrets and variables → Actions → New repository secret**. Name it `ANTHROPIC_API_KEY` and paste the key.
3. Done. The next hourly run uses it. (Never paste the key into a file.)

### Make it findable
- Search engines will find it over time. To speed that up, add the URL in Google Search Console (search.google.com/search-console).
- For a custom name like `ukrainemonitor.org`: buy the domain, then add it under **Settings → Pages → Custom domain**.

---

## Run it on your own computer

```
cd path/to/ukraine-monitor
python3 build_site.py --open
```

This builds `public/index.html` and opens it in your browser. It's handy for testing changes before uploading them.

---

## Common changes

**Add a news source.** In `build_site.py`, add a line to `NEWS_SOURCES`:
```python
("Neighbors", "Kyiv Post", google_news("site:kyivpost.com"), False),
```
Any site works through `google_news("site:...")`, even sites without their own feed.

**Add a Telegram channel.** Find a public channel's handle (the part after `t.me/`) and add it to `TELEGRAM_CHANNELS`:
```python
("Andrii Sybiha, Foreign Minister", "HANDLE_HERE", "Ukraine"),
```

**Track a new word** (a town, a weapon, a person): add it in lowercase to `KEYWORDS`, and to a topic in `TAGS` if it should get a topic label.

**Update casualties or territory**: edit the number, its `asof` date and its source link in `data/trackers.json`. Updating all three together keeps every figure honest.

**Add a timeline entry**: copy a line in `timeline`, then change the date (`"2026-12-01"`, or `"2026-12"` if you only know the month), category (`war`, `diplomacy`, `us`, `civilians`, `politics`), text and source.

---

## Things to know

- **Copyright.** The site shows headlines, the short excerpts publishers put in their own feeds, and original summaries, and always links to the full story. Copying whole articles onto a public site would infringe the publishers' copyright.
- **X / Twitter** posts aren't included, because X's API is paid. The same leaders post the same statements on Telegram and Truth Social, which are included.
- **If a source breaks** (sites change their feed addresses), the rest of the site still builds. Failed sources are listed at the bottom of the page under "Sources that did not load".
- **GitHub pauses hourly runs** if a repository has no activity for 60 days. Any edit (for example, updating `trackers.json`) resets that clock.
