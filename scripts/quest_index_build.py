#!/usr/bin/env python3
"""Build a local WoW Forever quest index from a pinned QuestieDB release.

  python3 quest_index_build.py [--out FILE] [--zip FILE]

Downloads the Forever-only release zip from github.com/Questie/QuestieDB,
checks its SHA-256 and writes an SQLite index (default: <profile>/data/quests.sqlite).
The generated data stays on this machine; do not redistribute it.
Only the standard library is used. No Lua is executed.
"""
import argparse, base64, copy, hashlib, io, json, os, re, sqlite3, struct, sys, time, urllib.request, zipfile

VERSION = "1.1.19"
URL = "https://github.com/Questie/QuestieDB/releases/download/v1.1.19/QuestieDB-1.1.19-Forever.zip"
SHA256 = "fb43e48c8ddaafd3eaa585d63a71ee2c455e808341930f17a530ed192d51a654"
BUILD = "1.60.1.71619"
HERE = os.path.dirname(os.path.abspath(__file__))
ALLIANCE, HORDE = 77 + (1 << 32), 178 + (1 << 33)
CLASSES = {1: "Warrior", 2: "Paladin", 4: "Hunter", 8: "Rogue", 16: "Priest", 64: "Shaman", 128: "Mage", 256: "Warlock", 1024: "Druid"}
def cbor(b, i=0):
    """Decode one CBOR item. Arrays and maps both become dicts keyed from 1, as in Lua."""
    h = b[i]; i += 1; t, a = h >> 5, h & 31
    if a < 24: v = a
    elif a <= 27:
        n = 1 << (a - 24); v = int.from_bytes(b[i:i + n], "big"); i += n
    else: raise ValueError("unsupported CBOR byte %d" % h)
    if t == 0: return v, i
    if t == 1: return -1 - v, i
    if t in (2, 3): return b[i:i + v].decode("utf-8", "replace"), i + v
    if t == 4:
        d = {}
        for k in range(1, v + 1):
            x, i = cbor(b, i)
            if x is not None: d[k] = x
        return d, i
    if t == 5:
        d = {}
        for _ in range(v):
            k, i = cbor(b, i); x, i = cbor(b, i)
            if x is not None: d[k] = x
        return d, i
    if t == 6: return cbor(b, i)
    if a in (25, 26, 27):
        f, n = {25: (">e", 2), 26: (">f", 4), 27: (">d", 8)}[a]
        return struct.unpack(f, v.to_bytes(n, "big"))[0], i
    return {20: False, 21: True}.get(a), i

def load_toc(text):
    raw, meta = {}, {}
    for line in text.splitlines():
        if not line.startswith("## "): continue
        k, _, v = line[3:].partition(": ")
        if k.startswith("X-l10n"): continue
        m = re.match(r"X-(Quest|Npc|Item|Object)-(.*)", k)
        if m: raw[(m.group(1), m.group(2))] = v.strip()
        else: meta[k] = v.strip()
    def val(e, k):
        v = raw[(e, k)]
        if v.startswith("~"): v = "".join(raw[(e, "%s-%d" % (k, n))] for n in range(1, int(v.strip("~")) + 1))
        return base64.b64decode(v)
    db = {"Quest": {}, "Npc": {}, "Item": {}, "Object": {}}
    for e, k in raw:
        m = re.fullmatch(r"(\d+)-(S|\d+)", k)
        if not m: continue
        row = db[e].setdefault(int(m.group(1)), {})
        x = cbor(val(e, k))[0]
        if m.group(2) == "S":
            x.pop("p", None); row.update(x)
        else: row[int(m.group(2))] = x
    return db, meta


# ---- A reader for the Lua table literals in QuestieDB's support files ----
TOK = re.compile(r'\s+|--\[\[.*?\]\]|--[^\n]*|"((?:\\.|[^"\\])*)"|\'((?:\\.|[^\'\\])*)\'|(-?\d+(?:\.\d+)?)|([A-Za-z_][\w.]*)|(.)', re.S)

