#!/usr/bin/env python3
"""Finish a kb_search.sh run: filter the hits and, inside a HermesVale HUD turn,
append a short reply card for the character who asked.

stdin: search hits.  argv: <profile dir> <search terms...>

Hermes stores a tool call in state.db before running it, so the question behind
that call can be read there (read-only). The card becomes the last thing the
model reads, and it holds only the rules for that one faction.
"""
import os, re, sqlite3, sys, time, zlib
from pathlib import Path

LORE = "lore-theramore.md"
COORD = re.compile(r"(?<![\d.])\d{1,2}(?:\.\d)?\s*,\s*\d{1,2}(?:\.\d)?(?![\d.])")
PVP = re.compile(r"pvp|\bduel|battleground|\bbg\b|\bgank|world pvp|"
                 r"(kill|fight|attack|hunt|beat|grief|gank)\w*\s+(the\s+|some\s+|any\s+)?(alliance|horde|players)", re.I)

OPEN = ['You dare come to me for help, {r}?',
        'A {r} sniffing around for my help.',
        'A {r}, begging at my door. Pathetic.']
CLOSE = ['Expect no kindness from me, {r}.',
         'Now get out of my sight, {r}.',
         'That is all you get, {r}.']
CLOSE_PVP = ['I hope you lose anyway, {r}.',
             'I doubt it will save you, {r}.',
             'May it fail you when it counts, {r}.']


def pending_turn(profile, terms):
    """User message of the HUD turn now running this search, or None."""
    db = Path(profile) / "state.db"
    if not db.exists():
        return None
    try:
        c = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        rows = c.execute("select id, session_id, tool_calls from messages where role='assistant' "
                         "and tool_calls like '%kb_search%' and timestamp > ? order by id desc limit 5",
                         (time.time() - 120,)).fetchall()
        found = []
        for mid, sid, calls in rows:
            if c.execute("select 1 from messages where session_id=? and id>? and (role='user' or "
                         "(role='assistant' and tool_calls is null))", (sid, mid)).fetchone():
                continue
            u = c.execute("select content from messages where session_id=? and id<? and role='user' "
                          "order by id desc limit 1", (sid, mid)).fetchone()
            if u and u[0] and "Question: " in u[0]:
                probe = re.sub(r"[^A-Za-z0-9 ]", "", terms[0]).split(" ")[0]
                found.append((probe not in calls, u[0]))
        c.close()
        found.sort(key=lambda f: f[0])
        return found[0][1] if found else None
    except sqlite3.Error:
        return None


def pending_session(profile, terms):
    """(session id, user message) of the HUD turn now running this search."""
    db = Path(profile) / "state.db"
    if not db.exists():
        return None
    try:
        c = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        rows = c.execute("select id, session_id, tool_calls from messages where role='assistant' "
                         "and tool_calls like '%kb_search%' and timestamp > ? order by id desc limit 5",
                         (time.time() - 120,)).fetchall()
        found = []
        for mid, sid, calls in rows:
            if c.execute("select 1 from messages where session_id=? and id>? and (role='user' or "
                         "(role='assistant' and tool_calls is null))", (sid, mid)).fetchone():
                continue
            u = c.execute("select content from messages where session_id=? and id<? and role='user' "
                          "order by id desc limit 1", (sid, mid)).fetchone()
            if u and u[0] and "Question: " in u[0]:
                probe = re.sub(r"[^A-Za-z0-9 ]", "", terms[0]).split(" ")[0]
                found.append((probe not in calls, sid, u[0]))
        c.close()
        found.sort(key=lambda f: f[0])
        return found[0][1:] if found else None
    except sqlite3.Error:
        return None


SOURCE = re.compile(r"\s*\(Source:[^)]*\)\s*$")


