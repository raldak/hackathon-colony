"""
Turn read rows into a reviewable import plan: what each value means, what each row will become,
and what a person needs to confirm or fix first.

Pure Python (colony_core only), so the same analysis runs on upload, after every decision the
person makes, and once more right before commit. Nothing here writes to the database.

Levels:
  ok       green: will import as shown
  confirm  yellow: a guess or an oddity; a person confirms it (or edits the row)
  error    red: can't import as is; edit the row or skip it
  skipped  the person chose not to import this row
  history  breeding pairs kept for reference but not imported as matings

Order of the analysis: loci -> rows merged -> values mapped -> founders -> breeding pairs
(which may add founders and link pups) -> founder genotypes -> per-mouse checks -> plan.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from colony_core import genetics

PENDING, UNTYPED = "__pending__", "__untyped__"
FLOXED, TRANSGENE = "floxed", "transgene"
AUTOSOMAL, X_LINKED = "autosomal", "x_linked"
INHERITANCE_CHOICES = (AUTOSOMAL, X_LINKED)
MAX_UID, MAX_BARCODE = 30, 40          # colony.models: Mouse.uid / ear_tag, Cage.barcode

FAILED_WORDS = {"fail", "failed", "retail", "re-tail", "re tail", "rerun", "re-run", "redo", "repeat", "pending",
                "retest", "re-test"}
UNTYPED_WORDS = {"", "na", "n/a", "unknown", "?", "nd", "not done", "none"}
WT_PARENT_WORDS = {"wt", "wild type", "wildtype", "wild-type", "b6", "c57bl/6", "c57bl/6j"}
PLACEHOLDER_PARENTS = {"unknown", "?", "-", "na", "n/a", "none"}
STATUS_ALIVE = {"", "active", "breeding", "alive", "in use", "holding", "breeder"}
STATUS_WORDS = {
    "euthanized": "euthanized", "euthanised": "euthanized", "sacrificed": "euthanized", "sac": "euthanized",
    "culled": "euthanized", "dead": "dead", "found dead": "dead", "died": "dead", "missing": "missing",
}
STATUS_LABELS = {
    "alive": "Alive (stays in colony)", "euthanized": "Euthanized", "dead": "Found dead", "missing": "Missing",
    "transferred": "Left the colony (transferred out)", "moved": "Moved between cages (still alive)",
}
PARENT_OPTIONS = [
    {"value": "link", "label": "A real animal: link it (created as a founder if it isn't listed)"},
    {"value": "wt_untagged", "label": "Untagged wild-type animals: don't link, count as wild type"},
    {"value": "placeholder", "label": "Unknown or a stand-in: don't link"},
]
PAIR_EDITABLE = {"date_paired", "pups_dob", "pups_born", "date_weaned", "pups_weaned", "males_weaned",
                 "females_weaned"}
MOVE_WORDS = re.compile(r"\bmoved?\b|\bcage\b|combined|transfer", flags=re.IGNORECASE)


@dataclass
class Context:
    """What the lab already has and its husbandry policy (from ColonyPolicy: no defaults here)."""
    today: date
    max_adults_per_cage: int
    gestation_days: int
    min_breeding_age_days: int
    wean_age_days: int
    existing_mice: set[str] = field(default_factory=set)
    existing_cages: dict[str, str] = field(default_factory=dict)        # barcode -> status
    existing_occupants: dict[str, int] = field(default_factory=dict)    # barcode -> live mice now
    existing_loci: dict[str, dict] = field(default_factory=dict)        # symbol lower -> {symbol, kind, alleles, inheritance}


def _key(field_name: str, raw: str) -> str:
    return f"{field_name}|{raw.strip().lower()}"


def _parse_date(text: str) -> tuple[date | None, str | None]:
    """ISO dates (what the reader produces from real Excel dates) are certain; anything else is not."""
    text = (text or "").strip()
    if not text:
        return None, None
    try:
        return date.fromisoformat(text[:10]), None
    except ValueError:
        pass
    match = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})", text)
    if match:
        a, b, y = (int(g) for g in match.groups())
        y = y + 2000 if y < 100 else y
        try:
            if a > 12:
                return date(y, b, a), None
            if b > 12 or a == b:
                return date(y, a, b), None
            return date(y, a, b), f"'{text}' could be month/day or day/month; read as {date(y, a, b)}"
        except ValueError:
            pass
    return None, f"'{text}' isn't a date"


def _count(text: str) -> tuple[int | None, bool]:
    """'9' -> (9, exact); '5 (O)' -> (5, not exact: there was extra text); '' -> (None, True)."""
    text = (text or "").strip()
    if not text:
        return None, True
    match = re.match(r"^(\d+)", text)
    if not match:
        return None, False
    return int(match.group(1)), match.group(1) == text


def suggest_symbol(header: str, hints: list[str]) -> str:
    """'GENEB1' -> 'Geneb1' when the sheet writes it that way elsewhere; mouse genes are capitalized."""
    for hint in hints:
        found = re.search(re.escape(header), hint, flags=re.IGNORECASE)
        if found and found.group(0) != header:
            return found.group(0)
    if header.isupper() and len(header) > 3 and any(ch.isdigit() for ch in header):
        return header[0] + header[1:].lower()
    return header


def infer_locus_kind(values: list[str], symbol: str, hints: list[str]) -> tuple[str, bool, str]:
    """(kind, confident, why) from the values in a genotype column and parent genotype text."""
    lowered = {v.strip().lower() for v in values if v.strip()}
    floxed_like = any(re.search(r"\bfl\b|flox", v) for v in lowered)
    transgene_like = any(v in {"cre+", "cre-", "tg", "tg/0", "0/0", "pos", "neg", "positive", "negative"}
                         or ("/" not in v and len(v) > 1 and v[-1] in "+-")
                         for v in lowered)
    bare_tg = bool(lowered & {"tg", "tg+", "tg/0", "tg/tg"})
    hinted_floxed = any(re.search(re.escape(symbol) + r"\s*\(?\s*fl/", h, flags=re.IGNORECASE) for h in hints)
    if floxed_like and not transgene_like:
        return FLOXED, True, "values like fl/+"
    if transgene_like and not floxed_like and not hinted_floxed:
        return TRANSGENE, True, "values like Cre+ / Cre- / Tg"
    if bare_tg and not floxed_like:
        return TRANSGENE, False, (f"'Tg' means transgenic, so this is read as a transgene, but parents are written "
                                  f"'{symbol} (fl/+)' elsewhere in the file. Confirm, or switch it to floxed.")
    if hinted_floxed:
        return FLOXED, False, f"parents are written '{symbol} (fl/+)', but this column also uses other values"
    return (TRANSGENE if transgene_like else FLOXED), False, "mixed values"


def wild_type(kind: str, inheritance: str, sex: str | None) -> str:
    a = "0" if kind == TRANSGENE else "+"
    return f"{a}/Y" if inheritance == X_LINKED and sex == "M" else f"{a}/{a}"


def genotype_choices(kind: str, inheritance: str = AUTOSOMAL, alleles: list[str] | None = None) -> list[dict]:
    standard = {"+", "fl"} if kind == FLOXED else {"0", "Tg"}
    if alleles and set(alleles) != standard:
        # The lab already defines this locus with its own alleles: offer those combinations.
        combos = sorted({genetics.normalize(f"{a}/{b}") for a in alleles for b in alleles})
        values = [(g, g) for g in combos] + [(f"{a}/?", f"Carries {a}, other allele unknown ({a}/?)")
                                             for a in alleles]
    elif kind == TRANSGENE:
        values = [("Tg/?", "Carrier, copy number unknown (Tg/?)"), ("Tg/0", "Carrier, one copy (Tg/0)"),
                  ("Tg/Tg", "Two copies (Tg/Tg)"), ("0/0", "Non-carrier (0/0)")]
    else:
        values = [("+/+", "Wild type (+/+)"), ("fl/+", "Heterozygous (fl/+)"), ("fl/fl", "Homozygous (fl/fl)"),
                  ("fl/?", "Carries fl, other allele unknown (fl/?)")]
    if inheritance == X_LINKED:
        for a in (alleles or sorted(standard)):
            values.append((f"{a}/Y", f"Male, {a} on his X ({a}/Y)"))
    return [{"value": v, "label": label} for v, label in values] + [
        {"value": PENDING, "label": "Needs re-genotyping (pending)"},
        {"value": UNTYPED, "label": "Not genotyped (leave blank)"},
    ]


def propose_genotype(raw: str, kind: str) -> tuple[str | None, str, str]:
    """(value, level, note) for one raw genotype cell."""
    v = raw.strip().lower()
    if v in FAILED_WORDS:
        return PENDING, "ok", "assay failed or re-tail requested: marked pending"
    if v in UNTYPED_WORDS:
        return UNTYPED, "ok", "no result"
    if v.endswith("/y"):
        return raw.strip()[:-2].strip() + "/Y", "ok", ""
    if kind == TRANSGENE:
        if v in {"0/0", "cre-", "neg", "negative", "-ve", "tg-"} or re.fullmatch(r"[a-z0-9-]+-", v):
            return "0/0", "ok", "non-carrier"
        if v in {"tg/0", "hemi", "hemizygous"}:
            return "Tg/0", "ok", ""
        if v in {"tg/tg", "homo", "homozygous"}:
            return "Tg/Tg", "ok", ""
        if v in {"cre+", "+", "tg", "pos", "positive", "+ve", "tg+"} or re.fullmatch(r"[a-z0-9-]+\+", v):
            return "Tg/?", "confirm", ("PCR shows the transgene is present but not how many copies. "
                                       "Choose Tg/0 if this line is always kept hemizygous.")
        if v in {"+/+", "wt", "wt/wt"}:
            return "0/0", "confirm", "wild type read as non-carrier (0/0)"
    else:
        if v in {"+/+", "wt", "wt/wt"}:
            return "+/+", "ok", ""
        if v == "+":
            return "+/+", "confirm", "a single '+' read as wild type (+/+), not as 'carries the allele'"
        if v in {"fl/+", "+/fl", "fl/wt", "wt/fl"}:
            return "fl/+", "ok", ""
        if v in {"fl/fl"}:
            return "fl/fl", "ok", ""
        if v in {"het", "heterozygous"}:
            return "fl/+", "confirm", "'Het' read as fl/+"
        if v in {"hom", "homo", "homozygous"}:
            return "fl/fl", "confirm", "'Hom' read as fl/fl"
        if v in {"tg", "pos", "positive", "+ve"}:
            return "fl/?", "confirm", ("this column is a floxed locus, so 'Tg' is read as 'carries fl'. "
                                       "Pick fl/+ or fl/fl if you know the zygosity.")
        if v in {"neg", "negative", "-ve"}:
            return "+/+", "confirm", "'negative' read as wild type"
    return None, "confirm", f"'{raw}' isn't a genotype the importer recognizes: choose what it means"


def adjust_for_sex(value: str | None, sex: str | None, inheritance: str) -> tuple[str | None, dict | None]:
    """X-linked loci: males carry one X. 'fl/fl' in a male means fl/Y; 'fl/+' in a male is impossible."""
    if inheritance != X_LINKED or value in (None, PENDING, UNTYPED) or sex not in ("M", "F"):
        return value, None
    parts = [p.strip() for p in value.split("/")]
    if len(parts) != 2:
        return value, None
    if sex == "F":
        if "Y" in parts:
            return value, {"code": "x_linked_female_y", "level": "error",
                           "message": f"{value} has a Y, but this mouse is female."}
        return value, None
    if "Y" in parts:
        return value, None
    a, b = parts
    if a == b or "?" in parts:
        allele = a if a != "?" else b
        return f"{allele}/Y", {"code": "x_linked_male", "level": "confirm",
                               "message": f"{value} read as {allele}/Y: males have one X at an X-linked locus."}
    return value, {"code": "x_linked_male_het", "level": "error",
                   "message": f"{value} is impossible for a male at an X-linked locus (he has one X). "
                              "Fix the genotype or the sex."}


def propose_status(raw: str, notes: list[str]) -> tuple[str | None, str, str]:
    v = raw.strip().lower()
    if v in STATUS_ALIVE:
        return "alive", "ok", ""
    if v in STATUS_WORDS:
        return STATUS_WORDS[v], "ok", ""
    if v.startswith("transfer"):
        moved = any(MOVE_WORDS.search(n) and not n.lower().startswith("transfer") for n in notes if n)
        return ("moved" if moved else "transferred"), "confirm", (
            "notes on some of these rows talk about moving to another cage, so they're read as still alive. "
            "Rows whose own notes don't mention a move are flagged one by one."
            if moved else "read as leaving the colony")
    if "lost" in v and "tag" in v:
        return "alive", "confirm", "read as alive with a lost ear tag; the rows are flagged so someone re-tags them"
    return None, "confirm", f"'{raw}' isn't a status the importer recognizes: choose what it means"


def propose_sex(raw: str) -> tuple[str | None, str, str]:
    v = raw.strip().lower()
    if v in {"m", "male", "♂"}:
        return "M", "ok", ""
    if v in {"f", "female", "♀"}:
        return "F", "ok", ""
    if not v:
        return None, "ok", ""
    return None, "confirm", f"'{raw}' isn't a sex the importer recognizes"


def propose_parent(raw: str) -> tuple[str, str, str]:
    """'link' (an animal), 'wt_untagged' (untagged wild-type stock) or 'placeholder' (unknown)."""
    v = raw.strip().lower()
    if v in WT_PARENT_WORDS:
        return "wt_untagged", "confirm", (
            "read as untagged wild-type animals: offspring aren't linked to one parent, but that parent counts "
            "as wild type at every locus in the genotype checks. A breeding cage with a WT parent gets its own "
            "untagged wild-type founder, and pups born in that cage are linked to it.")
    if v in PLACEHOLDER_PARENTS:
        return "placeholder", "confirm", "no parent recorded: imported without a link (the text stays in notes)"
    if re.fullmatch(r"(mouse|male|female|dam|sire|breeder|founder)\s*#?\s*\d+", v):
        return "link", "confirm", ("read as one untagged animal known by this name: it's created as a founder "
                                   "and its offspring are linked to it. Choose 'unknown or a stand-in' if the "
                                   "name was reused for different animals.")
    return "link", "ok", ""


def propose_cage(raw: str) -> tuple[str, str, str]:
    cleaned = re.sub(r"\s*\(.*\)\s*$", "", raw).strip()
    if cleaned and cleaned != raw.strip():
        return cleaned, "confirm", f"cage name '{raw}' simplified to '{cleaned}'"
    return raw.strip(), "ok", ""


def parse_genotype_text(text: str, loci: list[dict]) -> dict[str, str]:
    """'Genea fl/+; T Cre +' or positional '+/+; Cre+; Tg' -> {symbol: raw value}."""
    parts = [p.strip() for p in re.split(r"[;,]", text or "") if p.strip()]
    out: dict[str, str] = {}
    for locus in loci:
        names = {locus["symbol"].lower(), locus["column"].lower(), locus["column"].lower().replace("-", " ")}
        for part in parts:
            low = part.lower()
            name = next((n for n in sorted(names, key=len, reverse=True) if low.startswith(n)), None)
            if name:
                out[locus["symbol"]] = low[len(name):].strip(" ()")
    if not out and len(parts) == len(loci) and len(loci) > 1:
        out = {locus["symbol"]: part for locus, part in zip(loci, parts)}
    return out


# ── the analysis ────────────────────────────────────────────────────────────

class Plan:
    def __init__(self):
        self.mappings: dict[str, dict] = {}

    def mapping(self, field_name: str, label: str, raw: str, proposal: tuple, options: list[dict],
                settings: dict) -> dict:
        key = _key(field_name, raw)
        entry = self.mappings.get(key)
        if entry is None:
            value, level, note = proposal
            chosen = settings.get("values", {}).get(key)
            confirmed = key in settings.get("confirmed_values", []) or chosen is not None
            entry = {"key": key, "field": field_name, "label": label, "raw": raw, "count": 0,
                     "proposed": value, "value": chosen if chosen is not None else value, "options": options,
                     "note": note, "level": "ok" if level == "ok" or confirmed else "confirm",
                     "needs_choice": (chosen if chosen is not None else value) is None}
            if entry["needs_choice"]:
                entry["level"] = "confirm"
            self.mappings[key] = entry
        entry["count"] += 1
        return entry


def level_of(item: dict) -> str:
    if item["decision"].get("skip"):
        return "skipped"
    accepted = set(item["decision"].get("accepted", []))
    levels = [i["level"] for i in item["issues"] if not (i["level"] == "confirm" and i["code"] in accepted)]
    if "error" in levels:
        return "error"
    if "confirm" in levels:
        return "confirm"
    return "ok"


def _mark_accepted(item: dict) -> None:
    accepted = set(item["decision"].get("accepted", []))
    for issue in item["issues"]:
        issue["accepted"] = issue["code"] in accepted


def analyze(parsed: dict, settings: dict, decisions: dict, ctx: Context) -> dict:
    settings = settings or {}
    decisions = decisions or {}
    plan = Plan()
    sheets = parsed.get("sheets", [])
    mouse_sheets = [s for s in sheets if s["kind"] == "mice" and s["rows"]]
    pair_sheets = [s for s in sheets if s["kind"] == "pairs" and s["rows"]]
    if not mouse_sheets:
        return {"error": "No sheet with a mouse ID column was found. The importer looks for a header row "
                         "with columns like 'Mouse ID', 'Sex', 'DOB', 'MOM ID', 'DAD ID'.",
                "sheets": [{"name": s["name"], "kind": s["kind"], "rows": len(s["rows"])} for s in sheets]}

    primary_name = settings.get("primary_sheet")
    primary = next((s for s in mouse_sheets if s["name"] == primary_name), None) \
        or max(mouse_sheets, key=lambda s: len(s["rows"]))
    others = [s for s in mouse_sheets if s is not primary]

    hints = [r.get(k, "") for s in mouse_sheets for r in s["rows"] for k in ("mom_genotype", "dad_genotype")]
    hints += [r.get(k, "") for s in pair_sheets for r in s["rows"] for k in ("mom_genotype", "dad_genotype")]

    # ── loci ────────────────────────────────────────────────────────────────
    loci = []
    for column in primary["loci"]:
        values = [r["genotypes"].get(column, "") for s in mouse_sheets for r in s["rows"]]
        symbol = suggest_symbol(column, hints)
        kind, confident, why = infer_locus_kind(values, symbol, hints)
        override = settings.get("loci", {}).get(column, {})
        symbol, kind = override.get("symbol", symbol), override.get("kind", kind)
        inheritance = override.get("inheritance", AUTOSOMAL)
        existing = ctx.existing_loci.get(symbol.lower())
        note, alleles = why, None
        if existing:
            symbol, alleles = existing["symbol"], existing.get("alleles")
            inheritance = existing.get("inheritance", AUTOSOMAL)
            if existing["kind"] != kind:
                kind, note = existing["kind"], f"matches {symbol}, already defined in this lab"
            else:
                note = f"already defined in this lab as {symbol}"
        if inheritance not in INHERITANCE_CHOICES:
            inheritance = AUTOSOMAL
        confirmed = column in settings.get("confirmed_loci", []) or bool(override)
        loci.append({"column": column, "symbol": symbol, "kind": kind, "inheritance": inheritance,
                     "alleles": alleles, "note": note, "existing": bool(existing),
                     "level": "ok" if confident or confirmed or existing else "confirm"})
    locus_by_column = {l["column"]: l for l in loci}
    locus_by_symbol = {l["symbol"]: l for l in loci}
    core_loci = {l["symbol"]: genetics.Locus(l["symbol"], genetics.Inheritance(l["inheritance"])) for l in loci}

    # ── merge duplicate rows; compare with the other sheets ─────────────────
    by_uid: dict[str, list[dict]] = defaultdict(list)
    for row in primary["rows"]:
        by_uid[row["uid"]].append(row)
    other_rows: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for sheet in others:
        for row in sheet["rows"]:
            other_rows[row["uid"]].append((sheet["name"], row))

    projects = sorted({r.get("project", "") for s in mouse_sheets for r in s["rows"] if r.get("project")})
    status_notes = defaultdict(list)
    for rows in by_uid.values():
        for r in rows:
            status_notes[r.get("status", "").strip().lower()].append(r.get("notes", ""))

    mice: list[dict] = []
    for uid, rows in by_uid.items():
        key = f"mouse:{uid}"
        decision = decisions.get(key, {})
        issues: list[dict] = []
        rows_sorted = sorted(rows, key=lambda r: (r.get("event_date") or "", r["row"]))
        record = dict(rows_sorted[-1])
        record["genotypes"] = dict(record["genotypes"])
        if len(rows) > 1:
            core = {(r.get("sex"), r.get("dob"), r.get("mom"), r.get("dad")) for r in rows}
            listed = ", ".join(str(r["row"]) for r in rows)
            if len(core) > 1:
                issues.append({"code": "duplicate_conflict", "level": "error",
                               "message": f"Listed on rows {listed} with different sex, birth date, or parents. "
                                          "Fix the row below or skip it."})
            else:
                issues.append({"code": "duplicate_rows", "level": "confirm",
                               "message": f"Listed twice (rows {listed}), probably a cage move logged again. "
                                          f"Using the latest entry, row {record['row']}."})
        for sheet_name, other in other_rows.get(uid, []):
            diffs = []
            for name in ("status", "event_date", "cage", "project"):
                if (other.get(name) or "") != (record.get(name) or ""):
                    diffs.append(f"{name.replace('_', ' ')}: '{other.get(name) or '—'}' there, "
                                 f"'{record.get(name) or '—'}' here")
            for column, value in other["genotypes"].items():
                if (value or "") != (record["genotypes"].get(column) or ""):
                    diffs.append(f"{column}: '{value or '—'}' there, '{record['genotypes'].get(column) or '—'}' here")
            if diffs:
                issues.append({"code": "other_sheet_differs", "level": "confirm",
                               "message": f"'{sheet_name}' disagrees ({'; '.join(diffs)}). "
                                          f"Using '{primary['name']}'."})
        edits = decision.get("edits", {})
        for name, value in edits.items():
            if name == "genotypes" and isinstance(value, dict):
                record["genotypes"].update({k: str(v) for k, v in value.items() if k in locus_by_column})
            elif name != "genotypes":
                record[name] = str(value)
        mice.append({"key": key, "uid": uid, "record": record, "issues": issues, "decision": decision,
                     "skip": bool(decision.get("skip")), "sheet": primary["name"], "rows": [r["row"] for r in rows]})

    uids_in_sheet = {m["uid"] for m in mice}
    mouse_by_uid = {m["uid"]: m for m in mice}
    sex_of = {}

    # ── per-mouse values through the mappings ──────────────────────────────
    for m in mice:
        r = m["record"]
        sex_entry = plan.mapping("sex", "Sex", r.get("sex", ""), propose_sex(r.get("sex", "")),
                                 [{"value": "M", "label": "Male"}, {"value": "F", "label": "Female"},
                                  {"value": "U", "label": "Unknown"}], settings)
        sex = sex_entry["value"]
        sex_of[m["uid"]] = sex
        status_entry = plan.mapping(
            "status", "Status", r.get("status", ""),
            propose_status(r.get("status", ""), status_notes.get(r.get("status", "").strip().lower(), [])),
            [{"value": k, "label": v} for k, v in STATUS_LABELS.items()], settings)
        cage_raw = r.get("cage", "")
        cage = plan.mapping("cage", "Cage", cage_raw, propose_cage(cage_raw), [], settings)["value"] \
            if cage_raw else ""
        genotypes = {}
        for column, raw in r["genotypes"].items():
            locus = locus_by_column.get(column)
            if locus is None:
                continue
            entry = plan.mapping(f"locus:{column}", f"{locus['symbol']} genotype", raw,
                                 propose_genotype(raw, locus["kind"]),
                                 genotype_choices(locus["kind"], locus["inheritance"], locus["alleles"]), settings)
            value, issue = adjust_for_sex(entry["value"], sex, locus["inheritance"])
            if issue:
                issue["message"] = f"{locus['symbol']}: {issue['message']}"
                m["issues"].append(issue)
            genotypes[locus["symbol"]] = value
        parents, wt_parent = {}, {"mom": False, "dad": False}
        for role in ("mom", "dad"):
            raw = r.get(role, "")
            if not raw:
                parents[role] = None
                continue
            entry = plan.mapping("parent", "Parent ID", raw, propose_parent(raw), PARENT_OPTIONS, settings)
            parents[role] = raw if entry["value"] == "link" else None
            label = "Mother" if role == "mom" else "Father"
            if entry["value"] == "wt_untagged":
                wt_parent[role] = True
                r.setdefault("_placeholder_notes", []).append(f"{label}: untagged wild type (recorded as '{raw}')")
            elif entry["value"] != "link":
                r.setdefault("_placeholder_notes", []).append(f"{label} recorded as '{raw}'")
        m.update(sex=sex, status=status_entry["value"], status_raw=r.get("status", ""), cage=cage,
                 genotypes=genotypes, parents=parents, wt_parent=wt_parent,
                 dob=(_parse_date(r.get("dob", ""))[0] or None))
        m["dob"] = m["dob"].isoformat() if m["dob"] else None

    # ── founders: parents referenced but not listed as mice ─────────────────
    founders: dict[str, dict] = {}
    pair_genotype_text = {}
    for sheet in pair_sheets:
        for p in sheet["rows"]:
            for role in ("mom", "dad"):
                if p.get(role) and p.get(f"{role}_genotype"):
                    pair_genotype_text.setdefault(p[role], p[f"{role}_genotype"])
    skipped_mice = {m["uid"] for m in mice if m["skip"]}
    skipped_founders = {k.split(":", 1)[1] for k, d in decisions.items() if k.startswith("founder:") and d.get("skip")}

    def need_founder(uid: str, sex: str, project: str, genotype_text: str, wild=False):
        if uid in uids_in_sheet or uid in ctx.existing_mice:
            return
        f = founders.setdefault(uid, {"uid": uid, "sex": sex, "projects": set(), "wild_type": wild,
                                      "genotype_text": pair_genotype_text.get(uid, "") or genotype_text})
        f["projects"].add(project)
        if not f["genotype_text"]:
            f["genotype_text"] = genotype_text

    for m in mice:
        r = m["record"]
        for role, sex in (("mom", "F"), ("dad", "M")):
            uid = m["parents"][role]
            if uid:
                need_founder(uid, sex, r.get("project", ""), r.get(f"{role}_genotype", ""))

    dob_of = {m["uid"]: (date.fromisoformat(m["dob"]) if m["dob"] else None) for m in mice}

    # ── breeding pairs → matings (before the per-mouse checks: they link pups and find breeders) ──
    def kind_of(raw: str) -> str:
        if not raw:
            return "missing"
        return settings.get("values", {}).get(_key("parent", raw), propose_parent(raw)[0])

    alive_after = {m["uid"] for m in mice if m["status"] in ("alive", "moved") and not m["skip"]}
    alive_after |= set(founders) - skipped_founders
    pairs, active_pairs = [], {}
    dam_cage: dict[str, str] = {}          # a dam breeds in one cage; a male may rotate between cages
    for sheet in pair_sheets:
        for p in sheet["rows"]:
            key = f"pair:{sheet['name']}:{p['row']}"
            decision = decisions.get(key, {})
            edits = {k: str(v) for k, v in decision.get("edits", {}).items() if k in PAIR_EDITABLE}
            p = {**p, **edits}
            issues, reasons = [], []
            cage = p.get("breeding_cage", "")
            dam_raw, sire_raw = p.get("mom", ""), p.get("dad", "")
            dam_kind, sire_kind = kind_of(dam_raw), kind_of(sire_raw)
            dam_uid, sire_uid = (dam_raw if dam_kind == "link" else None), (sire_raw if sire_kind == "link" else None)
            # An untagged wild-type parent in a breeding cage is one real animal: give it a founder record.
            wt_founders = {}
            for role, kind, sex in (("dam", dam_kind, "F"), ("sire", sire_kind, "M")):
                if kind == "wt_untagged" and cage:
                    uid = f"WT-{cage}"[:MAX_UID - 2] + ("" if sex == "F" else "-M")
                    wt_founders[role] = uid
            dam_uid = dam_uid or wt_founders.get("dam")
            sire_uid = sire_uid or wt_founders.get("sire")
            same_pair = active_pairs.get((dam_uid, sire_uid))
            for uid, raw, kind, label in ((dam_uid, dam_raw, dam_kind, "mother"), (sire_uid, sire_raw, sire_kind, "father")):
                if uid is None:
                    reasons.append(f"{label} is " + ("missing" if kind == "missing" else f"not a single animal ('{raw}')"))
                elif uid in skipped_founders or uid in skipped_mice:
                    reasons.append(f"{label} {uid} isn't being imported")
                elif uid in uids_in_sheet and uid not in alive_after:
                    reasons.append(f"{label} {uid} isn't alive after import")
                elif label == "mother" and dam_cage.get(uid, cage) != cage:
                    reasons.append(f"mother {uid} is already breeding in cage {dam_cage[uid]}")
            if dam_uid and sex_of.get(dam_uid) == "M":
                issues.append({"code": "dam_is_male", "level": "error", "message": f"Mother {dam_uid} is recorded as male."})
            if sire_uid and sex_of.get(sire_uid) == "F":
                issues.append({"code": "sire_is_female", "level": "error", "message": f"Father {sire_uid} is recorded as female."})
            skip = bool(decision.get("skip"))
            active = not reasons and not skip
            if active:
                for role, sex in (("dam", "F"), ("sire", "M")):
                    uid = dam_uid if role == "dam" else sire_uid
                    raw = dam_raw if role == "dam" else sire_raw
                    genotype_text = p.get("mom_genotype" if role == "dam" else "dad_genotype", "")
                    need_founder(uid, sex, p.get("project", ""), genotype_text, wild=role in wt_founders)
            setup, _ = _parse_date(p.get("date_paired", ""))
            pups_dob, _ = _parse_date(p.get("pups_dob", ""))
            litter = ""
            if pups_dob:
                litter = (f"Litter born {pups_dob} ({p.get('pups_born') or '?'} pups)"
                          + (f", weaned {p['date_weaned']}" if p.get("date_weaned") else ", not marked weaned"))
            if active and setup is None:
                if pups_dob:
                    setup = pups_dob - timedelta(days=ctx.gestation_days)
                    issues.append({"code": "pair_date_guessed", "level": "confirm",
                                   "message": f"No pairing date ('{p.get('date_paired') or 'blank'}'); using "
                                              f"{setup}, one gestation before the first litter. A guessed date "
                                              "hides whether an earlier male could be the father."})
                else:
                    issues.append({"code": "pair_needs_date", "level": "error",
                                   "message": "No pairing date and no litter to estimate it from. Add a date."})
            if active and setup:
                if setup > ctx.today:
                    issues.append({"code": "pair_in_future", "level": "error",
                                   "message": f"Pairing date {setup} is in the future."})
                for uid, label in ((dam_uid, "Mother"), (sire_uid, "Father")):
                    bdob = dob_of.get(uid)
                    if bdob and (setup - bdob).days < ctx.min_breeding_age_days:
                        issues.append({"code": "breeder_too_young", "level": "error",
                                       "message": f"{label} {uid} was {(setup - bdob).days} days old on the pairing "
                                                  f"date {setup} (lab minimum {ctx.min_breeding_age_days}). "
                                                  "Check the dates."})
            if active:
                dam_cage.setdefault(dam_uid, cage)
                active_pairs.setdefault((dam_uid, sire_uid), {"cage": cage, "key": key})
                if same_pair and same_pair["cage"] == cage:
                    issues.append({"code": "repeat_litter", "level": "ok",
                                   "message": "Same pair and cage as an earlier row: recorded as another litter "
                                              "of that mating."})
            litter_plan = None
            if active and pups_dob:
                born, born_exact = _count(p.get("pups_born", ""))
                weaned_on, _ = _parse_date(p.get("date_weaned", ""))
                weaned, weaned_exact = _count(p.get("pups_weaned", ""))
                if weaned is None:
                    males, m_exact = _count(p.get("males_weaned", ""))
                    females, f_exact = _count(p.get("females_weaned", ""))
                    if males is not None or females is not None:
                        weaned, weaned_exact = (males or 0) + (females or 0), m_exact and f_exact

                def pup_of_this_litter(m):
                    if m["skip"] or m["dob"] != pups_dob.isoformat():
                        return False
                    mom_ok = m["wt_parent"]["mom"] if "dam" in wt_founders else m["parents"]["mom"] == dam_uid
                    dad_ok = m["wt_parent"]["dad"] if "sire" in wt_founders else m["parents"]["dad"] in (sire_uid, None)
                    return mom_ok and dad_ok
                pup_rows = [m for m in mice if pup_of_this_litter(m)]
                for m in pup_rows:              # pups of an untagged WT parent get linked to its founder
                    for role, prole in (("dam", "mom"), ("sire", "dad")):
                        if role in wt_founders and m["wt_parent"][prole]:
                            m["parents"][prole] = wt_founders[role]
                pups = sorted(m["uid"] for m in pup_rows)
                if born is None:
                    born = max(len(pups), weaned or 0) or None
                    if born:
                        issues.append({"code": "litter_size_guessed", "level": "confirm",
                                       "message": f"No litter size; using {born} from the mice listed."})
                if born is None:
                    issues.append({"code": "litter_not_imported", "level": "confirm",
                                   "message": "Litter has a birth date but no size and no listed pups, so it "
                                              "won't be recorded."})
                else:
                    if not born_exact or not weaned_exact:
                        issues.append({"code": "litter_counts_text", "level": "confirm",
                                       "message": f"Litter counts had extra text ('{p.get('pups_born')}', "
                                                  f"'{p.get('males_weaned')}', '{p.get('females_weaned')}'); "
                                                  f"read as {born} born, {weaned if weaned is not None else '?'} weaned."})
                    if len(pups) > born:
                        issues.append({"code": "litter_more_pups", "level": "error",
                                       "message": f"{len(pups)} mice list {dam_raw} as mother with birth date "
                                                  f"{pups_dob}, but the litter size is {born}."})
                    if weaned is not None and weaned > born:
                        issues.append({"code": "litter_weaned_too_many", "level": "error",
                                       "message": f"{weaned} weaned but only {born} born."})
                    if setup and pups_dob < setup:
                        issues.append({"code": "litter_before_pairing", "level": "error",
                                       "message": f"Litter born {pups_dob}, before the pairing date {setup}."})
                    if weaned_on and weaned_on > ctx.today:
                        issues.append({"code": "wean_in_future", "level": "error",
                                       "message": f"Wean date {weaned_on} is in the future."})
                    if weaned_on is None and pups:
                        # Pups already have their own rows, so the litter was weaned: estimate when.
                        weaned_on = min(pups_dob + timedelta(days=ctx.wean_age_days), ctx.today)
                        weaned = weaned if weaned is not None else len(pups)
                        issues.append({"code": "wean_date_guessed", "level": "confirm",
                                       "message": f"Pups {', '.join(pups)} are listed as mice but the litter has no "
                                                  f"wean date; using {weaned_on} (birth + {ctx.wean_age_days} days)."})
                    elif weaned_on is None:
                        issues.append({"code": "litter_not_weaned", "level": "confirm",
                                       "message": f"Litter born {pups_dob} isn't marked weaned. It will be recorded "
                                                  "as nursing, so it shows up as a wean task."})
                    if weaned_on is not None and weaned is not None and len(pups) > weaned:
                        issues.append({"code": "litter_more_pups_than_weaned", "level": "error",
                                       "message": f"{len(pups)} listed pups but only {weaned} weaned."})
                    litter_plan = {"birth_date": pups_dob.isoformat(), "born": born,
                                   "weaned_on": weaned_on.isoformat() if weaned_on else None,
                                   "weaned": weaned if weaned_on else None, "pups": pups}
            item = {"key": key, "sheet": sheet["name"], "row": p["row"], "project": p.get("project", ""),
                    "cage": cage, "dam": dam_uid or dam_raw, "sire": sire_uid or sire_raw,
                    "wt_founders": wt_founders, "setup_date": setup.isoformat() if setup else None,
                    "edits": edits,
                    "litter": litter, "litter_plan": litter_plan, "notes": p.get("notes", ""),
                    "issues": issues, "decision": decision, "skip": skip, "reason": "; ".join(reasons)}
            _mark_accepted(item)
            item["level"] = "skipped" if skip else ("history" if not active else level_of(item))
            pairs.append(item)

    active_pairs_list = [p for p in pairs if p["level"] not in ("history", "skipped")]

    # A male listed in several breeding cages was moved between them: he joins each cage on its
    # pairing date and leaves for the next one; he stays in the last.
    by_sire: dict[str, list[dict]] = defaultdict(list)
    for p in active_pairs_list:
        by_sire[p["sire"]].append(p)
    for sire, his in by_sire.items():
        cages_in_order = []
        for p in sorted(his, key=lambda p: (p["setup_date"] is None, p["setup_date"] or "", p["row"])):
            if p["cage"] not in cages_in_order:
                cages_in_order.append(p["cage"])
        if len(cages_in_order) < 2:
            continue
        start_of = {c: min((p["setup_date"] for p in his if p["cage"] == c and p["setup_date"]), default=None)
                    for c in cages_in_order}
        stays = {}
        for i, c in enumerate(cages_in_order):
            nxt = cages_in_order[i + 1] if i + 1 < len(cages_in_order) else None
            stays[c] = (start_of[c], start_of[nxt] if nxt else None)
        route = " → ".join(f"{c} ({start_of[c] or 'no date'})" for c in cages_in_order)
        same_day = len({d for d in start_of.values() if d}) < len([d for d in start_of.values() if d])
        for p in his:
            joined, left = stays[p["cage"]]
            p["sire_stay"] = {"joined": joined, "left": left}
            p["issues"].append({"code": "rotating_sire", "level": "confirm", "message": (
                f"{sire} is the male in {len(cages_in_order)} breeding cages: {route}. Read as one male moved "
                f"between them on the pairing dates; he ends up in {cages_in_order[-1]}, and the dams stay "
                "behind and keep breeding. Edit the pairing dates if he moved on other days."
                + (" Two cages have the same pairing date." if same_day else ""))})
            plan_ = p.get("litter_plan")
            if plan_ and joined:
                birth = date.fromisoformat(plan_["birth_date"])
                window = (birth - timedelta(days=ctx.gestation_days + 2), birth - timedelta(days=ctx.gestation_days - 1))
                present = date.fromisoformat(joined) <= window[1] and (left is None or date.fromisoformat(left) >= window[0])
                if not present:
                    p["issues"].append({"code": "litter_paternity_unclear", "level": "confirm", "message": (
                        f"By these dates {sire} wasn't in {p['cage']} when the litter born {birth} was conceived "
                        f"(around {window[0]} to {window[1]}). The litter will be marked paternity uncertain; "
                        "the pups keep the father the sheet gives them.")})
            _mark_accepted(p)
            p["level"] = level_of(p)
    breeders = {u for p in active_pairs_list for u in (p["dam"], p["sire"])}

    # ── founder rows, with genotypes from the sheet's text ──────────────────
    founder_rows = []
    for uid, f in sorted(founders.items()):
        key = f"founder:{uid}"
        decision = decisions.get(key, {})
        genotypes, unread = {}, []
        if f["wild_type"]:
            genotypes = {l["symbol"]: wild_type(l["kind"], l["inheritance"], f["sex"]) for l in loci}
        else:
            for symbol, raw in parse_genotype_text(f["genotype_text"], loci).items():
                locus = locus_by_symbol[symbol]
                value, _, _ = propose_genotype(raw, locus["kind"])
                value, problem = adjust_for_sex(value, f["sex"], locus["inheritance"])
                if value in (None, PENDING, UNTYPED) or (problem and problem["level"] == "error"):
                    if value is None or problem:
                        unread.append(f"{symbol} '{raw}'")
                    continue
                genotypes[symbol] = value
        f["genotypes"] = genotypes
        sex_word = "female" if f["sex"] == "F" else "male"
        what = ("an untagged wild-type " + sex_word + " (one per breeding cage)") if f["wild_type"] else \
            f"a live {sex_word} founder"
        shown = ", ".join(f"{s} {v}" for s, v in genotypes.items()) or "no genotypes"
        message = (f"{uid} is a parent but isn't listed as a mouse. It will be created as {what} with {shown}"
                   + (f" (read from '{f['genotype_text']}')" if f["genotype_text"] and not f["wild_type"] else "")
                   + ". Skip it to import without this animal: its offspring are then unlinked and its "
                     "breeding pairs kept as history.")
        issues = [{"code": "founder_created", "level": "confirm", "message": message}]
        if unread:
            issues.append({"code": "founder_genotype_unread", "level": "confirm",
                           "message": f"Couldn't read {', '.join(unread)} from the sheet's text; left untyped "
                                      "(the text is kept in its notes)."})
        item = {"key": key, "uid": uid, "sex": f["sex"], "projects": sorted(p for p in f["projects"] if p),
                "genotype_text": f["genotype_text"], "genotypes": genotypes, "wild_type": f["wild_type"],
                "issues": issues, "decision": decision}
        _mark_accepted(item)
        item["level"] = level_of(item)
        founder_rows.append(item)
    founder_by_uid = {f["uid"]: f for f in founder_rows}

    def genotypes_of(uid: str | None) -> dict:
        if uid in mouse_by_uid:
            return mouse_by_uid[uid]["genotypes"]
        if uid in founder_by_uid:
            return founder_by_uid[uid]["genotypes"]
        return {}

    # ── per-mouse checks ───────────────────────────────────────────────────
    occupancy: Counter = Counter({c: n for c, n in ctx.existing_occupants.items() if n})
    for m in mice:
        if m["status"] in ("alive", "moved") and not m["skip"] and m["cage"] and m["uid"] not in breeders:
            occupancy[m["cage"]] += 1
    breeder_cage = {}               # where each breeder lives after import (a rotated male: his last cage)
    for p in sorted(active_pairs_list, key=lambda p: (p["setup_date"] is None, p["setup_date"] or "")):
        if p["cage"]:
            breeder_cage.setdefault(p["dam"], p["cage"])
            breeder_cage[p["sire"]] = p["cage"]
    for u, c in breeder_cage.items():
        occupancy[c] += 1
    for p in active_pairs_list:
        if p["cage"] and occupancy[p["cage"]] > ctx.max_adults_per_cage:
            p["issues"].append({"code": "cage_over_capacity", "level": "error",
                                "message": f"Breeding cage {p['cage']} would hold {occupancy[p['cage']]} adults "
                                           f"(lab limit {ctx.max_adults_per_cage})."})
            _mark_accepted(p)
            p["level"] = level_of(p)

    for m in mice:
        r, issues = m["record"], m["issues"]
        uid = m["uid"]
        if len(uid) > MAX_UID:
            issues.append({"code": "id_too_long", "level": "error",
                           "message": f"ID is {len(uid)} characters; the colony allows {MAX_UID}. Shorten it."})
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.\-]*", uid) or (len(uid) == 1 and uid.isalpha()):
            issues.append({"code": "unusual_id", "level": "confirm",
                           "message": f"'{uid}' doesn't look like the other ear tags. Check the ID before importing."})
        if uid in ctx.existing_mice:
            issues.append({"code": "already_in_colony", "level": "error",
                           "message": f"Mouse {uid} is already in this lab. Skip this row or change its ID."})
        if m["sex"] not in ("M", "F", "U"):
            issues.append({"code": "no_sex", "level": "error", "field": "sex",
                           "message": "Sex is missing or unreadable. Choose M or F."})
        dob, dob_note = _parse_date(r.get("dob", ""))
        if dob_note:
            issues.append({"code": "unclear_dob", "level": "confirm" if dob else "error", "field": "dob",
                           "message": f"Birth date {dob_note}."})
        elif dob is None:
            issues.append({"code": "no_dob", "level": "confirm", "field": "dob",
                           "message": "No birth date. Ages and wean alerts won't work for this mouse."})
        elif dob > ctx.today:
            issues.append({"code": "future_dob", "level": "error", "field": "dob",
                           "message": f"Birth date {dob} is in the future."})

        status = m["status"]
        exit_date = None
        if status is None:
            issues.append({"code": "status_unclear", "level": "confirm",
                           "message": f"Status '{m['status_raw']}' needs a meaning (see value checks)."})
        elif status not in ("alive", "moved"):
            exit_date, _ = _parse_date(r.get("event_date", ""))
            if exit_date is None:
                issues.append({"code": "exit_needs_date", "level": "error", "field": "event_date",
                               "message": f"Marked {status} but there's no date. Add the event date."})
            elif dob and exit_date < dob:
                issues.append({"code": "exit_before_birth", "level": "error", "field": "event_date",
                               "message": f"Event date {exit_date} is before birth {dob}."})
            elif exit_date > ctx.today:
                issues.append({"code": "exit_in_future", "level": "error", "field": "event_date",
                               "message": f"Event date {exit_date} is in the future."})
        elif status == "moved" and m["status_raw"].strip().lower().startswith("transfer") \
                and not MOVE_WORDS.search(r.get("notes", "") or ""):
            issues.append({"code": "transfer_check", "level": "confirm", "field": "status",
                           "message": f"'{m['status_raw']}' is read as a move between cages, but this row's notes "
                                      "don't mention a move. Confirm it's still alive, or edit the status."})
        m["exit_date"] = exit_date.isoformat() if exit_date else None
        if "lost" in m["status_raw"].lower() and "tag" in m["status_raw"].lower():
            issues.append({"code": "lost_tag", "level": "confirm",
                           "message": "Ear tag lost: identity may be uncertain. Re-tag and confirm."})

        if len(m["cage"]) > MAX_BARCODE:
            issues.append({"code": "cage_name_too_long", "level": "error", "field": "cage",
                           "message": f"Cage name is {len(m['cage'])} characters; the colony allows {MAX_BARCODE}."})
        if status in ("alive", "moved") and not m["skip"]:
            home = breeder_cage.get(uid, m["cage"])
            if not home:
                issues.append({"code": "no_cage", "level": "confirm", "field": "cage",
                               "message": "Alive but no cage recorded. It will be imported without a cage."})
            elif occupancy[home] > ctx.max_adults_per_cage:
                issues.append({"code": "cage_over_capacity", "level": "error", "field": "cage",
                               "message": f"Cage {home} would hold {occupancy[home]} adults"
                                          + (f" ({ctx.existing_occupants[home]} already there)"
                                             if ctx.existing_occupants.get(home) else "")
                                          + f" (lab limit {ctx.max_adults_per_cage}). Fix a cage or a status."})
            elif ctx.existing_cages.get(home) == "closed":
                issues.append({"code": "cage_closed", "level": "error", "field": "cage",
                               "message": f"Cage {home} is closed in this lab. Choose another cage."})
        if r.get("cage_inferred"):
            issues.append({"code": "cage_filled_down", "level": "confirm", "field": "cage",
                           "message": f"Cage cell was blank (merged cell); using '{m['cage']}' from the row above."})
        if not r.get("project"):
            issues.append({"code": "no_project", "level": "confirm", "field": "project",
                           "message": "No project. Pick one, or confirm to leave it unassigned."})

        for role, label, want in (("mom", "mother", "F"), ("dad", "father", "M")):
            puid = m["parents"][role]
            if not puid:
                continue
            if puid == uid:
                issues.append({"code": "own_parent", "level": "error", "field": role,
                               "message": f"Listed as its own {label}."})
                continue
            psex = sex_of.get(puid) or (founders.get(puid) or {}).get("sex")
            if puid in sex_of and psex not in (want, "U", None):
                issues.append({"code": "parent_wrong_sex", "level": "error", "field": role,
                               "message": f"Recorded {label} {puid} is {'male' if psex == 'M' else 'female'}."})
            if puid in skipped_mice or puid in skipped_founders:
                issues.append({"code": "parent_skipped", "level": "confirm", "field": role,
                               "message": f"{label.capitalize()} {puid} is being skipped, so this mouse will be "
                                          "imported without that link."})
                r.setdefault("_placeholder_notes", []).append(f"{label.capitalize()} recorded as '{puid}' (not imported)")
            pdob = dob_of.get(puid)
            if pdob and dob and pdob >= dob:
                issues.append({"code": "parent_younger", "level": "error", "field": role,
                               "message": f"{label.capitalize()} {puid} was born {pdob}, not before this mouse."})

        # Mendelian check against parents with known genotypes (listed mice, founders, untagged WT).
        mom, dad = m["parents"]["mom"], m["parents"]["dad"]
        for symbol, value in m["genotypes"].items():
            if value in (None, PENDING, UNTYPED) or m["sex"] not in ("M", "F"):
                continue
            locus = locus_by_symbol[symbol]
            pg = {}
            for role, puid, prole, psex in (("sire", dad, "dad", "M"), ("dam", mom, "mom", "F")):
                pv = genotypes_of(puid).get(symbol) if puid else None
                if pv is None and not puid and m["wt_parent"][prole]:
                    pv = wild_type(locus["kind"], locus["inheritance"], psex)
                pg[role] = pv if pv not in (None, PENDING, UNTYPED) else None
            if not (pg["sire"] or pg["dam"]):
                continue
            try:
                verdict = genetics.check_parentage(core_loci[symbol], value, m["sex"], pg["sire"], pg["dam"])
            except genetics.GenotypeError:
                verdict = None
            if verdict is False:
                issues.append({"code": "genotype_exclusion", "level": "confirm",
                               "message": f"{symbol} {value} can't come from its recorded parents "
                                          f"({dad or ('WT' if m['wt_parent']['dad'] else '?')} {pg['sire'] or '?'} x "
                                          f"{mom or ('WT' if m['wt_parent']['mom'] else '?')} {pg['dam'] or '?'}). "
                                          "Check for a swapped sample or tag. Confirm to import it anyway; "
                                          "the colony will keep it flagged."})
        _mark_accepted(m)
        m["level"] = level_of(m)

    # ── categories, plan, summary ───────────────────────────────────────────
    def project_of(m):
        return m["record"].get("project") or "Unassigned"

    importing = [m for m in mice if not m["skip"]]
    by_project = defaultdict(lambda: {"alive": 0, "exited": 0})
    by_genotype = Counter()
    for m in importing:
        alive = m["status"] in ("alive", "moved")
        by_project[project_of(m)]["alive" if alive else "exited"] += 1
        if alive:
            label = " · ".join(f"{s} {('pending' if v == PENDING else v)}" for s, v in m["genotypes"].items()
                               if v not in (None, UNTYPED)) or "not genotyped"
            by_genotype[label] += 1
    cages_alive = {m["cage"] for m in importing
                   if m["cage"] and m["status"] in ("alive", "moved") and m["uid"] not in breeders}
    cages_all = {m["cage"] for m in importing if m["cage"]}
    mating_cages = {p["cage"] for p in active_pairs_list if p["cage"]}
    new_cages = sorted((cages_all | mating_cages) - set(ctx.existing_cages))
    to_close = sorted(c for c in cages_all - cages_alive - mating_cages if c in new_cages)

    # Cage dates: a holding cage opens when its oldest mouse was weaned; a cage closes when its last
    # mouse left (exit, or a breeder moving to its pairing cage).
    cage_dates = {}
    for c in new_cages:
        opens = [date.fromisoformat(m["dob"]) + timedelta(days=ctx.wean_age_days)
                 for m in importing if m["cage"] == c and m["dob"]]
        opens += [date.fromisoformat(p["setup_date"]) for p in active_pairs_list if p["cage"] == c and p["setup_date"]]
        closes = None
        if c in to_close:
            ends = [date.fromisoformat(m["exit_date"]) for m in importing if m["cage"] == c and m["exit_date"]]
            ends += [date.fromisoformat(p["setup_date"]) for p in active_pairs_list if p["setup_date"]
                     for u in (p["dam"], p["sire"]) if mouse_by_uid.get(u, {}).get("cage") == c]
            closes = min(max(ends), ctx.today) if ends else None
        opened = min(min(opens), ctx.today) if opens else None
        if opened and closes and opened > closes:
            opened = closes
        cage_dates[c] = {"opened_on": opened.isoformat() if opened else None,
                         "closed_on": closes.isoformat() if closes else None}

    mappings = sorted(plan.mappings.values(), key=lambda e: (e["field"], -e["count"]))
    counts = Counter(m["level"] for m in mice)
    pair_counts = Counter(p["level"] for p in pairs)
    founder_counts = Counter(f["level"] for f in founder_rows)
    blocking = (counts["error"] + counts["confirm"] + pair_counts["error"] + pair_counts["confirm"]
                + founder_counts["confirm"] + founder_counts["error"]
                + sum(1 for e in mappings if e["level"] == "confirm") + sum(1 for l in loci if l["level"] == "confirm"))
    issue_codes = Counter(i["code"] for group in (mice, pairs, founder_rows) for item in group
                          if item["level"] not in ("skipped",) for i in item["issues"]
                          if i["level"] == "confirm" and not i["accepted"])
    importing_founders = [f for f in founder_rows if f["level"] != "skipped"]
    return {
        "sheets": [{"name": s["name"], "kind": s["kind"], "rows": len(s["rows"]),
                    "role": "primary" if s is primary else ("comparison" if s in others else
                                                            ("pairs" if s["kind"] == "pairs" else "ignored"))}
                   for s in sheets],
        "primary_sheet": primary["name"],
        "loci": loci,
        "mappings": mappings,
        "mice": [{k: v for k, v in m.items() if k != "decision"} | {"project": project_of(m),
                 "breeding_cage": breeder_cage.get(m["uid"])} for m in mice],
        "founders": [{k: v for k, v in f.items() if k != "decision"} | {"skip": f["level"] == "skipped"}
                     for f in founder_rows],
        "pairs": [{k: v for k, v in p.items() if k != "decision"} for p in pairs],
        "projects": projects,
        "categories": {"by_project": dict(by_project), "by_genotype": dict(by_genotype.most_common())},
        "open_issue_codes": dict(issue_codes),
        "plan": {
            "mice": len(importing), "founders": len(importing_founders),
            "alive": sum(1 for m in importing if m["status"] in ("alive", "moved")),
            "exits": sum(1 for m in importing if m["status"] not in ("alive", "moved")),
            "genotypes": sum(1 for m in importing for v in m["genotypes"].values() if v not in (None, PENDING, UNTYPED))
            + sum(len(f["genotypes"]) for f in importing_founders),
            "pending_genotypes": sum(1 for m in importing for v in m["genotypes"].values() if v == PENDING),
            "matings": len({(p["cage"], p["sire"]) for p in active_pairs_list}),
            "litters": sum(1 for p in active_pairs_list if p["litter_plan"]),
            "new_cages": new_cages, "cages_to_close": to_close, "cage_dates": cage_dates,
        },
        "summary": {"mice": dict(counts), "pairs": dict(pair_counts), "founders": dict(founder_counts),
                    "value_checks": sum(1 for e in mappings if e["level"] == "confirm")
                    + sum(1 for l in loci if l["level"] == "confirm"),
                    "blocking": blocking, "ready": blocking == 0},
    }
