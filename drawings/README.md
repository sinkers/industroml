# Drawings

Formal electrical single line diagrams and P&IDs, generated from an
IndustroML model as DXF for CAD, PDF to issue, and PNG to review.

```bash
pip install -r requirements.txt            # ezdxf and matplotlib
python3 -m drawings examples/models/dc_hall_demo.yaml --out out/
python3 -m drawings MODEL --sld            # only the SLD
python3 -m drawings MODEL --pid --no-plot  # only the P&ID, DXF only
python3 -m drawings MODEL --flat           # plain DXF for FreeCAD
python3 -m drawings MODEL --sheet A3       # every sheet A3, scaled to fit
```

<p align="center">
  <img src="../examples/outputs/drawings/dc_hall_demo_sld.png" alt="Generated single line diagram of an invented data hall: HV supply and ring main unit, two transformers and generators through transfer switches, A and B main switchboards with a bus tie, UPS, critical boards, PDUs and a static transfer switch" width="100%">
</p>
<p align="center">
  <img src="../examples/outputs/drawings/dc_hall_demo_pid.png" alt="Generated P&ID of an invented chilled-water loop: two chillers to a supply header, three CDUs to a return header, an air separator and expansion vessel, two pumps back to the chillers, with valves, strainers and instruments" width="100%">
</p>

The examples are in `examples/outputs/drawings/`. The data hall is invented
(`examples/tools/make_dc_demo.py` writes it).

## What is on a sheet

- **Sheet.** The smallest of A3, A2, A1 or A0 landscape the diagram fits at
  full size. ISO 5457 border with a filing margin and lettered and numbered
  zones. A diagram too big for A0 is scaled to fit and the scale box says so.
- **Title block.** Bottom right, filled from the model's `meta.drawing`
  (client, project, number, drawn, checked, approved, status) and
  `meta.revisions`. Missing fields stay blank. Nothing is invented.
- **Revision table, notes and legend.** The legend lists only the symbols
  and line styles that sheet uses. The last note names the model file and
  its SHA-256, so a sheet can be traced back to the model that made it.

## Sheets in a set

A drawing that won't fit one sheet at a readable size is split, the way a
drafter would split it. Sheets are numbered across the set (`3 OF 10`), and
the drawing number takes a sheet suffix (`-03`).

- **SLD.** A *final board* is one whose circuits all end at loads. Each
  final board gets its own sheet, and its supplies arrive at off-sheet
  connectors ("FROM MSB-A F-MECH, SHEET 1"). Everything above the final
  boards goes on an overall sheet, with "OUTGOING CIRCUITS: SEE SHEET n"
  under each final board's busbar. If the overall sheet would still print
  below 0.6 scale, each main board (one fed straight from a transformer or
  generator) gets a sheet of its own, with its supplies, its busway or load
  feeders, and onward connectors ("TO MSSB-A IN, SHEET 5") to boards on
  other sheets. By default the SLD splits when a single sheet would need
  A0; `--split always|never` overrides that.
