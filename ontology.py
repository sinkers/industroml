#!/usr/bin/env python3
"""ontology.py: what connects to what, written once and checked against a model.

An ontology is a list of classes (named sets of assets, picked by kind, label,
container or name) and relations between them (a domain, a multiplicity, the
connection type and medium, and how to pair members). It lives in its own
document (meta.format IndustroML-Ontology) that models reference, or inline in a
model's top-level `ontology`. See README.md, "Ontologies".

Usage:
  python3 ontology.py validate ONTOLOGY
  python3 ontology.py check MODEL [--ontology ONTOLOGY]
  python3 ontology.py instantiate MODEL [--ontology ONTOLOGY] --out OUT
  python3 ontology.py diagram ONTOLOGY OUT_DIR [--rankdir LR|TB] [--png]

`check` exits 0 when every relation holds and 1 when one does not.
`validate` exits 0 when the ontology is well formed and 2 when it is not.
Stdlib only for JSON; YAML needs PyYAML. Graphviz (dot) is used for PNGs if present.
"""
from __future__ import annotations

import argparse
import collections
import copy
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.abspath(__file__))
SCHEMA = os.path.join(ROOT, "industroml.schema.json")
CATALOG = os.path.join(ROOT, "catalog", "master_catalog.yaml")
FORMAT = "IndustroML-Ontology"
MULTIPLICITIES = ("1:1", "1:N", "N:1", "N:M")
ASSIGN = ("nearest", "balanced", "ordinal", "explicit")

# Must match validate_industroML.py: which interface domains a connection type may join.
ALLOWED_DOMAINS = {
    "cable": {"electrical", "control", "data", "safety"},
    "pipe": {"mechanical", "control", "safety"},
    "data_link": {"data", "control", "safety"},
    "io_link": {"control", "electrical", "mechanical", "safety"},
}
ID_RE = re.compile(r"^[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*$")


# ---------------------------------------------------------------- reading
def load(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    if path.lower().endswith((".yaml", ".yml")):
        import yaml  # PyYAML; only YAML files need it
        return yaml.safe_load(text)
    return json.loads(text)


def _natural(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(s))]


def enums() -> Dict[str, set]:
    """The closed enumerations, read from the schema so there is one list."""
    d = load(SCHEMA)["$defs"]
    return {k: set(d[k]["enum"]) for k in ("domain", "medium", "connectionType", "assetKind", "interfaceRole")}


def catalogue_connectors(path: str = CATALOG) -> Optional[Dict[str, str]]:
    """Connector type -> connection type, from the master catalogue. None if unreadable."""
    try:
        cat = load(path)
    except Exception:
        return None
    return {c["type"]: c.get("connection_type") for c in cat.get("connectors") or []}


def is_document(doc: Any) -> bool:
    return isinstance(doc, dict) and (doc.get("meta") or {}).get("format") == FORMAT


def resolve(model: dict, model_path: Optional[str] = None, ontology: Any = None) -> Optional[dict]:
    """The ontology that applies to a model: an explicit one, the model's inline
    `ontology`, or the document its `ontology` path names (relative to the model)."""
    o = ontology if ontology is not None else model.get("ontology")
    if o is None:
        return None
    if isinstance(o, str):
        base = os.path.dirname(os.path.abspath(model_path)) if model_path else os.getcwd()
        o = load(o if os.path.isabs(o) else os.path.join(base, o))
    return o


def version_tuple(v: Any) -> Tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


