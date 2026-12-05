# Initiative: STEP File Interpreter (AP203 / AP214)

## 1. Executive Summary
This initiative aims to build a reliable **STEP File Interpreter** tailored for **MCAD detailers** working in mechanical CAD environments such as **Autodesk Inventor, SolidWorks, PTC Creo, and Siemens Solid Edge**. The solution will parse **ISO 10303 AP203 and AP214** STEP files, match extracted cross-sections against our **Master Catalogue** dimensions within a **±0.5 mm tolerance**, populate a unified **Feature Parameter Store** aligned with our existing feature detection library, flag any unrecognised items as **Pending / Needing Attention**, validate outputs against reference **NC (DSTV)** files, and export machine-ready **`.nc`** or **`.ifc` (EM.11)** files.

---

## 2. Target User Base & Workflow Context
* **Primary Users:** MCAD detailers and fabrication engineers exporting parts and assemblies from mechanical CAD platforms (**Inventor, SolidWorks, Creo, Solid Edge**, etc.).
* **Why This Matters:** Unlike dedicated structural BIM tools (e.g., Tekla Structures or Advance Steel) that natively export rich `.nc` or structural `.ifc` metadata, MCAD systems typically export generic Boundary-Representation (B-Rep) solids via **AP203/AP214 STEP**. These exports strip away Master Catalogue identities and machining semantics, creating a bottleneck between MCAD design and CNC fabrication.

---

## 3. Problem Statement
Currently, there is no reliable mechanism to import **AP203/AP214 STEP** files directly into downstream machine applications. Key challenges include:
* **Loss of Catalogue Intelligence in MCAD Exports:** When detailers model frame members, structural sections, or profiles in Inventor, SolidWorks, Creo, or Solid Edge and export to STEP, the resulting B-Rep solids lack standardised profile designations and nominal dimensions.
* **Catalogue Mapping Failures:** Automated importers fail to match raw cross-sectional geometry reliably against Master Catalogue dimensions.
* **Feature Misinterpretation & Inconsistent Schemas:** Raw solid geometry does not explicitly define machining operations (holes, slots, copes, notches, bevels, scribes), and ad-hoc parsing risks diverging from existing feature parameter structures.
* **Silent Failures on Edge Cases:** Importers either fail outright or make unsafe assumptions when encountering non-standard geometry, rather than surfacing items for human verification.

---

## 4. Objectives & Scope
* **MCAD-Resilient STEP Ingestion:** Accurately parse AP203 and AP214 single-part and multi-body assembly exports across major MCAD kernels (Inventor, SolidWorks, Creo, Solid Edge).
* **Master Catalogue Dimensional Matching (±0.5 mm Tolerance):** Match extracted 2D cross-section profiles directly against **Master Catalogue dimensions** (depth, width, web/flange thickness, wall thickness, root radii) within a strict **±0.5 mm** dimensional tolerance.
* **Unified Feature Parameter Store:** Reuse our existing IFC feature detection library as the canonical data structure and naming convention for storing recognised feature parameters.
* **Exception Flagging (`Pending / Needing Attention`):** Any profile exceeding the **±0.5 mm** Master Catalogue tolerance or any feature that cannot be fully resolved against the feature library must be explicitly flagged as **Pending** and **Needing Attention** for user review rather than silently ignored or guessed.
* **Ground-Truth Validation:** Validate recognised Master Catalogue profiles and feature parameters against paired `.nc` files.
* **Multi-Format Export:** Provide seamless export to either **`.nc` (DSTV)** for direct CNC machine consumption or **`.ifc` (EM.11)** for structural steel detailing and BIM interoperability.

---

## 5. Technical Approach & Leverage of Prior Work

### 5.1 Master Catalogue Dimensional Matching (±0.5 mm Tolerance)
1. **Cross-Section Extraction:** Analyse primary extrusion axes and slice STEP B-Rep solids (accounting for end cuts, mitres, and copes so modified ends do not distort the base profile).
2. **Master Catalogue Lookup:** Compare measured cross-sectional dimensions (outer bounds, flange/web thicknesses, wall gauges, and root/corner radii) directly against the **Master Catalogue** using a **±0.5 mm** matching tolerance to assign the canonical profile designation.
3. **Tolerance & Exception Handling:** If any key cross-sectional dimension deviates by more than **±0.5 mm** from the Master Catalogue (e.g., bespoke folded sections, modelling inaccuracies, or non-catalogue geometry), mark the part's catalogue status as **Pending / Needing Attention** so the detailer can verify or assign it manually before export.

