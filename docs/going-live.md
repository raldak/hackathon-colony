# Going live

`docs/aws.md` is the architecture — what gets built. This file is the running order: what to do,
in what sequence, and what has to be true before each step. It is written to be picked up weeks
later by someone who has forgotten the details, including the person who wrote it.

Four stages. Each one is useful on its own, and each is a reasonable place to stop. Nothing here
needs the stage after it to be worth doing.

---

## Stage 0 — off this laptop (an afternoon, no approvals)

The project currently exists in one directory on one disk. Everything else depends on fixing
that, and nothing about it is risky.

- [ ] **Push to a private repository.** Create an empty private repo, then from the repo root:
      `git remote add origin <url>` and `git push -u origin main hackathon-plan`. Nothing tracked
      is sensitive: `.env`, `db.sqlite3` and `imports/` are git-ignored, and every fixture is
      synthetic.
- [ ] **Watch CI run for the first time.** `.github/workflows/ci.yml` is committed but has never
      executed, because there has been no remote. Expect to fix something on the first run — a
      missing system package or a Node version — and treat a green tick as the real milestone.
- [ ] **Confirm a clean machine can build it.** Someone else clones, runs `make setup`,
      `make demo`, `make check`. If that works for them it works for a container.

Stop here and the work is safe, reviewable, and installable by a colleague. That alone is most of
what "being used" requires.

---

## Stage 1 — prove it on Postgres (half a day, no approvals)

Every test so far has run on SQLite. The two databases disagree about enough — transaction
behaviour, constraint timing, string comparison and ordering — that "it passes on SQLite" is not
evidence it passes on Postgres.

- [ ] `docker compose up` brings up Postgres 16, the app and the daily rule runner. The
      compose file is committed and its credentials are local-only throwaways.
- [ ] Run the full suite against it: `docker compose run --rm web python manage.py test`.
- [ ] Run `python manage.py run_rules` against it and check the tasks it raises match what SQLite
      produced for the same data.
- [ ] Seed a demo workspace and click through the pages that sort and filter — the colony sheet
      especially. Case-sensitive ordering is the classic place the two databases differ.
- [ ] Delete the "has not been run against Postgres" caveat from the README's Status section, and
      not before.

---

## Stage 2 — a pilot deployment, synthetic data only (a day or two)

A real URL colleagues can open, carrying **no real colony records**. This sidesteps the
institutional review entirely — there is no research data in it — so it can happen while the
approvals in stage 3 are still moving.

Build it from `docs/aws.md`. The deployment-specific work:

- [ ] **Delete the demo account.** `demo` / `demo-colony-2026` is a throwaway from local
      development. It must not exist anywhere reachable. Create real accounts with
      `createsuperuser` and let people set their own passwords.
- [ ] **Generate a real `DJANGO_SECRET_KEY`** and put it in Secrets Manager. The default in
      `config/settings.py` is the string `dev-only-not-secret`, which is doing exactly what its
      name says.
- [ ] **Set `DJANGO_DEBUG=0`.** This is load-bearing: with it off the app turns on
      `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE` and `SECURE_PROXY_SSL_HEADER`, and drops HTTP
      basic auth from the REST API. Leaving it on would publish tracebacks and let credentials
      travel in a header.
- [ ] **Set `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`** to the real hostname.
- [ ] **Set `DJANGO_NUM_PROXIES=1`** behind the load balancer, or the login rate limiter will
      count every attempt in the building as coming from one IP — the balancer's.
- [ ] **Set `TIME_ZONE`** to the facility's. Birth dates, wean dates and the calendar are all
      local dates; a server on UTC will put a 9pm birth on tomorrow.
- [ ] **Fill in `COLONY_SITE_*`.** Name, institution, contact, IT help desk, AI policy URL. Left
      blank the public pages say nobody has filled them in, which is honest but looks unfinished.
- [ ] **Give the task an IAM role for Bedrock** rather than AWS keys, if the assistants are on.
      They are the only part that needs credentials; the colony, studies, readings, dashboard,
      grid, calendar and samples all run without them.
