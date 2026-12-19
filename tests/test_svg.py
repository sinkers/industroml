"""SVG sheets for live overlays: every asset and cable drawn on a sheet is
one tagged group with a label anchor, and the JSON index and site map name
only things in the model."""
import collections
import json
import os
import sys
import xml.etree.ElementTree as ET

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

pytest.importorskip("ezdxf")
pytest.importorskip("yaml")

from drawings import pid, sld, svg  # noqa: E402
from drawings.build import draw  # noqa: E402
from drawings.model import Model, load  # noqa: E402
from drawings.sheet import compose  # noqa: E402
from drawings.symbols import library  # noqa: E402

MODELS = os.path.join(ROOT, "examples", "models")
RD40 = os.path.join(MODELS, "rd110_40mw.yaml")
DC = os.path.join(MODELS, "dc_hall_demo.yaml")
NS = "{http://www.w3.org/2000/svg}"


@pytest.fixture(scope="module")
def blocks():
    return library()


@pytest.fixture(scope="module")
def rd40(tmp_path_factory):
    out = tmp_path_factory.mktemp("rd40")
    report = draw(RD40, str(out), ["sld"], plot=False, svg=True)
    return out, report, Model(load(RD40))


@pytest.fixture(scope="module")
def dc(tmp_path_factory):
    out = tmp_path_factory.mktemp("dc")
    report = draw(DC, str(out), ["sld", "pid"], plot=False, svg=True)
    return out, report, Model(load(DC))


def _sheets(out, report):
    for d in report["drawings"]:
        root = ET.parse(os.path.join(out, d["svg"])).getroot()
        with open(os.path.join(out, d["svg_index"])) as fh:
            idx = json.load(fh)
        yield d, root, idx


def _tagged(root, cls, attr):
    return collections.Counter(g.get(attr) for g in root.iter(NS + "g")
                               if g.get("class") == cls)


def test_svg_parses_and_its_viewbox_is_the_sheet(rd40, dc):
    for out, report, _ in (rd40, dc):
        for d, root, idx in _sheets(out, report):
            assert root.tag == NS + "svg"
            w, h = d["paper_mm"]
            assert root.get("viewBox") == f"0 0 {w:g} {h:g}"
            assert idx["viewBox"] == [0, 0, w, h]
            # real, searchable text
            texts = [t for t in root.iter(NS + "text")]
            assert any("".join(t.itertext()) == idx["number"] for t in texts)


def test_every_placed_asset_has_exactly_one_group(rd40, blocks):
    out, report, m = rd40
    parts = sld.placed_parts(m, blocks)
    sheets = list(_sheets(out, report))
    assert len(parts) == len(sheets)
    seen = set()
    for (_, _, plan), (_, root, _) in zip(parts, sheets):
        groups = _tagged(root, "asset", "data-asset")
        assert set(groups.values()) == {1}
        assert set(groups) == set(plan.nodes)
        seen |= set(groups)
    assert seen == {a for a in m.assets if m.schematic(a)}


def test_every_laid_out_asset_and_cable_has_exactly_one_group(dc, blocks):
    out, report, m = dc
    by_kind = {d["kind"]: root for d, root, _ in _sheets(out, report)}
    _, plan = sld.layout(m, blocks)
    want = set(plan.nodes) | {a for f in plan.feeds for a in f.devices}
    groups = _tagged(by_kind["sld"], "asset", "data-asset")
    assert set(groups.values()) == {1} and set(groups) == want
    cables = _tagged(by_kind["sld"], "conn", "data-conn")
    assert set(cables.values()) == {1}
    assert set(cables) == {c["id"] for c in m.connections
                           if c.get("type") == "cable"}
    # protective devices drawn from board ports
    assert _tagged(by_kind["sld"], "port", "data-port")

    _, plan = pid.layout(m, blocks)
    want = set(plan.nodes) | {a for ln in plan.lines for a in ln.items}
    groups = _tagged(by_kind["pid"], "asset", "data-asset")
    assert set(groups.values()) == {1} and set(groups) == want
    pipes = _tagged(by_kind["pid"], "conn", "data-conn")
    assert set(pipes) == {c["id"] for c in m.connections
                          if c.get("type") == "pipe"}


