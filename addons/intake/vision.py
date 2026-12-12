"""Read a photograph: a cage card, or a genotyping gel.

Two rules shape this module.

*Reading is not deciding.* The model is asked for what it can see and told, in the schema itself,
to say when it cannot see something rather than fill it in. Every field comes back with the text
it was read from, so the person checking it can compare the proposal with the photograph.

*A gel is not a genotype.* Lane order, ladder position and which band means what are decided by
whoever ran the gel. The model reports the bands it sees per lane; turning that into a call is
the person's job, on a screen that shows what was read next to the lane they labelled.

Nothing here writes to the colony, and the image is not stored.
"""

from __future__ import annotations

import base64
import json
import logging

from django.conf import settings

from addons.assistant_core import bedrock
from addons.assistant_core.loop import is_throttle, model_chain

log = logging.getLogger("colony.assistant")

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MEDIA_TYPES = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"GIF87a": "image/gif",
    b"GIF89a": "image/gif",
    b"RIFF": "image/webp",
}
SUBMIT = "report_what_you_see"


class VisionError(Exception):
    """Something the person who uploaded the photograph needs to read."""


def media_type(data: bytes) -> str:
    """The format from the file's own first bytes, not from whatever the browser claimed."""
    for signature, kind in MEDIA_TYPES.items():
        if data.startswith(signature):
            return kind
    raise VisionError("That is not an image this can read. A photo from a phone (JPEG or PNG) works.")


CARD_SYSTEM = """\
You read photographs of cage cards from an animal facility and report what is printed or written
on them. You are transcribing, not interpreting.

Rules:
* Report only what you can actually see. If a field is not on the card, or you cannot read it,
  leave it empty and say so in `unreadable`. Never complete an ID, a date or a number from what
  would be usual.
* Give the text you read it from in `read_from`, so a person can compare your reading with the
  card.
* Cards are handwritten as often as printed, get wet, and get written over. Low confidence is a
  useful answer; a confident wrong ID is not.
* Dates on cards are written many ways. Give what is written in `read_from` and your reading as
  YYYY-MM-DD only when the order is unambiguous; otherwise leave the date empty and say why.
"""

CARD_SCHEMA = {
    "type": "object",
    "properties": {
        "cage_barcode": {"type": "string", "description": "The cage number or barcode, exactly as "
                                                          "written. Empty if you cannot read it."},
        "protocol": {"type": "string", "description": "Protocol or IACUC number, as written."},
        "principal_investigator": {"type": "string"},
        "line": {"type": "string", "description": "Strain or line named on the card, as written."},
        "kind": {"type": "string", "description": "What the card says the cage is for, if anything: "
                                                  "holding, breeding, weaning, experimental, quarantine."},
        "date_of_birth": {"type": "string", "description": "YYYY-MM-DD, or empty."},
        "animals": {
            "type": "array",
            "description": "One entry per animal listed on the card.",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Ear tag or animal ID, as written."},
                    "sex": {"type": "string", "enum": ["M", "F", "U"]},
                    "date_of_birth": {"type": "string"},
                    "genotype": {"type": "string", "description": "As written on the card."},
                    "notes": {"type": "string"},
                    "read_from": {"type": "string", "description": "The line of the card this came from."},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                },
                "required": ["id", "sex", "read_from", "confidence"],
            },
        },
        "other_text": {"type": "string", "description": "Anything else written on the card."},
        "unreadable": {
            "type": "array",
            "description": "Parts of the card you could not read, and why.",
            "items": {"type": "string"},
        },
    },
    "required": ["cage_barcode", "animals", "unreadable"],
}

GEL_SYSTEM = """\
You read photographs of agarose gels from genotyping PCRs and report the bands you can see.

You do not call genotypes. Band size, which band means which allele, and the order of the samples
are decided by the person who ran the gel; you report what is on the image so they can check their
own reading against it.

Rules:
* Number lanes left to right starting at 1. Say which lanes look like a ladder or a control, and
  say so in `role` rather than guessing a sample for them.
* For each lane report the bands you can see, top to bottom, with an approximate size only if a
  ladder is visible and legible; otherwise describe the position instead and leave `size_bp` empty.
* A faint or smeared lane is an honest answer. Use `confidence` and say what is wrong with it in
  `problem`. An empty lane is a real result: report it as no bands.
* If any sample labels are written on the gel or the image, transcribe them into `label`.
"""

