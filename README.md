# Mouse colony backbone

A working skeleton for mouse colony management software in the spirit of SoftMouse, JCMS, Moustra, and MouseJ: mice, cages, matings, litters, genotypes, pedigrees, IACUC protocols, alerts, per diem, an audit trail, and an add-on system. Django 5.2, Django REST Framework, and PostgreSQL, with the genetics and husbandry logic in a separate pure-Python package.

## Quick start

Needs Python 3.10 or newer (Django 5.2). If your system Python is older, `uv python install 3.12` gets one.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py makemigrations colony      # first run only; commit the result
python manage.py migrate
python manage.py test                       # run this before anything else
python manage.py createsuperuser
python manage.py seed_demo --user <your-username>
python manage.py runserver
```

- Admin (a usable first interface for setup and corrections): http://localhost:8000/admin/
- Browsable REST API: http://localhost:8000/api/ ; breeding planner: `POST /api/planner/cross/` ; census and per diem: `GET /api/reports/census/`
- Alerts: `python manage.py run_rules` (schedule it daily)
- Docker: `docker compose up` runs Postgres, the app, and a daily rule runner. Generate migrations in your local virtualenv first.
- The in-app assistants (Line Explorer, PK assistant) call Claude on Amazon Bedrock. They need AWS credentials in the environment — locally `AWS_PROFILE=<your-sso-profile> python manage.py runserver`, on AWS an instance role. Everything else runs without them; only the Lines and PK tabs need Bedrock.

### Web interface (frontend/)

Needs Node 20 or newer. With the Django server running on port 8000:

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173 ; proxies /api and /admin to Django
npm test           # unit tests (Vitest)
npm run build      # static build in frontend/dist/
```

Sign in with a Django user (for the demo, the one passed to `seed_demo`). Screens so far: the task dashboard, the active cage list, and the cage page (type or scan a cage barcode in the top bar) with record litter, wean, genotype, move, exit, and close-cage actions. The frontend uses session login at `/api/session/` and sends Django's CSRF token on every write.

### Importing a spreadsheet

The **Import** tab (manager role) takes a colony workbook (.xlsx) or .csv, such as a lab's genotyping log with a breeding-pair sheet. Nothing is written until a person has reviewed it:

1. The reader finds the header rows and recognizes columns by name (Mouse ID, Sex, DOB, MOM/DAD ID, `<gene> Genotype`, Status, Event Date, Cage #, Breeding Cage #, Project, Notes). Merged Cage # cells are filled down, and stacked pair tables with title rows are read as one sheet.
2. **Value checks**: each distinct value is interpreted once (for example `Cre+` → `Tg/?`, `fail` → pending re-genotyping, `Transferred` → moved between cages). Guesses are yellow until confirmed.
3. **Rows**: every mouse, founder parent, and breeding pair is green (ready), yellow (confirm), or red (fix or skip), with the reason: duplicates, disagreements with another sheet, missing exit dates, parents of the wrong sex, genotypes the recorded parents can't produce, lost ear tags, and more. Rows can be edited in the import without changing the spreadsheet, confirmed one by one or by kind, or skipped.
4. **Commit** writes everything in one transaction through `colony.services` (`import_mouse`, `record_genotype`, `mark_genotype_pending`, `setup_mating`, `record_litter`, `record_wean_history`, `close_cage`), so the normal checks and the audit trail apply. Cages left with no live mice are closed on their last exit date.

Real exports belong in `imports/` (git-ignored); tests use synthetic workbooks only.

### Line Explorer

The **Lines** tab answers one question: where is a recombinase driver line (Cre, CreERT2, Dre, Flp) active, and what is known to go wrong with it? Ask for a line (`Vil1-cre`) or a question about one.

The assistant may use two read-only tools: MGI's curated recombinase activity report, and PubMed-indexed papers through Europe PMC. It then hands in a structured answer, and the server checks it before anyone sees it:

- Every citation must name a record those tools returned **in that request**. Invented or mistyped IDs are removed, the removal is shown, and a claim left with no citation is marked unverified.
- Alongside the written answer, the page shows the MGI table and the paper list unchanged, straight from the sources, so the answer can be checked against them.
- MGI's "assayed, none found" is kept distinct from "never assayed"; the page says so.

Answers are cached for a day per question. What leaves the app is the typed question and public identifiers only — never a colony record, mouse ID, lab name or person. It is a reading aid, not advice about an experiment, and not an approval.

### Studies and cohorts

The **Studies** tab runs an in vivo experiment from cohort to freezer box.

**Building a cohort.** Set filters (sex, age, how many per group) and the app lists who could be used — and, for everyone else, why not: an active breeder, an animal already on another study, the wrong protocol. Those reasons stay on screen rather than the animal quietly vanishing from the list.

It then *proposes* a split. Nothing is written until a person confirms it. The split is stratified first (sex, litter, cage) and randomized inside each stratum, so one group can't end up with all the males; weight is handled by ranking animals and dealing them out of small blocks, which keeps group means close without making the split predictable. Where the result is weak — uneven groups, fewer animals than asked for, a group of one — it says so instead of looking tidy.

Every split runs from a **seed**, which is saved on the study. The same animals, groups and seed give the same split again, so the method section can be written honestly and a reviewer can check it.

**Running it.** Record each dose as it is actually given; the timepoints then count from that moment, so a dose given late moves its own collections. Collect a sample against a timepoint and it keeps the link back to the dose, so "how long after dosing was this really taken?" has an answer. Samples go into a square of a box, one sample per square; using a sample up frees the square.

Animals that leave the study are **excluded with a required reason** and stay on screen — a study has to be able to report its dropouts, not lose them.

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
  api.py, serializers.py, permissions.py   REST API with per-lab roles
  admin.py            Django admin configuration
  management/commands/  seed_demo, run_rules
frontend/           React + TypeScript + Vite web interface (see Web interface above)
addons/importer/    spreadsheet import with review (see Importing a spreadsheet)
addons/external_sources/  the only code that talks to outside sites: MGI, Europe PMC
                      (allow-listed hosts, caching, pacing; terms recorded in SOURCES.md)
addons/assistant_core/    Claude on Bedrock: the tool loop and the citation check
addons/line_explorer/     Line Explorer: where a driver line is active (see Line Explorer)
addons/strain_finder/     Strain Finder: who sells a line, and whether you already have it
addons/pk_assistant/      PK assistant: published mouse doses and PK, every number cited
addons/experiments/       in vivo studies: experiments, groups, assignments, dosing,
                      timepoints, samples, and freezer > rack > box storage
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

## Status

Phase 0 is done. The full suite (98 Django tests plus the `colony_core` tests) passes on Python 3.12 against SQLite; it hasn't been run against Postgres yet. Findings from the Phase 0 reviews that are still open, and the policy questions for the PI, are in `docs/phase0-review.md`. Husbandry numbers in `ColonyPolicy` are common defaults, not regulations: set them to your institution's IACUC policies.
