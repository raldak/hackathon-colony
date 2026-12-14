# Colony

**One place for in vivo work — from the breeding cage to the freezer box.**

Colony is a mouse colony and study management app built for the bench. A mouse, its cage, its
mating, its genotype, the study it's on, the dose it was given and every sample taken from it live
in one connected record, with a dated trail back to where each number came from. No more five
spreadsheets that have to agree.

It started as a project for the Scripps Research AI x Science Hackathon (December 2026). It is
built for mice first, but it is designed to stretch to in vivo work generally.

> **All demo data is synthetic.** No real colony record has ever been in this system.

---

## What it does

### Run the colony
- **Dashboard.** See animals by age, sex and strain, how full the racks are, this week's weans and
  which cages need attention, all on one screen and measured against your lab's own husbandry rules.
- **Cages, matings and litters.** Record litters, wean, genotype, move and retire animals. Every
  change is checked and logged, and pedigrees build themselves.
- **Genetics built in.** When pups are weaned, every genotype the cross already determines is
  filled in (fl/fl × fl/fl needs no PCR). A genotype the parents can't produce is flagged, which
  usually means a swapped tail sample or ear tag.
- **Daily tasks.** Wean due, overcrowded cage, idle mating or expiring protocol each becomes a task,
  which closes itself once the problem is fixed.
- **Colony sheet and calendar.** A spreadsheet-style grid for people who live in Excel, and a month
  view of births, weans, expected litters and deadlines.
- **Cross planner.** Punnett odds, how many litters you'll need, and better pairings if your cross
  is a poor route to the genotype you want. It's free and needs no account.

### Run a study
- **Cohort builder.** Proposes balanced, randomized groups (stratified by sex, litter and cage) and
  shows why each animal was left out. The split comes from a saved seed, so it can be reproduced.
- **Dosing and timepoints.** Collection times count from when each dose was actually given.
- **Readings that plot as you type them.** Body weight, glucose and insulin tolerance tests, and
  blood chemistry, each drawn the honest way, with one dot per animal and never a bare bar of means.
- **Samples and storage.** A 56-tissue dissection catalogue, whole-cage collection in two clicks,
  cryovial labels, and freezer → rack → box tracking through to histology.
- **Methods section.** An ARRIVE 2.0 draft written straight from the records, with every missing
  fact listed as a gap rather than glossed over.

### Get your data in
- **Spreadsheet import.** Upload your existing genotyping log. Every row is color-coded green,
  yellow or red, and nothing is saved until a person has reviewed it.
- **Intake.** Reads genotyping core files, **gel photos** and **cage cards** into proposed changes
  that you confirm.

### Ask an assistant, and check its sources
Powered by Claude on Amazon Bedrock. Every answer must cite records the assistant actually
retrieved, and any citation it can't back up is removed in plain view.
- **Lines.** Where is a Cre or Flp driver line active, and what is known to go wrong with it? Uses
  the MGI recombinase reports and Europe PMC.
- **Strains.** Who distributes a line, and do you already have it in your colony?
- **PK.** Published mouse doses and pharmacokinetics for a compound, every number cited.

Only the question you type and public identifiers leave the app, never a colony record.

📖 **[Full feature guide →](docs/features.md)**

---

## Quick start

You'll need **Python 3.10+** and **Node 22.19+** (24 recommended).

```bash
git clone https://github.com/raldak/hackathon-colony.git
cd hackathon-colony
git checkout hackathon-plan

make setup                                   # install everything and create the database
.venv/bin/python manage.py createsuperuser   # pick your own username and password
.venv/bin/python manage.py seed_demo --user <your-username>   # fill it with synthetic demo data
```

Then start it in **two terminal windows**:

```bash
make run                        # window 1: the server, on port 8000
cd frontend && npm run dev      # window 2: the web app
```

Open **http://localhost:5173** and sign in with the account you just made.

The Lines, Strains, PK and Intake assistants call Claude on Amazon Bedrock, so they need AWS
credentials (for example, `AWS_PROFILE=<your-profile> make run`). **Everything else works
without them.**

To run every test and the production build in one go: `make check`.

---

## Built with

Django 5.2 · Django REST Framework · React + TypeScript (Vite) · Claude on Amazon Bedrock ·
the genetics and husbandry logic in a separate, pure-Python package (`colony_core/`).

## Status

- **763 automated tests** (566 backend, 197 frontend). GitHub Actions runs them on every push.
- Every assistant has been tested live against Bedrock and the public databases.
- Runs on SQLite today. Docker and Postgres are set up but not yet proven.
- Known gaps are listed openly in [docs/going-live.md](docs/going-live.md) and
  [docs/phase0-review.md](docs/phase0-review.md).

Husbandry numbers in the settings are common defaults, not regulations, so set them to your
institution's IACUC policies. Before any real colony data goes in, check Scripps Policy 708 on
acceptable AI use.

## Learn more

| | |
|---|---|
| [Feature guide](docs/features.md) | Every feature in detail, and the rules behind it |
| [Developer guide](docs/developers.md) | Code layout, how it fits together, writing add-ons |
| [Going live](docs/going-live.md) | Deploying it and putting it to work in a real lab |
| [AWS architecture](docs/aws.md) | The cloud design |
| [Roadmap](docs/roadmap.md) | What's done and what's next |
