"""IndustroML 0.3 proposal: every field is optional, so existing files validate unchanged, and the 0.3 example passes.

  python3 -m pytest -q tests/test_v03_proposal.py
"""
from __future__ import annotations

import copy
import glob
import json
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

import validate_industroML as v  # noqa: E402

jsonschema = pytest.importorskip("jsonschema")
SCHEMA = json.load(open(os.path.join(ROOT, "industroml.schema.json")))
KIND_DOMAINS = v.load_kind_domains()
EXAMPLES = sorted(glob.glob(os.path.join(ROOT, "examples", "models", "*.y*ml"))
                  + glob.glob(os.path.join(ROOT, "examples", "models", "*.json")))
EXAMPLE_03 = os.path.join(ROOT, "docs", "proposals", "0.3-example.yaml")


def errors(model):
    out = [e.message for e in jsonschema.Draft202012Validator(SCHEMA).iter_errors(model)]
    return out + v.ref_validate(model, KIND_DOMAINS)


@pytest.mark.parametrize("path", EXAMPLES, ids=os.path.basename)
def test_existing_files_still_pass(path):
    assert errors(v.load_model(path)) == []


def test_the_03_example_passes():
    assert errors(v.load_model(EXAMPLE_03)) == []


def test_the_03_example_uses_every_new_field():
    m = v.load_model(EXAMPLE_03)
    assert any("placement" in a and "envelope_mm" in a for a in m["assets"])
    assert any(c["type"] == "containment" for c in m["containers"])
    assert any("placement" in i and "dir" in i["placement"] for i in m["interfaces"])
    conns = {c["id"]: c for c in m["connections"]}
    assert conns["F-BUS-1"]["design_current"]["source"] == "calculated"
    assert {c.get("state") for c in conns.values()} >= {"closed", "standby"}
    assert {c["length"]["source"] for c in conns.values()} == {"estimate", "measured", "routed"}
    assert {c["type"] for c in conns.values()} >= {"busway", "cable", "pipe"}


@pytest.mark.parametrize("break_it, expect", [
    (lambda m: m["connections"][0].update(state="open"), "is not one of"),
    (lambda m: m["connections"][0]["length"].update(source="guess"), "is not one of"),
    (lambda m: m["connections"][0]["design_current"].pop("source"), "'source' is a required property"),
    (lambda m: m["assets"][0]["placement"].pop("pos_mm"), "'pos_mm' is a required property"),
    (lambda m: m["assets"][0]["envelope_mm"].update(w=0), "less than or equal to the minimum"),
    (lambda m: m["connections"][3].update(state="closed"), "state is for busbar, busway, cable, line"),
    (lambda m: m["connections"][1].update(to="CDU-1.sec_supply"), "type busway connects electrical -> mechanical"),
])
def test_03_fields_are_checked(break_it, expect):
    m = copy.deepcopy(v.load_model(EXAMPLE_03))
    break_it(m)
    errs = errors(m)
    assert any(expect in e for e in errs), errs
