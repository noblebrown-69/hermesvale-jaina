<img src="assets/avatar.png" alt="Jaina Proudmoore" width="160" height="160">

# hermesvale-jaina

## What it is

Jaina is a ready-made Hermes Agent profile that answers questions about **World of Warcraft: Forever** from inside the game, through the [HermesVale](https://github.com/noblebrown-69/HermesVale) addon and desktop HUD. This repository is a [Hermes profile distribution](distribution.yaml): installing it creates Jaina as her own Hermes profile, with her personality, a sourced WoW Forever knowledge base and two jobs that keep that knowledge current. The HUD talks directly to your Hermes gateway; no Discord is involved.

## Who she is

Jaina Proudmoore, Lady of Theramore: bloodthirsty, eager for battle and PvP, and strongly anti-Horde. She mentions Theramore only when the question itself names it, or as the port in a boat route. She answers in two to four sentences and stays in character from the first one. She checks her knowledge base before answering, gives only coordinates found in your game context or her notes for that exact place, and says so when she doesn't know something.

- **Horde characters:** she treats them as enemies. Every reply opens with contempt and addresses the character by race when the HUD reports it. She then gives the correct answer, including Horde travel routes. She never cheers them on against the Alliance: for PvP questions she gives cold, neutral tactics or names a contested zone. Her trash talk stays PG-13 and targets the faction and its leaders, never real-world groups.
- **Alliance characters:** she speaks as their commander and calls them champion. She is bloodthirsty on their behalf, gives Alliance travel routes, and ends every reply by urging them to queue for a battleground or hunt Horde players in contested zones. On Normal or Roleplay rulesets she suggests battlegrounds or `/pvp`.

Example replies to "Where is Mankrik's wife?":

**Horde Tauren**

> You dare come to me for help, Tauren? Her corpse, the Beaten Corpse, lies at The Barrens 49.2, 50.4; click it and return to Mankrik at 52.0, 31.4. Expect no kindness from me, Tauren.

**Alliance, in Westfall**

> Her corpse, the Beaten Corpse, lies at The Barrens 49.2, 50.4, champion. Take the Deeprun Tram from Stormwind to Ironforge, travel to Menethil Harbor, sail to Theramore and cross into the Barrens. Then queue for a battleground and cut some Horde down.

## How it works with HermesVale

[HermesVale](https://github.com/noblebrown-69/HermesVale) is a separate project made of a WoW addon and a desktop HUD. This repository provides the Hermes profile that answers its questions.

```mermaid
flowchart LR
    A["Type a question in the in-game /hv panel"] --> B["Addon draws it as a pixel strip"]
    B --> C["Desktop HUD reads the strip from the screen"]
    C --> D["POST to Hermes gateway /p/&lt;profile&gt;"]
    D --> E["Jaina searches her knowledge base and answers"]
    E --> F["Answer appears on the HUD and in the docked box"]
```

1. With the HUD running, open the in-game panel with `/hv` or the minimap icon. Type a question and press Enter, or type `/hv ask <question>`.
2. The addon encodes the question as a thin strip of colored pixels along the top edge of the screen.
3. The HUD passively reads that strip. It adds a `[HermesVale in-game HUD ...]` header and your character's name, class, race, faction, level, zone, coordinates and quests, plus any matching quest references.
4. The HUD sends this to your local Hermes gateway at `http://127.0.0.1:8642/p/<profile>/v1/chat/completions`, authenticating with the profile's `API_SERVER_KEY`. It also sends the short `persona` line from its config. From HermesVale v0.4.1 it attaches the rules for your character's faction from `scripts/voice_rules.txt`, so her voice holds even if she skips the search.
5. On every question Jaina first runs `bash "$HERMES_HOME/scripts/kb_search.sh" "<term>"` in the terminal. During a HUD turn the search reads that turn's question, read-only, from the profile's `state.db` and ends with a short reply card for your character's faction and the coordinates she may use. The search still works with the bundled notes if `knowledge/live/` is missing.
6. The answer appears on the HUD and in a docked, click-through box over the in-game panel, without a `/reload`.

**Nothing reads or writes the game's memory, and nothing sends input to the game.** The addon only paints pixels and writes its own SavedVariables; the HUD only reads those pixels and SavedVariables.

You can also press **Ctrl+Shift+H** to open the HUD and type your question there. If you have more than one bot, choose Jaina.

## What's in the profile

| Path | Contents |
| --- | --- |
| `SOUL.md` | Jaina's persona, her behavior toward each faction, her lore guardrails (Theramore is blamed only on Garrosh Hellscream and his Horde, never on unconnected factions such as the Defias), and her rules for accurate answers. |
| `config.yaml` | Hermes settings. **No model is shipped**; you choose one after installing. Fresh installs turn off four optional Hermes agent-guidance prompt blocks that make small models narrate their plans. On an existing profile, add the `agent:` block from this file to yours. |
| `skills/wow-forever-expert/` | The skill that tells her to search her knowledge base before answering. |
| `knowledge/` | Sourced notes on WoW Forever: differences from Classic, patch notes, zones and travel, quests, dungeons, a warrior guide, professions, vendors and trainers, and a lore reference on Theramore and faction allegiances (`lore-factions.md`, and `lore-theramore.md`, which the search returns only when Theramore is named). See [knowledge/sources.md](knowledge/sources.md). |
| `knowledge/live/` | Created, along with `knowledge/live/cache/weekly/`, by `install.sh`. The update jobs store newer patch news, refreshed web pages and a log here. Profile updates never replace it. |
| `scripts/` | `kb_search.sh` searches the knowledge base and `kb_reply_card.py` adds the reply card and `voice_rules.txt` holds the rules the HUD always attaches; `quest_index_build.py`, `quest_update.py`, `quest_lookup.py` and `quest_fixes.json` provide the [quest lookup](#quest-lookup); the other scripts fetch data for the update jobs. |
| `cron/jobs.json` | The two scheduled update jobs. |
| `systemd/` | Templates for the optional quest updater's systemd user units, filled in by `quest_update.py --install-timer`. See [docs/QUEST-DATA.md](docs/QUEST-DATA.md). |
| `assets/avatar.png` | Jaina's 256×256 profile avatar, displayed by Hermes. The larger portrait, [assets/avatar-full.png](assets/avatar-full.png), is available in this repository. |

## Requirements

- **Hermes Agent ≥ 1.1.0**, with its gateway and API server running on `127.0.0.1:8642`.
- **A model of your choice.** A named Hermes profile does not inherit another profile's model.
- **The [HermesVale](https://github.com/noblebrown-69/HermesVale) HUD and addon**, installed as described in its README.
- For the installer: bash (Linux, or Git Bash on Windows), git, openssl and Python 3.

## Install

Replace `<profile>` in the commands and paths below with your profile name. The default is `jaina`; use another name with `--name`.

```bash
git clone https://github.com/noblebrown-69/hermesvale-jaina
cd hermesvale-jaina
./install.sh
hermes -p <profile> model
```

The last command chooses the model for the profile. To install without cloning:

```bash
curl -fsSL https://raw.githubusercontent.com/noblebrown-69/hermesvale-jaina/main/install.sh | bash
hermes -p <profile> model
```

Installer options (`./install.sh --help`):

```bash
./install.sh                 # install or update profile "jaina"
./install.sh --name NAME     # use another profile name (lowercased, as Hermes stores it)
./install.sh --source DIR    # install from a local checkout instead of GitHub (fresh installs)
./install.sh --no-hud        # skip writing the HermesVale config
./install.sh --no-quests     # skip building the local quest index
```

`install.sh` does the following:

1. **Installs the profile** with `hermes profile install`, or updates it if it was already installed from this distribution. It won't overwrite a same-named profile from another source, and it rejects the name `default`.
2. **Creates** `knowledge/live/` and `knowledge/live/cache/weekly/` in the profile, keeping anything already there.
3. **Generates an API key** and saves `API_SERVER_KEY` to `~/.hermes/profiles/<profile>/.env` with mode 600, without printing it. An existing key is kept.
4. **Resumes the update jobs on a fresh install only.** Hermes installs them paused. Re-running the installer leaves your jobs as they are.
5. **Writes the HUD config**, adding `[bot.<profile>]` to `~/.config/hermesvale/config.ini` (`%APPDATA%\HermesVale\config.ini` on Windows) and keeping other bots. It stores the path to the key file, not the key itself. Jaina becomes the default bot if none is set.
6. **Asks you to choose a model** if the profile doesn't have one yet.

To write to a different HUD config file, run `HV_CONFIG=/path/to/config.ini ./install.sh`. The installer also honors `HERMESVALE_CONFIG` when `HV_CONFIG` is unset. It warns you if the current folder or the HUD's executable folder has a `config.ini` that the HUD would read first.

The running gateway picks up a new profile within about 30 seconds. To check the install:

```bash
hermes profile info <profile>
hermes -p <profile> cron list
bash ~/.hermes/profiles/<profile>/scripts/kb_search.sh "mankrik"
hermesvale --ask "Where is Mankrik's wife?" --bot <profile>
```

You can also run `hermes profile install https://github.com/noblebrown-69/hermesvale-jaina` directly, but then you need to set up the API key, resume the jobs and configure the HUD yourself. The update jobs create `knowledge/live/` when they first run.

## Updating

```bash
cd hermesvale-jaina
git pull
./install.sh
```

You can also run `hermes profile update <profile>`. Both replace the files listed under `distribution_owned` in [distribution.yaml](distribution.yaml): `SOUL.md`, `skills/`, `scripts/`, the bundled `knowledge/*.md` files and `assets/avatar.png`. Shipped cron job definitions are merged, and your own jobs are kept.

Updates keep your `config.yaml` and model choice (unless you pass `--force-config`), your API key, memories and sessions, everything the update jobs wrote to `knowledge/live/`, and whether each job is paused or active. **A job you paused stays paused.** Back up any edits to the replaced files before updating.

Re-running `./install.sh` resets the settings it manages in the HUD's `[bot.<profile>]` section, including the `persona` line. Pass `--no-hud` to leave the HUD config untouched.

## Uninstall

```bash
hermes profile delete <profile>
```

This removes the profile, including its API key, knowledge base and update jobs. Then delete the `[bot.<profile>]` section from the HermesVale `config.ini`, and change or remove `default_bot = <profile>` if it is there.

## Quest lookup

Jaina can answer quest questions from a local index of WoW Forever quests: giver and turn-in with coordinates, objectives, prerequisites, follow-ups and rewards. Money rewards are not included.

The repository ships only the code. `install.sh` runs `scripts/quest_index_build.py`, which downloads the pinned Forever release v1.1.19 of [QuestieDB](https://github.com/Questie/QuestieDB), checks its SHA-256 and writes `data/quests.sqlite` inside the profile. That file is for local use; do not redistribute it. If the build fails, or you pass `--no-quests`, Jaina keeps answering from her notes.

```bash
python3 ~/.hermes/profiles/<profile>/scripts/quest_index_build.py              # build or rebuild
python3 ~/.hermes/profiles/<profile>/scripts/quest_index_build.py --zip FILE   # use a downloaded copy
bash ~/.hermes/profiles/<profile>/scripts/kb_search.sh --quest 20
bash ~/.hermes/profiles/<profile>/scripts/kb_search.sh --quest --faction Horde "Special Deliveries"
```

- **Lookup.** During a HUD turn, `kb_reply_card.py` calls `scripts/quest_lookup.py`. It uses a quest id from the question or from the HUD's quest list (HermesVale 0.5.2 or later), then the quest name, then a close spelling. The matching quest card comes before the notes, and its coordinates are the ones Jaina may cite.
- **Corrections.** `scripts/quest_fixes.json` holds a few hand corrections, each with a reason and a source. An entry with `"faction"` applies to that faction only. Rebuild the index after editing it, or run `quest_update.py` if you use automatic updates.
- **Drop chances** come from Classic tables and are labelled that way.
- **Classic fallback.** Classic quests are never matched by id. None are shipped. If you add `data/classic-quests.json`, a list of objects with `name`, `giver`, `zone`, `end` and `text`, a command-line lookup with `--giver` and `--zone` can fall back to it when all three match. The result is tagged as unverified Classic data and carries no coordinates.

### Keeping quest data current

`scripts/quest_update.py` keeps the index current when the game or QuestieDB changes. It is optional (**opt-in**) and uses systemd user units on Linux. `install.sh` builds the index but does not schedule updates; `--no-quests` skips the index entirely. No model fetches or writes quest data.

```bash
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py --install-timer   # turn automatic updates on; add --wow DIR if the game is not found
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py --install-timer --dry-run   # show the unit files without installing them
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py --now             # check now
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py --rollback        # go back to the previous index
python3 ~/.hermes/profiles/<profile>/scripts/quest_update.py --accept          # apply an update the safety check refused
systemctl --user disable --now quest-update-<profile>.timer quest-update-<profile>.path   # turn it off
```

- **When.** A daily timer at about 06:40 checks whether anything changed, and a path watcher checks as soon as the client build in the game's `.build.info` changes. A check is due when the client build, the installed QuestieDB addon or `quest_fixes.json` changed, or a week has passed.
- **Source.** The installed QuestieDB addon, if it is at least as new as the index; otherwise the latest stable Forever release of QuestieDB on GitHub, checked against its SHA-256. It never downgrades.
- **Safety.** If more than 10% of quests would disappear, more than half would change, or QuestieDB renumbered the fields the builder reads, the old index stays. The two previous indexes are kept for `--rollback`.
- **Output.** A short changelog for Jaina in `knowledge/live/quest-updates.md`, and items to check by hand in `data/quest-update/review.md`.
- **Data.** QuestieDB data is never committed; each user generates the index locally.

The full details, including the unit templates, rollback and accept, every safety check and troubleshooting, are in [docs/QUEST-DATA.md](docs/QUEST-DATA.md). [HermesVale](https://github.com/noblebrown-69/HermesVale) describes the same pipeline from the HUD side in its [docs/QUEST-DATA.md](https://github.com/noblebrown-69/HermesVale/blob/main/docs/QUEST-DATA.md).

## The update jobs

| Job | Schedule | What it does |
| --- | --- | --- |
| `jaina-daily-forever-patchnotes` | Daily at 05:17 | Reads [Blizzard's news](https://worldofwarcraft.blizzard.com/en-us/news) and [Wowhead's WoW Forever news](https://www.wowhead.com/forever/news) and adds new WoW Forever items to `knowledge/live/patch-updates.md`. |
| `jaina-weekly-wowhead-refresh` | Mondays and Thursdays at 06:23 | Refreshes 15 pages from Wowhead, Classic WoW Forever and ForeverDB into `knowledge/live/cache/weekly/`. |

Both jobs fetch pages themselves, without calling a model. They follow each site's `robots.txt`, wait at least **two seconds between requests to the same site**, and use conditional requests so unchanged pages aren't downloaded again. They log their runs to `knowledge/live/UPDATES.log`. **They never message you**: their output stays in local files.

```bash
hermes -p <profile> cron list
hermes -p <profile> cron pause <id>
hermes -p <profile> cron resume <id>
```

## Customizing

**Another profile name:**

```bash
./install.sh --name lady-jaina
hermes -p <profile> model
```

Names are lowercased and may contain letters, digits, `-` and `_`. In this example, `<profile>` is `lady-jaina`. The HUD section is named after the profile. Pass the same `--name` when updating.

**Persona:** edit `~/.hermes/profiles/<profile>/SOUL.md` and the `persona` line in the `[bot.<profile>]` section of the HUD config, since the HUD sends that line with every question, and the rules in `scripts/kb_reply_card.py` and `scripts/voice_rules.txt`. To keep your changes across updates, fork this repository and edit them in your fork.

**Avatar:** anyone can use `assets/avatar.png` or `assets/avatar-full.png`. To use a different picture, replace `assets/avatar.png` in your profile with your own 256×256 PNG.

## Privacy

The connection between the HUD and Hermes is local only. The HUD sends your questions and character context to the local Hermes gateway, and Hermes binds its API server to `127.0.0.1` by default; keep that default. The API key stays in your profile with mode 600, and the installer never prints it.

With a local model, your questions and game context stay on your computer. If you choose a hosted model, Hermes sends them to that provider. The update jobs separately download public web pages, and the optional quest updater contacts GitHub for QuestieDB releases. Neither sends character or chat data.

## License

[MIT](LICENSE)

## Credits

This is an unofficial fan project and is not affiliated with, endorsed by or sponsored by Blizzard Entertainment. World of Warcraft is a trademark of Blizzard Entertainment, Inc. Game information comes from Blizzard, Wowhead, QuestieDB (downloaded locally) and the other sources listed in [knowledge/sources.md](knowledge/sources.md).
