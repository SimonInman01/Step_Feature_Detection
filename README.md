# STEP feature interpreter (AP203 / AP214 → Feature Parameter Store → DSTV NC1)

Implements the initiative in `step-file-interpreter-initiative-v4.md`: read MCAD STEP
solids, match each cross-section to the Master Catalogue within ±0.5 mm, recognise
machining features into one parameter store, flag everything unresolved as
**Pending / Needs Attention**, validate against paired NC1 files, and export NC1.

Pure Python 3.8+, standard library only. No install, no build, no geometry kernel.

The Master Catalogue is kept in a separate private repository (`Catalogue`). Clone it
into `catalogue/` before running:

```bash
git clone https://github.com/SimonInman01/Catalogue.git catalogue
```

Paired validation jobs are client data and are not in this repository. List yours in
`tools/jobs.local.json` (shape: `tools/jobs.example.json`).

```bash
python3 -m stepfr interpret "path/to/part.stp" -o out
python3 -m stepfr validate "job/STEP/model.stp" "job/NC" -o out
python3 tools/import_master_library.py "catalogue/source/Master_Library 3.xlsx" \
    --properties catalogue/source/conversions/Master_Library.xlsx      # builds catalogue/sections.json
python3 tools/regression.py            # jobs from tools/jobs.local.json; --all adds slow ones
python3 tools/sweep.py SAMPLES_DIR     # every solid in a folder of STEP files -> out/sweep.csv
```

`interpret` writes `out/<name>/parts.json` (the store), `marks.csv` (identical solids
grouped, with status), `attention.csv` (the Pending queue, one row per reason) and
`nc/<mark>.nc1` for every **ready** mark. `--allow-pending` also writes review copies
named `*.NOT-FOR-MANUFACTURE.nc1` with the reasons as `**` comment lines.

## How it works, one module per step