- [ ] **Schedule `run_rules` daily** through EventBridge, in the facility's time zone. Without it
      no task is ever raised and the dashboard and calendar are quietly empty.
- [ ] **Check backups actually restore.** Take one, restore it somewhere else, open it. A backup
      nobody has restored is a hypothesis.
- [ ] **Put a banner on it** saying the data is synthetic, so nobody starts typing real animals
      into a pilot that has not been approved for them.

### The one thing that will break under a load balancer

The PK assistant holds its request open for about three minutes. A load balancer will cut it off
long before that — typically 60 seconds. Either raise the idle timeout for that path and accept
it is a workaround, or do the real fix: make it a background job that returns a job id, and have
the page poll. Until then, expect that one feature to fail on the deployed version while working
perfectly on a laptop.

---

## Stage 3 — real colony records (weeks, mostly waiting on other people)

This is the stage with a queue in front of it. Start the conversations early; the technical work
is smaller than the approvals.

- [ ] **Scripps Policy 708** on acceptable AI use, before any AI feature touches real colony
      data: https://scrippsresearch.sharepoint.com/sites/adminguide. The assistants send colony
      context to Claude on Bedrock. That is the clause to read with somebody, not alone.
- [ ] **Scripps IT / research computing**: is the AWS account approved for institutional research
      data, and how should sign-in work? Single sign-on through the institution's identity
      provider is what people will expect, and retrofitting it is harder than fitting it.
      Access, seats and licences: helpdesk@scripps.edu.
- [ ] **Your PI and the IACUC office**: whether this can be the system of record for protocol
      counts, or must stay alongside the official one for a period. Asking is cheap; assuming is
      not.
- [ ] **Set `ColonyPolicy` to your institution's actual SOPs.** The numbers in
      `colony_core/policy.py` — weaning age, cage density, breeder retirement — are common
      defaults, not regulations. They drive the dashboard's age bands, the calendar's dates and
      every task the rules engine raises. Wrong numbers produce confident wrong alerts, which is
      worse than no alerts. **This is a question for the PI, not a setting to guess.**
- [ ] **Decide what happens to `imports/`.** Real exports used for migration are git-ignored for
      a reason. Decide where they live, who can read them, and when they are deleted.
- [ ] **Agree a retention and backup policy** with whoever owns research data retention.
- [ ] **Write down who administers it** when you are away for a week.

---

## If this is going to be used in a lab

The technical work is the part that is finished. What decides whether software like this gets
used is nearly always everything around it.

**Start with one line, not the colony.** Pick a single strain or a single person's cages and run
them in parallel with the spreadsheet for a month. Two records of the same animals is annoying for
a month and is the only way anybody trusts the new one. The colony sheet exists precisely so that
month is bearable: it sorts, filters and bulk-edits the way the spreadsheet did.

**Import rather than retype.** `addons/importer` reads an existing spreadsheet, and the intake
tools read genotyping files, gel photographs and cage cards. Nobody adopts a system that begins
with a week of data entry.

**Find the person who keeps the spreadsheet.** There is always one, it is usually not the PI, and
they are the only person whose opinion predicts whether this gets used. Their objection is worth
more than ten features.

**Let the husbandry numbers be theirs on day one.** A system that says a litter is overdue using
somebody else's weaning age gets ignored by the second week, and once people learn to ignore the
alerts they ignore the real ones too.

**Keep the printing.** Bench sheets, record sheets, cage cards and tube labels are in here because
paper still wins at the rack and the necropsy bench. A system that demands a laptop in the animal
room loses to a clipboard.

**Make somebody responsible for it.** Not for writing it — for the five minutes a week of
checking the rules ran and the backups exist. Unowned internal tools die quietly, and usually
nobody notices for months.

### The smallest honest version

If none of the AWS work ever happens, this still gets used:

- one computer in the lab, `make setup` and `make run`
- `python manage.py run_rules` on a daily cron
- the SQLite file backed up nightly to a drive or a bucket
- everyone else reads it on the lab network

That is a real colony database for one lab, and it needs no cloud, no approvals beyond your PI,
and no budget. **Stage 2 and 3 are for sharing it beyond one lab — they are not what makes it
real.**