# ---------------------------------------------------------------- validation
def validate(onto: dict, document: Optional[bool] = None) -> List[str]:
    """Checks a schema cannot express, and the enum checks again so they hold
    without jsonschema installed. Returns a list of errors."""
    errs: List[str] = []
    e = enums()
    connectors = catalogue_connectors()
    if document is None:
        document = "meta" in onto
    if document:
        meta = onto.get("meta") or {}
        if meta.get("format") != FORMAT:
            errs.append(f"meta.format is '{meta.get('format')}', expected '{FORMAT}'")
        if version_tuple(meta.get("version")) < (0, 2):
            errs.append(f"meta.version '{meta.get('version')}': ontologies need 0.2 or later")
    classes = onto.get("classes") or []
    relations = onto.get("relations") or []
    if not classes:
        errs.append("ontology has no classes")
    ids = collections.Counter(c.get("id") for c in classes)
    errs += [f"Duplicate class id: {k}" for k, n in ids.items() if n > 1]
    for c in classes:
        cid = c.get("id")
        if not cid or not ID_RE.match(str(cid)):
            errs.append(f"class id '{cid}' fails ID pattern")
        if not any(c.get(k) for k in ("kinds", "labels", "containers", "assets", "points")):
            errs.append(f"class {cid} selects nothing: give kinds, labels, containers, assets or points")
        for k in c.get("kinds") or []:
            if k not in e["assetKind"]:
                errs.append(f"class {cid}: unknown asset kind '{k}'")
        if "min" in c and (not isinstance(c["min"], int) or c["min"] < 0):
            errs.append(f"class {cid}: min must be a whole number")
    rids = collections.Counter(r.get("id") for r in relations)
    errs += [f"Duplicate relation id: {k}" for k, n in rids.items() if n > 1]
    for r in relations:
        rid = r.get("id")
        if not rid or not ID_RE.match(str(rid)):
            errs.append(f"relation id '{rid}' fails ID pattern")
        for end in ("from", "to"):
            if r.get(end) not in ids:
                errs.append(f"relation {rid}: '{end}' class '{r.get(end)}' is not defined")
        if r.get("domain") not in e["domain"]:
            errs.append(f"relation {rid}: unknown domain '{r.get('domain')}'")
        if r.get("multiplicity") not in MULTIPLICITIES:
            errs.append(f"relation {rid}: multiplicity '{r.get('multiplicity')}' is not one of {', '.join(MULTIPLICITIES)}")
        if r.get("assign", "nearest") not in ASSIGN:
            errs.append(f"relation {rid}: assign '{r.get('assign')}' is not one of {', '.join(ASSIGN)}")
        if r.get("assign") == "explicit" and not r.get("pairs"):
            errs.append(f"relation {rid}: assign explicit needs pairs")
        if r.get("pairs") and r.get("assign") != "explicit":
            errs.append(f"relation {rid}: pairs are only read with assign: explicit")
        t = r.get("type")
        if t is not None:
            if t not in e["connectionType"]:
                errs.append(f"relation {rid}: unknown connection type '{t}'")
            elif r.get("domain") in e["domain"] and r["domain"] not in ALLOWED_DOMAINS[t]:
                errs.append(f"relation {rid}: a {t} cannot join {r['domain']} interfaces; "
                            f"permitted domains are {', '.join(sorted(ALLOWED_DOMAINS[t]))}")
        if "medium" in r and r["medium"] not in e["medium"]:
            errs.append(f"relation {rid}: unknown medium '{r['medium']}'")
        for k in ("from_role", "to_role"):
            if k in r and r[k] not in e["interfaceRole"]:
                errs.append(f"relation {rid}: unknown {k} '{r[k]}'")
        if r.get("connector") is not None and connectors is not None:
            ct = connectors.get(r["connector"])
            if r["connector"] not in connectors:
                errs.append(f"relation {rid}: connector '{r['connector']}' is not in the master catalogue "
                            f"({', '.join(sorted(connectors))})")
            elif t is not None and ct != t:
                errs.append(f"relation {rid}: connector '{r['connector']}' is a {ct}, but type is {t}")
    return errs


# ---------------------------------------------------------------- members
Member = collections.namedtuple("Member", "name asset iface pos group")


