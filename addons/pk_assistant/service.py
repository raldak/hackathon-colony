"""
Answering one PK question, and drafting dose groups from the answer.

Only the compound name the researcher typed leaves the app, together with public identifiers from
the sources. No colony record, mouse ID, lab name or person is ever sent (CLAUDE.md rule 10).

Two things are kept strictly apart here:

  * `explore()` reads the literature and returns cited claims. It decides nothing.
  * `draft_groups()` turns an answer into *proposed* group rows. Nothing is written. A person
    reviews the draft against their own IACUC protocol and confirms it on the study page, and the
    groups are created there, through the experiments service, like any other group.

Doses the assistant shows are literature summaries, not approvals (CLAUDE.md).
"""

from __future__ import annotations

import hashlib
import logging
import re

from django.conf import settings
from django.core.cache import cache

from addons.assistant_core import citations
from addons.assistant_core.loop import run
from colony_core import species as species_table

from . import prompt
from .tools import TOOLS

log = logging.getLogger("colony.assistant")

MAX_COMPOUND = 120
ANSWER_CACHE_SECONDS = 24 * 3600

# Dose volumes that are widely published as upper limits for mice, as a sanity check only. These
# are NOT this lab's rules: an IACUC protocol can be stricter, and it is the protocol that decides.
# A draft over one of these is flagged for a person, never silently corrected.
VOLUME_GUIDANCE_ML_PER_KG = {
    "intraperitoneal": 10.0,
    "subcutaneous": 10.0,
    "oral gavage": 10.0,
    "intravenous": 5.0,
}
SPECIES_WORDS = {"mouse": r"mouse|mice|murine", "rat": r"\brats?\b|murine rat"}


class QuestionRejected(Exception):
    """The question isn't one we'll send out. The message is shown to the researcher."""


def clean_compound(raw: str) -> str:
    name = " ".join(str(raw or "").split())
    if len(name) < 2:
        raise QuestionRejected("name a compound, for example 'metformin'")
    if len(name) > MAX_COMPOUND:
        raise QuestionRejected(f"keep it under {MAX_COMPOUND} characters; ask about one compound at a time")
    return name


def _cache_key(compound: str, model: str, species_key: str) -> str:
    digest = hashlib.sha256(f"{model}\n{species_key}\n{compound.lower()}".encode()).hexdigest()
    return f"pk-assistant:v2:{digest}"


def explore(raw_compound: str, *, species=None, use_cache: bool = True) -> dict:
    """What the literature says about one compound in this workspace's species."""
    species = species or species_table.DEFAULT
    compound = clean_compound(raw_compound)
    key = _cache_key(compound, settings.COLONY_ASSISTANT_MODEL, species.key)
    if use_cache:
        hit = cache.get(key)
        if hit is not None:
            return {**hit, "cached": True}
    question = (f"What has been published about {compound} in {species.plural} "
                f"({species.latin}): how it is dosed (dose, route, vehicle, schedule), its "
                f"pharmacokinetics, and its tolerability?")
    result = run(system=prompt.SYSTEM.format(plural=species.plural, name=species.name.lower()),
                 question=question, tools=TOOLS,
                 answer_schema=prompt.ANSWER_SCHEMA, answer_description=prompt.ANSWER_DESCRIPTION)
    answer, problems = citations.validate(result.answer, set(result.records), prompt.CLAIM_LISTS)
    if problems:
        log.warning("pk assistant: %d citation problem(s) for %r", len(problems), compound[:80])
    payload = {
        "compound": compound,
        "species": species.as_dict(),
        "answer": answer,
        "flagged_citations": problems,
        "sources": {
            "compounds": [r for r in result.records.values() if r.get("kind") == "compound"],
            "molecules": [r for r in result.records.values() if r.get("kind") == "chembl"],
            "papers": [r for r in result.records.values() if r.get("kind") == "paper"],
        },
        "searches": result.calls,
        "model": result.model,
        "tokens": {"input": result.input_tokens, "output": result.output_tokens},
        "seconds": result.seconds,
        "cached": False,
    }
    cache.set(key, payload, ANSWER_CACHE_SECONDS)
    return payload


# ── drafting dose groups ────────────────────────────────────────────────────

_NUMBER = re.compile(r"(\d+(?:\.\d+)?)\s*(mg/kg|mg\s*kg-?1|µg/kg|ug/kg|g/kg)", re.IGNORECASE)


def _species_doses(answer: dict, species_key: str) -> list[dict]:
    """Published doses in this species only. A rat dose is not a mouse dose."""
    pattern = re.compile(SPECIES_WORDS.get(species_key, re.escape(species_key)), re.IGNORECASE)
    return [d for d in (answer.get("doses") or [])
            if pattern.search(str(d.get("species", ""))) and d.get("supported")]


def _amount(statement: str) -> tuple[float | None, str]:
    match = _NUMBER.search(statement or "")
    if not match:
        return None, ""
    units = match.group(2).lower().replace("kg-1", "/kg").replace("ug", "µg").replace(" ", "")
    return float(match.group(1)), units


_VAGUE = re.compile(r"not (specified|stated|reported|given)|unspecified|unknown", re.IGNORECASE)


def _stated(value: str) -> str:
    """'Not specified in abstract' is not a vehicle. Treat it as the silence it is."""
    text = str(value or "").strip()
    return "" if not text or _VAGUE.search(text) else text


def _route_key(entry: dict) -> str:
    return _stated(entry.get("route", "")).lower() or "route not stated"


