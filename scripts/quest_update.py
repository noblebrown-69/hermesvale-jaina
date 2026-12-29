#!/usr/bin/env python3
"""Keep the local WoW Forever quest index current with game and QuestieDB updates.

  python3 quest_update.py                 check if due (what the timer runs)
  python3 quest_update.py --now           check now
  python3 quest_update.py --rollback      go back to the previous index
  python3 quest_update.py --accept        apply an update the safety gate refused
  python3 quest_update.py --install-timer [--wow DIR] [--dry-run]

A check is due when the client build in .build.info, the installed QuestieDB
addon or quest_fixes.json changed, or a week has passed. The installed
QuestieDB is used when it is at least as new as the index; otherwise the latest
QuestieDB release on GitHub, verified against its SHA-256. No model is involved.
"""
import argparse, fcntl, glob, hashlib, json, os, re, shutil, sqlite3, subprocess, sys, time, urllib.request

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import quest_index_build as qb

API = "https://api.github.com/repos/Questie/QuestieDB/releases/latest"
DAY = 86400
MAX_REMOVED, MAX_CHANGED = 0.10, 0.50
KEEP_BACKUPS, KEEP_DIFFS, KEEP_LOG, LOG_LINES = 2, 10, 5, 40
FIELDS = {"name": "name", "faction": "faction", "level": "level", "req": "required level", "zone": "zone",
          "start": "quest giver", "end": "turn-in", "text": "objective text", "obj": "objectives",
          "rewards": "rewards", "pre_all": "prerequisites", "pre_any": "prerequisites", "classes": "classes"}
# Field numbers the builder reads. If QuestieDB moves one, the data would be misread.
KEYS = {"quest": {"name": 1, "startedBy": 2, "finishedBy": 3, "requiredLevel": 4, "questLevel": 5, "requiredRaces": 6,
                  "requiredClasses": 7, "objectivesText": 8, "triggerEnd": 9, "objectives": 10, "preQuestGroup": 12,
                  "preQuestSingle": 13, "zoneOrSort": 17, "nextQuestInChain": 22, "reputationReward": 26},
        "npc": {"name": 1, "spawns": 7, "zoneID": 9},
        "item": {"name": 1, "npcDrops": 2, "objectDrops": 3, "questRewards": 6, "vendors": 14},
        "object": {"name": 1, "spawns": 4, "zoneID": 5}}


class Refused(Exception): pass

def say(*a): print(*a, flush=True)
def sha(b): return hashlib.sha256(b).hexdigest()
def ver(v): return tuple(int(x) for x in re.findall(r"\d+", v or ""))
def jload(p, default):
    try:
        with open(p, encoding="utf-8") as f: return json.load(f)
    except FileNotFoundError: return default
def put(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f: f.write(text)
    os.replace(p + ".tmp", p)
def jput(p, o): put(p, json.dumps(o, indent=1, ensure_ascii=False) + "\n")
def fetch(url, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "quest-update"}), timeout=timeout) as r:
        return r.read()


# ---- Where the game is and which build it runs ----
def find_wow(explicit=""):
    home = os.path.expanduser("~")
    cfg = os.environ.get("HV_CONFIG") or os.path.join(os.environ.get("XDG_CONFIG_HOME") or home + "/.config", "hermesvale", "config.ini")
    cands = [explicit, os.environ.get("HV_WOW_ROOT", "")]
    if os.path.exists(cfg):
        m = re.search(r"^\s*wow_root\s*=\s*(.+?)\s*$", open(cfg, encoding="utf-8", errors="replace").read(), re.M)
        if m: cands.append(m.group(1))
    if not explicit:
        sub = "drive_c/Program Files (x86)/World of Warcraft"
        cands += [home + "/.wine/" + sub, home + "/Games/world-of-warcraft/" + sub]
        for s in ("/.steam/steam", "/.local/share/Steam", "/.var/app/com.valvesoftware.Steam/.local/share/Steam"):
            cands += sorted(glob.glob(glob.escape(home + s) + "/steamapps/compatdata/*/pfx/" + sub))
    for c in filter(None, cands):
        c = os.path.expanduser(c).rstrip("/")
        for root in (c, os.path.dirname(c), os.path.join(c, "World of Warcraft")):
            if os.path.isdir(os.path.join(root, "_forever_")): return root
    if explicit: sys.exit("no _forever_ folder under " + explicit)
    return ""