GEL_SCHEMA = {
    "type": "object",
    "properties": {
        "lanes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "lane": {"type": "integer", "description": "Position left to right, from 1."},
                    "label": {"type": "string", "description": "Any label written for this lane."},
                    "role": {"type": "string", "enum": ["sample", "ladder", "positive_control",
                                                        "negative_control", "empty", "unclear"]},
                    "bands": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "size_bp": {"type": "string", "description": "Approximate size if a "
                                                                             "ladder is legible, else empty."},
                                "position": {"type": "string", "description": "Where it sits, e.g. "
                                                                              "'just below the 500 bp marker'."},
                                "intensity": {"type": "string", "enum": ["strong", "moderate", "faint"]},
                            },
                            "required": ["position", "intensity"],
                        },
                    },
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                    "problem": {"type": "string", "description": "What makes this lane hard to read."},
                },
                "required": ["lane", "role", "bands", "confidence"],
            },
        },
        "ladder_lane": {"type": "integer", "description": "0 if no ladder is visible."},
        "overall": {"type": "string", "description": "One or two sentences on the gel's quality."},
        "unreadable": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["lanes", "overall", "unreadable"],
}


def _ask(data: bytes, *, system: str, schema: dict, prompt: str, description: str) -> dict:
    """Read the image, moving to the next model if the one we are on is throttled.

    Someone standing at a rack with a photo of a cage card should not be told to come back later
    because a different team is busy using the same shared account.
    """
    if len(data) > MAX_IMAGE_BYTES:
        raise VisionError("That image is over 5 MB. A photo scaled down to about 2000 pixels "
                          "wide is plenty, and reads just as well.")
    kind = media_type(data)
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": kind,
                                     "data": base64.b64encode(data).decode("ascii")}},
        {"type": "text", "text": prompt},
    ]

    chain = model_chain()
    for position, model in enumerate(chain):
        try:
            response = bedrock.client().messages.create(
                model=model,
                max_tokens=settings.COLONY_ASSISTANT_MAX_TOKENS,
                system=system,
                thinking={"type": "adaptive"},
                output_config={"effort": settings.COLONY_ASSISTANT_EFFORT},
                tools=[{"name": SUBMIT, "description": description, "input_schema": schema}],
                messages=[{"role": "user", "content": content}])
        except Exception as exc:          # auth expired, throttled, network
            log.warning("vision call failed on %s: %s", model, type(exc).__name__)
            if is_throttle(exc) and position + 1 < len(chain):
                log.warning("%s is throttled; falling back to %s", model, chain[position + 1])
                continue
            raise VisionError("the AI service couldn't be reached; try again in a minute "
                              f"({type(exc).__name__})") from None

        if response.stop_reason == "refusal":
            raise VisionError("the model declined to read that image")
        for block in response.content:
            if block.type == "tool_use" and block.name == SUBMIT:
                return block.input if isinstance(block.input, dict) else json.loads(block.input)
        raise VisionError("nothing could be read from that image. A straight-on photo with the "
                          "whole card or gel in frame reads best.")
    raise VisionError("every model is busy right now; try again in a minute")


def read_cage_card(data: bytes) -> dict:
    return _ask(data, system=CARD_SYSTEM, schema=CARD_SCHEMA,
                prompt="Transcribe this cage card. Leave empty anything you cannot read.",
                description="Report what is written on the cage card.")


def read_gel(data: bytes, *, note: str = "") -> dict:
    prompt = "Report the lanes and bands you can see on this gel."
    if note.strip():
        prompt += ("\n\nWhat the person who ran it says about it (use it to label lanes, not to "
                   f"decide what a band means):\n{note.strip()[:2000]}")
    return _ask(data, system=GEL_SYSTEM, schema=GEL_SCHEMA, prompt=prompt,
                description="Report the bands visible in each lane.")
