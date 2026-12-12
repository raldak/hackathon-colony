# Mouse colony backbone

One record for in vivo work: a mouse, its cage, its mating, its genotype, its study, its dose and its sample, with a dated trail back to where every number came from — not five systems that have to agree.

In the territory of SoftMouse, JCMS, Moustra and MouseJ, and going further in three directions: studies run from cohort to freezer box, metabolic readings that plot as they are entered, and reading assistants that cannot assert anything they did not fetch. Django 5.2, Django REST Framework, React + TypeScript, Claude on Amazon Bedrock, with the genetics and husbandry logic in a separate pure-Python package.

**Everything in the demo is synthetic.** No real colony record has been in this system.

## Quick start

Needs Python 3.10 or newer (Django 5.2) and, for the web interface, Node 20 or newer. If your
system Python is older, `uv python install 3.12` gets one.

```bash
make setup     # virtualenv, dependencies, database
make demo      # a workspace of synthetic mice, matings, litters, a study and a freezer
make check     # 566 backend tests, 197 frontend tests, and a production build
make run       # Django on :8000; then `cd frontend && npm run dev` for the UI on :5173
```

`make check` is the one to run if you are reviewing this: it is the same three commands the CI
workflow runs, so a clean laptop and a green tick mean the same thing. It needs no database
server, no container and no AWS credentials.

The same thing by hand:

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

### Web interface (frontend/)

Needs Node 20 or newer. With the Django server running on port 8000:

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

### Readings and metabolic studies

A study's **Readings** section is where weights, intake and assay results go in while the study is
still running, and where the figure builds as they are typed.

Three shapes, and the measure decides which: **longitudinal** (body weight, food and water intake,
lean and fat mass, tumour volume) draws a line per group over days; **curve** (glucose or insulin in
a GTT, ITT or PTT) draws a time course with the area under it; **endpoint** (ALT, AST, ALP,
cholesterol, triglycerides, BUN, creatinine) draws one dot per animal with the group mean — never a
bar of means alone, which hides both n and the spread. A measure the catalogue does not know is
treated as an endpoint, because one dot per animal invents no structure the data does not have.

A tolerance test is a **session**, which carries its fast and its challenge dose with the readings:
a 6-hour and a 16-hour fast are different experiments. The area under the curve is trapezoidal on
the raw baseline and the app says so, because the incremental area is a different number and papers
rarely state which they used.

Re-recording the same animal, measure and day **overwrites and is logged as a correction** with
what it replaced — a second weighing is a correction, not a second data point. A round of readings
is all-or-nothing: half a weighing round written looks complete and is not. Summary statistics
(mean, SD, SEM, n) are computed on the server so the figure on screen and the export cannot
disagree; SD of a single animal is undefined rather than zero.

**On paper and back.** Print a recording sheet for a measure or a session — animals down the side,
dates or timepoints across the top, boxes to write in — fill it at the bench, then upload it as CSV
or paste it from a spreadsheet. The sheet's column headings are the ones the upload reads, and its
`#`, group, cage and notes columns are ignored on the way back. The upload shows every animal,
column and value before anything is sent, and a row it cannot place stops the whole file rather
than being skipped: a silently dropped row is how a group ends up with n=4 under a figure that says
n=6. Dates must be written `2026-12-11`; `11/12/2026` is refused rather than guessed.

### The methods section, written from the records

Every study has a **Methods (ARRIVE)** button. It drafts the ten essential items of ARRIVE 2.0
(Percie du Sert et al., PLoS Biology 2020) from what the study actually holds: the groups with
their doses and routes, the number of animals in each, the allocation and the seed it ran from,
who was excluded and why, the outcome measures and how they were recorded, the doses as they were
actually given, the species, strain, sex, age and weight of the animals, and the summary statistics
the figures use.

Two rules make it worth having:

- **No language model is involved.** Every sentence is assembled from database rows by ordinary
  Python, so the same study gives the same words every time and each item names the records it was
  built from.
- **A fact the records do not hold is listed as a gap, never written as prose.** The app does not
  know whether a power calculation was done, who was blinded, what the light cycle was, or which
  statistical test the analysis will use — so it asks for them. A study with no randomisation
  recorded gets an empty Randomisation item and a gap saying so, rather than the word "randomised".

The draft and its gaps copy together, so a pasted methods section cannot look finished when it is
not. It is a draft to check and finish, not a submission.

### The dashboard

The first screen answers the questions a Monday meeting usually spends twenty minutes
reconciling: animals by age, sex and strain; how full the racks are; what weans this week; and
which cages need a person. The figures refresh while you work, so two people quoting the screen
quote the same number.

Every threshold is the lab's own. Age bands are drawn at the policy's weaning age, minimum
breeding age and retirement age, and each band carries the number that drew it in its label, so a
lab that weans at P24 sees its own boundaries. A cage is measured against its own `max_occupancy`
and only falls back to the lab default when it has none.

Three things it will not do. It never invents an age for an animal whose date of birth nobody
recorded — those are counted under "age not recorded" rather than quietly called adults. It never
clamps a crowded cage to full; over the limit is reported as over. And "needs attention" is not a
second opinion: it is the urgent and high-priority tasks the daily rules already raised, grouped
by cage, so the dashboard and the task list can never disagree about the same cage.

### The colony sheet

Animals, cages and matings in a grid for people who arrived from a spreadsheet: click a header to
sort, type in the filter row to narrow on several columns at once, double-click a cell to edit,
Enter to commit, Escape to put it back. Select rows and set one column across all of them.