def client_build(root):
    if not root: return ""
    try:
        rows = [l.split("|") for l in open(os.path.join(root, ".build.info"), encoding="utf-8", errors="replace").read().splitlines() if l]
        cols = [c.split("!")[0] for c in rows[0]]
    except (OSError, IndexError): return ""
    product = "wowf"
    fl = os.path.join(root, "_forever_", ".flavor.info")
    if os.path.exists(fl):
        lines = open(fl, encoding="utf-8", errors="replace").read().split()
        if len(lines) > 1: product = lines[-1]
    for r in rows[1:]:
        d = dict(zip(cols, r))
        if d.get("Product") == product and re.fullmatch(r"[\d.]+", d.get("Version", "")): return d["Version"]
    return ""

def addon_dir(root):
    d = os.path.join(root, "_forever_", "Interface", "AddOns", "QuestieDB") if root else ""
    return d if d and os.path.exists(os.path.join(d, "QuestieDB_Forever.toc")) else ""

def addon_head(d):
    meta = {}
    with open(os.path.join(d, "QuestieDB_Forever.toc"), encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.match(r"## ([^:]+): (.*)", line)
            if not m: continue
            if m.group(1).startswith(("X-Quest-", "X-Npc-", "X-Item-", "X-Object-", "X-l10n")): break
            meta[m.group(1)] = m.group(2).strip()
    return meta

def addon_stamp(d):
    if not d: return ""
    st = os.stat(os.path.join(d, "QuestieDB_Forever.toc"))
    return "%d:%d" % (st.st_size, st.st_mtime_ns)


# ---- Sources ----
def release_source(state, api):
    rel = json.loads(fetch(api, 30))
    m = re.fullmatch(r"v?(\d+(?:\.\d+)+)", rel.get("tag_name", ""))
    if not m or rel.get("prerelease") or rel.get("draft"): raise Refused("unexpected QuestieDB release %r" % rel.get("tag_name"))
    v = m.group(1)
    asset = next((a for a in rel.get("assets", []) if a.get("name") == "QuestieDB-%s-Forever.zip" % v), None)
    if not asset: raise Refused("QuestieDB %s has no Forever zip" % v)
    digest = asset.get("digest") or ""
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest): raise Refused("QuestieDB %s publishes no SHA-256" % v)
    digest = digest[7:]
    pins = state.setdefault("pins", {})
    pins.setdefault(qb.VERSION, qb.SHA256)
    if pins.get(v, digest) != digest: raise Refused("QuestieDB %s changed after its checksum was pinned" % v)
    url = asset["browser_download_url"]
    if api == API and not url.startswith("https://github.com/Questie/QuestieDB/releases/download/"):
        raise Refused("unexpected download location " + url)
    def load():
        blob = fetch(url, 180)
        if sha(blob) != digest: raise Refused("checksum mismatch for QuestieDB %s" % v)
        pins[v] = digest
        return qb.zip_files(blob)
    return {"version": v, "id": "release:%s:%s" % (v, digest), "source": url, "sha256": digest, "load": load}

def addon_source(d):
    meta = addon_head(d)
    v = meta.get("Version", "")
    if meta.get("X-Flavor") != "Forever" or not ver(v): return None
    files = qb.dir_files(d)
    h = hashlib.sha256()
    for n in sorted(files):
        if "Forever" in n or n.startswith(("QuestieDB/src/meta/", "QuestieDB/src/corrections/enum/")):
            h.update(n.encode()); h.update(files[n].encode())
    return {"version": v, "id": "addon:%s:%s" % (v, h.hexdigest()), "source": "installed QuestieDB addon",
            "commit": meta.get("X-BUILD-COMMIT", ""), "sha256": h.hexdigest(), "load": lambda: files}