- **P&ID.** Separate systems (two independent CHW loops, say) are drawn in
  their own bands. With `--sheet`, if the combined sheet would print below
  0.6 scale, each system gets a sheet, named after its plant ("SYSTEM CH-1,
  CH-2").

## SLD

Symbols follow IEC 60617 (AS/NZS 1102). Supply is at the top and load at the
bottom; one line is a three-phase circuit.

| In the model | On the drawing |
|---|---|
| switchboard, mcc, distribution_board, panelboard | Busbar in a dashed enclosure, tag and rating at top left |
| A board interface with `device` (acb, cb, mccb, mcb, fuse, switch_fuse, isolator) or a current rating | That protective device on the feeder at the busbar, labelled with rating, poles and kA |
| breaker, fuse, isolator, CT or meter with one cable in and one out | Drawn inline on the feeder |
| transformer, generator, UPS, VSD, ATS, STS, RMU, PDU, motor | Its symbol, with tag, rating and voltage |
| Any other asset fed by a cable (chiller, CDU) | A labelled equipment box |
| A cable | A line, with id, construction (runs, cores, size, conductor, insulation, earth), length and method written beside it |
| A cable over 1 kV, or on an `ac_hv_3ph` interface | The HV layer, in red |
| A node fed from two places (ATS, STS, dual-input UPS) | Drawn under its nearest supply; the other feed is routed across to a second input |
| A generator that only feeds an ATS | Drawn beside the transformer, a level above the ATS |
| A cable between two boards that each have a supply, `tie: true`, or a port named `TIE` | A bus tie between the busbars |

## P&ID

Symbols follow ISO 10628-2 and instrument bubbles follow ISA-5.1. Flow runs
left to right.

| In the model | On the drawing |
|---|---|
| pump, chiller, CDU, tank, expansion vessel, air separator, heat exchanger, dry cooler | Its symbol, in columns in the order of flow |
| header | A heavy vertical bar, inlets on the left and outlets on the right |
| valve (`valve_type`: gate, globe, ball, butterfly, check, control), strainer, filter, orifice plate, with one pipe in and one out | Drawn inline on the line, in the order the model connects them, tagged below |
| A transmitter on the end of a pipe | An ISA bubble on a tapping line, with letters and loop number from its tag (`TT-101` → TT 101) |
| A pipe | A line with a flow arrow and a line number, `DN-service-id` or the connection's `line_number` |
| `service` (CHWS, CHWR, …) | A layer per service, `P-LINE-CHWS`, coloured so supply and return can be followed |
| A closed loop | Cut where it returns to the chillers (or tanks or dry coolers), with the return drawn along the bottom |

### Drawn where the model says

If every asset on a pipe has a `schematic` placement, the P&ID isn't laid
out at all. Each asset is drawn where the model says:

- **Equipment:** its symbol scaled into `schematic.size`.
- **Valves and fittings:** turned by `schematic.rotation`.
- **Tees** (`kind: tee`): drawn as nothing but the pipes meeting.
- **Assets on no pipe** (racks, say): a labelled outline.
- **Pipes:** each follows its connection's `schematic.path`, stopping short
  of the symbols at its ends. Pipe colour comes from its `service`.

A model read back from an existing drawing therefore keeps that drawing's
arrangement, and comes out in these symbols, tags and layers. Automatic
layout suits equipment-level models of tens of items. At reference-design
scale (hundreds of valves and tees) it produces spaghetti, and positions
are the answer.

```yaml
assets:
- id: NRV-1
  kind: valve
  attributes: {valve_type: check}
  schematic: {at: [12.0, 40.0], rotation: 0}
connections:
- id: L-101
  type: pipe
  from: PMP-1.DISCHARGE
  to: NRV-1.IN
  attributes: {service: CHWS}
  schematic: {path: [[13.5, 40.0], [12.0, 40.0]]}
```

Valve types drawn: `isolation`, `gate`, `globe`, `ball`, `butterfly`,
`check`, `control`, `control_3way`, `balancing`. Service layers are
coloured for CHWS/CHWR, HTWS/HTWR, TCSS/TCSR, CWS/CWR, HHWS/HHWR.

Clusters of placed assets more than 300 units apart in x go on separate
sheets. A sheet takes its title from the assets' `schematic.sheet` when they
have one; otherwise it is "IT ROOM" or "MECHANICAL", after its boards.

### Read back from an existing drawing

`importers/rd110` reads Schneider Electric's public RD110 one-line DXF into
a model with positions, and the SLD is redrawn in the same arrangement on
ISO sheets: the IT room on A0, the mechanical plant on A2. Each board is
drawn in a dashed enclosure, interlocked incomers are linked by an ATS, a
UPS is drawn as its enclosure with cables ending on it, busway stacks drop
into a rack-group box, and equipment fed from another sheet shows each feed
as "FROM <board> CB <breaker>". See
[its README](../importers/rd110/README.md).

<p align="center">
  <img src="../examples/outputs/drawings/rd110_elec_paris_sld_02.png" alt="Redrawn single line diagram of the RD110 mechanical plant: two transformers and generators feeding mechanical switchboards A and B, chillers and HT chillers, Galaxy VL UPS and the critical boards feeding CDUs" width="100%">
</p>

## The DXF

- **Format.** AutoCAD 2013 (AC1027), millimetres, drawn full size in model
  space. It plots 1:1 on the named sheet.
- **Symbols.** Blocks with attributes (`TAG`, `RATING`, `VOLTS`, `FUNC`,
  `LOOP`), so a value can be edited in CAD without exploding anything.
- **Layers.** Each layer carries colour, linetype and lineweight: `E-HV`,
  `E-LV`, `E-BUSBAR`, `E-ENCL`, `E-DEVICE`, `E-CABLE-TEXT`, `P-EQUIP`,
  `P-VALVE`, `P-LINE-<SERVICE>`, `P-LINE-TEXT`, `SHEET-*`.
- **`--flat`.** Explodes every symbol into plain lines and text. FreeCAD's
  DXF importer drops block attributes and text inside blocks; with `--flat`
  it imports cleanly.

## SVG for live overlays

`--svg` writes each sheet as SVG beside its DXF, PDF and PNG, for a web
page that shows the drawing and hangs live values on it:

```bash
python3 -m drawings MODEL --sld --svg --out out/
```

- **`<stem>.svg`.** The sheet as the PDF prints it: border, title block,
  legend, symbols, lines and text. Units are sheet millimetres
  (`viewBox="0 0 W H"`, origin top left, y down), and text is real
  `<text>`, so it is searchable and stays crisp when zoomed.
- **Groups.** Everything drawn for one model element is one group:
  `<g class="asset" data-asset=ID data-kind=KIND>` for an asset (breaker,
  board, busbar, transformer, UPS, generator, load, CDU, pump, chiller,
  valve) and `<g class="conn" data-conn=ID data-from=ASSET data-to=ASSET>`
  for a cable or pipe. A protective device drawn from a board's port, not
  from an asset, is `<g class="port" data-port=INTERFACE data-board=ASSET>`;
  an off-sheet connector is `<g class="offsheet" data-ref=ASSET
  data-sheet=N>`. The border, title block, revisions, notes and legend
  are `class="sheet-border"` and so on, with no model ids.
- **Label anchors.** Each tagged group has `data-anchor="x,y"` (sheet mm)
  and `data-label`, saying where a two-line value label (about 8 x 3.6 mm)
  fits without covering the symbol or any text or symbol near it.
  `right`: the label's left edge at the anchor, centred vertically
  (breakers); `left`: its right edge; `below`: its top centre (equipment);
  `above`: its bottom left (boards); `mid`: centred, at the middle of a
  cable or pipe run. On a crowded row the first choice is kept even if
  nothing is clear.
- **`<stem>_svg_index.json`.** The sheet's number, title, drawing number
  and viewBox, then each asset, connection and port with its id, kind,
  name, ratings from the model (`rating_a`, `trip_a`, `current_a`,
  `power_kw`, `power_kva`, `voltage_v`, `secondary_voltage_v`, `dn_mm`,
  `design_flow_ls`) and anchor.
- **`<model>_svg_map.json`.** The site map: every sheet, and for each
  asset, connection and port the SVGs it is drawn on, so a viewer (or a
  3D view) can jump from a component to its sheet. An SLD run and a P&ID
  run into the same folder add to one map.

Tees and other junctions are drawn as nothing but the pipes meeting, so
they have no group. The dashed ATS link between interlocked incomers
belongs to neither breaker and is left untagged. The tags live on the
canvas primitives (`Canvas.owner`); the DXF ignores them and is unchanged.

## Limits

- **Layout.** Automatic and reasonable, but no drafter. Cable text is placed
  beside its line without collision checks. P&ID line numbers avoid
  symbols, labels and headers, but on a crowded sheet one can still touch a
  line.
- **Missing from the model.** Port positions on equipment and protection
  settings, so neither is drawn.
- **Control.** Control loops beyond a bubble's tag (signal lines to the
  controller) aren't drawn yet.
