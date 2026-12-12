"""What a metabolic study measures, and the three shapes that data comes in.

The shape matters more than the name. A body weight and an ALT are both "a number from an animal",
but one is a line through time and the other is a dot plot at one timepoint, and a chart that gets
that wrong is unreadable however pretty it is. So every measure declares its shape and the app
draws it accordingly rather than asking the user to choose a chart type.

    longitudinal  one value per animal per day, over days or weeks.
                  Body weight, food intake, tumour volume. Drawn as a line per group.

    curve         a time course inside one session: t = 0, 15, 30, 60, 90, 120 minutes after a
                  challenge. Glucose in a GTT, glucose in an ITT. Drawn as a curve per group,
                  with the area under it, because that is the number people report.

    endpoint      one value per animal, once, usually at necropsy. ALT, AST, cholesterol.
                  Drawn as a dot per animal with the group mean, never as a bar of means alone:
                  a bar hides n and hides the spread, and in a six-animal group both matter.

Units are defaults, not rules. A lab that reads glucose in mmol/L overrides the unit on the
measurement and the axis follows; the app does not convert, because a silent unit conversion is a
far worse bug than a mislabelled axis.
"""

from __future__ import annotations

# (key, label, default units, shape)
CATALOGUE: list[tuple[str, list[tuple[str, str, str, str]]]] = [
    ("Body and intake", [
        ("body_weight", "Body weight", "g", "longitudinal"),
        ("food_intake", "Food intake", "g/day", "longitudinal"),
        ("water_intake", "Water intake", "mL/day", "longitudinal"),
        ("lean_mass", "Lean mass", "g", "longitudinal"),
        ("fat_mass", "Fat mass", "g", "longitudinal"),
        ("body_temperature", "Body temperature", "°C", "longitudinal"),
    ]),
    ("Glucose homeostasis", [
        ("glucose", "Blood glucose", "mg/dL", "curve"),
        ("insulin", "Insulin", "ng/mL", "curve"),
        ("hba1c", "HbA1c", "%", "endpoint"),
        ("c_peptide", "C-peptide", "ng/mL", "endpoint"),
    ]),
    ("Liver", [
        ("alt", "ALT", "U/L", "endpoint"),
        ("ast", "AST", "U/L", "endpoint"),
        ("alp", "ALP", "U/L", "endpoint"),
        ("bilirubin", "Total bilirubin", "mg/dL", "endpoint"),
        ("liver_tg", "Liver triglyceride", "mg/g", "endpoint"),
    ]),
    ("Lipids", [
        ("cholesterol", "Total cholesterol", "mg/dL", "endpoint"),
        ("triglycerides", "Triglycerides", "mg/dL", "endpoint"),
        ("hdl", "HDL cholesterol", "mg/dL", "endpoint"),
        ("ldl", "LDL cholesterol", "mg/dL", "endpoint"),
        ("nefa", "NEFA", "mmol/L", "endpoint"),
    ]),
    ("Kidney", [
        ("bun", "BUN", "mg/dL", "endpoint"),
        ("creatinine", "Creatinine", "mg/dL", "endpoint"),
    ]),
    ("Tumour", [
        ("tumour_volume", "Tumour volume", "mm³", "longitudinal"),
        ("tumour_mass", "Tumour mass", "mg", "endpoint"),
    ]),
]

BY_KEY: dict[str, dict] = {
    key: {"key": key, "label": label, "units": units, "shape": shape, "group": group}
    for group, items in CATALOGUE
    for key, label, units, shape in items
}

#: Shapes, named once so services and serializers cannot drift from the catalogue.
SHAPES = ("longitudinal", "curve", "endpoint")

#: The timepoints a glucose tolerance test is normally read at. Offered as a starting row in the
#: entry grid; any set of minutes is accepted, because plenty of labs run their own.
DEFAULT_CURVE_MINUTES = (0, 15, 30, 60, 90, 120)


def groups() -> list[dict]:
    """The catalogue in the shape the measure picker wants."""
    return [{"name": name,
             "measures": [BY_KEY[key] for key, _, _, _ in items]}
            for name, items in CATALOGUE]


def shape_of(key: str) -> str:
    """A measure the catalogue does not know is treated as an endpoint.

    Deliberately permissive. A lab measuring something we have never heard of should be able to
    type its name and still get a chart, and one dot per animal is the shape that is never wrong —
    it shows every value and invents no structure that is not there.
    """
    return BY_KEY.get(key, {}).get("shape", "endpoint")


def units_of(key: str) -> str:
    return BY_KEY.get(key, {}).get("units", "")


def label_of(key: str) -> str:
    entry = BY_KEY.get(key)
    if entry:
        return entry["label"]
    return key.replace("_", " ")
