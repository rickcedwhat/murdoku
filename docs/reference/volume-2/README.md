# Volume 2 rule reference and design notes

These are copies of the chapter rules, example maps, and Scribes’ Workshop case photos Cedrick provided on November 4, 2026. They are retained here so future case authoring and implementation can refer to the book pages. This document is a design review; it does not change the game.

## Source pages

- Chapter 1, The Middle Ages: [rules](01-middle-ages-rules.jpeg), [worked example](01-middle-ages-example.jpeg), [large map, p. 45](01-middle-ages-full-map.jpeg).
- Chapter 2, The Wild West: [rules](02-wild-west-rules.jpeg), [worked example](02-wild-west-example.jpeg), [large map, p. 77](02-wild-west-full-map.jpeg).
- Chapter 3, The Golden Age of Piracy: [rules](03-piracy-rules.jpeg), [worked example](03-piracy-example.jpeg), [large map](03-piracy-full-map.jpeg).
- Chapter 4, The Stone Age: [rules](04-stone-age-rules.jpeg), [worked example](04-stone-age-example.jpeg).
- Chapter 5, Ancient Egypt: [rules](05-egypt-rules.jpeg), [worked example](05-egypt-example.jpeg), [large map, p. 159](05-egypt-full-map.jpeg).
- Case 63, The Scribes’ Workshop: [suspects and clues](05-egypt-scribes-clues-p146.jpeg), [map and deduction diagram, p. 147](05-egypt-scribes-map-p147.jpeg).

The final mixed puzzles are described by Cedrick but are not pictured in these fourteen photos. Their exact combinations still need checking when those pages are available.

## What the four larger maps add

- The Middle Ages map includes irregular noble-area shapes and a one-cell blocking **time machine**. This supports defining objects in a case catalog rather than treating the chapter overview as a closed list.
- The Wild West map includes an occupiable **mine cart** and blocking **gold ore**, again beyond the introductory object list. Its areas are large and irregular.
- The piracy map has two separate two-cell sloops, but the ships are **areas**, not ordinary furniture. It also has multiple areas labeled `???` with a list of island names to deduce. Area identity therefore needs candidate and confirmed notes in history, not just a fixed label in the puzzle definition.
- The Egypt map combines many glyph squares with ordinary objects. The sarcophagus near the lower left appears to occupy about two adjacent cells; confirm its exact footprint against a square-on map before treating it as a one-cell object.

The evidence now supports a **generic footprint model**, even if most new furniture is one cell: existing tables, carpets, beds, and the pictured ships span cells, and the sarcophagus may do so too. Avoid an assumption that only the three old furniture kinds can span cells. Keep a distinction between a multi-cell area (ship), a multi-cell object (bed or sarcophagus), and a cell marker (glyph).

## Scribes’ Workshop case check

- This six-by-six case has four named areas: Archive, Papyrus Storage, Copy Room, and Writing Hall. The two Anubis glyphs are in the Archive; the deduction diagram marks their cells with a small glyph indicator rather than filling them as blocked.
- The cat sits at a grid intersection in the Copy Room. Its image overlaps neighboring cells, but its logical position is a vertex, and the four touching cells are beside it.
- The map also has ordinary blocking objects (baskets, papyrus, chest, and tables) and large floor shapes in the Copy Room and Writing Hall. Their artwork should be modeled independently of glyph and cat positions, with a generic footprint where applicable.
- The clue page includes six printed portraits and their text. A case import should retain a separate portrait asset for every suspect, including the victim, and verify that each path resolves before the case is considered complete.

## Diagram and art direction from the larger maps

The printed deduction diagrams use filled cells for squares that cannot hold a person. Open cells are white; an open cell with a rounded-square outline marks an occupiable object such as a chair or mine cart. Those symbols represent occupancy independently of the detailed map art. The diagram must still show area boundaries and special markers where relevant.

For map art, the photographed printed objects are a viable source of exact visual references. A production extraction pipeline should straighten the page image, identify a single object instance, cut a transparent mask around the printed object and its shadow, and save the result at enough resolution to draw slightly beyond its cell. Keep object geometry and occupancy separate from the sprite bounds: an image can visually overhang a cell without occupying neighboring cells. The standalone [diagram and book-art mockup](../../mockups/volume-2-diagram.html) uses browser-side crops of these original photos to test the look. Its soft masks still include some photographed floor, so it is a visual prototype, not a finished sprite sheet.

## Rules captured from the pages

### Middle Ages: roles and noble areas

Areas can be **common** or **noble**. Each character is a noble, villager, or knight. Nobles must be in noble areas; villagers cannot be in noble areas; knights can be in either. The example uses these as known character attributes, visible on their portrait style. New objects: occupiable horse and mud puddle; blocking weapons rack, jar, boar, cow, tree, and statue.

### Wild West: hidden outlaw membership

Some suspects are outlaws. Each case states their number and gives another condition, such as all outlaws having beards. The victim is never an outlaw; the murderer may be one. Clues may express relationships to an outlaw without naming one. The example's count is one outlaw, with the outlaw on a carpet. New blocking objects: safe, hay, dynamite, sack, coal, and register. Door is shown separately and should be inspected as an edge feature, not assumed to occupy a floor cell.

### Piracy: ships, water, and land

Each ship is its own area; pictured sizes include a sloop (2 cells), frigate (6 cells), and galleon (12 cells). A person **at sea** is on a ship or in water; everyone else is **on land**. All water cells count as one area even when ships interrupt them. New occupiable raft and hammock; blocking tree, cannon, barrel, chest, rope, crate, shark, and boulder. The worked example establishes that ship cells and water must support different area identities while sharing the same sea classification.