def choose(state, meta, d, api):
    have = ver(meta.get("questie"))
    if d:
        head = addon_head(d)
        if ver(head.get("Version")) >= have:
            s = addon_source(d)
            if s: return s
        else: say("Installed QuestieDB %s is older than the index (%s); using GitHub releases." % (head.get("Version"), meta.get("questie")))
    return release_source(state, api)


# ---- Diff ----
def read_index(p):
    c = sqlite3.connect(p)
    meta = dict(c.execute("select k, v from meta"))
    db = {}
    for i, s, r in c.execute("select id, side, rec from quest"): db.setdefault(i, {})[s] = json.loads(r)
    c.close()
    return meta, db

def sides(rows): return {s: rows.get("") or rows.get(s) for s in ("Alliance", "Horde")}

def diff(old, new):
    one = lambda rows: next(iter(rows.values()))
    brief = lambda i, rows: {"id": i, "name": one(rows)["name"], "level": one(rows)["level"], "zone": one(rows)["zone"]}
    out = {"old_count": len(old), "new_count": len(new),
           "added": [brief(i, new[i]) for i in sorted(new.keys() - old.keys())],
           "removed": [brief(i, old[i]) for i in sorted(old.keys() - new.keys())], "changed": []}
    for i in sorted(old.keys() & new.keys()):
        o, n, per = sides(old[i]), sides(new[i]), {}
        for s in o:
            if o[s] and n[s]:
                per[s] = {f: [o[s].get(f), n[s].get(f)] for f in FIELDS if o[s].get(f) != n[s].get(f)}
        got = [(s, c) for s, c in per.items() if c]
        if not got: continue
        if len(got) == 2 and got[0][1] == got[1][1]: got = [("", got[0][1])]
        elif one(old[i])["faction"] != "Both": got = [("", got[0][1])]
        for s, c in got: out["changed"].append({"id": i, "name": one(new[i])["name"], "side": s, "fields": c})
    return out

def counts(d): return "%d new, %d removed, %d changed" % (len(d["added"]), len(d["removed"]), len({c["id"] for c in d["changed"]}))

def gate(d):
    n = d["old_count"] or 1
    if not d["new_count"]: return "the new data has no quests"
    if len(d["removed"]) > MAX_REMOVED * n: return "%d of %d quests (%.0f%%) would be removed" % (len(d["removed"]), n, 100 * len(d["removed"]) / n)
    ch = len({c["id"] for c in d["changed"]})
    if ch > MAX_CHANGED * n: return "%d of %d quests (%.0f%%) would change at once" % (ch, n, 100 * ch / n)
    return ""


# ---- Words for people ----
def who(v): return ", ".join(g["name"] + (" in " + g["zone"] if g.get("zone") else "") for g in v or []) or "none"
def what(v): return ", ".join(("%d " % o["n"] if o.get("n") else "") + o["name"] for o in v or []) or "none"
def prize(v):
    v = v or {}
    return ", ".join(v.get("items", []) + (["%d XP" % v["xp"]] if v.get("xp") else []) + ["%d %s reputation" % (r, f) for f, r in v.get("rep", [])]) or "none"
def chain(v): return ", ".join(n for _, n in v or []) or "none"

def describe(f, a, b):
    """One change in words, without coordinates: the quest card carries the current ones."""
    fmt = {"start": who, "end": who, "obj": what, "rewards": prize, "pre_all": chain, "pre_any": chain,
           "classes": lambda v: ", ".join(v or []) or "any"}.get(f)
    if f == "text": return "objective text reworded"
    if not fmt: return "%s %s -> %s" % (FIELDS[f], a or "none", b or "none")
    x, y = fmt(a), fmt(b)
    if x == y: return "%s %s (%s)" % (FIELDS[f], "details updated" if f == "obj" else "moved", y)
    return "%s %s -> %s" % (FIELDS[f], x, y)

def clean(s): return re.sub(r"(\d)\s*,\s*(\d)", r"\1 / \2", " ".join(s.split()))

