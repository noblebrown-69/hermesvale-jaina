#!/usr/bin/env python3
"""Weekly: polite refresh of the Wowhead and guide pages behind Jaina's knowledge base.
Caches pages (ETag / If-Modified-Since), >= 2 s between requests, respects robots.txt.
Writes knowledge/live/cache/weekly/*.txt and knowledge/live/UPDATES.log only. knowledge/live/ is
not distribution-owned, so `hermes profile update` keeps it. Pages cached by older versions under
knowledge/cache/weekly/ are still searched by kb_search.sh."""
import html, os, re, sys, time, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jaina_kb_fetch import fetch

# This profile's folder is the parent of scripts/, so the scripts work under any profile name or HERMES_HOME.
PROFILE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
K = os.path.join(PROFILE, "knowledge")
CACHE = os.path.join(K, "live", "cache", "weekly")
RAW = os.path.join(os.path.dirname(K), "cache", "kb-raw", "weekly")  # raw HTML kept outside knowledge/ so grep does not hit page scripts/comments
LOG = os.path.join(K, "live", "UPDATES.log")

PAGES = [
    "https://www.wowhead.com/forever/news",
    "https://www.wowhead.com/forever/news/whats-new-and-whats-the-same-in-wow-forever-383712",
    "https://www.wowhead.com/classic/npc=3432/mankrik",
    "https://www.wowhead.com/classic/npc=10668/beaten-corpse",
    "https://www.wowhead.com/classic/quest=4921/lost-in-battle",
    "https://classicwowforever.com/zones/",
    "https://classicwowforever.com/boats-and-zeppelins/",
    "https://classicwowforever.com/class-guides/warrior/",
    "https://classicwowforever.com/guides/wow-forever-dungeons-by-level/",
    "https://classicwowforever.com/milestones/",
    "https://classicwowforever.com/professions/",
    "https://foreverdb.net/class/Warrior/arms",
    "https://foreverdb.net/quests",
    "https://foreverdb.net/trainers",
]


def log(msg):
    os.makedirs(CACHE, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [weekly] {msg}\n")


def to_text(t):
    m = re.search(r'WH\.markup\.printHtml\("(.*?)",\s*"', t, re.S)
    extra = ""
    if m:
        try:
            extra = m.group(1).encode().decode("unicode_escape", "ignore")
        except Exception:
            extra = m.group(1)
        extra = re.sub(r"\[/?[a-z]+[^\]]*\]", " ", extra)
    t = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", t)
    t = re.sub(r"(?s)<[^>]+>", "\n", t)
    lines = [l.strip() for l in html.unescape(t + "\n" + extra).splitlines() if l.strip()]
    return "\n".join(lines)


def slug(url):
    return re.sub(r"[^a-z0-9]+", "_", url.split("://", 1)[1].lower()).strip("_")[:90]


def main():
    os.makedirs(CACHE, exist_ok=True)
    counts = {}
    details = []
    for url in PAGES:
        status, text, note = fetch(url, RAW)
        counts[status] = counts.get(status, 0) + 1
        if text and status in ("new", "changed"):
            os.makedirs(CACHE, exist_ok=True)
            with open(os.path.join(CACHE, slug(url) + ".txt"), "w") as f:
                f.write(f"Source: {url}\nFetched: {time.strftime('%Y-%m-%d %H:%M')}\n\n" + to_text(text))
        details.append(f"{status}: {url} ({note})")
    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
    log(f"{len(PAGES)} pages; {summary}")
    for d in details:
        log("  " + d)
    print(f"{len(PAGES)} pages; {summary}")
    for d in details:
        print("  " + d)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("ERROR " + traceback.format_exc().replace("\n", " | "))
        raise