### Stone Age: unknown tasks and marked squares

Task square kinds shown are hunter, fisher, toolmaker, gatherer, and wolf tamer. A marked square can be occupied only by a person with its matching task. Each case gives counts for the tasks it uses; the example has one hunter and one gatherer. A suspect's task and location must both be deduced, and the victim may have a task. The text does not say every task holder must stand on a task square, so that should not be imposed without further evidence. New occupiable bed; blocking tree, fire, boar, bones, and sabertooth.

### Ancient Egypt: glyph squares and vertex objects

Anubis glyph: a person on it must be alone in their area. Ra glyph: a person on it cannot be alone. There is no general limit on who or how many people may occupy glyph squares unless a case states one. A **cat** sits at the vertex where four squares meet, and all four squares are beside it. New occupiable camel and boat; blocking shrub, tree, pillar, statue, basket, crocodile, obelisk, and sarcophagus.

## What the current app can and cannot express

- `src/puzzle.ts` stores one primary room per playable cell, furniture kinds with an occupancy flag and optional shared layer, wall objects, people, free-text clues, and only three numeric rule fields (`emptyRows`, `emptyCols`, `emptyRooms`). This covers the old placement grid and some new object shapes, but it cannot encode roles, outlaw or task assignments, terrain, special square effects, or vertex objects.
- `validatePlacements` enforces one person per row and column, one per cell, furniture occupancy, and the three numeric counts. It does not evaluate clue prose or the new chapter rules.
- `src/App.tsx` derives room colors from array position. It has one object chosen for most floor-cell behavior plus a special shared layer, and book-specific table geometry is handled separately by `src/tableGeometry.ts` and `src/TableLayer.tsx`. That makes new furniture and overlapping cell features hard to add consistently.
- `src/ObjectMark.tsx` has a fixed art list and hard-coded component branches. A new object name can fall back to a letter, but a new illustrated kind still needs code changes.
- `src/branches.ts` snapshots placements and cell notes. Deducted outlaw/task identities would also need to survive undo, branching, checkpoint previews, and export.

## Proposed extensible model

Keep the current map, deduction grid, clue carousel, notes, and history interaction, but separate the *meaning* of a cell from how it is drawn.

1. **Map geometry:** playable cells and area IDs, with explicit area metadata (`common`, `noble`, `ship`, `water`, etc.). Preserve one primary area per cell for the “alone in an area” rule. Allow an area to be disconnected: water is still one logical area across separated water cells. Add independent terrain tags such as `land` and `sea`, so a ship has its own area but still counts as at sea. An area can have a fixed public name or an unknown name with candidates and a confirmed answer, as the piracy map shows. Avoid deriving semantics from a room name or display color.
2. **Cell markers:** zero or more typed marks on a cell, independent of furniture: task squares and glyphs belong here. Mark definitions specify icons, drawing order, and constraints. They should not consume the furniture slot.
3. **Objects:** a catalog entry supplies an ID, label, asset, anchor type (`cell`, `edge`, or `vertex`), footprint, occupancy, and layering rules. Instances supply positions and orientation. A cat is a vertex object with four adjacent cells; a door/window is an edge object. Connected tables and carpets should be rendered from a generic union of footprint cells, with consistent margins, outlines, and overlap order. This replaces case-by-case geometry fixes.
4. **People, areas, and attributes:** fixed attributes (for example noble/villager/knight) live on the suspect. Unknown attributes (outlaw status and tasks), plus unknown area names, live in the deduction state as candidates and confirmations. A person may have several independent attributes, and victim/murderer status is separate from those attributes.
5. **Rule modules:** cases opt into a set of typed mechanics, such as `roleAreaRestriction`, `outlawCount`, `taskCount`, `matchingTaskSquare`, and `glyphOccupancy`. Each module validates case data, checks confirmed deductions, and can produce candidate exclusions or a readable reason. A final puzzle composes modules; it should not require a special one-off game type. Keep book clue text for display, and encode only the facts needed for machine checks in structured fields. Do not try to parse arbitrary clue prose at runtime.

The renderer should consume map layers in this order: terrain and area fill, grid and area outlines, cell markers, floor objects, edge/vertex objects, then suspect marks. One shared geometry/placement model should feed both map and diagram overlay. This directly addresses the current table and carpet discrepancies.

## Suggested implementation sequence when we start coding

1. Introduce a new puzzle format with area metadata, terrain, markers, object anchor/footprint metadata, and typed mechanics. The old cases are complete, so a clean version can be chosen; retain the familiar UI rather than preserving accidental schema constraints.
2. Build the generic layered renderer and a small shape playground covering every connected footprint up to 3×3 cells, including corners and holes, plus overlap with markers and furniture and edge/vertex objects. Use the same renderer for the map and the diagram overlay.
3. Add a catalog-driven editor for area type, terrain, object kinds/assets, markers, and fixed suspect attributes. Include validation errors at authoring time.
4. Extend the deduction state/history for outlaw, task, and area-name hypotheses. Add compact UI controls beside the existing person placement tools.
5. Implement and test the five rule modules using the pictured worked examples, then test representative combinations from the final puzzles when supplied.

## Details to confirm from actual case pages

- Whether multiple roles/tasks can apply to one person in a mixed puzzle, and whether task counts can be zero or unspecified.
- Whether ships always occupy water terrain, and whether any ship or water cell can also contain a raft or another object.
- Whether a door changes adjacency, or is only a clueable edge object. The chapter overview alone does not define this.
- Whether the final puzzles introduce additional exceptions to “alone,” area counting, or the one-person-per-row-and-column base rule.
