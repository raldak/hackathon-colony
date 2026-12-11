# Roadmap and kickoff prompts

Each phase lists the agents involved, a prompt to paste into Claude Code, and when it's done.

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

Check Scripps Policy 708 on acceptable AI use before any of these touch real colony data: https://scrippsresearch.sharepoint.com/sites/adminguide
