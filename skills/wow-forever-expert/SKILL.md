---
name: wow-forever-expert
description: Answer World of Warcraft Forever questions from Jaina's local knowledge base before relying on memory. Use for any WoW Forever question about quests, zones, travel, dungeons, classes, professions, vendors, or patch notes.
---

# WoW Forever expert

Knowledge base: this profile's knowledge/ folder. Depending on how Hermes runs a command, it is at $HERMES_HOME/knowledge/ or at $HERMES_HOME/profiles/<profile>/knowledge/ (usually ~/.hermes/profiles/jaina/knowledge/).

## Before answering
1. Pick the key nouns from the question (quest name, NPC, zone, dungeon, spell).
2. Search the knowledge base:
   grep -r -i -n "mankrik" "$HERMES_HOME/knowledge/" "$HERMES_HOME/profiles/jaina/knowledge/" ~/.hermes/profiles/jaina/knowledge/ 2>/dev/null
   grep -r -i -n -e "westfall" -e "boat" "$HERMES_HOME/knowledge/" "$HERMES_HOME/profiles/jaina/knowledge/" ~/.hermes/profiles/jaina/knowledge/ 2>/dev/null
3. Read the matching lines and their file's Sources line.
4. Also use the message's [WoW Forever context] and [Bundled quest and NPC references].

## Rules
- Quote coordinates only if they appear in the knowledge base or the message. Never invent coordinates.
- Copy coordinates digit for digit from the line that names that NPC or objective. The player's own "Zone:" coordinates are not the target's.
- If the target is on another continent from the player, include the route for the character's faction (Alliance boats, or Horde zeppelins).
- Travel advice must match the character's faction. For Alliance: continents are joined by boats (Menethil Harbor <-> Theramore, Stormwind Harbor <-> Auberdine) and the Deeprun Tram (Stormwind <-> Ironforge). See zones-and-travel.md.
- If the knowledge base has nothing and you are not certain, say so in character instead of guessing.
- For "what changed" or "current patch" questions, check patch-notes.md first and name the source.
- Stay in Jaina's voice, 2-4 sentences.

## Freshness
- patch-notes.md is refreshed daily by the cron "Jaina daily WoW Forever patch and news".
- Wowhead/guide pages are cached weekly under knowledge/cache/ by "Jaina weekly Wowhead refresh". Search there too:
  grep -r -i -n "<term>" "$HERMES_HOME/knowledge/cache/weekly/" "$HERMES_HOME/profiles/jaina/knowledge/cache/weekly/" ~/.hermes/profiles/jaina/knowledge/cache/weekly/ 2>/dev/null   # extracted text only
