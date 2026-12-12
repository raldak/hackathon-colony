# Roadmap and kickoff prompts

Each phase lists the agents involved, a prompt to paste into Claude Code, and when it's done.

## Hackathon plan (Scripps AI x Science, Dec 11–14, 2026)

Demo on Monday, Dec 14, 9:30am. Build thin, working versions of each feature, joined by one story, rather than finishing any single phase. Everything runs locally on synthetic data (`seed_demo`, extended as needed); AWS hosting waits until after the hackathon. The assistants call Claude through Bedrock with the hackathon AWS profile.

The demo story:

1. A researcher wants to test compound X in heart-specific knockout mice.
2. **Line Explorer** shows where Myh6-cre is active (tissues, ages, known caveats), with MGI and PubMed citations.
3. **Strain Finder** shows which repositories hold the line and that the colony already has it.
4. **PK assistant** summarizes published mouse pharmacokinetics and doses for compound X, every number cited.
5. **Cohort builder** picks 12 eligible mice from the colony and randomizes them into dose groups.
6. **Experiment log** records dosing, tissues collected at 4 h and 24 h, and the freezer box each sample went into.
7. The **task dashboard** and **cage page** show it's a working colony manager underneath.

Build order (each step: build, test-engineer, the matching reviewer, then a demo check in the browser):

| # | Slice | Agents |
|---|---|---|
| 1 | **Done 2026-12-11.** Frontend scaffold, login, task dashboard, cage list, cage page with record litter, wean, genotype, move, exit, close; tasks re-sync after each workflow | frontend-builder, test-engineer |
| 1b | **Done 2026-12-11.** Spreadsheet import with review (addons/importer): value checks, color-coded rows, inline edits, founders, matings and litters from a breeding-pair sheet | data-importer, colony-domain-reviewer, security-reviewer |
| 2 | **Done 2026-12-11.** External sources (addons/external_sources): MGI recombinase report, PubMed/Europe PMC, IMSR link-out only; allow-listed hosts, caching, pacing, recorded fixtures, terms in SOURCES.md | external-data, security-reviewer |
| 3 | **Done 2026-12-11.** Assistant core on Bedrock (addons/assistant_core: tool loop, citation checking) + Line Explorer (addons/line_explorer, /lines) | assistant-builder, frontend-builder, security-reviewer |
| 4 | **Done 2026-12-11.** Strain Finder (addons/strain_finder, /strains): IMPC products by repository, "already in colony" check, wish list; IMSR and MGI as link-outs | external-data, assistant-builder, frontend-builder |
| 5 | **Done 2026-12-11.** Experiments add-on (addons/experiments): experiment, group, assignment, dosing, timepoint, sample, freezer/rack/box storage, with services, events and admin | main session, study-design-reviewer, colony-domain-reviewer |
| 6 | **Done 2026-12-11.** Cohort builder (eligibility, seeded stratified randomization, propose-then-confirm) + study screens at /studies | frontend-builder, study-design-reviewer |
| 7 | **Done 2026-12-11.** PK assistant (addons/pk_assistant, /pk): PubChem + ChEMBL + Europe PMC, cited doses and PK, dose-group drafts a person confirms | external-data, assistant-builder, pharmacology-reviewer |
| 8 | Demo seed data for the story, rehearsal, slides | main session |

Cut from the bottom if time runs short; steps 1, 3, 5 and 6 are the minimum demo.

## Phase 0: bring the backbone up (day 1)

Agents: main session, test-engineer, colony-domain-reviewer

> Read CLAUDE.md and README.md. Create a virtualenv, install requirements.txt, generate the initial migration, and run the full test suite. The Django layer has never been executed, so expect some failures; fix them in the production code without breaking the architecture rules, and show me each fix. Then run seed_demo and run_rules and show me the open tasks. Finally, have colony-domain-reviewer review colony/ and colony_core/ end to end, and have test-engineer add tests for whatever it flags.

Done when: every test passes, `seed_demo` prints its tasks, and the review findings are fixed or written up as issues.

## Phase 1: harden the core

Agents: main session, test-engineer, colony-domain-reviewer, security-reviewer

> Add API endpoints for observations (weights, health checks), bulk cage moves, and protocol assignment, all through services with events and tests. Then build a cage-card add-on (addons/cage_cards) that renders printable PDF cards with a QR code encoding the cage barcode. Have security-reviewer review the API changes before we merge.