It is a view onto the API, not a second way into the database. Every cell sends the request the
detail page would send, so a sex that genotypes depend on is still refused, a date of birth owned
by a litter is still refused, and a cage change goes to the move endpoint and lands in the
animal's history as a move. The server's reason appears in the cell it belongs to. Bulk edit is a
loop over single rows: fifty rows with three illegal ones write forty-seven and name the three.

Refreshed every fifteen seconds — the honest version of "live", and a number you can read in the
source rather than a socket that drops quietly.

### The calendar

A month of the colony, worked out from the records every time it is opened rather than stored, so
it cannot drift out of step with them. Births, matings set up, weans coming, litters expected from
a timed mating, protocol expiries, and every open task carrying a date.

Facts and predictions are drawn differently and labelled. A birth happened; a wean date is
arithmetic on the lab's weaning age; an expected litter is arithmetic on a gestation figure that
is really a range. The difference is border style rather than colour, so it survives a printout
and a colourblind reader, and the detail line names the number that produced it.

Tasks can be handed to a named person — only someone who is a member of the workspace, because
work assigned to somebody who cannot open it looks exactly like work somebody is handling.

**On reminders.** "Due now" can raise a desktop notification, once per task per day, if you turn
it on. These are browser notifications: this device, while the app is open in a tab. There is no
service worker and no push service, so nothing reaches a phone with the app closed, and the
button says what it does rather than claiming push.

### Samples, storage and histology

Collect against a timepoint from a clickable catalogue of 56 tissues in the order a dissection
goes, with whatever else the lab has typed before offered alongside. Samples go into a square of a
box, one per square, in a freezer > rack > box tree that can be shared between workspaces.

A **collection schema** is a named set of tissues the lab agreed on beforehand — the standard
necropsy, written down once. Pick a cage and a schema and the whole round goes in at once, which
is two interactions instead of thirty-six while somebody is holding forceps. The schema exists to
stop drift: when each person ticks their own list, one study ends up with "left kidney", "kidney
(L)" and both kidneys in one tube, and nobody notices until the analysis. Editing a schema never
reaches back into samples already in a freezer.

The round is all or nothing. Every sample ID leads with the animal it came from, so a tube found
loose in a box is traceable without the database, and a second sample of the same tissue gets a
suffix rather than a refusal. **Tube labels** print at cryovial size carrying the sample ID, the
animal, the tissue and the date.

A sample can be **prepped for histology**: fixative and time in it, cassette, block, orientation,
stains, sections cut and their thickness. Stages move forwards only — in fixative, processing,
embedded, sectioned, stained — and each step leaves an event behind it.

### Intake: genotyping files, gels and cage cards

The **Intake** tab reads what is already on paper. A genotyping file (Transnetyx, a core facility,
or your own spreadsheet, one column per assay or one row per result). A **photograph of a gel** —
it reports the bands it can see in each lane and recognises water and ladder lanes as controls, not
as lost animals; which band means which allele stays your call. A **photograph of a cage card** —
transcribed and lined up against what is on file.

Every one stops at a proposal: you see what it read, what it would change and what it refused to
guess, and nothing reaches the colony until a person says yes. The photograph is read and then
dropped; it is never stored.

### The cross planner

`/tools/crosses` needs no account and talks to no server. Pick the parents' genotypes at up to
three loci and it gives the Punnett distribution, the chance a pup is what you want, how many pups
and litters you need for a given confidence, and — if the cross is a poor way to get there — better
pairings, found by searching every combination of parents. It warns when a suggested cross gives
100 % of the target, because that means no littermate controls.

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
addons/importer/    spreadsheet import with review (see Importing a spreadsheet)
addons/external_sources/  the only code that talks to outside sites: MGI, Europe PMC
                      (allow-listed hosts, caching, pacing; terms recorded in SOURCES.md)
addons/assistant_core/    Claude on Bedrock: the tool loop and the citation check
addons/line_explorer/     Line Explorer: where a driver line is active (see Line Explorer)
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

## Status

**763 tests pass**: 566 Django tests (including `colony_core`) on Python 3.12 against SQLite, and
197 frontend tests under Vitest. `make check` runs both and the production build. It has not been
run against Postgres. A GitHub Actions workflow is in `.github/workflows/ci.yml` but has never
run, because the repository has no remote yet.

Every assistant has been run live against Bedrock and the public databases rather than stubbed. The
model-fallback chain, the citation check, the control-lane handling on gels and the cage-card mover
warning were all found and fixed by live runs.

Known gaps, deliberately not hidden: the PK assistant takes about three minutes and holds the
request open, so it needs to become a background job before this sits behind a load balancer; there
is no organisation layer above workspaces; rat strain lookup from RGD is not written; a power
calculation is not recorded with a study, so the sample-size item of the ARRIVE draft can only
ever be a gap; reminders are browser notifications on one device rather than push, so nothing
reaches a closed phone; and the charts report mean, SD, SEM and n but no group comparison,
because the right test has to be chosen before the data is seen. Open findings from the
Phase 0 reviews, and the policy questions for the PI, are in `docs/phase0-review.md`.

Husbandry numbers in `ColonyPolicy` are common defaults, not regulations: set them to your
institution's IACUC policies. Before any real colony data enters the system, check Scripps Policy
708 on acceptable AI use.

`docs/going-live.md` is the running order for deploying it, and for putting it to work in a real
lab — including the smallest version that needs no cloud and no budget. `docs/aws.md` is the
architecture it builds.