class Lua:
    def __init__(self, text, env):
        self.t, self.i, self.env = [], 0, env
        for m in TOK.finditer(text):
            s, s2, n, w, p = m.groups()
            if s is not None or s2 is not None: self.t.append(("s", re.sub(r"\\(.)", r"\1", s if s is not None else s2)))
            elif n: self.t.append(("n", float(n) if "." in n else int(n)))
            elif w: self.t.append(("w", w))
            elif p: self.t.append(("p", p))

    def peek(self): return self.t[self.i]
    def take(self):
        self.i += 1
        return self.t[self.i - 1]
    def eat(self, p):
        if self.take() != ("p", p): raise ValueError("expected %r near %r" % (p, self.t[self.i - 5:self.i + 5]))

    def value(self):
        k, v = self.take()
        if k in "sn": return v
        if (k, v) == ("p", "{"): return self.table()
        if (k, v) == ("p", "("):          # ({...})[playerClass]: per-class values are left out
            self.value(); self.eat(")")
            if self.peek() == ("p", "["): self.take(); self.value(); self.eat("]")
            return None
        if k == "w":
            if v == "nil": return None
            if v in ("true", "false"): return v == "true"
            return self.env.get(v)
        raise ValueError("unexpected %r" % v)

    def table(self):
        d, n = {}, 1
        while self.peek() != ("p", "}"):
            if self.peek() == ("p", "["):
                self.take(); key = self.value(); self.eat("]"); self.eat("="); val = self.value()
            elif self.peek()[0] == "w" and self.t[self.i + 1] == ("p", "="):
                key = self.take()[1]; self.take(); val = self.value()
            else:
                key, n, val = n, n + 1, self.value()
            if key is not None and val is not None: d[key] = val
            if self.peek() in (("p", ","), ("p", ";")): self.take()
        self.take()
        return d

def lua_after(text, marker, env=None):
    m = re.search(re.escape(marker) + r"\s*=\s*(?:\[\[return\s*)?\{", text)
    if not m: raise ValueError("missing " + marker)
    return Lua(text[m.end():], env or {}).table()

def seq(d): return [d[k] for k in sorted(d)] if isinstance(d, dict) else []

def pretty(sym):
    w = sym.replace("_FOREVER", "").lower().split("_")
    return " ".join(x if i and x in ("of", "the", "and") else x.capitalize() for i, x in enumerate(w))

def norm(s):
    s = s.lower().replace("'", "").replace("\u2019", "")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())

def count_for(name, text, only):
    """Questie keeps counts only in the objective text; take one when it is unambiguous."""
    stem = re.escape(name.lower().rstrip("s"))
    m = re.search(r"\b(\d+)\s+(?:of\s+)?(?:[\w']+\s+){0,2}?" + stem, text.lower()) or \
        re.search(r"\b(\d+)\s+(?:of\s+)?(?:the\s+)?" + re.escape(name.lower().split()[0][:5]), text.lower())
    if m: return int(m.group(1))
    nums = re.findall(r"\b(\d+)\b", text)
    return int(nums[0]) if only and len(nums) == 1 else None


