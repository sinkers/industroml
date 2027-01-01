#!/usr/bin/env python3
"""Expand the RD110 one-line (10 MW GB300) into a 40 MW site: four blocks.

    python3 examples/tools/make_rd110_40mw.py [--base examples/models/rd110_elec_paris.yaml]
                                              [--out examples/models/rd110_40mw.yaml]

Each block is the RD110 model read from Schneider Electric's public one-line
(importers/rd110), copied unchanged except:

- every id is prefixed ``B<n>-`` and every name ``B<n> ``; the block's assets sit
  in a ``building`` container ``BLOCK-<n>``;
- the six 10 kV ``utility_supply`` stubs that fed the block's transformers are
  removed. Each transformer is fed instead by an 11 kV feeder from the site MV
  switchboard. RD110's transformers are 10 kV primary (Paris); here they are
  11 kV, the Australian distribution voltage. Ratings are otherwise unchanged;
- schematic positions are shifted right by ``DX * n`` so each block draws on its
  own sheets, titled ``BLOCK <n> IT ROOM`` and ``BLOCK <n> MECHANICAL``.

Added for the site (assumptions, not from RD110, each marked ``basis`` in the model):

- two 110 kV supplies, two 110/11 kV 60 MVA transformers (each carries the whole
  site: N+1);
- an 11 kV switchboard in two sections, A and B, with a normally open bus coupler.
  Section A feeds each block's TX-A, TX-C and MECH-TX-A; section B feeds TX-B,
  TX-D and MECH-TX-B, so the A/B split of RD110 carries through to the grid.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import pathlib

import yaml

HERE = pathlib.Path(__file__).resolve().parents[2]
BLOCKS = 4
DX = 6000.0            # schematic units between blocks
IT_ROOM_MAX_X = 3000   # in the RD110 model, the IT room lies left of this, the mech plant right
MV_KV = 11.0
SRC = "RD110_2.2 Electrical one-line R0"
SITE_BASIS = "40 MW expansion assumption (not in RD110)"


def _prefix_attr(v, ids, p):
    if isinstance(v, str) and v in ids:
        return p + v
    return v


def _shift(pt, dx):
    return [round(pt[0] + dx, 2), pt[1]]


def block(base: dict, n: int):
    """One RD110 block, prefixed and shifted. Returns (assets, interfaces,
    connections, feeds) where feeds maps the block transformer id to the
    removed HV stub's role (TX-A, MECH-TX-B ...)."""
    p = f"B{n}-"
    dx = DX * n
    ids = {a["id"] for a in base["assets"]}
    stubs = {a["id"] for a in base["assets"] if a["kind"] == "utility_supply"}
    stub_ifaces = {i["id"] for i in base["interfaces"] if i["asset"] in stubs}

    assets = []
    for a in base["assets"]:
        if a["id"] in stubs:
            continue
        b = copy.deepcopy(a)
        b["id"] = p + a["id"]
        b["name"] = f"B{n} {a['name']}"
        b["container"] = p + a["container"] if a.get("container") in ids else f"BLOCK-{n}"
        at = b.setdefault("attributes", {})
        for k, v in list(at.items()):
            at[k] = _prefix_attr(v, ids, p)
        at["block"] = n
        if "bus" in at:
            at["bus"] = [_shift(q, dx) for q in at["bus"]]
        if "rack_group_at" in at:
            at["rack_group_at"] = _shift(at["rack_group_at"], dx)
        if b["kind"] == "transformer" and at.get("primary_voltage_v") == 10000:
            at["primary_voltage_v"] = int(MV_KV * 1000)
            at["primary_voltage_note"] = "RD110 Paris is 10 kV; 11 kV here"
        sch = b.get("schematic")
        if sch:
            x0 = sch["at"][0]
            sch["at"] = _shift(sch["at"], dx)
            sch["sheet"] = f"BLOCK {n} " + ("IT ROOM" if x0 < IT_ROOM_MAX_X else "MECHANICAL")
        assets.append(b)

    interfaces = []
    for i in base["interfaces"]:
        if i["id"] in stub_ifaces:
            continue
        j = copy.deepcopy(i)
        j["id"] = p + i["id"]
        j["asset"] = p + i["asset"]
        interfaces.append(j)

    connections, feeds = [], {}
    for c in base["connections"]:
        if c["from"] in stub_ifaces:
            tx = c["to"].split(".")[0]
            feeds[p + tx] = tx
            # the transformer's HV terminal is now an 11 kV port
            for j in interfaces:
                if j["id"] == p + c["to"]:
                    j["medium"] = "ac_hv_3ph"
            continue
        d = copy.deepcopy(c)
        d["id"] = p + c["id"]
        d["from"] = p + c["from"]
        d["to"] = p + c["to"]
        if d.get("schematic", {}).get("path"):
            d["schematic"]["path"] = [_shift(q, dx) for q in d["schematic"]["path"]]
        connections.append(d)
    return assets, interfaces, connections, feeds