def changelog(d, head):
    L = ["## " + head, "- Quest update summary: %s (%d quests indexed)." % (counts(d), d["new_count"])]
    def block(items, line, kind):
        L.extend(clean(line(x)) for x in items[:LOG_LINES])
        if len(items) > LOG_LINES: L.append("- Quest update: %d more %s quests are in the index." % (len(items) - LOG_LINES, kind))
    block(d["added"], lambda q: "- New quest %s [#%d], level %d%s." % (q["name"], q["id"], q["level"], ", " + q["zone"] if q["zone"] else ""), "new")
    block(d["removed"], lambda q: "- Removed quest %s [#%d]; it is no longer in the quest data." % (q["name"], q["id"]), "removed")
    block(d["changed"], lambda c: "- Changed quest %s [#%d]%s: %s." % (c["name"], c["id"], " (%s)" % c["side"] if c["side"] else "",
          "; ".join(describe(f, *ab) for f, ab in c["fields"].items())), "changed")
    return "\n".join(L)

def prepend(path, title, section, keep):
    old = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    parts = [section] + ["## " + p.strip() for p in re.split(r"(?m)^## ", old)[1:]]
    put(path, title + "\n\n" + "\n\n".join(parts[:keep]) + "\n")


# ---- Conflicts with hand corrections and verified notes ----
def fix_key(f): return ("npc:" + f["npc"] if "npc" in f else "id:%d" % f["id"]) + ":" + f.get("faction", "")

def upstream(b, fixes):
    """What QuestieDB itself says, before corrections, about each corrected quest or NPC."""
    saved, b.fixes = b.fixes, []
    out = {}
    for i, s, r in b.rows():
        for f in fixes:
            if f.get("faction") and f["faction"] != (s or (r["faction"] if r["faction"] != "Both" else f["faction"])): continue
            if "npc" in f:
                for g in r["start"] + r["end"]:
                    if g["name"] == f["npc"]:
                        seen = out.setdefault(fix_key(f), [])
                        if g not in seen: seen.append(g)
            elif f.get("id") == i:
                out.setdefault(fix_key(f), {})[s] = {k: r.get(k) for k in f["set"]}
    b.fixes = saved
    for k, v in out.items():
        if isinstance(v, list): v.sort(key=lambda g: json.dumps(g, sort_keys=True))
    return json.loads(json.dumps(out))

def conflicts(fixes, before, after, d, notes):
    out, js = [], lambda v: json.dumps(v, ensure_ascii=False)
    for f in fixes:
        k, label = fix_key(f), f.get("npc") or "quest #%d" % f["id"]
        if f.get("faction"): label += " (%s)" % f["faction"]
        why = "Correction: %s (%s)" % (f.get("why", ""), f.get("source", ""))
        if k not in after:
            out.append("- %s: no longer in QuestieDB, so its correction does nothing. %s" % (label, why)); continue
        if before is not None and k in before and before[k] != after[k]:
            x, y = before[k], after[k]
            if isinstance(x, dict) and isinstance(y, dict):
                parts = []
                for s in sorted(x.keys() | y.keys()):
                    for fld in sorted((x.get(s) or {}).keys() | (y.get(s) or {}).keys()):
                        o, n = (x.get(s) or {}).get(fld), (y.get(s) or {}).get(fld)
                        if o != n: parts.append("%s %s -> %s" % (fld, js(o), js(n)))
                how = "; ".join(dict.fromkeys(parts))
            else: how = "%s -> %s" % (js(x), js(y))
            out.append("- %s: QuestieDB's own data changed under a correction (%s). %s" % (label, how, why))
        elif "id" in f:
            for r in after[k].values():
                miss = [v["name"] for fld, v in f["set"].items() if fld in ("start", "end") and v["name"] not in [g["name"] for g in r.get(fld) or []]]
                if miss:
                    out.append("- %s: the correction names %s, whom QuestieDB does not list there. %s" % (label, ", ".join(sorted(set(miss))), why)); break
    touched = [(q["id"], q["name"], "removed") for q in d["removed"]] + \
              [(c["id"], c["name"], "; ".join(describe(f, *ab) for f, ab in c["fields"].items())) for c in d["changed"]]
    for path in notes:
        if not os.path.exists(path): continue
        text = open(path, encoding="utf-8", errors="replace").read()
        ids = {int(x) for x in re.findall(r"(?:quest=|/quest/|quest (?:id )?#?|#)(\d{2,6})\b", text, re.I)}
        low = " " + qb.norm(text) + " "
        for i, name, how in touched:
            n = qb.norm(name)
            if i in ids or (len(n.split()) >= 2 and len(n) >= 10 and " " + n + " " in low):
                out.append("- %s [#%d] is covered by %s but QuestieDB changed it: %s." % (name, i, os.path.basename(path), how))
    return list(dict.fromkeys(out))