class Builder:
    def __init__(self, files, fixes):
        rd = lambda p: files["QuestieDB/" + p]
        self.fixes = fixes
        self.db, self.meta = load_toc(rd("QuestieDB_Forever.toc"))
        if self.meta.get("X-Flavor") != "Forever": sys.exit("not a Forever QuestieDB")
        sup = "support/Forever/"
        env = {}
        zsym = lua_after(rd("src/corrections/enum/zones.lua"), "constants.zoneIDs")
        fsym = lua_after(rd("src/corrections/enum/factions.lua"), "constants.factionIDs")
        self.factions = {v: pretty(k) for k, v in fsym.items()}
        env.update({"zoneIDs." + k: v for k, v in zsym.items()})
        env.update({"factionIDs." + k: v for k, v in fsym.items()})
        env.update({"raceIDs.NONE": 0, "raceIDs.ALL_HORDE": HORDE, "raceIDs.ALL_ALLIANCE": ALLIANCE})
        env.update({"classIDs." + v.upper(): k for k, v in CLASSES.items()})
        for e, pre in (("quest", "questKeys"), ("npc", "npcKeys"), ("item", "itemKeys"), ("object", "objectKeys")):
            for k, v in re.findall(r"\['(\w+)'\] = (\d+)", rd("src/meta/%sMeta.lua" % e)): env[pre + "." + k] = int(v)

        # Zones
        self.zones, self.parent, self.dungeons = {}, {}, set()
        for a, n in re.findall(r"\[\d+\] = (\d+), -- ([^\n]+)", rd(sup + "Zones/uiMapIdToAreaId.lua")):
            if "Referenced" not in n: self.zones[int(a)] = n.strip()
        sub = rd(sup + "Zones/subZoneToParentZone.lua")
        for part in ("subZoneToParentZone", "subZoneToParentZoneOverride"):
            self.parent.update(lua_after(sub, "ZoneDB.private." + part))
        for a, n in re.findall(r"\[(\d+)\] = \d+, -- ([^\n]+?) ->", sub): self.zones.setdefault(int(a), n.strip())
        for a, n, alt in re.findall(r'\[(\d+)\] = \{"([^"]+)",\s*(\{[\d, ]*\}|nil)', rd(sup + "Zones/dungeons.lua")):
            for z in [a] + re.findall(r"\d+", alt):
                self.zones[int(z)] = n; self.dungeons.add(int(z))
        for k, v in zsym.items():
            if k != "CRAFTING": self.zones.setdefault(v, pretty(k))   # a grouping, not a place

        # XP observed in Forever, and Classic drop chances in Questie's own order.
        self.xp = {int(a): int(b) for a, b in re.findall(r"db\[(\d+)\] = \{\d+, (\d+)\}", rd(sup + "QuestXP/xpDB-traces.lua"))}
        drops = rd(sup + "DropTables/classicItemDrops.lua")
        wh, cm = lua_after(drops, ".wowheadData"), lua_after(drops, ".cmangosData")
        self.drops = {i: dict(r) for i, r in wh.items()}
        for i, r in cm.items(): self.drops.setdefault(i, {}).update(r)
        corr = lua_after(rd(sup + "DropTables/itemDropCorrections.lua"), "QuestieItemDropCorrections.Era", {"DropKeys.WOWHEAD": -1, "DropKeys.PSERVER": -2})
        for i, r in corr.items():
            for n, v in r.items():
                if v < 0: v = (wh if v == -1 else cm).get(i, {}).get(n)
                if v is not None: self.drops.setdefault(i, {})[n] = v

        # QuestieDB's per-faction corrections, in its load order.
        self.side = {"Alliance": {}, "Horde": {}}
        c = "src/corrections/Forever/"
        for f in ("legacy/classicQuestFixes", "legacy/classicNPCFixes", "legacy/classicItemFixes", "legacy/classicObjectFixes",
                  "traces/foreverQuestDynamicTraces", "foreverQuestFixes", "foreverItemFixes", "foreverObjectFixes"):
            text = rd(c + f + ".lua")
            for kind, side in re.findall(r"local (quest|npc|item|object)Fixes(Horde|Alliance) =", text):
                for i, row in lua_after(text, kind + "Fixes" + side, env).items():
                    self.side[side].setdefault((kind.capitalize(), i), {}).update(row)
        self.rewards = {}
        for i, it in sorted(self.db["Item"].items()):
            for q in seq(it.get(6)): self.rewards.setdefault(q, []).append(it.get(1, ""))

    def get(self, e, i, side):
        row = self.db[e].get(i, {})
        fix = self.side.get(side, {}).get((e, i))
        return {**row, **fix} if fix else row

    def zone(self, z):
        if not z or z < 0: return ""
        if z not in self.dungeons and z in self.parent and self.parent[z] in self.zones: z = self.parent[z]
        return self.zones.get(z, "")

    def place(self, spawns, home=0, prefer=0):
        spawns = spawns or {}
        z = next((z for z in (prefer, home) if z in spawns), next(iter(sorted(spawns)), home))
        pts = [p for p in seq(spawns.get(z)) if p.get(1, -1) >= 0]
        out = {"zone": self.zone(z)} if self.zone(z) else {}
        if pts and out:
            # The spawn nearest the middle of the group, so the point is a real one.
            mx = sum(p[1] for p in pts) / len(pts); my = sum(p[2] for p in pts) / len(pts)
            p = min(pts, key=lambda p: (p[1] - mx) ** 2 + (p[2] - my) ** 2)
            out["at"] = [round(p[1] + 1e-6, 1), round(p[2] + 1e-6, 1)]
            if len(pts) > 1: out["spread"] = True
        return out

    def ent(self, e, i, side, prefer=0):
        r = self.get(e, i, side)
        if not r.get(1): return None
        out = {"name": r[1]}
        if e == "Npc": out.update(self.place(r.get(7), r.get(9, 0), prefer))
        elif e == "Object": out.update(self.place(r.get(4), r.get(5, 0), prefer)); out["kind"] = "object"
        else: out["kind"] = "item"
        return out

    def givers(self, g, side, prefer):
        out = []
        for k, e in ((1, "Npc"), (2, "Object"), (3, "Item")):
            for i in seq((g or {}).get(k))[:3]:
                x = self.ent(e, i, side, prefer)
                if x and x not in out: out.append(x)
        return out

    def ref(self, i):
        q = self.db["Quest"].get(abs(i))
        return [abs(i), q[1]] if q and q.get(1) else None

    def sources(self, item, side, prefer):
        it = self.get("Item", item, side)
        rates = self.drops.get(item, {})
        npcs = sorted(seq(it.get(2)), key=lambda n: -rates.get(n, 0))
        out = []
        for n in npcs[:4]:
            x = self.ent("Npc", n, side, prefer)
            if x:
                if rates.get(n): x["pct"] = round(rates[n], 1)
                out.append(x)
        for o in seq(it.get(3))[:3]:
            x = self.ent("Object", o, side, prefer)
            if x: out.append(x)
        for n in seq(it.get(14))[:2]:
            x = self.ent("Npc", n, side, prefer)
            if x: x["kind"] = "vendor"; out.append(x)
        return out, max(0, len(npcs) - 4)

    def record(self, i, side):
        q = self.get("Quest", i, side)
        races = q.get(6) or 0
        a, h = races & ALLIANCE, races & HORDE
        fac = "Alliance" if a and not h else "Horde" if h and not a else "Both"
        z = q.get(17) or 0
        text = " ".join(t for t in seq(q.get(8)) if t).strip()
        r = {"id": i, "name": q[1], "faction": fac, "level": max(q.get(5) or 0, 0), "req": q.get(4) or 0,
             "zone": self.zone(z), "start": self.givers(q.get(2), side, z), "end": self.givers(q.get(3), side, z), "text": text}
        if not r["zone"]:
            r["zone"] = next((g["zone"] for g in r["start"] + r["end"] if g.get("zone")), "")
        cls = [n for b, n in CLASSES.items() if (q.get(7) or 0) & b]
        if 0 < len(cls) <= 3: r["classes"] = cls
        pre_all = [x for x in map(self.ref, seq(q.get(12))) if x]
        pre_any = [x for x in map(self.ref, seq(q.get(13))) if x]
        if pre_all: r["pre_all"] = pre_all
        if pre_any: r["pre_any"] = pre_any
        nxt = [x for x in [self.ref(q.get(22) or 0)] if x]
        for n in self.unlocks.get(i, []):
            x = self.ref(n)
            if x and x not in nxt and len(nxt) < 3: nxt.append(x)
        if nxt: r["next"] = nxt
        o, objs = q.get(10) or {}, []
        total = sum(len(o.get(k) or {}) for k in (1, 2, 3, 5))
        for k, e in ((1, "Npc"), (2, "Object"), (3, "Item"), (5, "Npc")):
            for row in seq(o.get(k)):
                tid = (seq(row.get(1)) or [row.get(2)])[0] if k == 5 else row.get(1)
                label = row.get(3 if k == 5 else 2)
                x = self.ent(e, tid, side, z)
                if not x: continue
                if e == "Npc" and not label and any(g["name"] == x["name"] for g in r["start"] + r["end"]): continue   # placeholder credit
                ob = {"name": label or x["name"]}
                n = count_for(x["name"], text, total == 1)
                if n: ob["n"] = n
                if e == "Item":
                    src, more = self.sources(tid, side, z)
                    if src: ob["from"] = src
                    if more: ob["more"] = more
                else:
                    ob.update({kk: x[kk] for kk in ("zone", "at", "spread") if kk in x})
                objs.append(ob)
        if 4 in o and o[4].get(1) in self.factions:
            objs.append({"name": "reputation with " + self.factions[o[4][1]]})
        t = q.get(9)
        if t and t.get(1): objs.append({"name": t[1], **self.place(t.get(2))})
        if objs: r["obj"] = objs
        if any("pct" in s for ob in objs for s in ob.get("from", [])): r["drops_from"] = "Classic tables"
        rw = {}
        if self.rewards.get(i): rw["items"] = self.rewards[i][:8]
        if self.xp.get(i): rw["xp"] = self.xp[i]
        rep = sorted(seq(q.get(26)), key=lambda p: -p.get(2, 0))
        if rep:   # the leading faction; the smaller spillover shares are noise
            top = rep[0].get(2, 0)
            rw["rep"] = [[self.factions[p[1]], p[2]] for p in rep if p.get(2) == top and p.get(1) in self.factions][:3]
        if rw: r["rewards"] = rw
        r["url"] = "https://www.wowhead.com/forever/quest=%d" % i
        r["questie"], r["build"] = VERSION, BUILD
        return r

    def correct(self, r, side):
        for f in self.fixes:
            if f.get("faction") and f["faction"] != (side if r["faction"] == "Both" else r["faction"]): continue
            if "npc" in f:
                for g in r["start"] + r["end"]:
                    if g["name"] == f["npc"]: g.update(f["set"])
            elif f.get("id") == r["id"]:
                for k, v in f["set"].items():
                    if k in ("start", "end"):
                        for g in r[k]:
                            if g["name"] == v["name"]: g.update(v)
                    elif k == "rewards": r.setdefault("rewards", {}).update(v)
                    else: r[k] = copy.deepcopy(v)
        return r

    def rows(self):
        Q = self.db["Quest"]
        self.unlocks = {}
        for i in sorted(Q):
            for p in seq(Q[i].get(12)) + seq(Q[i].get(13)): self.unlocks.setdefault(abs(p), []).append(i)
        for i in sorted(Q):
            if not Q[i].get(1) or re.search(r"<(NYI|TXT|UNUSED)>", Q[i][1]): continue
            base = self.record(i, "")
            if base["faction"] != "Both":
                yield i, "", self.correct(self.record(i, base["faction"]), base["faction"]); continue
            a, h = (self.correct(self.record(i, s), s) for s in ("Alliance", "Horde"))
            if a == h: yield i, "", a
            else: yield i, "Alliance", a; yield i, "Horde", h


