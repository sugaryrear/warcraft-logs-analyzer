# HolyLight Analyzer

**A Windows-friendly Python CLI for analyzing World of Warcraft: The Burning Crusade Holy Paladin combat logs.**

Paste a public Warcraft Logs report URL, select a fight/player or batch mode, and export structured evidence for comparing healing decisions across encounters. Designed to investigate how **fight duration, gems, trinkets, spell ranks, and mana support** relate to a healer's playstyle.

> Independent community project. Not affiliated with Blizzard Entertainment or Warcraft Logs.

## What it does

- Accepts `fresh.warcraftlogs.com` and supported Warcraft Logs report links.
- Supports one player/fight, one player across boss kills, Paladins in a fight, or Paladins across boss kills.
- Retrieves report metadata and combat events using **OAuth 2.0 client credentials + the Warcraft Logs GraphQL API**.
- Exports gear snapshots, gem names/categories, trinkets, relics, known TBC spell ranks, successful casts, healing, event timelines, and available mana/resource observations.
- Writes a cumulative CSV to compare player/fight records across runs.
- Preserves raw events in JSON so findings can be rechecked.

## Quick start (Windows)

1. Install **Python 3.10+** from https://www.python.org/downloads/windows/.
2. Create a confidential API client at https://www.warcraftlogs.com/api/clients/ and obtain a Client ID and Client Secret.
3. Double-click `START.bat` or run:
   ```powershell
   py -3 hpal_extractor.py
   ```
4. Enter your credentials locally when prompted. Paste a **public report URL** such as:
   ```
   https://fresh.warcraftlogs.com/reports/RwbGzjMhNmp3tXAn?fight=48&type=healing&source=19
   ```
5. Choose an extraction mode. Results appear in `exports/`.

No `pip install` is required; the program uses the **Python standard library**.

## Outputs

| File | Purpose |
| --- | --- |
| `exports/<report>_.../summary.txt` | Human-readable summary |
| `exports/<report>_.../comparison.csv` | Per-fight/player metrics |
| `exports/<report>_.../UPLOAD_TO_CHATGPT.json` | Detailed JSON with raw events |
| `exports/<report>_.../*_timeline.csv` | Timestamped event timeline |
| `exports/<report>_.../*_healing.csv` | Healing-by-spell data |
| `exports/<report>_.../*_mana.csv` | Available mana observations |
| `exports/ALL_REPORTS.csv` | Cumulative comparison across reports |

**Do not commit generated exports:** they can be hundreds of megabytes and contain player/report data. The `.gitignore` excludes them.

## Technology

| Technology | Role |
| --- | --- |
| Python 3.10+ | Extraction, parsing, analysis, CSV/JSON generation |
| Warcraft Logs API v2 (GraphQL) | Structured report, combatant and event retrieval |
| OAuth 2.0 client credentials | Authentication for public API access |
| HTTPS + Python `urllib` | API requests without third-party dependencies |
| JSON / CSV | Portable, inspectable analysis output |
| Windows Batch / CMD | Double-click launcher |
| `unittest` | Automated tests |

## Why this project exists

A high-performing healer's rotation cannot be judged from spell counts alone. Short, late-tier farm fights and long progression fights have different mana and healing requirements. HolyLight Analyzer collects the underlying evidence needed to ask questions such as:

- Does a player gem +Healing or Intellect?
- Do they use max-rank Holy Light, downrank, or favor Flash of Light?
- How does the cast distribution change across boss durations?
- Are trinkets and cooldowns used in particular healing windows?
- Is external mana support present?

The tool **collects evidence**; it does not automatically establish causation, player skill, or optimal gearing.

## Limitations and validation

- Public reports only; requires your own API credentials and API availability.
- Gear and gems require a combatant snapshot. Missing snapshots are **unknown**, not zero.
- Gem categories use common TBC gem-name patterns, not complete stat calculations.
- Mana observations may not include exact start/end mana. External mana support requires careful event-level analysis.
- Cancel-casting cannot always be proven from logs.
- Spell-rank mapping is specific to TBC.
- API-derived HPS may differ from website calculations.
- Raw API responses may contain events from unrelated actors; the analysis filters casts and heals by the selected actor ID.
- **Locally tested using simulated API responses.** Live authenticated API integration has not been independently validated in this release.

## Run tests

```powershell
py -3 -m unittest discover -p "test_*.py" -v
```

## Security

- Enter the Client Secret only in the local terminal; never post it in an issue or commit.
- Credentials and tokens are not intentionally written to exports.
- Do not commit `.env` files or the `exports/` directory.
- Review exported combat data before sharing publicly.

## Repository contents

```text
HolyLight-Analyzer/
├── START.bat
├── hpal_extractor.py
├── test_extractor.py
├── README.md
└── .gitignore
```

## Future work

- Explicit cooldown-window metrics and external mana attribution
- Gear-change comparisons between bosses
- HTML dashboard with fight-duration charts
- Smaller export bundles for sharing and portfolio demonstrations

## API references

- https://www.warcraftlogs.com/api/docs
- https://www.warcraftlogs.com/api/clients/
