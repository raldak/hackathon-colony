# Mouse colony manager: instructions for Claude Code

Colony management for academic mouse labs: mice, cages, matings, litters, genotypes, pedigrees, IACUC protocols, alerts, and per diem. Django 5.2 + Django REST Framework + PostgreSQL. Framework-free domain logic lives in `colony_core/`. Read README.md for the layout and docs/roadmap.md for the plan.

## Architecture rules (don't break these)
1. `colony_core/` never imports Django. Genetics, generation nomenclature, and husbandry policy live there with plain unittest tests.
2. Every change to colony state goes through a function in `colony/services.py`. API views, admin actions, importers, commands, and add-ons call services; they never `.save()` mice, cages, matings, litters, genotypes, or tasks directly. (Reference data such as strains, loci, alleles, protocols, rooms is plain CRUD.)
3. Service functions are `@transaction.atomic`, validate before writing, raise `ColonyError` with a message a technician can act on, and emit an event with `colony.events.emit`. List new event kinds in the `colony/events.py` docstring.
4. Nothing deletes mice, matings, litters, or events. Mice leave through `record_exit`. Events are append-only.
5. Genotype strings follow `colony_core/genetics.py` (fl/+, Tg/0, Gfp/Y, "-", "?"). Store only `genetics.fmt(genetics.parse(...))` output.
6. Husbandry numbers (wean ages, cage density, breeding and retirement ages, gestation) come from `ColonyPolicy` and are overridable per lab. Never hard-code them in services, rules, API, or UI.
7. Every API queryset is scoped to the user's labs (`LabScoped`), every write checks the role (`resolve_lab` / `LabRole`), and references to strains, protocols, cages, or mice pass `services.ensure_same_lab`.
8. Anything that isn't core goes in an add-on (`addons/<name>/`, a Django app): subscribe to events, register rules, add routes, add models.
9. In-app AI assistants (Strain Finder, Line Explorer, PK assistant, cohort suggestions) propose; a person confirms; only then does a service function write, and the event names both the person and the assistant. Every factual claim cites a record the tools returned in that request (PMID, MGI ID, stock number, PubChem CID, ChEMBL ID), and invented citations are stripped and flagged. Only public identifiers (strain, gene, allele, compound names) leave the app; colony records never do.
10. Only `addons/external_sources/` talks to outside data sites, through allow-listed hosts, with timeouts, caching, and the source's terms of use respected. Tests use recorded responses and never call live sites.

## Commands
- Genetics/policy tests, no Django needed: `python -m unittest discover -s colony_core -t .`
- Everything: `python manage.py test`
- After model changes: `python manage.py makemigrations colony`, then `python manage.py migrate`. Commit migration files; never edit a migration that has been applied anywhere.
- Demo data: `python manage.py seed_demo --user <username>`; alerts: `python manage.py run_rules`
- Local Postgres stack: `docker compose up`

## Who does what
The main session plans and implements. Delegate to the project subagents in `.claude/agents/`:

| Agent | When |
|---|---|
| `colony-domain-reviewer` | After any change in `colony/` or `colony_core/`, and on every migration. Read-only. |
| `test-engineer` | After each feature or fix, and whenever a test fails. Writes tests, not production code. |
| `security-reviewer` | Before merging changes to the API, permissions, serializers, settings, `infra/`, or CI. Read-only. |
| `aws-infra` | Hosting, CDK in `infra/`, CI/CD, scheduling, monitoring, AWS costs. Never deploys. |
| `frontend-builder` | Anything in `frontend/`. |
| `data-importer` | Migrating records from SoftMouse, JCMS, or spreadsheets. |
| `assistant-builder` | The in-app AI assistants: Bedrock calls, tool use, prompts, citation checks, assistant endpoints (`addons/assistant_core/`, `strain_finder/`, `line_explorer/`, `pk_assistant/`). |
| `external-data` | Clients for IMSR, JAX, MGI, PubMed, Europe PMC, PubChem, ChEMBL, and vendor link-outs (`addons/external_sources/`); caching, rate limits, recorded fixtures. |
| `pharmacology-reviewer` | After changes to the PK assistant, dose planning, or dosing records. Read-only. |
| `study-design-reviewer` | After changes to the experiments add-on: cohort builder, randomization, timepoints, samples, storage. Read-only. |

## Definition of done
- Tests added or updated next to the change, and the full suite passes.
- Model or migration changes reviewed by `colony-domain-reviewer`.
- Auth, permission, settings, infra, or CI changes reviewed by `security-reviewer`.
- Assistant or external-source changes reviewed by `security-reviewer` (outbound calls, what data leaves the app).
- PK and dosing changes reviewed by `pharmacology-reviewer`; experiments, cohort, and sample changes by `study-design-reviewer`.
- README or docs updated when setup or behavior changes.

## Data and safety
- Never put real colony records, personnel names, or IACUC documents in fixtures, tests, commits, or prompts. Use synthetic data like `seed_demo`. Real exports for migration stay in `imports/` (git-ignored).
- Never run deploys (`cdk deploy`, `cdk destroy`, `terraform apply`) or AWS CLI commands that create, change, or delete resources. Prepare the change and give the human the exact commands.
- Never read or print `.env` files or secrets. Don't `git push`; the human reviews and pushes.
- Any lab-policy question (counting rules for protocols, weaning exceptions, breeder retirement) goes to the human. Don't guess.
- Doses the PK assistant shows are literature summaries, not approvals. Never present a dose as safe or approved; the lab's IACUC protocol decides.
- Before any AI feature touches real colony data, check Scripps Policy 708 on acceptable AI use: https://scrippsresearch.sharepoint.com/sites/adminguide