def zip_files(blob):
    z = zipfile.ZipFile(io.BytesIO(blob))
    return {n: z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith((".lua", ".toc"))}

def dir_files(path):
    """The same view of an installed QuestieDB addon folder."""
    files = {}
    for sub in ("src", "support/Forever"):
        for root, _, names in os.walk(os.path.join(path, sub)):
            for n in names:
                if n.endswith(".lua"):
                    p = os.path.join(root, n)
                    with open(p, encoding="utf-8", errors="replace", newline="") as f:
                        files["QuestieDB/" + os.path.relpath(p, path).replace(os.sep, "/")] = f.read()
    with open(os.path.join(path, "QuestieDB_Forever.toc"), encoding="utf-8", errors="replace", newline="") as f:
        files["QuestieDB/QuestieDB_Forever.toc"] = f.read()
    return files

def load_fixes(path):
    return json.load(open(path, encoding="utf-8"))["fixes"] if os.path.exists(path) else []

def write_index(out, rows, meta):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    tmp = out + ".tmp"
    if os.path.exists(tmp): os.remove(tmp)
    c = sqlite3.connect(tmp)
    c.executescript("create table meta(k text primary key, v text);"
                    "create table quest(id integer, side text, name text, norm text, faction text, level integer, zone text, rec text, primary key(id, side));"
                    "create index quest_norm on quest(norm);")
    c.executemany("insert into meta values(?,?)", [("built", time.strftime("%Y-%m-%d"))] + list(meta.items()))
    c.executemany("insert into quest values(?,?,?,?,?,?,?,?)",
                  [(i, s, r["name"], norm(r["name"]), r["faction"], r["level"], r["zone"], json.dumps(r, separators=(",", ":"), ensure_ascii=False)) for i, s, r in rows])
    n = c.execute("select count(distinct id) from quest").fetchone()[0]
    c.commit(); c.execute("vacuum"); c.close()
    os.replace(tmp, out)
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(os.path.dirname(HERE), "data", "quests.sqlite"))
    ap.add_argument("--zip", help="use an already downloaded copy of the release zip")
    ap.add_argument("--fixes", default=os.path.join(HERE, "quest_fixes.json"))
    args = ap.parse_args()
    if args.zip: blob = open(args.zip, "rb").read()
    else:
        print("Downloading", URL)
        with urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "quest-index-build"}), timeout=120) as resp:
            blob = resp.read()
    if hashlib.sha256(blob).hexdigest() != SHA256: sys.exit("checksum mismatch; index not built")
    b = Builder(zip_files(blob), load_fixes(args.fixes))
    n = write_index(args.out, b.rows(), {"questie": VERSION, "commit": b.meta.get("X-BUILD-COMMIT", ""), "build": BUILD, "source": URL})
    print("Indexed %d quests from QuestieDB %s into %s (%.1f MB)" % (n, VERSION, args.out, os.path.getsize(args.out) / 1e6))

if __name__ == "__main__":
    main()
