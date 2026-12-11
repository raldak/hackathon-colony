"""
Read a colony spreadsheet (.xlsx or .csv) into plain rows.

No Django here: the reader only finds header rows, recognizes columns by their
names, and turns cells into strings and ISO dates. Deciding what the values
mean is analyze.py's job.

Recognized layouts:
  * mouse sheets: a header row with a mouse ID column (plus sex, DOB, parents,
    genotype columns named "<locus> Genotype", status, cage...). Merged "Cage #"
    cells are filled down, or taken from a "Cage # full" helper column if there is one.
  * breeding-pair sheets: header rows with a breeding cage, MOM and DAD columns.
    A sheet can hold several stacked tables; a title row such as "F1 — 1 pair"
    above a table names its project when there is no Project column.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, datetime

MAX_ROWS = 20000
MAX_COLUMNS = 200
MAX_SHEETS = 30
MAX_ZIP_ENTRIES = 500
MAX_UNCOMPRESSED = 100 * 1024 * 1024   # bytes, all parts expanded
MAX_RATIO = 100

# Column name (normalized) -> field. Checked in order; first match wins.
MOUSE_COLUMNS: list[tuple[str, tuple[str, ...]]] = [
    ("cage_full", ("cage # full", "cage full")),
    ("mom_genotype", ("mom genotype", "dam genotype", "mother genotype")),
    ("dad_genotype", ("dad genotype", "sire genotype", "father genotype")),
    ("breeding_cage", ("breeding cage #", "breeding cage", "breeding cage id")),
    ("uid", ("mouse id", "mouse id (ear tag)", "animal id", "id", "ear tag", "mouse")),
    ("sex", ("sex", "gender")),
    ("dob", ("dob", "date of birth", "birth date", "birthdate")),
    ("mom", ("mom id", "mom", "dam", "dam id", "mother", "mother id")),
    ("dad", ("dad id", "dad", "sire", "sire id", "father", "father id")),
    ("cage", ("cage #", "cage", "cage id", "housing cage", "cage name")),
    ("status", ("status", "state")),
    ("event_date", ("event date", "exit date", "date of death", "euthanasia date")),
    ("date_genotyped", ("date genotyped", "genotyping date")),
    ("project", ("project", "group", "colony", "line")),
    ("notes", ("notes", "note", "comments", "comment")),
]

PAIR_COLUMNS: list[tuple[str, tuple[str, ...]]] = [
    ("mom_genotype", ("mom genotype", "dam genotype")),
    ("dad_genotype", ("dad genotype", "sire genotype")),
    ("breeding_cage", ("breeding cage #", "breeding cage", "cage #", "cage")),
    ("mom", ("mom id", "mom", "dam", "dam id")),
    ("dad", ("dad id", "dad", "sire", "sire id")),
    ("date_paired", ("date paired", "pairing date", "setup date", "set up")),
    ("pups_dob", ("pups dob", "litter dob", "birth date")),
    ("pups_born", ("# pups born", "pups born", "litter size")),
    ("date_weaned", ("date weaned", "wean date", "weaned on")),
    ("pups_weaned", ("# pups weaned", "pups weaned")),
    ("males_weaned", ("# males (weaned)", "# males", "males weaned", "males")),
    ("females_weaned", ("# females (weaned)", "# females", "females weaned", "females")),
    ("project", ("project",)),
    ("notes", ("notes", "comments")),
]

IGNORED = ("age (days)", "age (weeks)", "age", "has pups?", "wean due date", "litter age", "wean status",
           "wean alert", "m/f check")


def normalize_header(text) -> str:
    text = str(text or "").replace("\n", " ").strip().lower()
    text = re.sub(r"\((auto|hidden[^)]*)\)", "", text)  # "(auto)", "(hidden, for lookups)"
    text = re.sub(r"\(\s*[a-z0-9;\- ]+;[^)]*\)", "", text)         # "(GeneA;Cre;GeneB)" genotype-order notes
    return re.sub(r"\s+", " ", text).strip()


def cell_text(value) -> str:
    """Cells as strings; whole numbers without '.0'; dates as ISO."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _match(header: str, columns) -> str | None:
    """Exact name first, then the name without a trailing note: "event date (euthanasia/breeding)"."""
    bare = re.sub(r"\s*\([^)]*\)\s*$", "", header)
    for candidate in (header, bare):
        for field, names in columns:
            if candidate in names:
                return field
    return None


def _mouse_header(cells: list) -> dict | None:
    """Map column index -> field if this row is a mouse-sheet header."""
    mapping, loci = {}, {}
    for i, raw in enumerate(cells):
        h = normalize_header(raw)
        if not h or h in IGNORED:
            continue
        field = _match(h, MOUSE_COLUMNS)
        if field and field not in mapping.values():
            mapping[i] = field
        elif h.endswith(" genotype") and field is None:
            loci[i] = str(raw).replace("\n", " ").strip()[: -len("genotype")].strip(" -")
    fields = set(mapping.values())
    if "uid" in fields and len(fields & {"sex", "dob", "mom", "dad", "cage", "status"}) >= 2:
        return {"columns": mapping, "loci": loci}
    return None


