# KiLaunch

🌐 **Language / Langue :** [🇫🇷 Français](README.md) | [🇬🇧 English](README.en.md)

Reusable **hardware CI/CD pipeline** for **KiCad 10** projects on GitHub Actions.

Instead of duplicating KiBot configurations, Python scripts, and workflows across every electronics board, **KiLaunch** centralizes the entire toolchain in a single repository:

- **Automated checks**: Schematic ERC (blocking) + PCB DRC report parsed by [`scripts/drc_summary.py`](scripts/drc_summary.py) directly into the *Job Summary*.
- **Manufacturing exports (KiBot / KiCad 10)**: Schematic PDF, **interactive iBoM**, engineering CSV/HTML BOM, **JLCPCB** pack (Gerbers + Drill `.zip`, LCSC BOM, CPL with rotations), **Mouser / DigiKey** CSV carts, **3D STEP** model, **Web 3D GLB** model, and **Top/Bottom PNG** renders.
- **Multi-supplier sourcing & JLCPCB cost estimation**: Queries **JLCPCB / LCSC** (no API key required) and, when secrets are configured, **Mouser**, **DigiKey**, and **Octopart (Nexar)**; estimates BOM + PCB + SMT assembly costs across multiple quantities (`5, 10, 50`).
- **AI / RAG review artifact pack (`AI-Review/`)**: Automatically generates concise Markdown briefs, normalized XML netlist, ERC/DRC summaries, DFM costs, `manifest.json`, and pre-chunked `chunks.jsonl` to streamline AI-assisted hardware design reviews.
- **Public GitHub Pages portal** *(on `main`)*: Makes the interactive iBoM, schematic PDF (opened in a new tab), DRC status, static 3D renders (PNG) enhanced with an **interactive Three.js 3D viewer** (loaded automatically in the *3D Renders* tab), live stock, cost estimates, AI/RAG pack, and Gerbers accessible to **anyone without a GitHub account** (`https://<user>.github.io/<repo>/`).
- **Automatic GitHub Releases** *(on `v*` tags)*: Permanently archives immutable manufacturing files for each hardware revision.

---

## Architecture

```text
Your hardware repo (e.g. Avionic-Mastodonte)
└── .github/workflows/kibot.yml   (~30 lines: calls KiLaunch)
                │
                ▼  uses: axpaul/KiLaunch/.github/workflows/kicad10-ci.yml@v1
┌──────────────────────────────────────────────────────────────────────────┐
│  axpaul/KiLaunch                                                         │
│  ├── .github/workflows/kicad10-ci.yml   (Reusable workflow, 0 inline)    │
│  ├── .github/workflows/test.yml         (Unit tests & KiBot Docker)      │
│  ├── kibot/kibot.yaml                   (Unified KiBot config 2/4/6/8+L) │
│  ├── scripts/check_pcb_hygiene.py       (Stackup, SCH/PCB sync, CPL)     │
│  ├── scripts/drc_summary.py             (DRC JSON -> MD/JSON analysis)   │
│  ├── scripts/check_lcsc_stock.py        (Sourcing & JLCPCB costing)      │
│  ├── scripts/suppliers/                 (JLCPCB, Mouser, DigiKey, Nexar) │
│  ├── scripts/build_ai_context.py        (AI / RAG pack generator)        │
│  └── scripts/build_pages_site.py        (GitHub Pages portal generator)  │
└──────────────────────────────────────────────────────────────────────────┘
        │                        │                        │
        ▼                        ▼                        ▼
   CI Artifacts           GitHub Pages (main)       GitHub Release (v*)
  (Build, Stock, AI)     1-click public portal     Immutable fab pack
```

---

## Quick Start (connect a KiCad project in 2 steps)

### Step 1 — Add `.github/workflows/kibot.yml` to your KiCad project

Copy [`examples/hardware-ci.yml`](examples/hardware-ci.yml) into `.github/workflows/kibot.yml` in your hardware repository and simply update `project_name`:

```yaml
name: KiLaunch Hardware CI

on:
  push:
    branches: [ main ]
    tags: [ 'v*' ]
  pull_request:
    branches: [ main ]
  schedule:
    - cron: '0 8 * * 1'
  workflow_dispatch:

permissions:
  contents: write
  pages: write
  id-token: write

jobs:
  kilaunch:
    uses: axpaul/KiLaunch/.github/workflows/kicad10-ci.yml@v1
    with:
      project_name: BR-Motor
      providers: auto
      cost_quantities: '5,10,50'
      generate_ai_context: true
      publish_pages: true
      publish_release: true
      kilaunch_ref: v1
    # Optional: uncomment to enable Mouser / DigiKey / Octopart via GitHub Secrets
    # secrets: inherit
```

