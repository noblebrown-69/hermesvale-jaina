#!/usr/bin/env python3
"""Daily: pull WoW Forever news/patch notes from Blizzard and Wowhead.

New items are appended to knowledge/live/patch-updates.md, which the distribution does not own,
so `hermes profile update` never wipes them. The shipped knowledge/patch-notes.md is the
baseline and is only read (to skip items it already lists). The run is logged to
knowledge/live/UPDATES.log. Prints a one-line summary plus any new items, for manual runs;
cron output is delivered locally and never messaged."""
import html, os, re, sys, time, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jaina_kb_fetch import fetch

# This profile's folder is the parent of scripts/, so the scripts work under any profile name or HERMES_HOME.
PROFILE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
K = os.path.join(PROFILE, "knowledge")
CACHE = os.path.join(os.path.dirname(K), "cache", "kb-raw", "daily")  # raw HTML outside knowledge/
BASE = os.path.join(K, "patch-notes.md")  # shipped baseline, read only
LIVE = os.path.join(K, "live")
PN = os.path.join(LIVE, "patch-updates.md")  # cron output, not distribution-owned
LOG = os.path.join(LIVE, "UPDATES.log")
BLIZZ = "https://worldofwarcraft.blizzard.com/en-us/news"
WOWHEAD = "https://www.wowhead.com/forever/news"


def ensure_live():
    os.makedirs(os.path.join(LIVE, "cache", "weekly"), exist_ok=True)


def log(msg):
    ensure_live()
    with open(LOG, "a") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [daily] {msg}\n")


def text_lines(t):
    t = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", t)
    t = re.sub(r"(?s)<[^>]+>", "\n", t)
    return [l.strip() for l in html.unescape(t).splitlines() if l.strip()]


def blizzard_items(t):
    lines = text_lines(t)
    items = []
    for i, l in enumerate(lines):
        if "Forever" in l and i + 1 < len(lines) and len(l) < 160:
            desc = lines[i + 1] if i + 1 < len(lines) else ""
            if l.startswith("Here you will find") or l in ("News",):
                continue
            if re.fullmatch(r"[\d,]+|\d+ (days?|weeks?|months?) ago|a month ago", desc):
                desc = ""
            if l not in [x[0] for x in items]:
                items.append((l, desc[:220]))
    return items[:15]


def wowhead_items(t):
    titles = re.findall(r'"title":"([^"]{8,200})"', t)
    out = []
    for x in titles:
        x = html.unescape(x.encode().decode("unicode_escape", "ignore")) if "\\u" in x else html.unescape(x)
        if "Forever" in x and x not in out:
            out.append(x)
    return out[:20]


def main():
    ensure_live()
    today = time.strftime("%Y-%m-%d")
    results = {}
    notes = []
    for name, url, parser in (("Blizzard", BLIZZ, blizzard_items), ("Wowhead", WOWHEAD, wowhead_items)):
        status, text, note = fetch(url, CACHE)
        results[name] = (status, parser(text) if text else [], url)
        notes.append(f"{name}: {status} ({note})")
    os.makedirs(LIVE, exist_ok=True)
    base = open(BASE).read() if os.path.exists(BASE) else ""
    pn = open(PN).read() if os.path.exists(PN) else (
        "# WoW Forever patch and news updates (written by the daily cron)\n\n"
        "Newer than the shipped patch-notes.md baseline. Newest entries first.\n\n"
        "## Changelog of this file\n\n## Entries (newest first)\n")
    known = base + pn
    new_lines = []
    for name, (status, items, url) in results.items():
        for it in items:
            title = it[0] if isinstance(it, tuple) else it
            if title and title not in known:
                line = f"- {name}: {title}"
                if isinstance(it, tuple) and it[1] and it[1] != title:
                    line += f" — {it[1]}"
                new_lines.append(line)
                known += title
    builds = set(re.findall(r"1\.60\.\d+\.\d{5}", " ".join(n for n in new_lines)))
    if new_lines:
        entry = f"\n### {today} - Daily news check\n" + "\n".join(new_lines) + \
                f"\n- Sources: {BLIZZ} , {WOWHEAD}\n"
        marker = "## Entries (newest first)\n"
        if marker in pn:
            pn = pn.replace(marker, marker + entry, 1)
        else:
            pn += "\n" + entry
        cl = "## Changelog of this file\n"
        if cl in pn:
            pn = pn.replace(cl, cl + f"- {today}: daily check added {len(new_lines)} new item(s).\n", 1)
        if builds:
            line = f"Latest build seen by the daily check: **{sorted(builds)[-1]}** ({today})"
            if "Latest build seen by the daily check:" in pn:
                pn = re.sub(r"Latest build seen by the daily check: \*\*[0-9.]+\*\* \([0-9-]+\)", line, pn)
            else:
                pn = pn.replace("Newest entries first.\n", "Newest entries first.\n" + line + "\n", 1)
        ensure_live()
        with open(PN, "w") as f:
            f.write(pn)
    log("; ".join(notes) + f"; new items added: {len(new_lines)}")
    # stdout for manual runs only; cron stdout is not delivered anywhere (deliver=local)
    print("; ".join(notes) + f"; new items added: {len(new_lines)}")
    for n in new_lines:
        print("  " + n)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("ERROR " + traceback.format_exc().replace("\n", " | "))
        raise