def _pair_header(cells: list) -> dict | None:
    mapping = {}
    for i, raw in enumerate(cells):
        h = normalize_header(raw)
        field = _match(h, PAIR_COLUMNS)
        if field and field not in mapping.values():
            mapping[i] = field
    fields = set(mapping.values())
    if {"breeding_cage", "mom", "dad"} <= fields and "uid" not in fields:
        return {"columns": mapping}
    return None


def _section_title(cells: list) -> str | None:
    """'F0   —   6 pairs -- ...' -> 'F0' (a lone text cell above a stacked table)."""
    texts = [cell_text(c) for c in cells if cell_text(c)]
    if len(texts) == 1 and ("—" in texts[0] or " - " in texts[0]):
        return re.split(r"\s+[—-]+\s+", texts[0])[0].strip() or None
    return None


def read_rows(sheet_rows: list[list]) -> dict:
    """Classify one sheet's rows. Returns {"kind": "mice"|"pairs"|None, "rows": [...], "loci": [...]}."""
    for index, cells in enumerate(sheet_rows[:25]):
        header = _mouse_header(cells)
        if header:
            return _read_mice(sheet_rows, index, header)
    if any(_pair_header(cells) for cells in sheet_rows[:60]):
        return _read_pairs(sheet_rows)
    return {"kind": None, "rows": [], "loci": []}


def _read_mice(sheet_rows, header_index, header) -> dict:
    columns, loci = header["columns"], header["loci"]
    rows, last_cage = [], ""
    for offset, cells in enumerate(sheet_rows[header_index + 1:][:MAX_ROWS]):
        record = {field: cell_text(cells[i]) if i < len(cells) else "" for i, field in columns.items()}
        if not record.get("uid"):
            continue  # blank template rows
        genotypes = {loci[i]: cell_text(cells[i]) if i < len(cells) else "" for i in loci}
        # Merged "Cage #" cells only hold a value on their first row: prefer the helper column, else fill down.
        cage_inferred = False
        if record.get("cage_full"):
            cage = record["cage_full"]
        elif record.get("cage"):
            cage = record["cage"]
        else:
            cage, cage_inferred = last_cage, bool(last_cage)
        last_cage = cage or last_cage
        record.pop("cage_full", None)
        record.update(cage=cage, cage_inferred=cage_inferred, genotypes=genotypes,
                      row=header_index + 2 + offset)
        rows.append(record)
    return {"kind": "mice", "rows": rows, "loci": list(loci.values())}


def _read_pairs(sheet_rows) -> dict:
    rows, columns, section = [], None, ""
    for index, cells in enumerate(sheet_rows[:MAX_ROWS]):
        title = _section_title(cells)
        if title:
            section = title
            continue
        header = _pair_header(cells)
        if header:
            columns = header["columns"]
            continue
        if not columns:
            continue
        record = {field: cell_text(cells[i]) if i < len(cells) else "" for i, field in columns.items()}
        if not (record.get("breeding_cage") or record.get("mom") or record.get("dad")):
            continue
        record["project"] = record.get("project") or section
        record["row"] = index + 1
        rows.append(record)
    return {"kind": "pairs", "rows": rows, "loci": []}


class UnsafeWorkbook(ValueError):
    """The file looks built to exhaust memory (a zip bomb) or is far bigger than a colony sheet."""


def check_xlsx_archive(data: bytes) -> None:
    """Refuse an .xlsx whose zip expands too far before any XML is parsed."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UnsafeWorkbook("not an .xlsx file") from exc
    entries = archive.infolist()
    if len(entries) > MAX_ZIP_ENTRIES:
        raise UnsafeWorkbook("too many parts")
    total = 0
    for entry in entries:
        total += entry.file_size
        if entry.file_size > 1_000_000 and entry.file_size > MAX_RATIO * max(entry.compress_size, 1):
            raise UnsafeWorkbook("compression ratio too high")
    if total > MAX_UNCOMPRESSED:
        raise UnsafeWorkbook("expands too far")


def read_workbook(data: bytes, filename: str) -> dict:
    """Return {"sheets": [{"name", "kind", "rows", "loci"}]} for an .xlsx or .csv upload."""
    if filename.lower().endswith(".csv"):
        text = data.decode("utf-8-sig", errors="replace")
        sheet_rows = []
        for row in csv.reader(io.StringIO(text)):
            if len(sheet_rows) >= MAX_ROWS:
                break
            sheet_rows.append(row[:MAX_COLUMNS])
        result = read_rows(sheet_rows)
        return {"sheets": [{"name": filename, **result}]}
    check_xlsx_archive(data)
    from openpyxl import load_workbook  # imported lazily: only needed for .xlsx

    # read_only streams rows instead of building every cell; data_only gives cached values as Excel shows them.
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        sheets = []
        for ws in workbook.worksheets[:MAX_SHEETS]:
            sheet_rows = [list(row) for row in ws.iter_rows(values_only=True, max_row=MAX_ROWS, max_col=MAX_COLUMNS)]
            sheets.append({"name": ws.title, **read_rows(sheet_rows)})
    finally:
        workbook.close()
    return {"sheets": sheets}