def mv_section(feeds: dict):
    """The 110/11 kV intake and the 11 kV board, placed left of block 1."""
    A, I, C = [], [], []

    def asset(id_, name, kind, at, size, container="MV-ROOM", **attrs):
        A.append({"id": id_, "name": name, "kind": kind, "domain": "electrical",
                  "container": container, "attributes": {"basis": SITE_BASIS, **attrs},
                  "schematic": {"at": [round(at[0], 2), round(at[1], 2)], "size": list(size),
                                "sheet": "110/11 kV INTAKE"}})

    def iface(id_, role, medium="ac_hv_3ph"):
        I.append({"id": id_, "asset": id_.split(".")[0], "domain": "electrical",
                  "medium": medium, "role": role})

    def cable(id_, a, b, path, **attrs):
        C.append({"id": id_, "type": "cable", "from": a, "to": b,
                  "attributes": {"basis": SITE_BASIS, "voltage_class": "HV", **attrs},
                  "schematic": {"path": [[round(x, 2), round(y, 2)] for x, y in path]}})

    bus_y, inc_y, out_y = 1691.0, 1703.7, 1678.92
    pitch = 42.0
    sections = {"A": -1500.0, "B": -800.0}         # left end of each bus
    a_side = ("TX-A", "TX-C", "MECH-TX-A")
    for s, x0 in sections.items():
        mine = sorted((tx for tx, role in feeds.items() if (role in a_side) == (s == "A")),
                      key=lambda t: (int(t[1:t.index("-")]), t))
        x_inc = x0 + pitch
        x_end = x0 + pitch * (len(mine) + 3)
        sw = f"MV-SWBD-{s}"
        asset(sw, f"11 kV MV Switchboard {s}", "switchboard", ((x0 + x_end) / 2, bus_y),
              (x_end - x0, 2.0), container="MV-ROOM", bus=[[x0, bus_y], [x_end, bus_y]],
              current_a=3150, voltage_v=int(MV_KV * 1000), earthing="resistance earthed",
              fault_ka=31.5)
        # supply, transformer, incomer
        g, t, cb = f"GRID-{s}", f"TX-HV-{s}", f"CB-MV-INC-{s}"
        asset(g, f"110 kV supply {s}", "utility_supply", (x_inc, 1787.14), (8, 14), voltage_v=110000)
        asset(t, f"Transformer TX-HV-{s}", "transformer", (x_inc, 1749.49), (31.3, 31.3),
              power_kva=60000, primary_voltage_v=110000, secondary_voltage_v=int(MV_KV * 1000),
              impedance_pct=12.0, vector_group="Dyn1", cooling="ONAN/ONAF",
              note="Each carries the whole site (N+1). Neutral earthing resistor on the 11 kV star point.")
        asset(cb, f"Breaker MV-INC-{s}", "breaker", (x_inc, inc_y), (4.0, 9.63), container=sw,
              designation=f"INC-{s}", rating_a=3150)
        for i_ in (f"{g}.OUT", f"{t}.LV", f"{cb}.LOAD"):
            iface(i_, "out")
        for i_ in (f"{t}.HV", f"{cb}.LINE", f"{sw}.IN-{s}"):
            iface(i_, "in")
        cable(f"C-110-{s}", f"{g}.OUT", f"{t}.HV", [(x_inc, 1780.14), (x_inc, 1765.14)],
              construction="110 kV line entry")
        cable(f"C-TXHV-{s}", f"{t}.LV", f"{cb}.LINE", [(x_inc, 1733.8), (x_inc, 1708.52)],
              construction="11 kV cable bus, 3150 A")
        cable(f"C-INC-{s}", f"{cb}.LOAD", f"{sw}.IN-{s}", [(x_inc, 1698.89), (x_inc, 1690.95)])
        # feeders to the blocks
        for k, tx in enumerate(mine):
            x = x0 + pitch * (k + 2)
            role = feeds[tx]
            n = tx[1:tx.index("-")]
            des = f"F{s}{k + 1:02d}"
            cbf = f"CB-MV-{des}"
            asset(cbf, f"Breaker MV-{des}", "breaker", (x, out_y), (4.0, 9.63), container=sw,
                  designation=des, rating_a=630, feeds=f"B{n} {role}")
            iface(f"{sw}.OUT-{des}", "out")
            iface(f"{cbf}.LINE", "in")
            iface(f"{cbf}.LOAD", "out")
            cable(f"C-MV-{des}-BUS", f"{sw}.OUT-{des}", f"{cbf}.LINE",
                  [(x, 1690.95), (x, 1683.74)])
            kva = 2500 if role.startswith("MECH") else 3150
            cable(f"C-MV-{des}", f"{cbf}.LOAD", f"{tx}.HV", [(x, 1674.11), (x, 1640.0)],
                  construction="3c 95 mm2 Cu XLPE 6.35/11 kV", length_m=200,
                  design_current_a=round(kva / (3 ** 0.5 * MV_KV), 1),
                  length_basis="assumed, site layout not drawn")
    # bus coupler, normally open, on section A's right-hand end
    xa_end = sections["A"] + pitch * (12 + 3)
    xt = xa_end - pitch * 0.5
    asset("CB-MV-TIE", "Breaker MV bus coupler", "breaker", (xt, inc_y), (4.0, 9.63),
          container="MV-SWBD-A", designation="BC (N/O)", rating_a=3150, normally_open=True)
    iface("MV-SWBD-A.OUT-TIE", "out")
    iface("CB-MV-TIE.LINE", "in")
    iface("CB-MV-TIE.LOAD", "out")
    iface("MV-SWBD-B.IN-TIE", "in")
    cable("C-MV-TIE-A", "MV-SWBD-A.OUT-TIE", "CB-MV-TIE.LINE", [(xt, 1690.95), (xt, 1698.89)])
    xb0 = sections["B"]
    cable("C-MV-TIE-B", "CB-MV-TIE.LOAD", "MV-SWBD-B.IN-TIE",
          [(xt, 1708.52), (xt, 1718.0), (xb0 + 10, 1718.0), (xb0 + 10, 1690.95)], tie=True)
    return A, I, C