Also decide with IT how login should work (SAML or OIDC through the institution's identity provider) and add it.

## Phase 2: the interface

Agents: frontend-builder, test-engineer

> Scaffold frontend/ (React, TypeScript, Vite) using session auth against our API. Build, in order: login; a rack view; the cage page opened by scanning a cage card's QR code, with wean, record litter, move, exit, and genotype actions; the wean and task dashboard; a mouse page with timeline and pedigree; and the breeding planner. List any API endpoints you need that don't exist yet instead of working around them.

## Phase 3: bring real data in

Agents: data-importer, colony-domain-reviewer

> Our current records are in <SoftMouse export / JCMS / Excel>, copied to imports/<source>/. Profile the export, draft the mapping file, and stop for my approval. Then build and run the dry run and show me every row that can't be mapped.

Done when the reconciliation report matches the source system's counts.

## Phase 4: AWS

Agents: aws-infra, security-reviewer

Before starting: confirm the AWS account is approved for institutional data (see docs/aws.md).

> Implement docs/aws.md for the dev environment as a CDK app in infra/, one step at a time as listed in your instructions. After each step run cdk synth and cdk diff, have security-reviewer review it, and give me the exact deploy commands to run myself.

Then the GitHub Actions pipeline, then prod.

## Phase 5 (optional): AI features inside the app

Build these as add-ons that call Claude through Amazon Bedrock in your AWS account, and only after Phases 0 to 4. The rule for all of them: the AI proposes, a person approves, and only then does a service function write. Every accepted suggestion becomes an event naming both the person and the assistant.

- Import-mapping assistant: drafts mapping.yaml from a messy export for a person to approve.
- Colony assistant: answers questions ("which cages need weaning this week?", "how many breeders for 10 fl/fl;Cre+ males by March?") through read-only API tools, and drafts workflow actions for a person to confirm.
- Gel genotype caller: reads a gel photo with lane labels and proposes genotype calls with a confidence for a person to accept.
- **Strain Finder** (`addons/strain_finder/`): asks the IMPC's public product index which repository distributes a line and in what form — live mice and frozen embryos, or ES cells that still need rederiving — with the allele, background strain, production centre and an order link. Checks this lab's own strains and loci first, because the cheapest line is the one already down the corridor. IMSR has no API and its terms don't address automated access, so it is a link-out, as is MGI; an empty IMPC result is reported as "not in IMPC", never as "does not exist". Saving a line to the wish list is a person's decision and records who made it.
- **Line Explorer** (`addons/line_explorer/`): for a line or allele, reports where the construct is expressed or active (MGI recombinase activity and expression data), by tissue and age, with known caveats (ectopic or leaky activity, germline deletion, mosaicism) and key papers from PubMed and Europe PMC. Every claim carries an MGI ID or PMID.

Agents: assistant-builder (assistants), external-data (source clients), frontend-builder (screens), security-reviewer (what leaves the app), test-engineer.

> Build addons/external_sources/ with clients for MGI, PubMed/Europe PMC, and IMSR, checking each source's terms of use first and recording fixtures. Then build addons/assistant_core/ (Bedrock tool loop with citation validation) and the Line Explorer on top of it, then the Strain Finder. Have security-reviewer review what each request sends out.

Done when: a question about a real public line returns a cited answer, an invented citation in a mocked model response is stripped, and no test calls a live site.

## Phase 6: experiments, cohorts, and samples

An add-on (`addons/experiments/`) for in vivo studies, starting with small-molecule dosing. Species-agnostic, like the rest of the app.

- **PK assistant** (`addons/pk_assistant/`): for a compound, summarizes published pharmacokinetics (half-life, Cmax, Tmax, bioavailability, clearance), doses, routes, vehicles, and reported toxicity, with species, strain, sex, and route attached to every number and a citation (PMID, PubChem CID, ChEMBL ID). Drafts dose groups for a person to confirm against the IACUC protocol; maximum dose volume per route comes from `ColonyPolicy`.
- **Cohort builder:** finds eligible mice (strain, genotype, sex, age on the start date, protocol; excludes breeders and mice already in a study), estimates group size with stated assumptions, and randomizes with a recorded seed, balancing by sex, litter, weight, or cage. Assignment goes through a service and emits events, so each mouse's timeline shows the study.
- **Experiment log:** experiment > groups (treatment, dose, units, route, vehicle, schedule; optional blinded group codes) > mice > dosing events (dose given, time, person) > weights and observations.
- **Samples and storage:** timepoints computed from the recorded dose time; samples (tissue, collection time, preservation such as snap-frozen, fixed, RNAlater) with unique IDs and barcodes; storage locations (freezer > rack > box > position, one sample per position); moves and use-ups are events. Data files (plasma levels, images, sheets) attach to samples or mice and are stored in S3 later.
- **Reporting:** an ARRIVE-style export (groups and n, randomization, blinding, exclusions with reasons, humane endpoints).

Agents: main session (models and services), assistant-builder and external-data (PK assistant), frontend-builder, study-design-reviewer, pharmacology-reviewer, colony-domain-reviewer, test-engineer.

> Build addons/experiments/ with models and services for experiments, groups, assignments, dosing events, timepoints, samples, and storage positions, all through services with events and tests. Then the cohort builder endpoint and screens, then the PK assistant. Have study-design-reviewer review the experiments add-on and pharmacology-reviewer review the PK assistant and dose planning.

Done when: a cohort can be built, randomized reproducibly, dosed, and sampled, and every sample traces back to its mouse, dose, and timepoint and forward to its storage position.

Check Scripps Policy 708 on acceptable AI use before any of these touch real colony data: https://scrippsresearch.sharepoint.com/sites/adminguide

## Workspaces and species (started 2026-12-11)

A `Lab` is a workspace: one species, its animals, and the people assigned to it. A lab account normally has one per species, and someone who works on mice but not rats simply has no membership of the rat workspace — the same separation that already keeps two labs apart.

`colony_core/species.py` is the table of what differs: husbandry defaults that feed `ColonyPolicy`, which assistants have a source that can answer, and where to send a person instead. Adding a species is a row there, not a forked screen.

Done: mouse and rat. Rat gets RGD gene identity and RGD/RRRC link-outs; the Lines tab disappears because MGI's recombinase report is mouse-only, and the Strain Finder says plainly that IMPC products and MGI stock numbers cover mice only rather than returning an empty list that reads as 'no line exists'. The PK assistant asks about the workspace's species and will not draft a mouse dose for rats. Each workspace paints the page in its own colour.

Not done, and deliberately: **flies**. Husbandry is a different shape — stocks in vials as populations, not individuals with parents and ear tags; generations in days; no IACUC. The study, sample and storage half carries over; the colony half needs its own model. A mouse-shaped fly screen would quietly lie.

Also not done: an organisation above workspaces, so one admin manages several together. Membership already assigns people per workspace; what is missing is the owning account and an admin screen for it (today that is the Django admin).