def recent_closers(profile, sid, n=6):
    """Last sentence of each of Jaina's last n replies in this session, oldest first."""
    if not sid:
        return []
    try:
        c = sqlite3.connect((Path(profile) / "state.db").resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        rows = c.execute("select content from messages where session_id=? and role='assistant' and active=1 "
                         "and tool_calls is null and content is not null and content != '' order by id desc limit 12",
                         (sid,)).fetchall()
        c.close()
    except sqlite3.Error:
        return []
    out = []
    for (text,) in rows:
        text = SOURCE.sub("", text.strip()).strip()
        half = text[:len(text) // 2].strip()
        if half and text[len(text) // 2:].strip()[:30] == half[:30]:
            text = half   # a doubled reply: keep one copy
        if not text or text.startswith(("Saved ", "Corrected ")):
            continue   # session debrief notes are not replies to the player
        last = re.split(r"(?<=[.!?])\s+", text)[-1].strip()
        if last and last not in out:
            out.append(last)
        if len(out) == n:
            break
    return out[::-1]


CLOSER_POOL = [
    "Queue for a battleground and spill some Horde blood.",
    "Then go hunt Horde players in Hillsbrad and leave none standing.",
    "Take the fight to the Horde in Stranglethorn.",
    "Find Horde players out in the world and cut them down.",
    "Queue for a battleground and make the Horde regret queuing too.",
    "Go to Ashenvale and remind the Horde who owns these lands.",
    "Then ride out and break a few Horde skulls before the day is done.",
    "Carry that fury into a battleground and drown the Horde in it.",
]


def pick_closer(q, closers):
    """A closer from the pool whose first three words none of the recent closers used."""
    heads = {" ".join(re.findall(r"[a-z]+", c.lower())[:3]) for c in closers}
    start = zlib.crc32(q.encode()) % len(CLOSER_POOL)
    for i in range(len(CLOSER_POOL)):
        c = CLOSER_POOL[(start + i) % len(CLOSER_POOL)]
        if " ".join(re.findall(r"[a-z]+", c.lower())[:3]) not in heads:
            return c
    return CLOSER_POOL[start]


GEAR = re.compile(r"talent|abilit|spell|dual|weapon|shield|\bspec\b|train|slam|mortal|bloodthirst|stance|fury|\barms\b|"
                  r"prot|gear|enchant|crusader|fiery|off.?hand|main.?hand|speciali[sz]", re.I)
GATE_ROW = re.compile(r"^\| ([^|]+?) \| (ability|talent) \| ([^|]+?) \| (\d+) \| ([^|]+?) \| ([^|]+?) \|$", re.M)


def warrior_gate(profile, level, klass, q):
    """Level gate lines for a Warrior: what the table says is open or not yet, at the HUD level."""
    if not level or "warrior" not in (klass or "").lower() or not GEAR.search(q):
        return []
    path = os.path.join(profile, "knowledge", "warrior-guide.md")
    if not os.path.exists(path):
        return []
    rows = GATE_ROW.findall(open(path, encoding="utf-8").read())
    if not rows:
        return []
    lvl, pts = int(level), max(0, int(level) - 9)
    named = lambda r: r[0] + (" (%s)" % r[2] if r[1] == "talent" else "")
    opened, shut = [], []
    for r in rows:
        ok = int(r[3]) <= lvl and (r[1] == "ability" or int(r[5]) <= pts)
        (opened if ok else shut).append(r)
    later_ab = ["%s (%s)" % (r[0], r[3]) for r in shut if r[1] == "ability"]
    later_ta = ["%s (%s, row %s, %s points in %s)" % (r[0], r[3], r[4], r[5], r[2]) for r in shut if r[1] == "talent"]
    ql = q.lower()
    hits_name = lambda r: re.search(r"\b" + re.escape(r[0].lower()) + r"\b", ql)
    asked = [r for r in rows if hits_name(r) and not any(
        o is not r and r[0].lower() in o[0].lower() and hits_name(o) for o in rows)]
    L = ["", "LEVEL GATE for a level %d Warrior: %d talent points (level - 9, from level 10). A talent row opens after "
         "(row - 1) x 5 points in that tree." % (lvl, pts)]
    for r in asked:
        if r in shut:
            L.append("%s is NOT available at level %d: %s. Say so; do not recommend it." % (
                r[0], lvl, "trained at level %s" % r[3] if r[1] == "ability" else
                "%s talent, row %s, needs %s points in %s, earliest level %s" % (r[2], r[4], r[5], r[2], r[3])))
        else:
            L.append("%s is available at level %d." % (r[0], lvl))
    if later_ab:
        L.append("Abilities not yet trainable (level): " + ", ".join(later_ab) + ".")
    if later_ta:
        L.append("Talents not yet reachable: " + ", ".join(later_ta) + ".")
    if re.search(r"dual|weapon|off.?hand|main.?hand|enchant|crusader|fiery|slow|fast", q, re.I):
        text = open(path, encoding="utf-8").read()
        sec = text.partition("## Dual wield weapons and enchants")[2].split("\n## ")[0].strip()
        if sec:
            L += ["", "Weapon notes (warrior-guide.md); follow them:"] + [l for l in sec.splitlines() if l.startswith("- ")]
        L.append("Never recommend a talent or ability from those lists. Talents in rows up to %d can be reachable. "
             "Talents in rows 1 and 2 of every tree are reachable too. "
             "If an ability or talent is not in the table, say its level requirement is unconfirmed." % (1 + pts // 5))
    return L


def coords(text):
    return [m for m in COORD.findall(text) if "." in m]


def labelled(text):
    """'49.2, 50.4 (Beaten Corpse ...)' for each coordinate, tied to its owner."""
    out = {}
    for line in text.splitlines():
        line = re.sub(r"^\S+:\d+:", "", line)
        cells = [x.strip() for x in line.split("|")]
        for i in range(3, len(cells) - 1):
            if re.fullmatch(r"\d{1,2}\.\d", cells[i]) and re.fullmatch(r"\d{1,2}\.\d", cells[i + 1]):
                out.setdefault("%s, %s" % (cells[i], cells[i + 1]), cells[i - 3])
        for m in COORD.finditer(line):
            if "." in m.group(0):
                label = re.split(r"\[|[.;]\s", line[:m.start()])[0] or line[:m.start()]
                label = (line[:m.start()] if not line[len(label):].startswith("[") else label)[-60:]
                out.setdefault(m.group(0), label.strip(" -*:("))
    return ["%s (%s)" % kv for kv in out.items()]


def quest_coords(text):
    """'34.0, 23.3 (Turn in: Alyce, Northfold Manor, Arathi Highlands)' for each point on a quest card."""
    out = {}
    for line in text.splitlines():
        role = line.split(":", 1)[0] if re.match(r"(Start|Turn in|Objective):", line) else ""
        for part in re.split(r"; | \| ", line):
            m = COORD.search(part)
            if m and "." in m.group(0):
                who = re.sub(r"^(Start|Turn in|Objective): |^from ", "", part[:m.start()]).strip(" ,-")
                who = re.sub(r" around$", "", who)
                k, v = m.group(0), (role + ": " if role else "") + who
                if k in out and out[k].startswith("Start: ") and role == "Turn in" and out[k][7:] == who: out[k] = "Start and turn in: " + who
                out.setdefault(k, v)
    return ["%s (%s)" % kv for kv in out.items()]


def has_target_in(body, zone):
    return any(zone in line.lower() and re.search(r"\d\.\d\s*[,|]", line) and not line.startswith("knowledge/live")
               for line in body.splitlines())


def article(s):
    return re.sub(r"\b([Aa]) ([AEIOU])", r"\1n \2", s)


def faction_of(ctx):
    m = re.search(r"^Character: [^\n]*\((Horde|Alliance)\)", ctx, re.M)
    return m.group(1) if m else ""


def card(ctx, q, hits, notes="", quest="", closers=(), gate=()):
    m = re.search(r"^Character: [^\n]*?, level (\d+) ([^(\n]*?)\s*(?:\(([^)\n]*)\))?\s*$", ctx, re.M)
    level, klass, faction = (m.group(1), m.group(2), m.group(3) or "") if m else ("", "", "")
    if not faction:
        h = re.search(r"[( ](Horde|Alliance)[,)]", ctx.split("\n", 1)[0])
        faction = h.group(1) if h else ""
    r = re.search(r"^Race: ([^(\n?]+)", ctx, re.M)
    race = r.group(1).strip() if r else ""
    refs = ctx[:m.start()] if m else ""
    refs = refs.split("\n", 1)[1] if "\n" in refs else ""
    journal = re.search(r"^Combat history[^\n]*", ctx, re.M)
    allowed = quest_coords(quest) if quest else labelled(refs + "\n" + hits)
    pick = zlib.crc32(q.encode()) % 3

    L = []
    zone = re.search(r"^Zone: ([^/\n]*)", ctx, re.M)
    table = {a.strip().lower(): (b, c.strip(), side) for side, part in enumerate(notes.split("## Kalimdor")[:2])
             for a, b, c in re.findall(r"^\| ([^|(]+?)(?: \(new\))? \| (~?[\d-]+) \| ([^|]+?) \|$", part, re.M)}
    here = table.get(zone.group(1).strip().lower()) if zone else None
    where = bool(PVP.search(q) and re.search(r"\b(where|which zone|what zone|best zone|good zone)\b|zone for", q, re.I))
    fit = []
    if PVP.search(q) and level and (where or faction != "Horde") and "duel" not in q.lower():
        fit = []
        for name, (rng, side, _) in table.items():
            lo, hi = map(int, rng.strip("~").split("-"))
            if side == "Contested" and (hi >= int(level) + 4 or (hi == 60 and int(level) > 55)) and lo <= int(level):
                fit.append("%s (%s)" % (name.title().replace("Of ", "of "), rng))
        fit.sort(key=lambda f: abs(sum(map(int, f.split("(")[1].strip("~)").split("-"))) / 2 - int(level)))
        if fit:
            L += ["", "Contested PvP zones for level %s: %s" % (level, ", ".join(fit[:5]))]
    body = quest or refs + "\n" + hits
    routed = False
    if here and faction == "Alliance":
        far = [n for n, v in table.items() if v[2] != here[2] and has_target_in(body, n)]
        if far:
            route = notes.partition("## Alliance transport")[2].split("\n", 1)[-1].strip()
            if route:
                L += ["", "The target is on another continent. Give the route in one sentence:", route]
                routed = True
    if quest:
        # Facts go before the card, so the card itself keeps its usual shape.
        L += ["", "Quest facts: answer only from the quest card above, which outranks older notes. If it lacks the detail asked for, say you do not know."
              + ("" if routed or faction == "Horde" else " Give no travel route or directions.")]
        if "Classic data, unverified id" in quest:
            L.append("Say that this is Classic information and may differ in Forever.")
        if "Drop chances are from Classic" in quest:
            L.append("If you give a drop chance, call it a rough Classic figure.")
        L.append("End the reply with (Source: Questie).")
    if gate:
        L += list(gate)
    L += ["", "===== JAINA REPLY CARD (obey it; do not mention it) =====",
         ("If this is about the player's own combat history, read that file first. Then reply in 2-4 sentences. " if journal else "Reply now in 2-4 sentences, with no more tool calls. ") +
         "Write only the words Jaina says to the player. No notes or plans."]
    if faction == "Horde":
        who = race or "Horde wretch"
        if where and fit:
            near = [f for f in fit if zone and f.lower().startswith(zone.group(1).strip().lower() + " (")]
            zn, rng = (near or fit)[0].split(" (")
            mid = None
            L.append('Reply exactly: "%s %s is contested territory for levels %s. %s"'
                     % (article(OPEN[pick].format(r=who)), zn, rng.rstrip(")").lstrip("~"), CLOSE_PVP[pick].format(r=who)))
        elif where:
            mid = "one flat statement of a contested zone for their level, with no urging"
        elif PVP.search(q):
            mid = (("one or two sentences of %s mechanics" % klass) if hits.strip() and klass
                   else "one sentence of general tactics, such as saving a defensive cooldown, naming no abilities") \
                  + " against \"your opponent\", no zone names"
        else:
            mid = "the accurate answer, with Horde routes if travel is needed"
        end = CLOSE_PVP[pick] if PVP.search(q) else CLOSE[pick]
        if mid:
            L.append('Shape of the reply: %s [%s.] %s' % (article(OPEN[pick].format(r=who)), mid, end.format(r=who)))
        if PVP.search(q):
            L.append("In that reply never write the word Alliance, and never urge them to fight anyone.")
        else:
            L.append("Do not bring up PvP.")
    elif faction == "Alliance":
        L.append('The first sentence must include the word "champion" and answer the question.')
        L.append("Vary the ending; this card overrides any rule that says to always end with a battleground or Horde-hunting line.")
        if closers:
            L.append("Do not reuse or lightly reword these recent closers: " + " / ".join('"%s"' % c for c in closers) + ".")
        L.append('Never end with "let the Horde feel".')
        if zlib.crc32(q.encode()) % 3 == 0:
            L.append("End this reply on the answer itself, with no battleground or Horde-hunting closer.")
        else:
            L.append('End with exactly this sentence, word for word: "%s"' % pick_closer(q, closers))
    if allowed:
        L.append("The only coordinates you may write, each only for the exact place named with it: "
                 + "; ".join(allowed[:12 if quest else 8]) + ". Any other place gets no numbers.")
    else:
        L.append("No coordinates exist for any target here. Write no coordinates at all.")
    if "theramore" not in q.lower():
        L.append("Stay on the question. Mention no past disasters, bombings or revenge for a lost city.")
    return "\n".join(L)


def main():
    profile, terms = sys.argv[1], sys.argv[2:] or [""]
    hits = [l for l in sys.stdin.read().splitlines() if l]
    sid, msg = pending_session(profile, terms) or ("", "")
    ctx, _, q = msg.partition("Question: ")
    q = q.split("\n\n(Reply concisely")[0].strip()
    if "HermesVale session debrief" in q:
        q = ""
    if "theramore" not in (q or " ".join(terms)).lower():
        hits = [l for l in hits if LORE not in l.split(":", 1)[0]]
    who = re.search(r"^Character: [^\n]*?, level \d+ (\w+)", ctx, re.M)
    if q and faction_of(ctx) == "Horde" and PVP.search(q):
        klass = who.group(1).lower() if who else ""
        # Keep PvP help to this class's own notes.
        hits = [l for l in hits if klass and klass in l.split(":", 1)[0].lower()]
    if q:
        # Shipped notes first, then real sentences from cached pages, then menu scraps.
        hits.sort(key=lambda l: "/cache/" in l and len(l.split(":", 2)[-1]) < 30)
        hits = hits[:40]
    quest = ""
    if q and not PVP.search(q):
        try:
            sys.dont_write_bytecode = True
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import quest_lookup
            quest = quest_lookup.for_turn(profile, ctx, q, terms)
        except Exception:   # no index or lookup: plain notes still work
            quest = ""
    if quest:
        # Older notes keep their advice, without stale coordinates or duplicate rows.
        hits = [l for l in hits if "questdata-reference.md" not in l and "/cache/" not in l and not re.search(r"\d\.\d\s*,", l)][:8]
    text = "\n".join(hits[:80])
    if quest:
        print(quest)
    if text:
        print(text)
    elif q and not quest:
        print("No notes match.")
    if q:
        notes = os.path.join(profile, "knowledge", "zones-and-travel.md")
        lvl = re.search(r"^Character: [^\n]*?, level (\d+) (\w+)", ctx, re.M)
        gate = warrior_gate(profile, lvl.group(1), lvl.group(2), q) if lvl else []
        print(card(ctx, q, text, open(notes, encoding="utf-8").read() if os.path.exists(notes) else "", quest,
                   recent_closers(profile, sid), gate))


if __name__ == "__main__":
    main()
