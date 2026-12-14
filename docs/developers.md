# Developer guide

How the code is laid out, how the pieces fit together, and how to extend it. For a tour of the features, see [features.md](features.md).

## Setting up by hand


```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate                    # SQLite by default; nothing to configure
python manage.py test                       # 566 tests; run this before anything else
python manage.py createsuperuser
python manage.py seed_demo --user <your-username>
python manage.py runserver
```

That is the whole setup on a machine with Python 3.12 and no database installed. The migrations
are committed, so there is no `makemigrations` step; `seed_demo` fills a workspace with synthetic
mice, matings, litters, a study and a freezer, and prints what the rules engine found in it.

- Admin (a usable first interface for setup and corrections): http://localhost:8000/admin/
- Browsable REST API: http://localhost:8000/api/ ; breeding planner: `POST /api/planner/cross/` ; census and per diem: `GET /api/reports/census/`
- Alerts: `python manage.py run_rules` (schedule it daily)
- Docker: `docker compose up` runs Postgres, the app, and a daily rule runner.
- The assistants (Lines, Strains, PK) and the Intake tab call Claude on Amazon Bedrock. They need AWS credentials in the environment — locally `AWS_PROFILE=<your-sso-profile> python manage.py runserver`, on AWS an instance role. Everything else, the colony and studies included, runs without them.

## Web interface (frontend/)

Needs Node 22.19 or newer (24 recommended). With the Django server running on port 8000:

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173 ; proxies /api and /admin to Django
npm test           # unit tests (Vitest)
npm run build      # static build in frontend/dist/
```

Sign in with a Django user (for the demo, the one passed to `seed_demo`). The frontend uses
session login at `/api/session/` and sends Django's CSRF token on every write.

Screens: the task dashboard · the cage list and cage page (type or scan a barcode in the top bar)
with record litter, wean, genotype, move, exit and close-cage · spreadsheet import with review ·
the intake tab for genotyping files, gel photographs and cage cards · studies, with the cohort
builder, dosing, timepoints, samples, histology and readings · the sample list and freezer boxes ·
printable bench and recording sheets · Lines, Strains and PK · and the cross planner, which needs
no account at all.

## Layout

```
colony_core/        pure Python, no Django
  genetics.py         genotype notation, multi-locus predictions (autosomal, X, Y, mito),
                      parentage checks, linkage warnings, litters-needed calculator
  generations.py      N/F generation nomenclature (F1 = N1, backcrosses, intercrosses)
  policy.py           husbandry and IACUC defaults as data, overridable per lab
colony/             Django app
  models.py           the schema
  services.py         every state change: atomic, validated, emits events
  events.py           append-only event log + publish/subscribe for add-ons
  rules.py            alert engine that keeps Task rows in sync
  census.py           cage-days, per diem, colony snapshot
  overview.py         the dashboard's figures, every threshold from ColonyPolicy
  calendar.py         dates derived from litters, matings, protocols and tasks
  api.py, serializers.py, permissions.py   REST API with per-lab roles
  admin.py            Django admin configuration
  management/commands/  seed_demo, run_rules
frontend/           React + TypeScript + Vite web interface (see Web interface above)
addons/importer/    spreadsheet import with review (see features.md)
addons/external_sources/  the only code that talks to outside sites: MGI, Europe PMC
                      (allow-listed hosts, caching, pacing; terms recorded in SOURCES.md)
addons/assistant_core/    Claude on Bedrock: the tool loop and the citation check
addons/line_explorer/     Line Explorer: where a driver line is active (see features.md)
addons/strain_finder/     Strain Finder: who sells a line, and whether you already have it
addons/pk_assistant/      PK assistant: published mouse doses and PK, every number cited
addons/experiments/       in vivo studies: experiments, groups, assignments, dosing, timepoints,
                      samples, freezer > rack > box storage, histology preps, assay sessions
                      and measurements, with the measure catalogue in measures.py and the
                      tissue catalogue in tissues.py
addons/intake/            genotyping files, gel photographs and cage cards, read into proposals
addons/public_site/       the signed-out site: home, about, resources, and the cross planner
addons/example_addon/ template add-on: webhook notifications and a custom rule
config/             settings (all from environment variables), URLs, health check
.claude/            Claude Code subagents, permissions, and hooks (see CLAUDE.md)
docs/               aws.md (deployment spec), roadmap.md (phased plan with prompts)
```

## How it fits together

The data model's spine is a loop: a mating produces litters, litters are weaned into mice, and mice go into new matings, so pedigrees come for free. A mouse's cage (where it is) is separate from its mating membership (what it's doing), because breeders get moved. Pups exist as counts on a litter until weaning. Mice are never deleted; they exit with a status, date, and reason.

Every change goes through one function in `colony/services.py` (set up a mating, record a litter, wean, genotype, move, exit, close a cage). Each validates first, writes atomically, and emits an event. The event table is the audit trail, the per-mouse timeline, and the hook add-ons subscribe to. A daily rules run turns conditions (wean due, overcrowded cage, idle mating, expiring protocol, empty cage still billing) into tasks and closes them when the condition clears.

When pups are weaned, the genetics engine fills in every genotype the cross determines (fl/fl x fl/fl needs no PCR), leaves the rest pending, and computes the generation. A genotype that the recorded parents can't produce raises a `genotype.inconsistent` event, which usually means a swapped tail sample or ear tag.

## Extending it

Without code: lab-defined custom fields (`CustomField`, stored in each record's `extra`), and policy overrides in `Lab.config["policy"]`, for example `{"policy": {"wean_latest_age_days": 28, "max_adults_per_cage": 4}}`.

With an add-on (a Django app listed in `COLONY_ADDONS`):

```python
from colony.events import subscribe
from colony.rules import Rule, TaskSpec, register

@subscribe("litter.weaned")
def label_new_cages(event):
    ...  # print cage cards, notify a channel, sync to another system

@register
class SentinelDue(Rule):
    key = "sentinel"
    def evaluate(self, lab, today, policy):
        yield TaskSpec(key="sentinel:q1", title="Submit quarterly sentinel samples")
```

Add-ons can also define their own models (cryopreservation, experiments, surgeries) and register API routes on `colony.api.router` from `AppConfig.ready()`. See `addons/example_addon/`.

## Working on it with Claude Code

`CLAUDE.md` holds the rules every session follows. `.claude/agents/` defines ten subagents (domain reviewer, test engineer, security reviewer, AWS infrastructure, frontend, data importer, assistant builder, external data, pharmacology reviewer, study-design reviewer). `.claude/settings.json` blocks deploys, pushes, and reading `.env`, and re-runs the genetics tests after any edit to `colony_core/`. Phase 0 is done; for the hackathon, follow the "Hackathon plan" at the top of `docs/roadmap.md`.