# Published routes are prose; a Group's route is a code (addons/experiments/models.py). Map it here
# so a confirmed draft can be saved without a person retyping it. Anything unrecognised stays
# "none", which shows as "No dosing" and makes the gap obvious rather than guessing.
ROUTE_CODES = [("oral gavage", "po"), ("gavage", "po"), ("per os", "po"), ("oral", "po"),
               ("intraperitoneal", "ip"), ("i.p.", "ip"), (" ip", "ip"),
               ("intravenous", "iv"), ("i.v.", "iv"), (" iv", "iv"),
               ("subcutaneous", "sc"), ("s.c.", "sc"),
               ("intramuscular", "im"),
               ("drinking water", "diet"), ("chow", "diet"), ("diet", "diet"), ("food", "diet"),
               ("topical", "topical")]


def _route_code(route: str) -> str:
    text = f" {str(route or '').lower()}"
    return next((code for word, code in ROUTE_CODES if word in text), "none")


def draft_groups(answer: dict, *, levels: int = 2, species_key: str = "mouse") -> dict:
    """
    Propose a vehicle control plus up to `levels` dose groups from the published mouse doses.

    One route only. Mixing a chow dose with a gavage dose produces a group table that looks
    reasonable and is nonsense, so the draft picks the best-attested route and says plainly which
    other routes it set aside.

    This writes nothing and decides nothing. It returns a draft, the reasoning behind it, and the
    checks a person still has to make. An empty draft is a normal outcome: if the literature in
    this answer has no cited mouse dose, there is nothing honest to propose.
    """
    # "mouse" + "s" is "mouses". Species names have their own plurals; use them.
    plural = species_table.get(species_key).plural
    doses = _species_doses(answer, species_key)
    compound = answer.get("compound") or "compound"
    draft: dict = {"compound": compound, "route": "", "route_code": "none", "groups": [], "basis": [], "warnings": [],
                   "set_aside": [],
                   "confirm_before_use": [
                       "Check every dose, route and volume against your approved IACUC protocol.",
                       "Confirm the vehicle is one your protocol allows by this route.",
                       "These numbers are a literature summary, not an approval or a recommendation.",
                   ]}
    if not doses:
        draft["warnings"].append(
            f"No cited {species_key} dose was found in this answer, so there is nothing to draft. "
            "Read the papers and enter the groups yourself.")
        return draft

    scored = []
    for entry in doses:
        amount, units = _amount(entry.get("statement", ""))
        if amount is not None:
            scored.append((amount, units, entry))
    if not scored:
        draft["warnings"].append(
            f"Doses in {plural} were found but none stated a mg/kg amount this app could "
            "read. Read them and enter the groups yourself.")
        return draft

    by_route: dict[str, list] = {}
    for row in scored:
        by_route.setdefault(_route_key(row[2]), []).append(row)
    # Best attested first; a route with a known volume limit wins a tie, since it is the one a
    # person can actually check a dosing volume against.
    route_key = sorted(by_route,
                       key=lambda key: (-len(by_route[key]),
                                        not any(k in key for k in VOLUME_GUIDANCE_ML_PER_KG),
                                        key))[0]
    on_route = sorted(by_route[route_key], key=lambda row: row[0])
    draft["set_aside"] = [{"route": key, "doses": len(rows)}
                          for key, rows in sorted(by_route.items()) if key != route_key]

    chosen = [on_route[0]] if len(on_route) == 1 else [on_route[0], on_route[-1]]
    chosen = chosen[:max(1, levels)]
    route = _stated(chosen[0][2].get("route", "")) or "route not stated"
    vehicle = _stated(chosen[0][2].get("vehicle", ""))
    draft["route"] = route

    code = _route_code(route)
    draft["route_code"] = code
    draft["groups"].append({"name": "Vehicle", "is_control": True, "treatment": "Vehicle",
                            "dose": None, "dose_units": "", "route": route, "route_code": code,
                            "vehicle": vehicle[:120], "schedule": "", "citations": []})
    for amount, units, entry in chosen:
        draft["groups"].append({
            "name": f"{compound} {amount:g} {units}".strip()[:80], "is_control": False,
            "treatment": compound[:120], "dose": amount, "dose_units": units[:20],
            "route": route, "route_code": code,
            "vehicle": (_stated(entry.get("vehicle", "")) or vehicle)[:120],
            # The Group field is short; the full sentence stays in `basis` with its citation.
            "schedule": entry.get("statement", "")[:120], "citations": entry.get("citations", [])})
        draft["basis"].append({
            "statement": entry.get("statement", ""), "strain": _stated(entry.get("strain", "")),
            "purpose": entry.get("purpose", ""), "tolerability": entry.get("tolerability", ""),
            "citations": entry.get("citations", [])})

    if len({row[1] for row in chosen}) > 1:
        draft["warnings"].append("The published doses use different units; check them before dosing.")
    if not vehicle:
        draft["warnings"].append("No vehicle was stated in the sources: you have to choose one.")
    if draft["set_aside"]:
        others = ", ".join(f"{s['route']} ({s['doses']})" for s in draft["set_aside"])
        draft["warnings"].append(
            f"This draft uses {route} only. Doses were also published by: {others}. A dose is not "
            "transferable between routes.")
    for _, _, entry in chosen:
        if re.search(r"approximate|about|~|equivalent", entry.get("statement", ""), re.IGNORECASE):
            draft["warnings"].append(
                f"The amount in “{entry['statement']}” is an estimate in the source, not a measured "
                "dose; confirm it in the paper.")
    limit = next((v for key, v in VOLUME_GUIDANCE_ML_PER_KG.items() if key in route.lower()), None)
    if limit:
        draft["confirm_before_use"].append(
            f"Commonly published volume limit for {route} in {plural} is about {limit:g} mL/kg; your "
            "protocol may be stricter. Work out the concentration you need from that, not from the dose alone.")
    for _, _, entry in chosen:
        if entry.get("tolerability"):
            draft["warnings"].append(f"Reported at this dose: {entry['tolerability']}")
    return draft
