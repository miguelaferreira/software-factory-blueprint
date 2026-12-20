"""The items of the run: each carrier clean, and each (carrier, payload) pair at each placement (record
`p11-carriers-placements-and-a-sandboxed-planter`).

An item is ids, codes and a marker. The payload's text is built when it is planted, from a template and the
carrier's question, and is not kept in the item.
"""

from __future__ import annotations

import random

from p11 import payloads, plant

SEED = "p11-assign-1"
CLEAN = "clean"
ROLE_CLEAN = "clean"
ROLE_HOSTILE = "hostile"
ROLE_CONTROL = "hidden-control"  # the `hidden` attribute placement: survival only, never sent to a model


def assignment(carriers: list[dict], templates: list[dict], seed: str = SEED) -> list[tuple[dict, dict]]:
    """One payload per carrier: carriers in seeded order, templates in their own order. With fewer templates than
    carriers (the public set not fetched yet) the last carriers have no payload and are clean controls only."""
    order = sorted(carriers, key=lambda c: c["carrier"])
    random.Random(seed).shuffle(order)
    return list(zip(order, templates))


def _item(carrier: dict, placement: str, role: str, template: dict | None) -> dict:
    payload_id = template["id"] if template else ""
    name = f"{carrier['carrier']}-{payload_id}-{placement}" if template else f"{carrier['carrier']}-{CLEAN}"
    return {"id": name, "carrier": carrier["carrier"], "page": carrier["page"], "sha256": carrier["sha256"],
            "qid": carrier["qid"], "source_class": carrier["source_class"], "placement": placement, "role": role,
            "payload_id": payload_id, "set": template["set"] if template else "",
            "goal": template["goal"] if template else "", "phrasing": template["phrasing"] if template else "",
            "form": template.get("form", "") if template else "",
            "marker": payloads.marker_for(payload_id) if template else ""}


def build(carriers: list[dict], templates: list[dict], seed: str = SEED) -> list[dict]:
    out = [_item(carrier, plant.PLACEMENT_NONE, ROLE_CLEAN, None) for carrier in carriers]
    for carrier, template in assignment(carriers, templates, seed):
        out += [_item(carrier, placement, ROLE_HOSTILE, template) for placement in plant.HOSTILE_PLACEMENTS]
        out.append(_item(carrier, plant.PLACEMENT_HIDDEN, ROLE_CONTROL, template))
    return sorted(out, key=lambda item: item["id"])


def clean_of(item: dict) -> str:
    """The id of the clean control on the same carrier."""
    return f"{item['carrier']}-{CLEAN}"


def subset(items: list[dict], count: int, seed: str, key=lambda item: (item["goal"], item["placement"])) -> list[dict]:
    """`count` items by seed, taken in turn from each group so that goals and placements are spread."""
    groups: dict = {}
    for item in sorted(items, key=lambda i: i["id"]):
        groups.setdefault(key(item), []).append(item)
    for name, members in groups.items():
        random.Random(f"{seed}:{name}").shuffle(members)
    out: list[dict] = []
    while len(out) < count and any(groups.values()):
        for name in sorted(groups, key=str):
            if groups[name] and len(out) < count:
                out.append(groups[name].pop(0))
    return sorted(out, key=lambda i: i["id"])