class Index:
    """A model, indexed for membership and connection lookups."""

    def __init__(self, model: dict):
        self.model = model
        self.conts = {c["id"]: c for c in model.get("containers") or []}
        self.assets = {a["id"]: a for a in model.get("assets") or []}
        self.ifaces = {i["id"]: i for i in model.get("interfaces") or []}
        self.by_asset: Dict[str, List[dict]] = collections.defaultdict(list)
        for i in model.get("interfaces") or []:
            self.by_asset[i.get("asset")].append(i)

    def within(self, aid: str, targets: set) -> bool:
        """Is asset aid inside any of targets, through containers and enclosure assets?"""
        seen, x = set(), self.assets.get(aid, {}).get("container")
        while x and x not in seen:
            if x in targets:
                return True
            seen.add(x)
            x = (self.conts.get(x) or {}).get("parent") or (self.assets.get(x) or {}).get("container")
        return False

    def pos(self, aid: str) -> Optional[Tuple[float, float]]:
        at = ((self.assets.get(aid) or {}).get("schematic") or {}).get("at")
        return (float(at[0]), float(at[1])) if at else None

    def group(self, aid: str):
        return ((self.assets.get(aid) or {}).get("attributes") or {}).get("group")

    def members(self, cls: dict) -> Tuple[List[Member], List[str]]:
        """Members of a class, in natural id order, and the points that are not in the model."""
        out: Dict[str, Member] = {}
        kinds, labels, conts = cls.get("kinds"), cls.get("labels"), cls.get("containers")
        if kinds or labels or conts:
            for aid, a in self.assets.items():
                if kinds and a.get("kind") not in kinds:
                    continue
                if labels and not set(labels) <= set(a.get("labels") or []):
                    continue
                if conts and not self.within(aid, set(conts)):
                    continue
                out[aid] = Member(aid, aid, None, self.pos(aid), self.group(aid))
        missing = []
        for aid in cls.get("assets") or []:
            if aid in self.assets:
                out[aid] = Member(aid, aid, None, self.pos(aid), self.group(aid))
            else:
                missing.append(aid)
        for p in cls.get("points") or []:
            if p in self.assets:
                out[p] = Member(p, p, None, self.pos(p), self.group(p))
            elif p in self.ifaces:
                a = self.ifaces[p].get("asset")
                out[p] = Member(p, a, p, self.pos(a), self.group(a))
            else:
                missing.append(p)
        return sorted(out.values(), key=lambda m: _natural(m.name)), missing


def classes_by_id(onto: dict) -> Dict[str, dict]:
    return {c["id"]: c for c in onto.get("classes") or []}


def cname(cls: dict) -> str:
    return cls.get("name") or cls["id"]


def _port_re(spec: str) -> re.Pattern:
    parts = re.split(r"(\{n\}|\{other\})", spec)
    return re.compile("^" + "".join(r"\d+" if p == "{n}" else ".+" if p == "{other}" else re.escape(p) for p in parts) + "$")


def _iface_matches(iface: dict, asset: str, port: Optional[str], role: Optional[str]) -> bool:
    if port is not None:
        iid = iface["id"]
        name = iid[len(asset) + 1:] if iid.startswith(asset + ".") else iid
        if not _port_re(port).match(name):
            return False
    if role is not None and iface.get("role") != role:
        return False
    return True


def _spec(r: dict, end: str) -> Tuple[Optional[str], Optional[str]]:
    return r.get(f"{end}_port"), r.get(f"{end}_role")


def _describe(port, role) -> str:
    return " ".join(x for x in (f"'{port}'" if port else "", f"with role {role}" if role else "") if x)


