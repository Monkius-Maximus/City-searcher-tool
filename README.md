# World City Map System

A three-layer geographic content system for bird's-eye game maps: research once, reuse everywhere, distort geography — never identity.

Built and stress-tested on Brazil (3 state passes + 2 hero cities + 1 project lens); designed to replicate for any country. **Read `playbook.md` first** — it is the method; everything else is data produced by it.

## Repository layout

```
playbook.md                  THE method: architecture, replication steps, Paradox lessons, quality gates
gazetteer/br.json            Layer 1 — canonical place tree (IBGE levels, archetype refs, city tiers)
archetypes/{id}.md           Layer 2 — cross-border cultural kits (tags). Instances/variants appended per pass
dossiers/{city-id}.md        Layer 2 — handcrafted hero city briefs (filename = gazetteer ID)
lenses/{project}.json        Layer 3 — time-stamped project selectors + overlays + research queue
docs/saturation-log.md       cost tracking per pass (the reuse curve)
docs/lista-de-assets.md      Etapa 1 asset spec (pt-BR): resolutions, formats, sizes, slot schema
docs/arquitetura-mapa.md     how the containment tree drives loading + simulation (pt-BR)
docs/biblioteca-offline.md   offline knowledge library (Wikipedia/Wikidata dumps, local LLM): investigation (pt-BR)
tools/research.py            researcher: country code -> draft gazetteer (Wikidata + optional Claude)
tools/worldbuild.py          exporter: all layers -> build/<cc>/world.json + validation report
tools/mapper/                world editor: spatial map + full CRUD on localities (see docs/arquitetura-mapa.md)
tools/viewer/                data inspector (same tree, list form)
tools/prototype/             turn-based loop prototype for testing candidate verbs
map/edits.<cc>.json          optional: nodes/edits/zones made in the editor; merged at build time
research/<cc>/               researcher output: draft gazetteer, report, interpretation
tests/                       python3 -m unittest discover -s tests (no network needed)
archetypes/_template.md      blank kit for new archetypes
dossiers/_template.md        blank structure for new hero dossiers
```

## Current status

**Spain** (`gazetteer/es.json`): researched from Wikidata with `tools/research.py`, reviewed through `research/es/corrections.json` — 17 autonomous communities + Ceuta and Melilla, 50 provinces, 67 municipalities above 100k people. No archetypes or dossiers yet.

**Brazil:**


- **Gazetteer:** 5 regions, 10 states loaded, sub-regions for PE / BA / CE
- **Archetype library:** 10 archetypes + 3 variants; ~5 multi-state. Nordeste near saturation (PE full price → BA ~60% → CE ~35%)
- **Hero dossiers:** Rio de Janeiro, Salvador (full vertical slice: gazetteer → archetype → dossier → lens overlay)
- **Lenses:** Brasileirão Série A 2026 (20 clubs → 11 cities; Centro-Oeste coverage gap documented)
- **Next frontiers:** São Paulo dossier (3 lens clubs), Amazônia archetype family (Belém), Sul family (Porto Alegre)

## Tooling

```bash
python3 tools/research.py es                # research a new country -> research/es/
python3 tools/research.py es --interpret    # + archetype suggestions (needs `pip install anthropic`)
python3 tools/research.py es --promote      # draft -> gazetteer/es.json (never overwrites)
python3 tools/worldbuild.py                 # every country in gazetteer/ -> build/<cc>/ + build/index.html
python3 tools/worldbuild.py --country es    # one country
python3 tools/worldbuild.py --check         # validate only; exit 1 on error
python3 -m unittest discover -s tests       # tests, offline
```

The exporter and the structural researcher need only Python 3.11+ stdlib. The optional
`--interpret` step calls Claude through the official SDK:
`pip install anthropic`, then `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`.

**Researcher.** `research.py <cc>` builds the official administrative tree from Wikidata
(divisions via P150, ISO 3166-2 codes, population, coordinates, and cities above
`--min-pop`, attached to their deepest division via P131). That part is deterministic and
every node carries its Wikidata QID. `--interpret` adds the judgment step of the playbook:
for each unit at the cultural grain, Claude suggests reuse / variant / new against the
archetype library. Suggestions land in the draft as `archetypeProposal`, never straight
into the gazetteer. Every Wikidata answer is cached in `research/<cc>/cache/`, so
`--offline` re-runs without a network.

**Review.** Wikidata hierarchies are volunteer-edited and come with units that are
extra, missing or on the wrong level. Every run flags them in the report and in the
draft (`review`): a unit whose type belongs to another level, a unit with no
subdivisions when its siblings have them, a city attached above the last division.
A city stuck in a division with a single subdivision is moved down automatically. Fixes
live in `research/<cc>/corrections.json` — `remove`, `add`, `reparent`, `rename`, or
`accept` to keep a flagged point as is — and are re-applied on every run, so a new
research pass never loses them. Each entry needs a `why`; nodes added by hand carry no
invented QID.

**Any country shape.** The number of administrative levels comes from `country.levels` in
the gazetteer: Brazil has region/state/sub-region above the city, Spain community/province,
Portugal just district. City, district and venue always sit at the last three levels.

**Exporter.** Merges the gazetteer tree with the districts and landmarks parsed out of the
dossiers into one containment tree, resolves archetype inheritance, applies lens overlays
separably, computes the spatial layout, and emits the asset-slot manifest. Open
`build/<cc>/mapper.html` (or `build/index.html`) directly in a browser — no server needed.

**Core vs. lens.** The core is the place researcher: a tree of localities, classified by
level, with their characteristics. That part is country- and project-agnostic. Interaction
pins, clubs and match events are a *lens* — toggleable in the mapper and deletable from
disk without breaking the core. A lens applies to a country when it declares
`lens.country` or when its entries point at that country's cities. See
`docs/arquitetura-mapa.md`.

## How to add a new country

Start with `python3 tools/research.py <cc>`: it automates the first two moves (official divisions, levels) and, with `--interpret`, drafts the cultural-grain assignments of the third. Then follow the Quick-Start Card at the end of `playbook.md`: find the official divisions → declare levels → locate the cultural grain → build the lens → archetype passes (reuse > variant > new) → hero dossiers → track saturation.

## Invariants (do not break)

1. One tree, single parent — everything else is a tag or a lens
2. Archetypes are tags, not nodes — they cross admin borders
3. Lenses are snapshots; gazetteer and dossiers are permanent
4. Resolution follows gameplay value, not geographic size
5. Tiers are metadata — promotion never changes an ID