### Step 2 — Public repo vs. private / confidential repo

- **Public repository**: Enable GitHub Pages once under **Settings -> Pages -> Build and deployment -> Source -> `GitHub Actions`**. The public portal will be deployed at `https://<your-account>.github.io/<your-repo>/`.
- **Private repository or `confidential: true`**: Do not enable anything in GitHub Pages. KiLaunch automatically detects private repositories (*fail-closed* mode), disables GitHub Pages and public Releases, exposes no external links, and keeps all deliverables inside the run's **GitHub Actions artifacts**. When `confidential: true` is set and `providers` is `auto`, all external supplier API calls are also disabled by default (`providers: none`).

---

## Inputs (`with:`) and Optional Secrets (`secrets:`)

### Inputs (`with:`)

| Parameter | Default | Description |
| :--- | :---: | :--- |
| `project_name` | *(required)* | Base filename of `<project_name>.kicad_sch` and `.kicad_pcb` |
| `project_dir` | `'.'` | Subdirectory containing the KiCad project (useful for multi-board monorepos) |
| `jlcpcb_assembly_mode` | `'smt'` | `'smt'` (SMD only in JLCPCB BOM+CPL) or `'all'` (SMD + through-hole THT) |
| `strict_drc` | `false` | `true` to fail CI if DRC errors / unconnected ratsnest items remain (**always blocking on `v*` tags**) |
| `strict_sync` | `false` | `true` to fail CI on Value/Footprint mismatches between SCH and PCB |
| `providers` | `'auto'` | `'auto'` (JLCPCB + providers whose secrets are defined), `'none'` (offline), or explicit list (`jlcpcb,mouser,digikey,octopart`) |
| `cost_quantities` | `'5,10,50'` | Board quantities used for JLCPCB ballpark cost estimation |
| `low_stock_threshold` | `500` | Low-stock warning threshold for JLCPCB / LCSC |
| `fail_on_oos` | `false` | `true` to fail CI if any populated component has `0` stock or if the JLCPCB/LCSC API is unavailable |
| `generate_ai_context` | `true` | Generates the `AI-Review/` artifact (Markdown, JSON, `chunks.jsonl`, ZIP) |
| `export_3d_glb` | `true` | Exports the Web 3D model `3D/<project_name>.glb` (solder mask, silkscreen, tracks, pads, zones, components) for the portal's Three.js viewer |
| `confidential` | `false` | `true` to force confidential mode (Actions artifacts only; no Pages, no Releases, and no supplier API calls by default) |
| `publish_pages` | `true` | Deploys the static portal to GitHub Pages on `main` (automatically skipped on private repos or when `confidential=true`) |
| `publish_release` | `true` | Creates an immutable GitHub Release on `v*` tags (automatically skipped on private repos or when `confidential=true`) |
| `docker_image` | `ghcr.io/inti-cmnb/kicad10_auto_full:1.9.1` | Pinned KiCad 10 + KiBot Docker image for reproducible builds |
| `kilaunch_ref` | `'v1'` | Branch, tag, or SHA of `KiLaunch` used for scripts & configs (**keep aligned with the workflow `@<ref>`**) |
| `layers` | `'auto'` | *(Deprecated, kept for compatibility)* — all active copper layers (2, 4, 6, 8+) are exported via `layers: copper` |

### Optional Secrets (multi-supplier)

Configure under **Settings -> Secrets and variables -> Actions** in your hardware repository (with `secrets: inherit`):

| Secret | Supplier | Notes |
| :--- | :--- | :--- |
| `MOUSER_API_KEY` | Mouser Search API v1 | Free API key with a Mouser account |
| `DIGIKEY_CLIENT_ID` / `DIGIKEY_CLIENT_SECRET` | DigiKey API v4 | OAuth2 Client Credentials |
| `NEXAR_CLIENT_ID` / `NEXAR_CLIENT_SECRET` | Octopart / Nexar GraphQL | Multi-distributor aggregator (limited free quota) |

> **Local override:** If your hardware repository contains `.kibot/kibot.yaml` (at the root or in `<project_dir>/.kibot/kibot.yaml`), KiLaunch automatically uses it instead of the centralized [`kibot/kibot.yaml`](kibot/kibot.yaml).

