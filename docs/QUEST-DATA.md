# Quest data

How Jaina's local quest lookup is built, how the HermesVale HUD feeds it quest ids, and how the quest updater keeps it current when the game or QuestieDB changes. For a short overview see [Quest lookup](../README.md#quest-lookup) in the README.

## Contents

- [What the quest lookup is](#what-the-quest-lookup-is)
- [Quest ids from the HermesVale HUD](#quest-ids-from-the-hermesvale-hud)
- [Building the index](#building-the-index)
- [The quest updater](#the-quest-updater)
- [Turning automatic updates on](#turning-automatic-updates-on)
- [The systemd units](#the-systemd-units)
- [Manual commands](#manual-commands)
- [Rollback and accept](#rollback-and-accept)
- [Safety checks](#safety-checks)
- [What gets written where](#what-gets-written-where)
- [Data sources and licensing](#data-sources-and-licensing)
- [Troubleshooting](#troubleshooting)

## What the quest lookup is

Jaina answers quest questions from a local SQLite index, `data/quests.sqlite` in her profile. Each quest card gives the quest giver and turn-in with zone and coordinates, the objectives and their counts, prerequisites and follow-ups, the faction, the level, and the rewards (money rewards are not included). The index holds the WoW Forever quests from QuestieDB, keyed by the Forever quest id.

Why a local index: the bot should cite coordinates and NPCs that come from data, not from memory, and it should work without a network lookup on every question.

## Quest ids from the HermesVale HUD

Since HermesVale 0.5.2, the addon records each quest's id, and the HUD writes it after the quest title in the context block of every question:

```
Active quests (3):
- Lost in Battle [#4921] [L20]: 6/15 Defias Trapper
```

During a HUD turn, `scripts/kb_reply_card.py` calls `scripts/quest_lookup.py`. The lookup tries, in order:

1. a quest id written as `[#id]`, in the question or in the HUD's quest list;
2. the quest name;
3. a close spelling of the name.

The matching quest card is placed before the notes, and its coordinates are the ones Jaina may cite. Classic quests are never matched by id. HermesVale 0.5.2 also removed its automatic Wowhead Classic lookup, because Classic pages can describe different quests, ids and drop data than WoW Forever. Each quest card links to the quest's Wowhead Forever page (`https://www.wowhead.com/forever/quest=<id>`) instead.

The pipeline is described from the HUD side in [HermesVale's quest data notes](https://github.com/noblebrown-69/HermesVale/blob/main/docs/QUEST-DATA.md).

## Building the index

The repository ships only the code, never the quest data. `install.sh` runs `scripts/quest_index_build.py`, which downloads the pinned Forever release v1.1.19 of [QuestieDB](https://github.com/Questie/QuestieDB), checks its SHA-256 and writes `data/quests.sqlite`. Pass `--no-quests` to skip this step. Without an index, Jaina answers from her notes.

```bash
python3 ~/.hermes/profiles/<profile>/scripts/quest_index_build.py              # build or rebuild
python3 ~/.hermes/profiles/<profile>/scripts/quest_index_build.py --zip FILE   # use a downloaded copy
bash ~/.hermes/profiles/<profile>/scripts/kb_search.sh --quest 4921
bash ~/.hermes/profiles/<profile>/scripts/kb_search.sh --quest --faction Alliance "Lost in Battle"
```

`scripts/quest_fixes.json` holds a few hand corrections, each with a reason and a source. An entry with `"faction"` applies to that faction only. The builder applies them every time it builds, and so does the updater.

## The quest updater

`scripts/quest_update.py` keeps the index current. Game patches and new QuestieDB releases change quests, and an index built once would slowly drift. The updater is a plain script: no model fetches or writes quest data, so nothing can be invented.

**Why it lives here.** The updater belongs to the Hermes profile, which owns the index, the corrections and the knowledge files it writes to. The HermesVale HUD does not run it and runs no Python.

**When a check runs.** A run does real work only when a check is due:

- the client build recorded in the game's `.build.info` changed;
- the installed QuestieDB addon changed;
- `quest_fixes.json` changed;
- a week has passed since the last check;
- after a game update that arrived before new quest data, once a day for up to a week.

**Which source it uses.**

1. The QuestieDB addon installed in `_forever_/Interface/AddOns/QuestieDB`, if it is there and its version is at least as new as the index. That copy matches the player's client.
2. Otherwise, the latest stable Forever release of QuestieDB on GitHub. The updater checks the SHA-256 that GitHub publishes for the download, remembers it, and refuses a release whose file changed after it was pinned.

It never moves to an older QuestieDB version.

**What a run does.** It builds a new index separately, applies `quest_fixes.json`, compares the result with the current index, and applies the [safety checks](#safety-checks). If they pass, the new index replaces the old one and the old one is kept for rollback.

## Turning automatic updates on

Automatic updates are **opt-in**. `install.sh` builds the index but does not install the schedule. On Linux with systemd, turn them on with:

```bash
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py --install-timer
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py --install-timer --wow "/path/to/World of Warcraft"
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py --install-timer --dry-run   # show the unit files only
```

`--install-timer` finds the World of Warcraft folder from `wow_root` in the HermesVale config (`~/.config/hermesvale/config.ini`), `HV_WOW_ROOT`, or the usual Wine and Steam locations. If it cannot find the game, it still installs the daily timer, and you can add the path watcher later by running it again with `--wow`. `--notes FILE` adds another verified notes file to the conflict check; it can be repeated.

The units are named after the profile, `quest-update-<profile>.*`, so several profiles can each have their own.

To turn automatic updates off:

```bash
systemctl --user disable --now quest-update-<profile>.timer quest-update-<profile>.path
```

## The systemd units

The templates are in [`systemd/`](../systemd) and contain no user paths. `--install-timer` fills in the placeholders (`@PROFILE@`, `@PYTHON@`, `@SCRIPT@`, `@PROFILE_DIR@`, `@BUILD_INFO@`) for the current user and writes the result to `~/.config/systemd/user/` (or `$XDG_CONFIG_HOME/systemd/user/`).

| Template | Installed as | Purpose |
| --- | --- | --- |
| `quest-update.service` | `quest-update-<profile>.service` | Runs `quest_update.py` once, at low priority, with a 15 minute limit. |
| `quest-update.timer` | `quest-update-<profile>.timer` | Starts the service daily at about 06:40, with a random delay of up to 10 minutes. `Persistent=true` runs a missed check after the computer was off. |
| `quest-update.path` | `quest-update-<profile>.path` | Starts the service when the game's `.build.info` changes, so a patch is noticed soon after it lands. |

The daily timer run is cheap: it exits at once unless a check is due.

## Manual commands

```bash
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py          # check if due (what the timer runs)
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py --now    # check now
systemctl --user start quest-update-<profile>.service               # the same, through systemd
journalctl --user -u quest-update-<profile>.service                  # read past runs
systemctl --user list-timers quest-update-<profile>.timer           # next scheduled check
```

Only one update runs at a time; a second one exits with "Another update is running."

## Rollback and accept

```bash
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py --rollback   # go back to the previous index
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py --accept     # apply an update the safety check refused
```

The last two previous indexes are kept in `data/quest-update/rollback/`, so `--rollback` can go back twice. After a rollback, the version that was rolled back is held, and later runs do not reapply it until you run `--accept`. `--accept` applies a held or refused update, except one with no quests at all. A rollback is also written to the changelog.

## Safety checks

The old index stays in place, and the reason is written to the review file, when:

- more than 10% of the quests would disappear;
- more than half of the quests would change at once;
- the new data has no quests;
- QuestieDB renumbered any of the quest, NPC, item or object fields the builder reads, which would make the data be misread;
- the download's checksum does not match, the release changed after it was pinned, or the release is not a stable Forever release;
- the data cannot be read.

A refused version stays held until `--accept`.

## What gets written where

All paths are inside the profile, `~/.hermes/profiles/<profile>/`.

| Path | Contents |
| --- | --- |
| `data/quests.sqlite` | The current quest index. |
| `data/quest-update/state.json` | Last check, client build, source, pinned checksums and held versions. |
| `data/quest-update/config.json` | The game folder and extra notes files saved by `--install-timer`. |
| `data/quest-update/rollback/` | The last two previous indexes. |
| `data/quest-update/diffs/` | The last ten full comparisons, including refused ones (`-refused.json`). |
| `knowledge/live/quest-updates.md` | A short changelog for Jaina: the latest five updates, each listing new, removed and changed quests with their ids. `kb_search` finds it, so asking "which quests changed?" brings up the latest one. |
| `data/quest-update/review.md` | Things to check by hand: refused updates, corrected quests whose upstream data changed, corrections that no longer match, and changed quests that `knowledge/quests.md` covers. |

Profile updates never replace `data/` or `knowledge/live/`. Once automatic updates are on, re-running `install.sh` runs the updater instead of rebuilding the pinned release, so the index cannot go backwards.

## Data sources and licensing

- Quest data comes from [QuestieDB](https://github.com/Questie/QuestieDB), either from the installed addon or from its GitHub releases.
- QuestieDB's license is not a standard open-source license, so **no QuestieDB data is committed to this repository**. Users generate the index on their own machine, and the generated files are for local use; do not redistribute them.
- The code in this repository is MIT licensed.
- The updater contacts GitHub only to read QuestieDB releases. It sends no character or chat data.

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| `No quest index yet. Run quest_index_build.py first.` | Build the index (see [Building the index](#building-the-index)). |
| `Missing systemd/quest-update.*` | The templates were not installed into the profile. Update the profile with `./install.sh`, or copy `systemd/` from the repository into the profile. |
| `World of Warcraft folder not found` | Run `--install-timer --wow "/path/to/World of Warcraft"`, the folder that contains `.build.info` and `_forever_`. |
| The path watcher does not fire | Check it with `systemctl --user status quest-update-<profile>.path`. If the game folder was not found at install time, the watcher was skipped. |
| `Installed QuestieDB ... is older than the index` | Normal. The installed addon is behind, so the updater uses GitHub releases and never downgrades. |
| `Refused: ...` | The old index stays. Read `data/quest-update/review.md` and the diff in `data/quest-update/diffs/`. If the change is genuine, run `--accept`. |
| `... was refused or rolled back earlier` | The held version is skipped. Run `--accept` to apply it. |
| `Another update is running.` | Wait for it to finish. |
| `systemctl --user` fails | Automatic updates need a Linux systemd user session. Run `quest_update.py --now` by hand or from your own scheduler instead. |
| An update looks wrong in game | Run `--rollback`, then check `data/quest-update/review.md`. |