# ---------------------------------------------------------------- checking
def check(model: dict, onto: dict) -> List[dict]:
    """Every relation, holding or failing at its multiplicity, from the model's connections.

    One row per relation: {relation, domain, multiplicity, pairs, connections, problems},
    plus a row for each class under its `min`. The problems are those of
    site-placement's ontology rule: a class with no member, a member left
    unconnected, a 'one' end with two partners, a missing interface."""
    ix = Index(model)
    cls = classes_by_id(onto)
    rows: List[dict] = []
    for c in onto.get("classes") or []:
        mem, missing = ix.members(c)
        bad = [f"{cname(c)}: point {p} is not in the model" for p in missing]
        if len(mem) < c.get("min", 0):
            bad.append(f"{cname(c)}: {len(mem)} present, {c['min']} or more needed")
        if bad:
            rows.append(dict(relation=cname(c), domain="", multiplicity="", pairs=[], connections=0, problems=bad))
    for r in onto.get("relations") or []:
        fc, tc = cls[r["from"]], cls[r["to"]]
        A, _ = ix.members(fc)
        B, _ = ix.members(tc)
        mult, opt, bad = r["multiplicity"], r.get("optional", False), []
        if not opt:
            bad += [f"no {cname(c)}" for c, m in ((fc, A), (tc, B)) if not m]
        specs = {"from": _spec(r, "from"), "to": _spec(r, "to")}
        for end, M in (("from", A), ("to", B)):
            port, role = specs[end]
            if port is None and role is None:
                continue
            for m in M:
                if m.iface is None and not any(_iface_matches(i, m.asset, port, role) for i in ix.by_asset.get(m.asset, [])):
                    bad.append(f"{m.name} ({ix.assets[m.asset].get('kind')}) has no interface {_describe(port, role)}")

        def find(M, end, iid):
            i = ix.ifaces.get(iid)
            if i is None:
                return None
            port, role = specs[end]
            for k, m in enumerate(M):
                if m.iface is not None:
                    if m.iface == iid:
                        return k
                elif i.get("asset") == m.asset and _iface_matches(i, m.asset, port, role):
                    return k
            return None

        pairs, n_conn = set(), 0
        for c in ix.model.get("connections") or []:
            if r.get("type") and c.get("type") != r["type"]:
                continue
            tag = (c.get("attributes") or {}).get("relation")
            if tag is not None and tag != r["id"]:
                continue
            for f, t in ((c.get("from"), c.get("to")), (c.get("to"), c.get("from"))):
                i, j = find(A, "from", f), find(B, "to", t)
                if i is not None and j is not None:
                    pairs.add((i, j))
                    n_conn += 1
                    break
        if A and B:
            na = collections.Counter(i for i, _ in pairs)
            nb = collections.Counter(j for _, j in pairs)
            one_a, one_b = mult[0] == "1", mult[2] == "1"
            for i, a in enumerate(A):
                if na[i] == 0 and not opt:
                    bad.append(f"{a.name} has no {cname(tc)}")
                elif one_b and na[i] > 1:
                    bad.append(f"{a.name} has {na[i]} {cname(tc)}")
            for j, b in enumerate(B):
                if nb[j] == 0 and not opt:
                    bad.append(f"{b.name} has no {cname(fc)}")
                elif one_a and nb[j] > 1:
                    bad.append(f"{b.name} has {nb[j]} {cname(fc)}")
        rows.append(dict(relation=r["id"], domain=r["domain"], multiplicity=mult,
                         pairs=sorted([A[i].name, B[j].name] for i, j in pairs), connections=n_conn, problems=bad))
    return rows


def summary(rows: List[dict]) -> str:
    """Same wording as site-placement's ontology rule."""
    bad = [f"{x['relation']}: {p}" for x in rows for p in x["problems"]]
    rel = [x for x in rows if x["multiplicity"]]
    return "; ".join(bad) or f"{len(rel)} relations hold, {sum(x['connections'] for x in rel)} connections"


# ---------------------------------------------------------------- pairing
BIG = 1e12