> **Copper zones:** `check_zone_fills: true` in [`kibot/kibot.yaml`](kibot/kibot.yaml) refills zones before exporting Gerbers, and `kicad-cli pcb drc --refill-zones` does the same before DRC so checks run against the exact same fills used for fabrication. Still remember to refill zones (press `B` in KiCad) before committing to keep `.kicad_pcb` clean.

> **Version pinning:** If you pin the workflow call to a specific SHA (`uses: axpaul/KiLaunch/.github/workflows/kicad10-ci.yml@<SHA>`), also set `kilaunch_ref: <SHA>` so that Python scripts and KiBot configs come from the exact same commit.

---

## AI / RAG Artifact Pack (`build/AI-Review/`)

On every CI run (when `generate_ai_context: true`), KiLaunch publishes a `<project_name>-ai-review` artifact (along with a `<project_name>-ai-review.zip` archive) optimized for AI-assisted technical review or RAG indexing:

| File | Role |
| :--- | :--- |
| `manifest.json` | Project metadata, key metrics (layers, dimensions, ERC/DRC, stockouts, estimated cost), and file index |
| `00_overview.md` | High-level dossier (sheets, PCB, notes extracted from schematics, datasheets, review guide) |
| `01_bom_sourcing.md` + `bom_sourcing.json` | Complete BOM, multi-supplier stock/pricing/lifecycle, DNP parts, and property lint |
| `02_netlist_topology.md` + `netlist.json` | Cleaned XML netlist: power rails, buses (I2C/SPI/UART/CAN/USB), single-pin nets, and per-component connectivity |
| `03_erc_drc_findings.md` + `erc_drc.json` | Structured summary of ERC & DRC errors/warnings and ratsnest items |
| `04_pcb_dfm_cost.md` | PCB geometry, SMD/THT sides, Extended parts audit, and JLCPCB cost estimation |
| `chunks.jsonl` | Pre-split JSONL chunks (`id`, `source_file`, `title`, `metadata`, `text`) ready for RAG ingestion |

---

## KiCad 10 Symbol Field Convention

To take full advantage of automated BOM generation, JLCPCB assembly, and multi-supplier tracking, every symbol placed in `.kicad_sch` uses the 8 standard properties (+ optional `Mouser` / `DigiKey`):

| Property | Example | Role |
| :--- | :--- | :--- |
| `Reference` | `R12` | Reference designator |
| `Value` | `10k` | Normalized value (lowercase `k`, `uF`, `nF`, `R`) |
| `Footprint` | `Resistor_SMD:R_0603_1608Metric` | PCB footprint |
| `Datasheet` | `Document/Datasheet/DRV8872.pdf` or `~` | Local relative path (active parts) or `~` (passives) |
| `Description` | `Resistor 10k 1% 1/10W 0603` | Normalized description |
| `Manufacturer` | `UNI-ROYAL` | Manufacturer name |
| `MPN` | `0603WAF1002T5E` | Exact manufacturer part number |
| `LCSC` | `C25804` *(or blank if not on LCSC)* | JLCPCB / LCSC part code |
| `Mouser` *(optional)* | `603-RC0603FR-0710KL` | Mouser part number (falls back to `MPN` search) |
| `DigiKey` *(optional)* | `497-STM32G431CBU6-ND` | DigiKey part number (falls back to `MPN` search) |

Do-not-populate components use KiCad's native **`(dnp yes)`** flag, and PCB-only features (solder jumpers, mounting holes) use **`(in_bom no)`**.

---

## Local Usage (without GitHub Actions)

```bash
# Check stock, JLCPCB costs, and export Mouser/DigiKey carts
python3 scripts/check_lcsc_stock.py \
  --project-dir /path/to/my-project \
  --providers auto \
  --quantities 5,10,50 \
  --summary-file build/Reports/lcsc_stock_report.md \
  --json-out build/Reports/bom_sourcing.json \
  --export-carts-dir build/BOM/Carts

# Parse a KiCad 10 JSON DRC report
python3 scripts/drc_summary.py \
  --drc-json build/Reports/drc.json \
  --summary-file build/Reports/drc_summary.md \
  --json-out build/Reports/drc_summary.json

# Generate the AI / RAG review pack
python3 scripts/build_ai_context.py \
  --project-dir /path/to/my-project \
  --build-dir build \
  --output-dir build/AI-Review \
  --project-name MyProject \
  --zip-out build/AI-Review/MyProject-ai-review.zip

# Run the KiLaunch unit test suite
python3 -m unittest discover -s tests -p "test_*.py" -v
```

---

## Roadmap

See [`ROADMAP.md`](ROADMAP.md) for upcoming planned features and task tracking.