def test_anchors_lie_inside_the_viewbox(rd40, dc):
    for out, report, _ in (rd40, dc):
        for d, root, idx in _sheets(out, report):
            w, h = d["paper_mm"]
            tagged = [g for g in root.iter(NS + "g")
                      if g.get("class") in ("asset", "conn", "port")]
            assert tagged
            for g in tagged:
                x, y = map(float, g.get("data-anchor").split(","))
                assert 0 <= x <= w and 0 <= y <= h
                assert g.get("data-label") in ("right", "left", "below",
                                               "above", "mid")
            for e in idx["assets"] + idx["connections"] + idx["ports"]:
                x, y = e["anchor"]
                assert 0 <= x <= w and 0 <= y <= h


def test_breakers_are_labelled_beside_and_cables_at_their_middle(rd40):
    out, report, m = rd40
    _, root, idx = next(_sheets(out, report))
    breakers = [e["label"] for e in idx["assets"] if "breaker" in e["kind"]]
    beside = sum(s in ("right", "left") for s in breakers)
    assert breakers and beside >= 0.8 * len(breakers)
    labels = {e["id"]: e["label"] for e in idx["assets"]}
    assert labels["CB-MV-INC-A"] in ("right", "left")
    assert {e["label"] for e in idx["connections"]} == {"mid"}


def test_index_and_map_name_only_what_is_in_the_model(rd40, dc):
    for out, report, m in (rd40, dc):
        conns = {c["id"] for c in m.connections}
        for d, root, idx in _sheets(out, report):
            assert idx["sheet"] == d["sheet"] and idx["title"] == d["title"]
            for e in idx["assets"]:
                assert e["id"] in m.assets
                assert e["kind"] == m.kind(e["id"])
                attrs = m.assets[e["id"]].get("attributes") or {}
                assert e["ratings"] == {k: attrs[k] for k in svg.RATING_KEYS
                                        if k in attrs}
            for e in idx["connections"]:
                assert e["id"] in conns
                assert e["from"] in m.assets and e["to"] in m.assets
            for e in idx["ports"]:
                assert e["id"] in m.interfaces and e["board"] in m.assets
        with open(os.path.join(out, report["svg_map"])) as fh:
            site = json.load(fh)
        svgs = {d["svg"] for d in report["drawings"]}
        assert {s["svg"] for s in site["sheets"]} == svgs
        for ident, where in site["assets"].items():
            assert ident in m.assets and set(where) <= svgs
            for name in where:
                root = ET.parse(os.path.join(out, name)).getroot()
                assert ident in _tagged(root, "asset", "data-asset")


def test_site_map_keeps_the_other_kind(dc, tmp_path):
    draw(DC, str(tmp_path), ["sld"], plot=False, svg=True)
    draw(DC, str(tmp_path), ["pid"], plot=False, svg=True)
    with open(tmp_path / "dc_hall_demo_svg_map.json") as fh:
        site = json.load(fh)
    assert sorted(s["kind"] for s in site["sheets"]) == ["pid", "sld"]


def test_offsheet_connectors_point_at_the_asset_and_its_sheet(blocks,
                                                              tmp_path):
    m = Model(load(DC))
    parts = sld.split(m, blocks, min_feeders=2)
    found = 0
    for i, (sub, c, _) in enumerate(parts):
        sheet, meta = compose(c, blocks, {"subtitle": sub},
                              sld.legend_items(c, blocks), [])
        path = str(tmp_path / f"s{i}.svg")
        recs = svg.write(sheet, blocks, path, meta["paper_mm"], m)
        for r in recs:
            if r["type"] == "offsheet":
                found += 1
                assert r["ref"] in m.assets and isinstance(r["sheet"], int)
            elif r["type"] == "asset":
                assert r["id"] in m.assets
        ET.parse(path)
    assert found


def test_tags_do_not_change_the_dxf(blocks, tmp_path):
    import ezdxf
    from drawings.dxf import write
    m = Model(load(DC))
    c, _ = sld.layout(m, blocks)
    sheet, meta = compose(c, blocks, {}, sld.legend_items(c, blocks), [])
    assert any(p.owner for p in sheet.prims)
    write(sheet, blocks, str(tmp_path / "a.dxf"), paper=meta["paper_mm"])
    for p in sheet.prims:
        p.owner = None
    write(sheet, blocks, str(tmp_path / "b.dxf"), paper=meta["paper_mm"])

    def ents(path):
        doc = ezdxf.readfile(path)
        return [(e.dxftype(), sorted((k, str(v)) for k, v in
                                     e.dxfattribs().items()
                                     if k not in ("handle", "owner")))
                for e in doc.modelspace()]
    assert ents(tmp_path / "a.dxf") == ents(tmp_path / "b.dxf")