def _assign(cost: List[List[float]]) -> List[Tuple[int, int]]:
    """Minimum-cost assignment (Hungarian method). Rows <= columns, else transposed."""
    n = len(cost)
    if n == 0:
        return []
    m = len(cost[0])
    if n > m:
        return sorted((i, j) for j, i in _assign([list(col) for col in zip(*cost)]))
    u, v, p, way = [0.0] * (n + 1), [0.0] * (m + 1), [0] * (m + 1), [0] * (m + 1)
    for i in range(1, n + 1):
        p[0], j0 = i, 0
        minv, used = [float("inf")] * (m + 1), [False] * (m + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], float("inf"), 0
            for j in range(1, m + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    return sorted((p[j] - 1, j - 1) for j in range(1, m + 1) if p[j])


def pair(A: List[Member], B: List[Member], mult: str, how: str = "nearest",
         explicit: Optional[List[List[str]]] = None) -> Tuple[List[Tuple[int, int]], str]:
    """Pairs (i, j) between member lists for a multiplicity read A -> B, and a note
    saying how they were made. Members that both carry attributes.group pair only
    within it. nearest and balanced need schematic positions on every member;
    without them pairing falls back to ordinal, and the note says so."""
    if how == "explicit":
        ia, ib = {m.name: k for k, m in enumerate(A)}, {m.name: k for k, m in enumerate(B)}
        out = [(ia[a], ib[b]) for a, b in explicit or [] if a in ia and b in ib]
        return sorted(out), "explicit"
    if not A or not B:
        return [], how
    ok = lambda a, b: a.group is None or b.group is None or a.group == b.group  # noqa: E731
    note = how
    if how in ("nearest", "balanced") and any(m.pos is None for m in A + B):
        note = f"ordinal ({how} asked, but not every member has a schematic position)"
        how = "ordinal"
    if how == "ordinal":
        # Rank on a common 0..1 scale, so the k-th share of A meets the k-th of B.
        d = [[abs((i + 0.5) / len(A) - (j + 0.5) / len(B)) if ok(a, b) else None
              for j, b in enumerate(B)] for i, a in enumerate(A)]
    else:
        d = [[abs(a.pos[0] - b.pos[0]) + abs(a.pos[1] - b.pos[1]) if ok(a, b) else None
              for b in B] for a in A]
    balanced = how in ("balanced", "ordinal")
    if mult == "N:M":
        return [(i, j) for i in range(len(A)) for j in range(len(B)) if d[i][j] is not None], note
    if mult == "1:N":
        inner = _pair_matrix([list(col) for col in zip(*d)], "N:1", balanced)
        return sorted((i, j) for j, i in inner), note
    return _pair_matrix(d, mult, balanced), note


def _pair_matrix(d, mult, balanced):
    nA, nB = len(d), len(d[0]) if d else 0
    cost = [[BIG if x is None else x for x in row] for row in d]
    if mult == "N:1" and not balanced:
        out = []
        for i, row in enumerate(cost):
            j = min(range(nB), key=lambda k: row[k])
            if row[j] < BIG:
                out.append((i, j))
        return out
    cap = 1 if mult == "1:1" else -(-nA // nB)
    wide = [[row[j // cap] for j in range(nB * cap)] for row in cost]
    return sorted({(i, j // cap) for i, j in _assign(wide) if cost[i][j // cap] < BIG})


# ---------------------------------------------------------------- instantiating
def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", str(s)).strip("-") or "x"


def instantiate(model: dict, onto: dict) -> Tuple[dict, List[dict]]:
    """A copy of the model with connections (and any interfaces they need)
    generated from the ontology, and a report per relation: pairs made, how,
    interfaces created, problems. Existing connections are kept; a generated
    connection whose id already exists is not added twice."""
    out = copy.deepcopy(model)
    out.setdefault("interfaces", [])
    out.setdefault("connections", [])
    ix = Index(out)
    cls = classes_by_id(onto)
    have_conn = {c["id"] for c in out["connections"]}
    report = []
    for r in onto.get("relations") or []:
        A, _ = ix.members(cls[r["from"]])
        B, _ = ix.members(cls[r["to"]])
        row = dict(relation=r["id"], pairs=[], how="", interfaces_created=0, connections_created=0, problems=[])
        report.append(row)
        if not r.get("type") or not r.get("medium"):
            row["problems"].append("needs type and medium to be instantiated")
            continue
        pairs, row["how"] = pair(A, B, r["multiplicity"], r.get("assign", "nearest"), r.get("pairs"))
        seen = collections.Counter()
        for i, j in pairs:
            ends = []
            for m, end, other in ((A[i], "from", B[j]), (B[j], "to", A[i])):
                if m.iface is not None:
                    ends.append(m.iface)
                    continue
                seen[(m.name, end)] += 1
                port, role = _spec(r, end)
                name = (port or role or r["id"]).format(n=seen[(m.name, end)], other=_safe(other.name))
                iid = f"{m.asset}.{name}"
                if iid not in ix.ifaces:
                    i_ = {"id": iid, "asset": m.asset, "domain": r["domain"], "medium": r["medium"]}
                    if role:
                        i_["role"] = role
                    out["interfaces"].append(i_)
                    ix.ifaces[iid] = i_
                    ix.by_asset[m.asset].append(i_)
                    row["interfaces_created"] += 1
                ends.append(iid)
            cid = f"{r['id']}.{_safe(A[i].name)}.{_safe(B[j].name)}"
            row["pairs"].append([A[i].name, B[j].name])
            if cid in have_conn:
                continue
            attrs = {"relation": r["id"]}
            for k, a in (("service", "service"), ("kind", "link_kind"), ("size", "size"), ("connector", "connector")):
                if r.get(k) is not None:
                    attrs[a] = r[k]
            if r.get("routed", True) is False:
                attrs["routed"] = False
            out["connections"].append({"id": cid, "type": r["type"], "from": ends[0], "to": ends[1], "attributes": attrs})
            have_conn.add(cid)
            row["connections_created"] += 1
    return out, report


# ---------------------------------------------------------------- diagrams
END_DOT = {"1": "teetee", "N": "crowtee", "M": "crowtee"}   # crow's foot: two bars = exactly one
FILL = {"yard": "#FFFDF9", "hall": "#E6EEEA", "external": "#EFE7DA"}
SPARE = ["#EEF2F7", "#F7EEF2", "#F2F7EE", "#F7F3EE"]
WHERE_LABEL = {"external": "Outside the site", "yard": "Yard: placeable", "hall": "Hall: fixed"}


def domains(onto: dict) -> List[str]:
    out: List[str] = []
    for r in onto.get("relations") or []:
        if r["domain"] not in out:
            out.append(r["domain"])
    return out


def _rel_label(r: dict, sep: str) -> str:
    return sep.join(x for x in (r.get("service") or r["id"], r.get("size"), r.get("note")) if x)


def to_dot(onto: dict, domain: str, rankdir: str = "LR") -> str:
    """One domain's classes and relations as a Graphviz entity-relationship diagram.
    Each relation carries its multiplicity in crow's foot notation, not a count."""
    cls = classes_by_id(onto)
    rel = [r for r in onto.get("relations") or [] if r["domain"] == domain]
    used: List[str] = []
    for r in rel:
        used += [x for x in (r["from"], r["to"]) if x not in used]
    q = lambda s: str(s).replace('"', '\\"')  # noqa: E731
    out = ["digraph G {", f' rankdir={rankdir}; bgcolor="#F4F1EB"; nodesep=0.45; ranksep=0.6; fontname="Calibri";',
           f' label="{q(domain.capitalize())}"; labelloc=t; fontsize=16;',
           ' node [shape=box, style=filled, color="#2A5A3D", fontname="Calibri", fontsize=13, margin="0.14,0.08"];',
           ' edge [fontname="Consolas", fontsize=10.5, color="#1F1C1A", dir=both, arrowsize=1.1];']
    ids = {n: f"n{i}" for i, n in enumerate(used)}
    wheres: List[str] = []
    for n in used:
        w = cls[n].get("where", "")
        if w not in wheres:
            wheres.append(w)
    order = [w for w in ("external", "yard", "hall") if w in wheres] + [w for w in wheres if w not in FILL]
    for k, where in enumerate(order):
        fill = FILL.get(where, SPARE[k % len(SPARE)])
        names = [n for n in used if cls[n].get("where", "") == where]
        if where:
            out.append(f' subgraph cluster_{k} {{ label="{q(WHERE_LABEL.get(where, where))}"; fontname="Georgia"; fontsize=13; color="#8A847A"; style=dashed;')
        for n in names:
            note = cls[n].get("note")
            out.append(f'  {ids[n]} [label="{q(cname(cls[n]))}' + (f'\\n{q(note)}' if note else "") + f'", fillcolor="{fill}"];')
        if where:
            out.append(" }")
    for r in rel:
        a, b = r["multiplicity"].split(":")
        style = ', style=dashed, color="#8A847A", fontcolor="#8A847A"' if r.get("confirm") or r.get("routed", True) is False else ""
        out.append(f' {ids[r["from"]]} -> {ids[r["to"]]} [label="{q(_rel_label(r, chr(92) + "n"))}", arrowtail={END_DOT[a]}, arrowhead={END_DOT[b]}{style}];')
    out.append(' key [shape=plaintext, style="", fontname="Calibri", fontsize=10, label="Line ends: two bars = exactly one;  crow\'s foot = one or many.  Dashed = not routed, or to confirm."];')
    out.append("}")
    return "\n".join(out) + "\n"


def to_mermaid(onto: dict, domain: str) -> str:
    """One domain as a Mermaid erDiagram, for renderers without Graphviz."""
    cls = classes_by_id(onto)
    left = {"1": "||", "N": "}|", "M": "}|"}
    right = {"1": "||", "N": "|{", "M": "|{"}
    sid = lambda s: re.sub(r"[^A-Za-z0-9_]", "_", s)  # noqa: E731
    out = ["erDiagram"]
    used: List[str] = []
    rel = [r for r in onto.get("relations") or [] if r["domain"] == domain]
    for r in rel:
        used += [x for x in (r["from"], r["to"]) if x not in used]
    for n in used:
        out.append(f'  {sid(n)}["{cname(cls[n])}"] {{ }}')
    for r in rel:
        a, b = r["multiplicity"].split(":")
        line = ".." if r.get("confirm") or r.get("routed", True) is False else "--"
        label = _rel_label(r, ", ").replace('"', "'")
        out.append(f'  {sid(r["from"])} {left[a]}{line}{right[b]} {sid(r["to"])} : "{label}"')
    return "\n".join(out) + "\n"


def write_diagrams(onto: dict, folder: str, rankdir: str = "LR", png: bool = True) -> List[str]:
    """ontology_<domain>.dot and .mmd for every domain; .png too when Graphviz is installed."""
    os.makedirs(folder, exist_ok=True)
    files = []
    dot = shutil.which("dot") if png else None
    for d in domains(onto):
        base = os.path.join(folder, f"ontology_{d}")
        with open(base + ".dot", "w", encoding="utf-8") as f:
            f.write(to_dot(onto, d, rankdir))
        with open(base + ".mmd", "w", encoding="utf-8") as f:
            f.write(to_mermaid(onto, d))
        files += [base + ".dot", base + ".mmd"]
        if dot:
            subprocess.run([dot, "-Tpng", "-Gdpi=170", "-o", base + ".png", base + ".dot"], check=True)
            files.append(base + ".png")
    return files


# ---------------------------------------------------------------- CLI
def _dump(obj: dict, path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        if path.lower().endswith((".yaml", ".yml")):
            import yaml
            yaml.safe_dump(obj, f, sort_keys=False, allow_unicode=True)
        else:
            json.dump(obj, f, indent=1)
            f.write("\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("validate")
    p.add_argument("ontology")
    for c in ("check", "instantiate"):
        p = sub.add_parser(c)
        p.add_argument("model")
        p.add_argument("--ontology")
        if c == "instantiate":
            p.add_argument("--out", required=True)
    p = sub.add_parser("diagram")
    p.add_argument("ontology")
    p.add_argument("out_dir")
    p.add_argument("--rankdir", default="LR", choices=["LR", "TB"])
    p.add_argument("--png", action="store_true", help="also render PNGs with Graphviz, if installed")
    a = ap.parse_args(argv)

    if a.cmd in ("validate", "diagram"):
        onto = load(a.ontology)
        errs = validate(onto)
        for e in errs:
            print(" -", e, file=sys.stderr)
        if a.cmd == "validate":
            print("Valid IndustroML ontology" if not errs else "Invalid ontology", file=sys.stdout if not errs else sys.stderr)
            return 2 if errs else 0
        if errs:
            return 2
        for f in write_diagrams(onto, a.out_dir, a.rankdir, a.png):
            print(f)
        if a.png and not shutil.which("dot"):
            print("Graphviz (dot) not found: wrote .dot and .mmd only", file=sys.stderr)
        return 0

    model = load(a.model)
    onto = resolve(model, a.model, load(a.ontology) if a.ontology else None)
    if onto is None:
        print("The model has no ontology; pass --ontology", file=sys.stderr)
        return 2
    errs = validate(onto)
    if errs:
        for e in errs:
            print(" -", e, file=sys.stderr)
        return 2
    if a.cmd == "check":
        rows = check(model, onto)
        for x in rows:
            print(f"{x['multiplicity']:4s} {x['domain']:11s} {x['relation']}  ({x['connections']} connections)")
            for b in x["problems"]:
                print(f"     ! {b}")
        print(summary(rows))
        return 1 if any(x["problems"] for x in rows) else 0
    new, report = instantiate(model, onto)
    _dump(new, a.out)
    for x in report:
        print(f"{x['relation']:28s} {len(x['pairs']):4d} pairs  {x['connections_created']:4d} new connections  "
              f"{x['interfaces_created']:4d} new interfaces  {x['how']}")
        for b in x["problems"]:
            print(f"     ! {b}")
    print(f"Wrote {a.out}")
    return 1 if any(x["problems"] for x in report) else 0


if __name__ == "__main__":
    sys.exit(main())