| Step | Module | What it does |
|---|---|---|
| Read | `stepfr/p21.py` | ISO 10303-21 parser: records read once, arguments parsed lazily, complex entities supported. |
| B-rep | `stepfr/brep.py` | Solids → faces → loops → sampled edges, in mm. `CONVERSION_BASED_UNIT` (INCH) always beats a co-present `SI_UNIT`. Faces that can't be read are reported, never dropped. |
| Frame & section | `stepfr/section.py` | The long axis is the direction with the most lateral area, and the longest wins ties. Slices at nine stations, and the most common slice is the nominal section, so copes don't distort it. Templates for I, U, L, T, RHS, CHS, round and plate. Plates get their own frame, from the minimum-area rectangle of the plate face. |
| Catalogue | `stepfr/catalogue.py` | ±0.5 mm on every key dimension the Master Catalogue carries. Anything outside is Pending, with the nearest entry and each deviation. Size picks the product (the chosen country's own products first, default UK, then the closest). The radius then decides between same-size products. A product with no radius in the catalogue never stands in for a same-size one whose radius was checked and failed: the part goes Pending ("size matches X but the corner radius does not"). Ties the radius cannot settle are written on the part (`stock.catalogueNotes`, `catalogueAlternatives`, `radiusRule`). |
| Features | `stepfr/features.py` | **Holes**: concave cylinders square to a DSTV face, coaxial faces split per wall, countersinks from coaxial cones, near-square holes accepted only if drift across the material is ≤ 0.1 mm. **Outer contours**: profiles by silhouette scan per face; plates read exactly from the face loop, arcs kept as radii. **Inner contours**: non-hole loops of a plate. **Residue**: every face not explained by stock, a feature or a square through-cut makes the part Pending. |
| Store & export | `stepfr/pipeline.py`, `stepfr/nc1.py` | Part model schema `stepfr.partmodel/1.1`, the 1.0 shape from the earlier work plus `status` and `attention[]`. NC1 output for ready parts only. |
| Validation | `stepfr/validate.py` | Pairs each reference NC1 with STEP solids using the NC header dimensions: measured h, b, tf, tw within 0.6 mm and length within 0.5 mm for profiles (never the designation text, which varies, e.g. `RHS100*50*5` / `RHS100*50*5.0`); thickness and outline size for plates. Then compares holes (±0.5 mm) and contours (point-to-outline, both directions) under every rigid motion of the stock box. Mirrors are scored separately and reported as `MIRRORED`, never as a match. |

## Conventions learnt from the reference NC1 (do not change without re-running validation)

- Angles: y is measured from the heel, v is the longer leg, and (x, v, u) has a fixed handedness. Equal-leg angles can't reveal the handedness; unequal ones in Job B fixed it.
- RHS: each wall's face slab includes the outer corner radius, or the outline comes out short by (r − t). v is the front wall (towards the viewer, z = b) and h the back. The other way round mirrors side-wall holes, which Job C caught.
- AK column 3 (radius): the exporter writes either a rounded *corner* (tangent point, corner, tangent point, both tagged with r) or an arc from this point to the next. The sign follows the material: negative bulges into the part. Contours are traversed both ways round in the reference set.
- Block codes start in column 0. Header values such as `RO`, `SO` and `C` are indented and must not be read as blocks.
- Plates: the exporter's plate x-axis is its own modelling choice, so plates are compared free of in-plane rotation and flip.
- Tekla exports CHS as an *unrolled plate* (code B). These references are reported "not comparable"; tube features are Pending anyway.

## Results (December 2026)

| Paired job | References | Comparable | Match | Notes |
|---|---|---|---|---|
| Job A (Tekla STEP) | 495 | 371 | **91.6%** | 76 references have no STEP solid of that size; 48 are unrolled CHS |
| Job B (Tekla STEP) | 738 | 573 | **93.0%** | 73 not in the STEP; 92 unrolled CHS |
| Job C (29 Tekla STEP files) | 2861 | 2612 | **83.5%** | NC dated 31 Oct, STEP 4 Dec: ~300 plates are plain rectangles in the NC but notched in the STEP. Looks like a model revision, not a recognition error |

No part in any job is reported MIRRORED.

Most remaining differences are the STEP and NC disagreeing at source. For example, a reference with 14 holes where the STEP solid has none, or an RHS drilled through both walls in the NC but cut through one wall in the STEP. Each is listed in `out/<job>.validation.csv`.

The three paired jobs give the same results with the Master Library as with the NC1-derived stand-in.

All 73 MCAD sample files (Inventor, SolidWorks, Solid Edge…) process without crashing: 5,319 solids. With the Master Library and its radii, **2,281 are ready, 3,038 pending**; with the stand-in it was 1,345 / 3,974. 940 solids moved from Pending to ready; 4 moved back (SHS modelled with Tekla-style 1.25t corners in a non-Tekla file). Those have no paired NC1 yet, so they are not validated. Per-solid results go to `out/` (not in git).

## Known gaps (each one leaves the part Pending, never silently wrong)

1. **Master Catalogue**: `Master_Library 3.xlsx` (27,270 products, 5 Dec) for sizes, names and mass. Columns Q–X (radii, flange slope, hole gauges, area, surface per metre) come from `Master_Library.xlsx` in `Catalogue conversions.zip` (19 Nov). The two are joined on shape group, process and size, because product codes were renumbered between versions (832 codes point to different products). 134 sizes whose properties disagree within the older file are left without properties rather than guessed.
   - **Radius** = Radius 1 (root radius for open sections, outside corner for hollow). Rectangular and square hollow sections take the corner from the product standard:
     - EN 10219-2 (cold-formed): 2t for t ≤ 6, 2.5t up to 10, 3t above, accepted anywhere in the permitted range (1.6–2.4t / 2.0–3.0t / 2.4–3.6t).
     - EN 10210-2 (hot-finished): 1.5t.
     - Other standards (ASTM A500, AS/NZS 1163, JIS, GOST…): no rule has been given yet. They keep the workbook's Radius 1 if any; otherwise the radius is not checked and the part says so.
   - **Paint** = Surface per metre ÷ 1000 (m²/m), written to the NC1 header. It is blank (0) where the workbook has no surface.
   - **Tekla hollow sections are modelled with r = 1.25t** (e.g. 7.88 mm for a 6.3 wall), which fits neither standard. Agreed 5 Dec 2026: **accepted for files whose STEP header names Tekla**. The part records `radiusRule: "Tekla 1.25t"` and a note. Between same-size products, the one whose standard radius is nearest wins, which is the hot-finished product, matching the Tekla NC1 designations (`SHS150*150*6.3`). At small walls (e.g. 5 mm) both standards are equally near, so the part carries a "same nominal size" note. Files from other systems get no such allowance.
   - **Suspect rows**: 2,257 rows in `Master_Library 3.xlsx` have a wall or thickness impossible for their size, almost all GOST names split wrongly (`PK10X0.8_32931_2015` read as wall 2015, `L20X4_8509_93` as 93). They are never matched; they are listed by `suspect` in `catalogue/sections.json`.
   - 71 rows with a missing key dimension are never matched. Tapered-flange sections (IPE / UPN type) are not recognised yet. The flange slope is now in the catalogue, ready for that. The library has no 12.7 mm or 24 mm plate.
2. Tube features (saddles, tube end cuts), weld preparations and bevels, folded plates, slots and counterbores, and markings are detected as residue but not yet recognised.
3. Profile contours are polylines: arcs from copes are sampled, not written as DSTV radii (plates do write radii).
4. IFC (EM.11) export is not started.
5. The radius sign for plain arcs (as opposed to corner-form) is only weakly evidenced: few occur in the reference set.
6. Feature naming follows the schema from the earlier work (hole, outerContour, innerContour, endCut, notch…). It has **not** been checked against the existing IFC feature-detection library the initiative names; that library wasn't available here.
