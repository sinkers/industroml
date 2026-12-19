"""The 40 MW expansion of RD110: four blocks and an 110/11 kV intake
(examples/tools/make_rd110_40mw.py), and the sheets it draws on."""
import collections
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "examples", "tools"))

pytest.importorskip("ezdxf")
yaml = pytest.importorskip("yaml")

import make_rd110_40mw as gen  # noqa: E402
from drawings import sld  # noqa: E402
from drawings.model import Model  # noqa: E402
from drawings.symbols import library  # noqa: E402

BASE = os.path.join(ROOT, "examples", "models", "rd110_elec_paris.yaml")


@pytest.fixture(scope="module")
def model():
    import pathlib
    return gen.build(pathlib.Path(BASE))


def test_four_blocks_and_an_intake(model):
    base = yaml.safe_load(open(BASE))
    stubs = sum(1 for a in base["assets"] if a["kind"] == "utility_supply")
    kinds = collections.Counter(a["kind"] for a in model["assets"])
    assert kinds["ups"] == 4 * 14                    # 12 Galaxy VXL + 2 Galaxy VL per block
    assert kinds["transformer"] == 4 * 6 + 2         # block transformers + two 110/11 kV
    assert kinds["utility_supply"] == 2              # the 10 kV stubs are gone; two 110 kV supplies
    assert len(model["assets"]) == 4 * (len(base["assets"]) - stubs) + len(
        [a for a in model["assets"] if a["container"] in ("MV-ROOM", "MV-SWBD-A", "MV-SWBD-B")])


def test_ids_unique_and_every_end_exists(model):
    ids = [a["id"] for a in model["assets"]]
    assert len(ids) == len(set(ids))
    ifaces = {i["id"] for i in model["interfaces"]}
    for c in model["connections"]:
        assert c["from"] in ifaces and c["to"] in ifaces, c["id"]


def test_every_block_transformer_has_one_11kv_feeder(model):
    A = {a["id"]: a for a in model["assets"]}
    fed = collections.Counter()
    for c in model["connections"]:
        to = c["to"].split(".")[0]
        if A[to]["kind"] == "transformer" and to.startswith("B"):
            src = A[c["from"].split(".")[0]]
            assert src["container"] in ("MV-SWBD-A", "MV-SWBD-B"), c["id"]
            fed[to] += 1
            assert A[to]["attributes"]["primary_voltage_v"] == 11000
    assert len(fed) == 24 and set(fed.values()) == {1}


def test_a_and_b_split_carries_to_the_grid(model):
    A = {a["id"]: a for a in model["assets"]}
    for c in model["connections"]:
        to = c["to"].split(".")[0]
        if to.startswith("B") and A[to]["kind"] == "transformer":
            board = A[c["from"].split(".")[0]]["container"]
            role = to.split("-", 1)[1]
            assert (board == "MV-SWBD-A") == (role in ("TX-A", "TX-C", "MECH-TX-A")), to


def test_sheets_are_named_from_the_model(model):
    m = Model(model)
    parts = sld.placed_parts(m, library())
    titles = [t for t, _, _ in parts]
    assert titles[0] == "110/11 kV INTAKE"
    assert titles[1:] == [f"BLOCK {n} {s}" for n in range(1, 5) for s in ("IT ROOM", "MECHANICAL")]
