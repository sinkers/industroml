"""0.3 proposal: positions are relative to the parent container (decided 28 Dec 2026), not in the site frame.

The same two prefabricated pods (made up) are written both ways in docs/proposals/frames/, to show what the choice
costs. Both validate, both
resolve to the same boxes on site, and the tests count what each costs to edit.
"""
from __future__ import annotations

import copy
import json
import math
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import validate_industroML as v  # noqa: E402

jsonschema = pytest.importorskip("jsonschema")
SCHEMA = json.load(open(os.path.join(ROOT, "industroml.schema.json")))
FRAMES = os.path.join(ROOT, "docs", "proposals", "frames")


def load(name):
    return v.load_model(os.path.join(FRAMES, name))


def _rot(p, deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [p[0] * c - p[1] * s, p[0] * s + p[1] * c, p[2]]


def site_placement(model, item):
    """An asset's or container's (pos_mm, rot_deg) in the site frame: walk up the container tree composing
    placements; a container without one is the identity. meta.placement_frame "site" marks the comparison file,
    whose positions are already in the site frame."""
    pl = item.get("placement") or {"pos_mm": [0, 0, 0]}
    pos, rot = list(pl["pos_mm"]), pl.get("rot_deg", 0)
    if model["meta"].get("placement_frame", "parent") == "site":
        return pos, rot
    conts = {c["id"]: c for c in model["containers"]}
    parent = conts.get(item.get("container") or item.get("parent"))
    while parent is not None:
        ppl = parent.get("placement") or {"pos_mm": [0, 0, 0]}
        q = _rot(pos, ppl.get("rot_deg", 0))
        pos = [ppl["pos_mm"][i] + q[i] for i in range(3)]
        rot += ppl.get("rot_deg", 0)
        parent = conts.get(parent.get("parent"))
    return pos, rot % 360


def site_box(model, item):
    pos, rot = site_placement(model, item)
    e = item["envelope_mm"]
    pts = [_rot([x, y, z], rot) for x in (0, e["w"]) for y in (0, e["d"]) for z in (0, e["h"])]
    return tuple(round(pos[i] + f(p[i] for p in pts), 6) for f in (min, max) for i in range(3))


@pytest.mark.parametrize("name", ["pods-site-frame.yaml", "pods-relative.yaml"])
def test_both_validate(name):
    m = load(name)
    errs = [e.message for e in jsonschema.Draft202012Validator(SCHEMA).iter_errors(m)]
    assert errs + v.ref_validate(m, v.load_kind_domains()) == []


def test_both_put_every_asset_in_the_same_place():
    a, b = load("pods-site-frame.yaml"), load("pods-relative.yaml")
    boxes_a = {x["id"]: site_box(a, x) for x in a["assets"]}
    boxes_b = {x["id"]: site_box(b, x) for x in b["assets"]}
    assert boxes_a == boxes_b
    # the turned pod: its first rack sits inside the pod's own box
    pod = next(c for c in b["containers"] if c["id"] == "POD-B")
    px0, py0, _, px1, py1, _ = site_box(b, pod)
    rx0, ry0, _, rx1, ry1, _ = boxes_b["POD-B-RACK-1"]
    assert px0 <= rx0 < rx1 <= px1 and py0 <= ry0 < ry1 <= py1


def _edits(before, after):
    """How many assets' own placement changed."""
    pa = {x["id"]: x["placement"] for x in before["assets"]}
    return sum(pa[x["id"]] != x["placement"] for x in after["assets"])


def test_moving_a_pod_costs_one_edit_relative_and_one_per_asset_in_the_site_frame():
    rel = load("pods-relative.yaml")
    moved = copy.deepcopy(rel)
    next(c for c in moved["containers"] if c["id"] == "POD-B")["placement"]["pos_mm"][0] += 3000
    assert _edits(rel, moved) == 0      # only the pod's own line changed

    site = load("pods-site-frame.yaml")
    moved_site = copy.deepcopy(site)
    for x in moved_site["assets"]:
        if x["container"] == "POD-B":
            x["placement"]["pos_mm"][0] += 3000
    assert _edits(site, moved_site) == 3   # every asset in the pod
    # and both moves land in the same place
    assert {x["id"]: site_box(moved, x) for x in moved["assets"]} == \
           {x["id"]: site_box(moved_site, x) for x in moved_site["assets"]}


def test_the_pod_contents_are_identical_text_only_when_relative():
    rel = load("pods-relative.yaml")
    site = load("pods-site-frame.yaml")
    inner = lambda m, pod: [(x["kind"], x["placement"]) for x in m["assets"] if x["container"] == pod]
    assert inner(rel, "POD-A") == inner(rel, "POD-B")       # one pod definition, used twice
    assert inner(site, "POD-A") != inner(site, "POD-B")
