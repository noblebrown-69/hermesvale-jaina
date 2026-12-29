#!/usr/bin/env python3
"""Look up WoW Forever quests in the local index built by quest_index_build.py.

  quest_lookup.py [--faction Alliance|Horde] [--giver NAME] [--zone NAME] <id or name>

kb_reply_card.py calls for_turn() with the HUD context and question.
Order: an id given in the question or by the HUD, then the name, then a fuzzy name.
"""
import argparse, difflib, json, os, re, sqlite3, sys
from pathlib import Path

CLASSIC_TAG = "Classic data, unverified id, may differ in Forever"
CUE = re.compile(r"quest|turn[- ]?in|hand[- ]?in|turn (it|this|that|them) in|giver|gives|objective|chain|prereq|unlock|complete|finish|reward|drop|deliver|writ|"
                 r"where (do|can|should) i (start|begin|pick up|accept|go for)|how (do|can) i (start|do|begin)", re.I)
LORE = re.compile(r"who (are|were|was)|what do you think|think (of|about)|behind|lore|history|tell me about the", re.I)
STOP = set("a an the of to in on at for and or is are was do does i me my we you it this that what where who whom how when which why can should "
           "get go find take give gives giver start starts end ends turn hand in quest quests complete finish do doing need about tell with from "
           "reward rewards drop drops next chain please there have has be".split())

def norm(s):
    s = s.lower().replace("'", "").replace("\u2019", "")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())

def words(s): return [w for w in norm(re.sub(r"'s\b", "", s)).split() if w not in STOP]

def inside(needle, hay): return bool(needle) and (" " + needle + " ") in (" " + hay + " ")