def build(base_path: pathlib.Path) -> dict:
    base = yaml.safe_load(base_path.read_text())
    assets, interfaces, connections, feeds = [], [], [], {}
    containers = [{"id": "SITE", "name": "40 MW site: four RD110 blocks", "type": "site"},
                  {"id": "MV-ROOM", "name": "110/11 kV intake and MV switchroom", "type": "room",
                   "parent": "SITE"}]
    for n in range(1, BLOCKS + 1):
        containers.append({"id": f"BLOCK-{n}", "name": f"Block {n} (RD110)", "type": "building",
                           "parent": "SITE"})
        a, i, c, f = block(base, n)
        assets += a
        interfaces += i
        connections += c
        feeds.update(f)
    a, i, c = mv_section(feeds)
    today = dt.date.today().isoformat()
    return {
        "meta": {
            "format": "IndustroML", "version": "0.1",
            "site_name": "40 MW GB300 site (4 x RD110)",
            "schematic": {"units": base["meta"]["schematic"]["units"],
                          "source": f"{base_path.name} x {BLOCKS}, by examples/tools/make_rd110_40mw.py"},
            "drawing": {
                "client": "Illustrative",
                "project": "40 MW GB300 (4 x RD110)",
                "numbers": {"sld": "RD110-40MW-IML"},
                "status": "From public RD110 - for review, not for construction",
            },
            "revisions": [{"rev": "A", "date": today, "by": "IML", "chk": "",
                           "description": "First issue for review"}],
            "notes": [
                "Blocks 1-4 are Schneider Electric RD110 (Paris variant) as read by importers/rd110, "
                "with transformer primaries at 11 kV instead of 10 kV.",
                "110 kV supplies, 110/11 kV transformers and the 11 kV board are assumptions "
                "(attribute basis) for review.",
            ],
        },
        "containers": containers,
        "assets": a + assets,
        "interfaces": i + interfaces,
        "connections": c + connections,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default=str(HERE / "examples/models/rd110_elec_paris.yaml"))
    ap.add_argument("--out", default=str(HERE / "examples/models/rd110_40mw.yaml"))
    a = ap.parse_args()
    m = build(pathlib.Path(a.base))
    hdr = ("# Generated by examples/tools/make_rd110_40mw.py from the RD110 model read from\n"
           "# Schneider Electric's public Reference Design 110 one-line. Edit the generator, not this file.\n")
    pathlib.Path(a.out).write_text(hdr + yaml.safe_dump(m, sort_keys=False, width=120))
    print(f"{a.out}: {len(m['assets'])} assets, {len(m['interfaces'])} interfaces, "
          f"{len(m['connections'])} connections")


if __name__ == "__main__":
    main()
