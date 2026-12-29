# hermesvale-jaina

Jaina Proudmoore, as she is in the days right after the Horde's mana bomb destroyed Theramore, is a World of Warcraft: Forever companion for the [HermesVale](https://github.com/noblebrown-69/HermesVale) in-game HUD. This repository is a Hermes profile distribution: one command installs her as her own Hermes profile, with a sourced WoW Forever knowledge base, a lookup skill, and two quiet update jobs (daily patch notes and news, and a twice-weekly Wowhead and guide refresh). She answers Alliance characters as cold allies and nudges them toward battlegrounds and PvP, and answers Horde characters accurately but with open contempt, addressing them by race when the HUD reports it. Everything runs on your own Hermes gateway; nothing goes through Discord.

## Requirements

- Hermes Agent >= 1.1.0 (`hermes profile install`), with the gateway API server enabled on 127.0.0.1:8642.
- A model configured in Hermes. The distribution does not ship `config.yaml`, so a fresh profile uses your Hermes defaults; set its model with `hermes -p jaina model` if needed.
- `git`, `openssl`, `python3`, and bash (Linux, or Git Bash on Windows).
- The [HermesVale](https://github.com/noblebrown-69/HermesVale) HUD and its addon.

## Install

```bash
git clone https://github.com/noblebrown-69/hermesvale-jaina && cd hermesvale-jaina && ./install.sh
```

Or without cloning, once the repository is public:

```bash
curl -fsSL https://raw.githubusercontent.com/noblebrown-69/hermesvale-jaina/main/install.sh | bash
```

`install.sh`:

1. Runs `hermes profile install` for profile `jaina` (or `hermes profile update jaina` if it is already installed from this distribution). It refuses to overwrite a `jaina` profile that was not installed from this distribution.
2. Generates `API_SERVER_KEY` with `openssl rand -hex 32` straight into `~/.hermes/profiles/jaina/.env` (mode 600) unless one is already set. The key is never printed.
3. Resumes the two shipped cron jobs, which Hermes installs paused: `jaina-daily-forever-patchnotes` (05:17 daily) and `jaina-weekly-wowhead-refresh` (06:23 Mondays and Thursdays). Both only write files in the profile and deliver locally; neither messages you.
4. Adds a `[bot.jaina]` section to the HermesVale config (`~/.config/hermesvale/config.ini`), keeping everything already there: `kind = hermes_local`, endpoint `http://127.0.0.1:8642`, `profile = jaina`, and `api_key_file` pointing at the profile's `.env`. It sets `default_bot = jaina` only if no default bot is set.

Options: `--name NAME` (another profile name), `--source DIR` (install from a local checkout), `--no-hud` (leave the HUD config alone). `HERMESVALE_CONFIG` overrides the HUD config path.

The gateway picks up a new profile within about 30 seconds. No gateway restart is needed.

## Use with HermesVale

Start the HUD, press Ctrl+Shift+H in game, pick Jaina if she is not the default bot, and ask from the in-game panel. The HUD sends your character, race, faction, zone and quests with each question.

Check her from a terminal:

```bash
hermes profile info jaina
hermes -p jaina cron list
hermesvale --ask "Where is Mankrik's wife?" --bot jaina
```

## Update

```bash
cd hermesvale-jaina && git pull && ./install.sh
```

Updates replace only the distribution-owned files (`SOUL.md`, `skills/`, the shipped cron jobs, `knowledge/`, `scripts/`). Your `config.yaml`, memories, sessions and `.env` are kept.

## Uninstall

```bash
hermes profile delete jaina
```

Then remove the `[bot.jaina]` section from `~/.config/hermesvale/config.ini` (and change `default_bot` if it names jaina). Deleting the profile also removes its `.env` key and cron jobs.

## Layout

| Path | Purpose |
| --- | --- |
| `distribution.yaml` | Distribution manifest |
| `SOUL.md` | Jaina's persona and answer rules |
| `skills/wow-forever-expert/` | Look up the knowledge base before answering |
| `knowledge/` | WoW Forever knowledge base (markdown, with sources) |
| `scripts/` | Fetch scripts used by the cron jobs |
| `cron/jobs.json` | The daily and weekly update jobs |
| `install.sh` | Installer described above |

## License

MIT