### 5.2 Reuse of Existing Feature Detection Library (Parameter Store & Naming)
We have already established proven feature-recognition capabilities for **IFC** geometry and validated those outputs using `.nc` files. This initiative builds directly on that foundation:
1. **Geometry Normalisation:** Convert AP203/AP214 B-Rep solids (normalising export nuances across Inventor, SolidWorks, Creo, and Solid Edge) into the internal solid/face-edge topology expected by our existing feature detection engine.
2. **Canonical Feature Parameter Store & Naming:** Adopt the **previous feature detection library** as the strict schema for both **parameter storage** and **feature naming conventions** (e.g., holes, slots, copes/notches, end cuts/mitres, web/flange openings, and layout/scribe markings). This guarantees downstream compatibility with existing `.nc` and `.ifc` writers without translation layers.
3. **Incomplete Feature Flagging:** Any geometric anomaly, partial feature, or ambiguous machining operation that cannot be fully resolved into the Feature Parameter Store is flagged as **Pending / Needing Attention** for operator review.

### 5.3 Validation Framework (STEP + NC Pairing)
To guarantee production-grade accuracy across MCAD exports, paired datasets will be used throughout development and QA:
* **Input Pair:** Sample AP203/AP214 `.stp`/`.step` files (exported from Inventor, SolidWorks, Creo, Solid Edge, etc.) paired with their corresponding ground-truth `.nc` files.
* **Automated Comparison:** Compare Master Catalogue matches and Feature Parameter Store entries directly against reference `.nc` blocks (`AK`, `IK`, `BO`, `SI`, `KA`, etc.).
* **Regression Suite:** Maintain the paired STEP/NC library as an automated benchmark to prevent regressions across different MCAD exporters and Master Catalogue definitions.

---

## 6. Input & Output Specifications

| Direction | Component / Format | Standard / Schema | Details |
| :--- | :--- | :--- | :--- |
| **Input** | `.step`, `.stp` | ISO 10303-21 (AP203 / AP214) | Single-part and multi-body assembly B-Rep geometry from Inventor, SolidWorks, Creo, Solid Edge, etc. |
| **Catalogue Lookup** | Master Catalogue | Internal Master Dimensions (**±0.5 mm**) | Exact dimensional matching of cross-sections against Master Catalogue definitions within a **±0.5 mm** tolerance |
| **Internal Store** | Feature Parameter Store | Existing Feature Library Schema | Canonical parameter structure and naming inherited from the previous IFC feature detection library |
| **Review State** | Exception Queue | `Pending / Needing Attention` | Flags any catalogue profiles outside **±0.5 mm** tolerance or partially recognised features for user resolution |
| **Validation Ref** | `.nc`, `.nc1` | DSTV-NC | Ground-truth machine data used for automated verification |
| **Output Option A** | `.nc` | DSTV-NC | Direct CNC fabrication output generated from verified Feature Parameter Store & Master Catalogue data |
| **Output Option B** | `.ifc` | IFC (EM.11 / Steel Detailing MVD) | Standardised structural steel exchange format |

---

## 7. Success Criteria
* **Master Catalogue Match Accuracy:** Reliable identification of structural/mechanical sections strictly via Master Catalogue dimensional matching within **±0.5 mm**, even when parts include complex end cuts or copes.
* **Schema Consistency:** 100% alignment between extracted STEP feature parameters/naming and the existing feature detection library store.
* **Zero Silent Failures:** All catalogue profiles exceeding the **±0.5 mm** tolerance and all unrecognised or partially recognised features are accurately surfaced as **Pending / Needing Attention**.
* **Feature Parity & Valid Exports:** Verified parity against paired `.nc` validation datasets, producing compliant **`.nc` (DSTV)** and **`.ifc` (EM.11)** outputs.

---

## 8. Next Steps & Milestones
1. **Dataset Collection:** Assemble paired AP203/AP214 STEP files (from Inventor, SolidWorks, Creo, Solid Edge) alongside corresponding `.nc` validation files.
2. **STEP-to-Internal-Model Adapter:** Implement B-Rep ingestion to feed the existing feature detection library.
3. **Master Catalogue Matcher:** Implement dimensional cross-section matching against the Master Catalogue enforcing the **±0.5 mm** tolerance threshold.
4. **Parameter Store & Pending State Integration:** Wire extracted features into the existing Feature Parameter Store schema and implement `Pending / Needing Attention` flagging for partial/out-of-tolerance items.
5. **Validation Harness & Exporters:** Validate against paired `.nc` files and finalise `.nc` and `.ifc` (EM.11) export pipelines.
