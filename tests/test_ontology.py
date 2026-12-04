"""Tests for ontology.py and the v0.2 ontology layer: validation, the checker,
the instantiator, pairing and the diagrams.

The fixture is examples/ontologies/gb300_50mw_yard.yaml, the ontology of a
synthetic 50 MW hall. `yard_model` builds the plant it describes (assets only,
no connections): 24 lineups of transformer, generator and power train, 36 dry
coolers in six groups, and so on. Instantiated, it gives the same figures as
the site-placement tool's ontology rule on the same ontology: 172 routed links,
13 relations holding over 364 connections.

  python3 -m pytest -q tests
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

import ontology as O  # noqa: E402
import validate_industroML as v  # noqa: E402

yaml = pytest.importorskip("yaml")
FIXTURE = os.path.join(ROOT, "examples", "ontologies", "gb300_50mw_yard.yaml")
SCHEMA = os.path.join(ROOT, "industroml.schema.json")
LINEUPS = [f"{s}{i}" for s in "NS" for i in range(1, 13)]
GROUPS = [f"{s}{i}" for s in "WE" for i in (1, 2, 3)]


@pytest.fixture()
def onto():
    return O.load(FIXTURE)


def asset(aid, kind, domain, container="YARD", at=None, labels=None, group=None):
    a = {"id": aid, "name": aid, "domain": domain, "kind": kind, "container": container}
    if labels:
        a["labels"] = labels
    if at is not None:
        a["schematic"] = {"at": list(at)}
    if group:
        a["attributes"] = {"group": group}
    return a


def yard_model(positions=True):
    """The plant of the 50 MW example, as an IndustroML v0.2 model with no connections."""
    P = (lambda *xy: xy) if positions else (lambda *xy: None)
    A = []
    for k, L in enumerate(LINEUPS):
        x, s = (k % 12) * 12500, (1 if L[0] == "N" else -1)
        A += [asset(f"TX-{L}", "transformer", "electrical", at=P(x, s * 170000)),
              asset(f"GEN-{L}", "generator", "electrical", at=P(x, s * 180000)),
              asset(f"PT-{L}", "ups", "electrical", at=P(x, s * 160000)),
              asset(f"INLET-{L}", "busbar_section", "electrical", "HALL", at=P(x, s * 147000))]
    for s, y in (("1", 250000), ("2", -250000)):
        A += [asset(f"MVSW-{s}", "switchboard", "electrical", labels=["hv"], at=P(70000, y)),
              asset(f"FUEL-{s}", "tank", "mechanical", at=P(-20000, y))]
    for k, g in enumerate(GROUPS):
        x, y = (-60000 if g[0] == "W" else 220000), (k % 3 - 1) * 40000
        A += [asset(f"HTP-{g}", "pump", "mechanical", labels=["facility-water"], at=P(x, y), group=g),
              asset(f"FW-{g}", "header", "mechanical", "HALL", at=P(x + (10000 if g[0] == "W" else -10000), y))]
        A += [asset(f"DC-{g}-{i}", "dry_cooler", "mechanical", at=P(x + (-5000 if g[0] == "W" else 5000), y + i * 3000), group=g)
              for i in range(1, 7)]
    for side, x in (("W", -90000), ("E", 250000)):
        A += [asset(f"LTP-{side}", "pump", "mechanical", labels=["chilled-water"], at=P(x, 0)),
              asset(f"CHW-{side}", "header", "mechanical", "HALL", at=P(x + (20000 if side == "W" else -20000), 0))]
    A += [asset(f"CH-{i}", "chiller", "mechanical", at=P(-90000 if i <= 2 else 250000, 5000 * i)) for i in range(1, 5)]
    A += [asset("UTILITY-A", "utility_supply", "electrical", "SITE", at=P(70000, 300000)),
          asset("UTILITY-B", "utility_supply", "electrical", "SITE", at=P(70000, -300000)),
          asset("CARRIER-1", "router", "data", "SITE", at=P(-100000, 100000)),
          asset("CARRIER-2", "router", "data", "SITE", at=P(260000, -100000)),
          asset("MMR-1", "ethernet_switch", "data", "HALL", at=P(-30000, 100000)),
          asset("MMR-2", "ethernet_switch", "data", "HALL", at=P(190000, -100000))]
    return {"meta": {"format": "IndustroML", "version": "0.2", "site_name": "Synthetic 50 MW hall"},
            "containers": [{"id": "SITE", "name": "Site", "type": "site"},
                           {"id": "YARD", "name": "Yard", "type": "area", "parent": "SITE"},
                           {"id": "HALL", "name": "Hall", "type": "building", "parent": "SITE"}],
            "assets": A, "interfaces": [], "connections": []}


def row(rows, rid):
    return next(x for x in rows if x["relation"] == rid)


# ---------------------------------------------------------------- the fixture and the schema
def test_fixture_is_a_valid_ontology_document(onto):
    jsonschema = pytest.importorskip("jsonschema")
    s = v.load_json(SCHEMA)
    jsonschema.validate(onto, {"$ref": "#/$defs/ontologyDocument", "$defs": s["$defs"]})
    assert O.validate(onto) == []
    assert len(onto["classes"]) == 15 and len(onto["relations"]) == 13
    assert O.domains(onto) == ["electrical", "mechanical", "data"]


def test_validator_cli_reads_an_ontology_document():
    r = subprocess.run([sys.executable, os.path.join(ROOT, "validate_industroML.py"), FIXTURE],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "ontology" in r.stdout


@pytest.mark.parametrize("mutate,expect", [
    (lambda o: o["classes"][2].update(kinds=["transformerr"]), "unknown asset kind 'transformerr'"),
    (lambda o: o["relations"][0].update(medium="ac_mv_3ph"), "unknown medium 'ac_mv_3ph'"),
    (lambda o: o["relations"][0].update(domain="hydraulic"), "unknown domain 'hydraulic'"),
    (lambda o: o["relations"][0].update(to="nowhere"), "'to' class 'nowhere' is not defined"),
    (lambda o: o["relations"][0].update(domain="mechanical"), "a cable cannot join mechanical"),
    (lambda o: o["relations"][0].update(connector="fluid"), "connector 'fluid' is a pipe, but type is cable"),
    (lambda o: o["relations"][0].update(connector="hose"), "connector 'hose' is not in the master catalogue"),
    (lambda o: o["relations"][0].update(multiplicity="2:1"), "multiplicity '2:1'"),
    (lambda o: o["relations"][0].update(assign="explicit"), "assign explicit needs pairs"),
    (lambda o: o["relations"][0].update(from_role="sideways"), "unknown from_role 'sideways'"),
    (lambda o: o["classes"].append({"id": "empty"}), "class empty selects nothing"),
    (lambda o: o["classes"].append(dict(o["classes"][0])), "Duplicate class id: utility"),
    (lambda o: o["meta"].update(version="0.1"), "ontologies need 0.2 or later"),
])
def test_each_ontology_check_fires(onto, mutate, expect):
    mutate(onto)
    errs = O.validate(onto)
    assert any(expect in e for e in errs), errs


@pytest.mark.parametrize("mutate,path", [
    (lambda o: o["classes"][2].update(kinds=["transformerr"]), "kinds"),
    (lambda o: o["relations"][0].update(medium="ac_mv_3ph"), "medium"),
    (lambda o: o["relations"][0].update(domain="hydraulic"), "domain"),
])
def test_schema_rejects_unknown_enums(onto, mutate, path):
    jsonschema = pytest.importorskip("jsonschema")
    mutate(onto)
    s = v.load_json(SCHEMA)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(onto, {"$ref": "#/$defs/ontologyDocument", "$defs": s["$defs"]})


def test_model_references_an_ontology_and_needs_v02(tmp_path):
    m = yard_model()
    m["ontology"] = FIXTURE
    assert v.ref_validate(m, v.load_kind_domains()) == []
    m["meta"]["version"] = "0.1"
    assert any("0.2 or later" in e for e in v.ref_validate(m))
    m["meta"]["version"] = "0.2"
    m["ontology"] = "missing.yaml"
    assert any("could not be read" in e for e in v.ref_validate(m, None, str(tmp_path / "m.json")))


def test_inline_ontology_passes_schema(onto):
    pytest.importorskip("jsonschema")
    m, _ = O.instantiate(yard_model(), onto)
    m["ontology"] = {"classes": onto["classes"], "relations": onto["relations"]}
    assert v.try_schema_validate(m, v.load_json(SCHEMA)) == []
    assert v.ref_validate(m, v.load_kind_domains()) == []


# ---------------------------------------------------------------- instantiate, then check
def test_instantiated_yard_holds_like_site_placement(onto):
    model, report = O.instantiate(yard_model(), onto)
    assert all(not x["problems"] for x in report), report
    routed = [c for c in model["connections"] if (c.get("attributes") or {}).get("routed", True)]
    assert len(routed) == 172
    assert len(model["connections"]) == 364
    rows = O.check(model, onto)
    assert O.summary(rows) == "13 relations hold, 364 connections"
    assert ["TX-N7", "PT-N7"] in row(rows, "tx-lv")["pairs"]
    # balanced and kept to groups: six coolers to each pump plant, each in its own group
    fw = row(rows, "fw-cooler")["pairs"]
    assert all(c.split("-")[1] == p.split("-")[1] for c, p in fw) and len(fw) == 36
    # the instantiated model is a valid IndustroML model
    assert v.ref_validate(model, v.load_kind_domains()) == []
    if pytest.importorskip("jsonschema"):
        assert v.try_schema_validate(model, v.load_json(SCHEMA)) == []


def test_interfaces_take_port_role_and_medium(onto):
    model, _ = O.instantiate(yard_model(), onto)
    ifaces = {i["id"]: i for i in model["interfaces"]}
    assert ifaces["TX-N1.lv"] == {"id": "TX-N1.lv", "asset": "TX-N1", "domain": "electrical",
                                  "medium": "ac_lv_3ph", "role": "out"}
    assert ifaces["HTP-W1.coolers"]["medium"] == "pipe_welded"
    c = next(c for c in model["connections"] if c["from"] == "TX-N1.lv")
    assert c["type"] == "cable" and c["to"] == "PT-N1.tx"
    assert c["attributes"] == {"relation": "tx-lv", "service": "LV 5,000 A", "link_kind": "LV-5000A", "connector": "low_voltage"}


def test_nearest_pairs_by_position_not_by_name(onto):
    m = yard_model()
    pts = {a["id"]: a for a in m["assets"]}
    pts["PT-N1"]["schematic"], pts["PT-N2"]["schematic"] = pts["PT-N2"]["schematic"], pts["PT-N1"]["schematic"]
    model, report = O.instantiate(m, onto)
    pairs = row(report, "tx-lv")["pairs"]
    assert ["TX-N1", "PT-N2"] in pairs and ["TX-N2", "PT-N1"] in pairs
    assert row(report, "tx-lv")["how"] == "nearest"


def test_without_positions_pairing_is_ordinal_and_says_so(onto):
    model, report = O.instantiate(yard_model(positions=False), onto)
    r = row(report, "tx-lv")
    assert r["how"].startswith("ordinal") and "schematic position" in r["how"]
    assert ["TX-N7", "PT-N7"] in r["pairs"]
    assert O.summary(O.check(model, onto)) == "13 relations hold, 364 connections"


def test_instantiate_is_idempotent(onto):
    once, _ = O.instantiate(yard_model(), onto)
    twice, report = O.instantiate(once, onto)
    assert len(twice["connections"]) == len(once["connections"])
    assert all(x["connections_created"] == 0 for x in report)


def test_explicit_pairs(onto):
    r = next(x for x in onto["relations"] if x["id"] == "carrier-fibre")
    r.update(assign="explicit", pairs=[["CARRIER-1", "MMR-2"], ["CARRIER-2", "MMR-1"]])
    _, report = O.instantiate(yard_model(), onto)
    assert row(report, "carrier-fibre")["pairs"] == [["CARRIER-1", "MMR-2"], ["CARRIER-2", "MMR-1"]]


# ---------------------------------------------------------------- the checker's failures (rule G-03's)
def test_check_finds_an_empty_class(onto):
    m = yard_model()
    m["assets"] = [a for a in m["assets"] if a["kind"] != "chiller"]
    model, _ = O.instantiate(m, onto)
    assert "no Chiller" in O.summary(O.check(model, onto))


def test_check_finds_an_unconnected_member(onto):
    model, _ = O.instantiate(yard_model(), onto)
    model["connections"] = [c for c in model["connections"] if not c["from"].startswith("GEN-N7.")]
    s = O.summary(O.check(model, onto))
    assert "PT-N7 has no Generator" in s and "GEN-N7 has no Power train" in s


def test_check_finds_a_one_end_with_two_partners(onto):
    model, _ = O.instantiate(yard_model(), onto)
    model["connections"].append({"id": "extra", "type": "cable", "from": "TX-N1.lv", "to": "PT-N2.tx"})
    s = O.summary(O.check(model, onto))
    assert "TX-N1 has 2 Power train" in s and "PT-N2 has 2 Transformer" in s


def test_check_finds_a_missing_interface(onto):
    rows = O.check(yard_model(), onto)
    probs = row(rows, "tx-lv")["problems"]
    assert "TX-N1 (transformer) has no interface 'lv' with role out" in probs
    assert "TX-N1 has no Power train" in probs


def test_check_finds_a_short_class(onto):
    m = yard_model()
    m["assets"] = [a for a in m["assets"] if a["id"] != "UTILITY-B"]
    s = O.summary(O.check(m, onto))
    assert "point UTILITY-B is not in the model" in s and "1 present, 2 or more needed" in s


def test_points_may_name_an_interface(onto):
    m = yard_model()
    m["interfaces"].append({"id": "INLET-N1.busway", "asset": "INLET-N1", "domain": "electrical", "medium": "ac_lv_3ph"})
    cls = next(c for c in onto["classes"] if c["id"] == "hall-inlet")
    cls["points"] = ["INLET-N1.busway" if p == "INLET-N1" else p for p in cls["points"]]
    model, _ = O.instantiate(m, onto)
    assert any(c["to"] == "INLET-N1.busway" for c in model["connections"])
    assert O.summary(O.check(model, onto)) == "13 relations hold, 364 connections"


def test_check_cli_exit_codes(tmp_path, onto):
    model, _ = O.instantiate(yard_model(), onto)
    model["ontology"] = FIXTURE
    good = tmp_path / "good.json"
    good.write_text(json.dumps(model))
    run = lambda p: subprocess.run([sys.executable, os.path.join(ROOT, "ontology.py"), "check", str(p)],  # noqa: E731
                                   capture_output=True, text=True)
    r = run(good)
    assert r.returncode == 0 and "13 relations hold, 364 connections" in r.stdout
    model["connections"] = model["connections"][1:]
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(model))
    assert run(bad).returncode == 1


def test_instantiate_cli(tmp_path):
    m = yard_model()
    m["ontology"] = FIXTURE
    src, out = tmp_path / "bare.json", tmp_path / "full.json"
    src.write_text(json.dumps(m))
    r = subprocess.run([sys.executable, os.path.join(ROOT, "ontology.py"), "instantiate", str(src), "--out", str(out)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert len(json.loads(out.read_text())["connections"]) == 364


# ---------------------------------------------------------------- pairing: the same cases as site-placement's tests
def member(name, x, y, group=None):
    return O.Member(name, name, None, (x, y), group)


def test_pairing_nearest_balanced_and_all():
    A = [member(f"a{i}", x, 0) for i, x in enumerate((0, 1, 2, 9))]
    B = [member("b0", 0, 0), member("b1", 10, 0)]
    assert O.pair(A, B, "N:1", "nearest")[0] == [(0, 0), (1, 0), (2, 0), (3, 1)]
    assert sorted(O.pair(A, B, "N:1", "balanced")[0]) == [(0, 0), (1, 0), (2, 1), (3, 1)]
    assert sorted(O.pair(B, A, "1:N", "nearest")[0]) == [(0, 0), (0, 1), (0, 2), (1, 3)]
    assert len(O.pair(A, B, "N:M", "nearest")[0]) == 8
    assert O.pair(A[:2], B, "1:1", "nearest")[0] == [(0, 0), (1, 1)]


def test_pairing_keeps_to_groups():
    A = [member("a0", 0, 0, "x"), member("a1", 1, 0, "y")]
    B = [member("b0", 0, 0, "y"), member("b1", 50, 0, "x")]
    assert O.pair(A, B, "N:1", "nearest")[0] == [(0, 1), (1, 0)]
    assert O.pair(A, [B[0]], "1:1", "nearest")[0] == [(1, 0)]


def test_assignment_matches_brute_force():
    import itertools
    import random
    rnd = random.Random(3)
    for _ in range(30):
        n, m = rnd.randint(1, 5), rnd.randint(1, 5)
        c = [[rnd.randint(0, 20) for _ in range(m)] for _ in range(n)]
        got = sum(c[i][j] for i, j in O._assign(c))
        k = min(n, m)
        best = min(sum(c[i][j] for i, j in zip(rows, cols))
                   for rows in itertools.permutations(range(n), k) for cols in itertools.combinations(range(m), k))
        assert got == best and len(O._assign(c)) == k


# ---------------------------------------------------------------- diagrams
def test_dot_draws_each_relation_with_its_multiplicity(onto):
    d = O.to_dot(onto, "mechanical")
    assert d.count(" -> ") == 5
    assert "arrowtail=crowtee, arrowhead=teetee" in d   # N:1 dry coolers to pump plant
    assert 'label="Yard: placeable"' in d and 'label="Hall: fixed"' in d
    e = O.to_dot(onto, "electrical")
    assert e.count("style=dashed, color") == 2           # the two unrouted supplies


def test_mermaid_er_diagram(onto):
    m = O.to_mermaid(onto, "electrical")
    assert m.startswith("erDiagram")
    assert 'mv_switchboard ||--|{ transformer : "MV feeder"' in m
    assert "power_train }|..|{ fw_pumps" in m


def test_generate_draws_one_diagram_per_domain(tmp_path):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "generate.py"), FIXTURE, "--ontology-out", str(tmp_path)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    names = sorted(os.listdir(tmp_path))
    for d in ("electrical", "mechanical", "data"):
        assert f"ontology_{d}.dot" in names and f"ontology_{d}.mmd" in names
