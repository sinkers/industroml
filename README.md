# IndustroML

**One schema for a plant, across every engineering domain that has to agree
about it.**

<p align="center">
  <img src="examples/outputs/diagram_electrical.png" alt="The Ravenbrook example rendered as an electrical single line: transformer to main switchboard to MCC to VFD, with each cable labelled with its CSA, cores, insulation, length and installation method" width="100%">
</p>
<p align="center"><sub>One model, filtered to the electrical domain and rendered. The same file also produces the P&amp;ID, the network diagram and the control loops.</sub></p>

An electrical engineer, a mechanical engineer, a controls engineer and a network
engineer describe the same building four times, in four tools, and reconcile
them in meetings. IndustroML is a markup language that lets them describe it
once — containers, assets, interfaces and connections — so that a pump is one
object with a power feed, a pipe, an I/O point and a network address rather than
four unrelated drawings of a pump.

It is a **text format**, which is the whole point: it diffs, it reviews, it
validates in CI, and an agent can write it.

---

## Where this sits

IndustroML is the interchange format for
**[SD-DC](https://github.com/sinkers/sd-dc)**, an agentic stack for data centre
design. There, the model is the thing that cable sizing, pipe routing, costing,
CFD and containerised CAD agents all read and write, so that no tool has to
invent a format to talk to the next one.

```mermaid
flowchart LR
    A["a human draws"] --> IR
    B["a model reads<br/>a drawing"] --> IR
    C["an agent composes<br/>from a brief"] --> IR

    IR[("<b>IndustroML</b>")]

    IR --> T1["cable sizing"]
    IR --> T2["pipe routing"]
    IR --> T3["costing"]
    IR --> T4["CFD · twins"]
    IR --> T5["CAD · drawings"]

    T1 --> IR
    T2 --> IR
    T3 --> IR
```

Nothing about the format is data-centre specific. The worked examples here are a
water treatment plant and a wastewater plant, because those exercise all five
domains harder than a data hall does.

---

## The object model

Four lists, and that is the entire format.

| | What it is | Examples |
|---|---|---|
| **containers** | Physical or logical groupings. They nest. | site, building, room, area, skid, cabinet, rack, tray, pipe_rack, conduit |
| **assets** | The equipment. Each belongs to one container. | transformer, switchboard, pump, heat_exchanger, PLC, firewall, gas_detector |
| **interfaces** | The ports on an asset. Each has a domain and a medium. | `P1.SUC`, `MSB1.FEED-MCC1`, `PLC1.AI1` |
| **connections** | What joins two interfaces, and how it gets there. | cable, pipe, data_link, io_link |

Five domains: **electrical**, **mechanical**, **data**, **control**, **safety**.
Around 150 asset kinds, 14 media and 4 connection types, all closed enumerations
— so a validator rejects a typo instead of passing it downstream to a tool that
will silently ignore it.

```yaml
meta:
  format: IndustroML
  version: "0.1"
  site_name: Ravenbrook Water Plant
  units: { length: m, diameter: mm, pressure: bar, voltage: V, current: A, power: kW }

containers:
  - { id: SITE,     name: Ravenbrook Site, type: site }
  - { id: BLD-MCC,  name: MCC Room,        type: room, parent: SITE }

assets:
  - id: MSB1
    name: Main Switchboard 1600A
    domain: electrical
    kind: switchboard
    container: BLD-MCC
    attributes: { voltage_v: 415, current_a: 1600 }

  - id: BRK-VFD1
    name: Breaker for VFD P1
    domain: electrical
    kind: breaker
    container: MCC1          # an asset, not a container — see Enclosures
    attributes: { rating_a: 125, curve: C, breaking_capacity_ka: 25 }

interfaces:
  - { id: MSB1.FEED-MCC1, asset: MSB1, name: Feeder to MCC1,
      domain: electrical, medium: ac_lv_3ph, attributes: { current_a: 800 } }

connections:
  - id: C-MSB1-MCC1
    type: cable
    from: MSB1.FEED-MCC1
    to: MCC1.IN
    route: [TRAY-A1, TRAY-A2, RISER-3]
    attributes: { csa_mm2: 185, cores: 4, insulation: XLPE, length_m: 15, method: tray }
```

### Where things are on the drawing, and what each port does

Optional, and only for models that need them:

- **`schematic` on an asset:** `{at, size, rotation}`, where it sits on a
  P&ID or SLD.
- **`schematic` on a connection:** `{path}`, the route it takes.
- **`meta.schematic`:** the units and source drawing those numbers come
  from.
- **`role` on an interface:** `in`, `out`, `supply`, `return`, `suction`,
  `discharge`, `tap`, `vent`, `drain`, `a`, `b`. Tools then don't have to
  guess what a port is from its name.
- **Kinds:** `tee` and `flexible_connection` are asset kinds, so a pipe
  network read from a drawing has somewhere to put its junctions and
  bellows.

### The two fields that earn the format

**`route`** turns a connection from a line on a diagram into a physical object.
`route: [TRAY-A1, TRAY-A2, RISER-3]` is simultaneously an electrical fact, a
geometric fact, and a quantity on a bill of materials. It is what lets a sizing
tool hand a length to a costing tool and a bundle to a tray-fill tool without
anyone inventing a second format in between.

**Scoped interfaces.** An interface id is `ASSET.PORT`, so a connection names
exactly which port it lands on. No positional convention, no "the first
connection is the incomer".

### Enclosures

Some assets contain other assets: a breaker lives *inside* its MCC, not beside
it. So an asset's `container` may name either a container or an **enclosure
asset** — `switchboard`, `mcc`, `distribution_board`, `panelboard`,
`busbar_section`, `hmi_panel` or `fire_alarm_panel`.

The alternative is modelling every switchboard twice, once as the asset it is
and once as a shadow cabinet to put things in, and then keeping the two in step
forever.

### Connections cross domains

The common case, not the exception. A pipe ends at an inline flow transmitter
whose process port is mechanical but whose device is control. A data link runs
from a PLC to a switch. The validator permits the crossings that are real and
rejects the ones that are not:

| Connection | May join |
|---|---|
| `cable` | electrical, control, data, safety |
| `pipe` | mechanical, control, safety |
| `data_link` | data, control, safety |
| `io_link` | control, electrical, mechanical, safety |

---

## Ontologies: what connects to what, written once

A model says *this* transformer feeds *that* power train. An ontology says
*every* transformer feeds exactly one power train, at 415 V, by cable, on its
`lv` port. Write the rule once and a tool can check a model against it, or
generate the connections of a model whose assets exist but whose wiring does not.
New in v0.2, and additive: a v0.1 model is a valid v0.2 model.

```yaml
meta: { format: IndustroML-Ontology, version: "0.2", name: Yard plant }

classes:
  - { id: transformer, name: Transformer, kinds: [transformer] }
  - { id: power-train, name: Power train, kinds: [ups] }
  - { id: fw-pumps,    name: Facility water pump plant, kinds: [pump], labels: [facility-water] }
  - { id: hall-inlet,  name: Hall busway inlet, points: [INLET-N1, INLET-N2] }

relations:
  - id: tx-lv
    domain: electrical
    from: transformer
    to: power-train
    multiplicity: "1:1"          # read from : to. 1:1, 1:N, N:1 or N:M
    type: cable                  # connectionType, closed
    medium: ac_lv_3ph            # medium, closed
    connector: low_voltage       # master catalogue connector, closed
    kind: LV-5000A               # the project's own link kind: a cable make-up, a pipe spec. Open
    service: "LV 5,000 A"        # free label
    from_port: lv                # interface ASSET.lv; {n} numbers several: in{n}
    to_port: tx
    from_role: out               # interfaceRole, closed
    to_role: in
    assign: nearest              # nearest | balanced | ordinal | explicit (+ pairs)
    routed: true                 # false: recorded and checked, not routed or costed
```

**A class** is a named set of assets. An asset is a member when it meets every
filter given — `kinds` (from the master catalogue), `labels` (it carries all of
them), `containers` (it sits in one, at any depth) — or is named in `assets`.
`points` add named terminals: in a model, the id of an asset or of one interface
(the connection then lands on exactly that port); a tool with no model, such as a
site-placement engine, resolves them to its own named locations. `min` is the
fewest members a model may have. `where` and `note` only group and annotate the
diagrams.

**A relation** joins two classes in one of the five **domains** and carries the
same closed enumerations as a model — connection `type`, `medium`, interface
roles — so a typo is rejected, not passed on. A cable relation in the mechanical
domain is rejected for the same reason a cable between two pipe flanges is.

### Where it lives

Usually in its own document, which models reference by path:

```yaml
# model.yaml
meta: { format: IndustroML, version: "0.2" }
ontology: ../ontologies/yard_plant.yaml
```

An ontology is a rule for a family of designs, not a fact about one of them.
Ten layout options for one site, or every site built to one reference design,
share it, the way a project catalogue is shared, and a change to it is one diff
that every model is re-checked against. It is also what a tool with no
IndustroML model reads: a layout engine pairs plant from it before any model
exists. So the separate document (`meta.format: IndustroML-Ontology`) is the
normal form. `ontology:` may instead hold the classes and relations inline, for
a self-contained model or a one-off.

Both validate against `industroml.schema.json`: a model against the root, an
ontology document against `#/$defs/ontologyDocument`. `validate_industroML.py`
picks the right one from `meta.format`.

### Check, instantiate, draw

```bash
python3 ontology.py validate examples/ontologies/gb300_50mw_yard.yaml
python3 ontology.py check       model.yaml [--ontology ONTOLOGY]   # exit 1 if a relation fails
python3 ontology.py instantiate model.yaml [--ontology ONTOLOGY] --out wired.yaml
python3 ontology.py diagram     examples/ontologies/gb300_50mw_yard.yaml out/ --png
python3 generate.py examples/ontologies/gb300_50mw_yard.yaml --ontology-out out/
```

**check** reads the model's connections and reports each relation as holding or
failing at its multiplicity: a class with no member, a member left unconnected, a
"one" end with two partners, a member without the named interface, a class under
its `min`. A connection counts for a relation when its type matches, it lands on
the named ports or roles, and any `attributes.relation` it carries names this
relation. The summary reads `13 relations hold, 364 connections`, or lists every
problem.

**instantiate** generates the connections, and any interfaces they need (id
`ASSET.port`, with the relation's domain, medium and role), tagging each with
`attributes.relation`. Running it twice adds nothing. Pairing:

| `assign` | Pairs |
|---|---|
| `nearest` (default) | least total rectilinear distance between `schematic.at` positions, by optimal assignment |
| `balanced` | as nearest, with every "one" end taking an equal share |
| `ordinal` | by id in natural order, the k-th share of one class to the k-th of the other |
| `explicit` | the `pairs` listed |

N:M joins every member to every member. Assets that both carry
`attributes.group` pair only within the group. IndustroML assets need not have
positions; when any member of a `nearest` or `balanced` relation has no
`schematic.at`, pairing falls back to `ordinal` and the report says so.

**Diagrams** are one entity-relationship diagram per domain, each relation drawn
with its multiplicity in crow's foot notation, not a count. Graphviz `.dot`
(and `.png` if `dot` is installed) and a Mermaid `erDiagram` `.mmd`.

<p align="center">
  <img src="examples/outputs/ontology/ontology_electrical.png" alt="Electrical ontology of a 50 MW hall: utility to MV switchboard to transformer to power train to hall busway inlet, and generator to power train, each line end marked one or many" width="100%">
</p>

`examples/ontologies/gb300_50mw_yard.yaml` is the worked example: the yard plant
of a synthetic 50 MW liquid-cooled hall, 15 classes and 13 relations across the
electrical, mechanical and data domains. It is the same ontology the
[SD-DC](https://github.com/sinkers/sd-dc) site-placement tool reads to pair yard
plant in a layout search, and the tests build its plant and show both tools agree:
172 routed connections, and 364 with the two unrouted supply relations.

---

## Quick start

No dependencies for JSON models. YAML needs PyYAML; full schema validation
needs `jsonschema`. Both are in `requirements.txt` and both are optional.

```bash
pip install -r requirements.txt          # pyyaml, jsonschema

# validate
python3 validate_industroML.py examples/models/ravenbrook_site.yaml
# -> Valid IndustroML ✅

# render — Mermaid, PNG, an HTML tree, and node/edge JSON
python3 generate.py examples/models/ravenbrook_site.yaml \
    --out diagram.mmd \
    --domains electrical \
    --html components.html \
    --export-graph-json graph.json \
    --catalog catalog/master_catalog.yaml

# everything, for every domain filter, in one go
bash examples/generate_examples.sh --skip-png
bash examples/generate_examples.sh --renderer mermaid-cli   # …with PNGs
```

`validate_industroML.py` exits 0 valid, 1 on schema errors, 2 on referential
errors — so it drops into CI as-is.

---

## Filtering by domain

The same model, rendered four ways. This is the argument for one file: the
mechanical engineer and the network engineer are looking at the same object
graph, not at two drawings that were true on different Tuesdays.

<table>
<tr>
<td width="50%"><img src="examples/outputs/diagram_mechanical.png" alt="The mechanical view: tank to gate valve to pump, each pipe labelled with material, DN, schedule, length and service"></td>
<td width="50%"><img src="examples/outputs/diagram_data_control.png" alt="The data and control view: PLC, ADC, sensor and network switch with their links"></td>
</tr>
<tr>
<td align="center"><sub><code>--domains mechanical</code></sub></td>
<td align="center"><sub><code>--domains data,control</code></sub></td>
</tr>
</table>

Connector colours follow the convention: **black** low-voltage electrical,
**red** high-voltage, **green** data, **blue** fluid.

---

## Formal drawings

The same model also prints as formal engineering drawings: an electrical
single line diagram and a P&ID, as DXF for CAD, PDF to issue and PNG to
review. Each comes on an ISO sheet with a zoned border, a title block filled
from `meta.drawing`, a revision table, notes and a legend of the symbols used.

```bash
python3 -m drawings examples/models/dc_hall_demo.yaml --out out/
```

<p align="center">
  <img src="examples/outputs/drawings/dc_hall_demo_sld.png" alt="Generated single line diagram of an invented data hall" width="100%">
</p>

Symbols follow IEC 60617 / AS/NZS 1102 for the SLD, and ISO 10628-2 and
ISA-5.1 for the P&ID. Each symbol is a DXF block with attributes, and each
layer carries its colour, linetype and lineweight. See
[`drawings/README.md`](drawings/README.md) for what each model element becomes
on the drawing.

---

## What is here

| | |
|---|---|
| `industroml.schema.json` | JSON Schema 2020-12. The normative definition. |
| `validate_industroML.py` | Schema validation plus the referential and domain checks a schema cannot express. Reads JSON or YAML, models or ontology documents. |
| `ontology.py` | Ontologies: validate, check a model against one, instantiate a model's connections from one, draw one. |
| `generate.py` | Model → Mermaid, PNG, HTML tree, tree JSON, graph JSON. Domain filters, catalogue enrichment, icon mapping. |
| `catalog/` | Master catalogue of element types with default attributes, typical interfaces and icon keys; `icon_map.yaml`; SVG icons across all five domains. |
| `examples/models/` | Worked models — water plants, data centre halls, a reference electrical design. All validate. |
| `examples/ontologies/` | Ontology documents. `gb300_50mw_yard.yaml` is the yard plant of a synthetic 50 MW hall. |
| `examples/outputs/` | Generated artefacts, regenerated by `generate_examples.sh`. |
| `ui/` | A Next.js 15 / React 19 editor: filtered tree view, add / edit / clone / delete, form validation. `npm test` runs 49 Jest tests across 7 suites. |
| `extract/` | Extraction helpers for turning documents into models. |
| `drawings/` | Model → formal DXF single line diagrams and P&IDs, with PDF and PNG prints. `python3 -m drawings MODEL`. |

### The catalogue

`catalog/master_catalog.yaml` defines each element type once — its domain, kind,
label, default attributes, typical interfaces and an icon key. A **project
catalogue** is a subset of it, so an editor offers a designer the twenty types
this job actually uses rather than all 150.

Icon keys are opaque (`sld:transformer`, `pid:pump`, `net:switch`, `ctrl:plc`)
and resolved through `catalog/icon_map.yaml`, so a renderer can swap symbol sets
without touching a model. The bundled SVGs are simple placeholders. Curated
sources worth substituting:

- Mechanical P&ID — <https://blog.projectmaterials.com/category/epc-projects/engineering/pid-symbols-list/>
- Electrical single-line — <https://symbols.radicasoftware.com/229/single-line-symbols>
- Networking — <https://github.com/DukeNuke3D/ntwrk-clean-and-flat>

---

## Status and gaps

v0.2, and honest about it. v0.2 adds ontologies and nothing else; every v0.1
model is still valid.

- **No geometry.** Assets have no pose and no extent; a `route` is a list of
  names, not a polyline. This is the gap between a model that *describes* a
  plant and one that *compiles* to a building, and it is the next piece of work.
- **The editor does not round-trip.** The UI loads sample data; file upload,
  export and validation against the full schema are specified in §7 of the
  original spec and not wired up.
- **Enclosure assets are not drawn as enclosures.** The validator accepts a
  breaker inside an MCC; `generate.py` still renders it as a loose node rather
  than nesting it in a subgraph.
- **No ID schema generator.** The spec calls for a naming convention that can
  mint ids across a model; it is not implemented.
- **`meta.units` is documentation.** Nothing converts. Attribute names carry
  their units by suffix (`length_m`, `dn_mm`, `csa_mm2`) and that is the only
  thing actually enforced — by convention, not by code.
- **One version, no migrations.** `meta.version` is checked to be well-formed;
  the only use made of it is that an ontology needs 0.2 or later.
- **Ontology pairing is only as good as the positions.** `nearest` reads
  `schematic.at`, which is a drawing coordinate, not a site position. Until assets
  carry geometry, plan-accurate pairing belongs to a layout tool and the model
  should record its result.

### Recently fixed

The examples shipped broken for a while; they do not now.

- The validator could not read YAML, which is what every example is written in.
- Assets inside enclosure assets were rejected, which made a breaker in an MCC
  unrepresentable.
- Every cross-domain connection was reported as an error: the code that was
  meant to allow bridges ran *after* the error had already been appended, and
  its body was `pass`.
- An unknown connection type passed the referential checks silently.
- `generate.py` emitted a literal `\n` into Mermaid labels, which rendered as
  the two characters in every diagram.
- `generate_examples.sh` broke on any path containing a space.

---

## Contributing

The schema is the contract. If you add an asset kind, a medium or a connection
type, add it to `industroml.schema.json`, to `catalog/master_catalog.yaml` with
an icon key, and to an example that exercises it — and make sure
`validate_industroML.py` still passes on every example. An ontology class or
relation that names a kind, medium, domain or connector uses the same lists.

## Licence

**No licence file yet**, which means default copyright applies and you have no
rights to reuse this beyond what the law gives you. That is an oversight rather
than a position; raise an issue if you need it resolved.

The bundled placeholder icons are original. The symbol sources linked above are
other people's work and are linked, not vendored — nothing scraped is published
from this repository.