# ---- The run ----
class Updater:
    def __init__(self, a):
        self.a, self.profile = a, os.path.abspath(a.profile)
        self.index = os.path.join(self.profile, "data", "quests.sqlite")
        self.dir = os.path.join(self.profile, "data", "quest-update")
        self.log = os.path.join(self.profile, "knowledge", "live", "quest-updates.md")
        self.review = os.path.join(self.dir, "review.md")
        self.backups = os.path.join(self.dir, "rollback")
        if not getattr(a, "dry_run", False): os.makedirs(self.backups, exist_ok=True)
        self.cfg = jload(os.path.join(self.dir, "config.json"), {})
        self.state = jload(os.path.join(self.dir, "state.json"), {})
        self.fixes_path = a.fixes or os.path.join(HERE, "quest_fixes.json")
        self.api = a.release_api or API

    def save(self): jput(os.path.join(self.dir, "state.json"), self.state)
    def flag(self, head, lines):
        prepend(self.review, "# Quest updates to review", "## %s\n%s" % (head, "\n".join(lines)), 20)
        say("Flagged for review in " + self.review)
    def keep(self, folder, n):
        for p in sorted(glob.glob(os.path.join(folder, "*")))[:-n]: os.remove(p)

    def run(self):
        st, a, now = self.state, self.a, time.time()
        root = find_wow(a.wow or self.cfg.get("wow_root", ""))
        build, d = client_build(root), addon_dir(root)
        stamp = addon_stamp(d)
        fh = sha(open(self.fixes_path, "rb").read()) if os.path.exists(self.fixes_path) else ""
        if not os.path.exists(self.index): sys.exit("No quest index yet. Run quest_index_build.py first.")
        first = "checked" not in st
        why = []
        if first: why.append("first run")
        if build and build != st.get("build") and not first: why.append("client build %s -> %s" % (st.get("build"), build))
        if stamp != st.get("addon") and not first: why.append("installed QuestieDB changed")
        if fh != st.get("fixes") and not first: why.append("quest_fixes.json changed")
        if not first and now - st["checked"] >= 7 * DAY - 3600: why.append("weekly check")
        elif not first and now < st.get("follow_until", 0) and now - st["checked"] >= DAY - 3600: why.append("follow-up after a game update")
        if a.now or a.accept: why.append("requested")
        if not why:
            say("No change (client build %s); nothing to do." % (build or "unknown")); return 0
        say("Checking: " + ", ".join(why))
        meta, old = read_index(self.index)
        fixes = qb.load_fixes(self.fixes_path)
        try:
            src = choose(st, meta, d, self.api)
            key = src["id"] + ":" + fh
            same = src["id"] == st.get("source") or (src["id"].startswith("addon:") and src["version"] == meta.get("questie")
                    and src.get("commit") and src["commit"] == meta.get("commit")) or src["source"] == meta.get("source") or \
                    src["sha256"] == meta.get("sha256", qb.SHA256 if meta.get("source") == qb.URL else "")
            if ver(src["version"]) < ver(meta.get("questie")):
                say("Newest source %s is older than the index (%s); keeping the index." % (src["version"], meta.get("questie"))); applied = False
                fh = st.get("fixes", fh)
            elif key == st.get("held") and not a.accept:
                say("QuestieDB %s was refused or rolled back earlier; keeping the index. Use --accept to apply it." % src["version"]); applied = False
            elif same and (first or fh == st.get("fixes")):
                if "upstream" not in meta and "upstream" not in st: st["upstream"] = upstream(qb.Builder(src["load"](), []), fixes)
                st["source"] = src["id"]
                say("QuestieDB %s is already indexed; nothing to rebuild." % src["version"]); applied = False
            else:
                applied = self.apply(src, key, meta, old, fixes, build or meta.get("build", qb.BUILD))
        except Refused as e:
            msg = str(e)
            say("Refused: %s. The old index stays." % msg)
            if st.get("refused") != msg:
                self.flag(time.strftime("%Y-%m-%d %H:%M") + " update refused", ["- %s. The old index stays in use." % msg])
                st["refused"] = msg
            if not isinstance(e, Gated):
                self.save(); return 1
            applied = False
        if build and st.get("build") and build != st["build"]: st["follow_until"] = now + 7 * DAY
        if applied: st.pop("follow_until", None); st.pop("refused", None)
        st.update(checked=now, build=build or st.get("build", ""), addon=stamp, fixes=fh)
        self.save()
        return 0

    def apply(self, src, key, meta, old, fixes, build):
        files = src["load"]()
        for e, want in KEYS.items():
            have = dict(re.findall(r"\['(\w+)'\] = (\d+)", files.get("QuestieDB/src/meta/%sMeta.lua" % e, "")))
            moved = [k for k, v in want.items() if have.get(k) != str(v)]
            if moved: raise Refused("QuestieDB %s moved %s fields (%s); the builder needs an update" % (src["version"], e, ", ".join(moved)))
        qb.VERSION, qb.BUILD = src["version"], build
        try:
            b = qb.Builder(files, fixes)
            if b.meta.get("Version") != src["version"]: raise Refused("the download says QuestieDB %s, expected %s" % (b.meta.get("Version"), src["version"]))
            rows = list(b.rows())
            after = upstream(b, fixes)
        except (KeyError, ValueError, IndexError, TypeError, AttributeError, SystemExit) as e:
            raise Refused("QuestieDB %s could not be read (%s: %s)" % (src["version"], type(e).__name__, e))
        new = {}
        for i, s, r in rows: new.setdefault(i, {})[s] = json.loads(json.dumps(r))
        d = diff(old, new)
        d.update({"from": meta.get("questie"), "to": src["version"], "build": build, "source": src["source"]})
        ts = time.strftime("%Y%m%d-%H%M%S")
        head = "%s: QuestieDB %s -> %s (client %s)" % (time.strftime("%Y-%m-%d"), meta.get("questie"), src["version"], build)
        bad = gate(d)
        if bad and not (self.a.accept and d["new_count"]):
            d["refused"] = bad
            p = os.path.join(self.dir, "diffs", ts + "-refused.json"); jput(p, d); self.keep(os.path.dirname(p), KEEP_DIFFS)
            self.state["held"] = key
            say("Diff: " + counts(d))
            raise Gated("QuestieDB %s: %s (diff in %s)" % (src["version"], bad, p))
        say("Diff: " + counts(d))
        jput(os.path.join(self.dir, "diffs", ts + ".json"), d); self.keep(os.path.join(self.dir, "diffs"), KEEP_DIFFS)
        cand = os.path.join(self.dir, "candidate.sqlite")
        qb.write_index(cand, rows, {"questie": src["version"], "commit": b.meta.get("X-BUILD-COMMIT", ""), "build": build,
                                    "source": src["source"], "sha256": src["sha256"], "upstream": json.dumps(after)})
        n = max([int(os.path.basename(p).split("-")[0]) for p in glob.glob(self.backups + "/*.sqlite")] or [0]) + 1
        shutil.copy2(self.index, os.path.join(self.backups, "%06d-%s.sqlite" % (n, meta.get("questie"))))
        os.replace(cand, self.index)
        self.keep(self.backups, KEEP_BACKUPS)
        if d["added"] or d["removed"] or d["changed"]:
            prepend(self.log, "# Quest updates\n\nWhat changed in recent updates of the local quest data. The quest card has the current details.", changelog(d, head), KEEP_LOG)
        notes = [os.path.join(self.profile, "knowledge", "quests.md")] + [os.path.expanduser(p) for p in self.cfg.get("notes", [])]
        found = conflicts(fixes, json.loads(meta["upstream"]) if "upstream" in meta else self.state.get("upstream"), after, d, notes)
        if found: self.flag(head, found)
        self.state["source"] = src["id"]
        self.state.pop("held", None)
        say("Applied QuestieDB %s (%d quests)." % (src["version"], len(new)))
        return True

    def rollback(self):
        saved = sorted(glob.glob(self.backups + "/*.sqlite"))
        if not saved: sys.exit("No earlier index to roll back to.")
        meta, cur = read_index(self.index)
        prev, old = read_index(saved[-1])
        os.replace(saved[-1], self.index)
        fh = sha(open(self.fixes_path, "rb").read()) if os.path.exists(self.fixes_path) else ""
        self.state["held"] = self.state.pop("source", "") + ":" + fh
        self.save()
        d = diff(cur, old)
        prepend(self.log, "# Quest updates\n\nWhat changed in recent updates of the local quest data. The quest card has the current details.",
                changelog(d, "%s: rolled back QuestieDB %s -> %s" % (time.strftime("%Y-%m-%d"), meta.get("questie"), prev.get("questie"))), KEEP_LOG)
        say("Rolled back to QuestieDB %s." % prev.get("questie"))
        return 0

    def install(self):
        root = find_wow(self.a.wow or self.cfg.get("wow_root", ""))
        dry = self.a.dry_run
        if not dry:
            if root: self.cfg["wow_root"] = root
            if self.a.notes: self.cfg["notes"] = [os.path.abspath(os.path.expanduser(p)) for p in self.a.notes]
            jput(os.path.join(self.dir, "config.json"), self.cfg)
        units = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd", "user")
        profile = os.path.basename(self.profile)
        name = "quest-update-" + profile
        q = lambda p: p.replace("%", "%%")
        fill = {"@PROFILE@": profile, "@PYTHON@": q(sys.executable), "@SCRIPT@": q(os.path.abspath(__file__)),
                "@PROFILE_DIR@": q(self.profile), "@BUILD_INFO@": q(os.path.join(root, ".build.info")) if root else ""}
        def template(kind):
            # Templates ship in systemd/ next to scripts/; a copy inside scripts/ also works.
            for d in (os.path.join(os.path.dirname(HERE), "systemd"), os.path.join(HERE, "systemd")):
                p = os.path.join(d, "quest-update." + kind)
                if os.path.exists(p):
                    text = open(p, encoding="utf-8").read()
                    for k, v in fill.items(): text = text.replace(k, v)
                    return text
            sys.exit("Missing systemd/quest-update.%s; reinstall the profile from the repository." % kind)
        files = {name + ".service": template("service"), name + ".timer": template("timer")}
        on = [name + ".timer"]
        if root:
            files[name + ".path"] = template("path")
            on.append(name + ".path")
        else:
            say("World of Warcraft folder not found; the path watcher is skipped. Pass --wow DIR to add it.")
        if dry:
            say("Dry run: nothing is written and systemd is not touched.")
            for fn, text in files.items():
                say("\n--- %s ---" % os.path.join(units, fn)); sys.stdout.write(text)
            say("\nWould enable: " + " and ".join(on))
            return 0
        for fn, text in files.items(): put(os.path.join(units, fn), text)
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "--now"] + on, check=True)
        say("Enabled " + " and ".join(on))
        return 0


class Gated(Refused): pass

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default=os.path.dirname(HERE))
    ap.add_argument("--wow", default="", help="World of Warcraft folder (found automatically)")
    ap.add_argument("--fixes", default="")
    ap.add_argument("--notes", action="append", help="with --install-timer: another verified notes file to check for conflicts")
    ap.add_argument("--release-api", help=argparse.SUPPRESS)
    g = ap.add_mutually_exclusive_group()
    for f in ("--now", "--accept", "--rollback", "--install-timer"): g.add_argument(f, action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="with --install-timer: print the unit files instead of installing them")
    a = ap.parse_args()
    u = Updater(a)
    if a.install_timer: return u.install()
    if a.dry_run: sys.exit("--dry-run only works with --install-timer")
    lock = open(os.path.join(u.dir, "lock"), "w")
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: say("Another update is running."); return 0
    try: return u.rollback() if a.rollback else u.run()
    except OSError as e:
        say("Could not check (%s); will try again next run." % e); return 1

if __name__ == "__main__":
    sys.exit(main())