class Index:
    def __init__(self, path, faction="", level=0, zone=""):
        self.c = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
        self.faction, self.level, self.zone = faction, level, zone
        self._names = None

    def get(self, i):
        rows = dict(self.c.execute("select side, rec from quest where id=?", (i,)).fetchall())
        r = rows.get("") or rows.get(self.faction) or rows.get("Alliance")
        return json.loads(r) if r else None

    def names(self):
        if self._names is None:
            self._names = {}
            for i, n, f, lv, z in self.c.execute("select distinct id, norm, faction, level, zone from quest order by id"):
                self._names.setdefault(n, []).append((i, f, lv, z))
        return self._names

    def rank(self, ids):
        def key(t):
            i, f, lv, z = t
            return (bool(self.faction) and f not in (self.faction, "Both"), z != self.zone and bool(self.zone),
                    abs(lv - self.level) // 6 if self.level else 0, i)
        return sorted(ids, key=key)

    def by_name(self, name):
        n = norm(name)
        if n in self.names(): return self.names()[n]
        close = difflib.get_close_matches(n, self.names(), n=1, cutoff=0.8)
        return self.names()[close[0]] if close else []

    def in_text(self, text, terms=()):
        """The quest a free-form question names, or []."""
        q, cue = norm(text), bool(CUE.search(text))
        tset = {norm(t) for t in terms}
        best = ""
        for n in self.names():
            if len(n) <= len(best) or not inside(n, q): continue
            k = len(n.split())
            # Short or common names count only when the question is clearly about a quest.
            asked = bool(re.search(r"\bquest\b", text, re.I))
            if n in ZONES and not asked: continue
            if not asked and (LORE.search(text) or (not cue and all(f not in (self.faction, "Both") for _, f, _, _ in self.names()[n]) and self.faction)): continue
            if k >= 3 or (k == 2 and (cue or n in tset or n == q)) or (k == 1 and len(n) > 4 and (n == q or asked)): best = n
        if best: return self.names()[best]
        # "Blue Overalls" for "Craftsman's Writ: Blue Overalls"
        if re.search(r"writ", text, re.I):
            for n in self.names():
                if n.startswith("craftsmans writ ") and inside(n[16:], q): return self.names()[n]
        if not re.search(r"quest|turn[- ]?in|hand[- ]?in", text, re.I) or LORE.search(text): return []
        qw = q.split()
        top, score = "", 0.86
        for n in self.names():
            k = len(n.split())
            if k < 2 or len(n) < 8: continue
            sm = difflib.SequenceMatcher(None, "", n, autojunk=False)
            for j in range(max(1, len(qw) - k + 1)):
                sm.set_seq1(" ".join(qw[j:j + k]))
                if sm.real_quick_ratio() > score and sm.quick_ratio() > score:
                    r = sm.ratio()
                    if r > score: top, score = n, r
        return self.names()[top] if top else []

ZONES = {"the deadmines", "the barrens", "the stockade", "stormwind city", "the hinterlands", "warsong gulch", "arathi basin", "alterac valley"}


def spot(g, coords=True):
    s = g["name"] + {"item": " (item)", "vendor": " (vendor)"}.get(g.get("kind"), "")
    if g.get("pct"): s += " %g%%" % g["pct"]
    where = ", ".join(x for x in (g.get("spot"), g.get("zone")) if x)
    if coords and g.get("at"): where += (" around " if g.get("spread") else " ") + "%.1f, %.1f" % tuple(g["at"])
    return s + (", " + where if where else "")

def refs(l): return ", ".join("%s [#%d]" % (n, i) for i, n in l[:4])

def card(r, progress=""):
    head = "QUEST CARD: %s [#%d] | %s | level %s" % (r["name"], r["id"], r["faction"], r["level"] or "?")
    if r.get("req"): head += " (requires %d)" % r["req"]
    if r.get("classes"): head += " | " + "/".join(r["classes"])
    if r.get("zone"): head += " | " + r["zone"]
    L = [head]
    if progress: L.append("Your progress: " + progress)
    L.append("Start: " + ("; ".join(map(spot, r["start"])) or "unknown"))
    L.append("Turn in: " + ("; ".join(map(spot, r["end"])) or "unknown"))
    if r.get("text"): L.append("Task: " + r["text"])
    for o in r.get("obj", [])[:5]:
        line = "Objective: " + ("%d x " % o["n"] if o.get("n") else "") + spot(o)
        if o.get("from"):
            line += " | from " + "; ".join(map(spot, o["from"][:4])) + (" and %d more" % o["more"] if o.get("more") else "")
        L.append(line)
    if r.get("drops_from"): L.append("Drop chances are from Classic tables and may differ in Forever.")
    if r.get("pre_all"): L.append("Requires all of: " + refs(r["pre_all"]))
    if r.get("pre_any"): L.append(("Requires: " if len(r["pre_any"]) == 1 else "Requires one of: ") + refs(r["pre_any"]))
    if r.get("next"): L.append("Leads to: " + refs(r["next"]))
    rw = r.get("rewards", {})
    parts = rw.get("items", []) + (["%d XP" % rw["xp"]] if rw.get("xp") else []) + ["%g %s reputation" % (v, f) for f, v in rw.get("rep", [])]
    if parts: L.append("Rewards (money not listed): " + ", ".join(parts))
    L.append("Source: QuestieDB %s (WoW Forever %s). Link: %s" % (r["questie"], r["build"], r["url"]))
    return "\n".join(L)

def brief(r, progress=""):
    return "- %s [#%d]%s | turn in: %s" % (r["name"], r["id"], " (" + progress + ")" if progress else "", "; ".join(map(spot, r["end"][:1])) or "unknown") + " | " + r["url"]


def classic(profile, name, giver, zone):
    """Optional fallback. Needs all three of name, giver and zone; never matches on id."""
    path = os.path.join(profile, "data", "classic-quests.json")
    if not (name and giver and zone and os.path.exists(path)): return ""
    for r in json.load(open(path, encoding="utf-8")):
        if norm(r.get("name", "")) == norm(name) and norm(r.get("giver", "")) == norm(giver) and norm(r.get("zone", "")) == norm(zone):
            strip = lambda s: re.sub(r"\(?\d{1,2}(?:\.\d+)?\s*,\s*\d{1,2}(?:\.\d+)?\)?", "", s or "").strip()
            return "QUEST CARD: %s [%s]\nStart: %s, %s\nTurn in: %s\nTask: %s\nNo coordinates from Classic data." % (
                r["name"], CLASSIC_TAG, r["giver"], r["zone"], strip(r.get("end")) or "unknown", strip(r.get("text")))
    return ""


def active(ctx):
    m = re.search(r"^Active quests \(\d+\):\n((?:- .*\n?)*)", ctx, re.M)
    out = []
    for line in (m.group(1).splitlines() if m else []):
        line = line[2:]
        k = re.match(r"(.+?) \[#(\d+)\](?: \[L\d+\])?(.*)", line)
        if k: out.append((int(k.group(2)), k.group(1), k.group(3).lstrip(": ").strip()))
        else: out.append((0, re.sub(r" \[L\d+\]| \(complete.*", "", line), ""))
    return out

def mentions(title, q, terms, progress=""):
    t, nq = norm(title), norm(q)
    if inside(t, nq): return True
    tail = t.split(" writ ", 1)[-1] if " writ " in t else t
    if inside(tail, nq): return True
    pw = {w for w in words(progress) if len(w) > 4}
    if len(pw & set(words(q))) >= 2 and "writ" not in t: return True
    tw = set(words(tail))
    hit = tw & set(words(q))
    if tw and len(hit) >= max(1, (len(tw) + 1) // 2) and any(len(w) > 4 for w in hit) and (len(hit) > 1 or CUE.search(q)): return True
    return any(len(norm(x)) > 4 and inside(norm(x), tail) and inside(norm(x), nq) and len(words(x)) >= min(2, len(tw)) for x in terms)


ASKS_UPDATES = re.compile(r"\b(?:what|which|any|did|has|have)\b.*\bquests?\b.*\b(?:changed|updated|removed|been added)|\b(?:changed|updated|removed) quests\b|\bquest (?:updates?|changes?|changelog)\b", re.I)

def updates(profile):
    """The newest section of the changelog written by quest_update.py, or ''."""
    path = os.path.join(profile, "knowledge", "live", "quest-updates.md")
    if not os.path.exists(path): return ""
    with open(path, encoding="utf-8") as f: parts = f.read().split("\n## ")
    return "LATEST QUEST UPDATE " + "\n".join(parts[1].strip().splitlines()[:16]) if len(parts) > 1 else ""

def for_turn(profile, ctx, q, terms=()):
    """Quest cards for one HUD question, or ''."""
    if ASKS_UPDATES.search(q.split("(Reply concisely")[0]):
        u = updates(profile)
        if u: return u
    path = os.path.join(profile, "data", "quests.sqlite")
    if not os.path.exists(path): return ""
    m = re.search(r"^Character: [^\n]*?, level (\d+)[^\n(]*(?:\((Horde|Alliance)\))?", ctx, re.M)
    z = re.search(r"^Zone: ([^/\n]*?)(?: /| at |$)", ctx, re.M)
    ix = Index(path, (m.group(2) or "") if m else "", int(m.group(1)) if m else 0, z.group(1).strip() if z else "")
    q = re.split(r"\(Reply concisely", q)[0].strip()
    log = active(ctx)
    found = []
    def resolve(i, title):
        r = ix.get(i) if i else None
        if r: return r
        # Older HUDs send no id, so the title may still carry progress text.
        for n in sorted((n for n in ix.names() if norm(title) == n or norm(title).startswith(n + " ")), key=len, reverse=True)[:1]:
            return ix.get(ix.rank(ix.names()[n])[0][0])
        return None
    for s in re.findall(r"(?:#|quest=|quest\s+(?:id\s*)?)(\d{1,6})\b", q, re.I):
        r = ix.get(int(s))
        if r: found.append((r, next((p for i, _, p in log if i == r["id"]), "")))
    if not found:
        for i, title, p in log:
            if i:
                if mentions(title, q, terms, p) and ix.get(i): found.append((ix.get(i), p))
            else:
                r = resolve(0, title)
                if r and mentions(r["name"], q, terms, title[len(r["name"]):]): found.append((r, title[len(r["name"]):].lstrip(": ")))
    extra = ""
    if not found and re.search(r"\b(my|these|those|all|the) (active |current )?(quests|writs)\b|\bquest log\b|\bwrits\b", q, re.I):
        rows = [(resolve(i, t), p) for i, t, p in log if "writ" in t.lower() or not re.search(r"writs", q, re.I)]
        rows = [brief(r, p) for r, p in rows if r]
        if rows:
            meta = dict(ix.c.execute("select k, v from meta"))
            return "QUEST CARDS (your active quests):\n" + "\n".join(rows[:10]) + "\nSource: QuestieDB %s (WoW Forever %s)." % (meta["questie"], meta["build"])
    if not found:
        hits = ix.in_text(q, terms)
        if hits:
            ranked = ix.rank(hits)
            r = ix.get(ranked[0][0])
            found.append((r, ""))
            same = [t for t in ranked[1:] if t[1] in (r["faction"], "Both") or r["faction"] == "Both"]
            if same:
                extra = "\nOther quests with this name: " + ", ".join("[#%d] level %d %s" % (t[0], t[2], t[3]) for t in same[:4])
    if not found: return ""
    return "\n\n".join(card(r, p) for r, p in found[:2]) + extra


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="+")
    ap.add_argument("--faction", default="", choices=["", "Alliance", "Horde"])
    ap.add_argument("--giver", default=""); ap.add_argument("--zone", default="")
    ap.add_argument("--profile", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    a = ap.parse_args()
    q = " ".join(a.query)
    path = os.path.join(a.profile, "data", "quests.sqlite")
    if os.path.exists(path):
        ix = Index(path, a.faction, 0, a.zone)
        r = ix.get(int(q.lstrip("#"))) if q.lstrip("#").isdigit() else None
        if not r and not q.lstrip("#").isdigit():
            hits = ix.rank(ix.by_name(q))
            if hits:
                print(card(ix.get(hits[0][0])))
                if len(hits) > 1: print("Same name: " + ", ".join("#%d (%s, level %d)" % t[:3] for t in hits[1:8]))
                return
        if r: print(card(r)); return
    elif not os.path.exists(os.path.join(a.profile, "data", "classic-quests.json")):
        sys.exit("No quest index. Run: python3 %s" % os.path.join(os.path.dirname(os.path.abspath(__file__)), "quest_index_build.py"))
    print(classic(a.profile, q, a.giver, a.zone) or "No such quest in the index.")
    sys.exit(1)

if __name__ == "__main__":
    main()
