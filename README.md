# KiLaunch

🌐 **Langue / Language :** [🇫🇷 Français](README.md) | [🇬🇧 English](README.en.md)

Pipeline **CI/CD matérielle réutilisable** pour projets **KiCad 10** sur GitHub Actions.

Au lieu de dupliquer les fichiers KiBot, scripts Python et workflows dans chaque carte électronique, **KiLaunch** centralise toute la chaîne en un seul dépôt :

- **Contrôles automatiques** : ERC schéma (bloquant) + rapport DRC PCB analysé par [`scripts/drc_summary.py`](scripts/drc_summary.py) dans le *Job Summary*.
- **Exports de fabrication (KiBot / KiCad 10)** : schéma PDF, **iBoM interactive**, BOM ingénierie CSV/HTML, pack **JLCPCB** (Gerbers + Drill `.zip`, BOM LCSC, CPL avec rotations), paniers CSV **Mouser / DigiKey**, modèle **STEP 3D**, modèle **GLB 3D Web** et rendus **PNG Top/Bottom**.
- **Sourcing multi-fournisseurs & estimation des coûts JLCPCB** : interroge **JLCPCB / LCSC** (sans clé) et, si les secrets sont configurés, **Mouser**, **DigiKey** et **Octopart (Nexar)** ; estime le coût BOM + PCB + assemblage SMT pour plusieurs quantités (`5, 10, 50`).
- **Pack d'artefacts IA / RAG (`AI-Review/`)** : génère automatiquement des dossiers Markdown synthétiques, netlist XML normalisée, résumés ERC/DRC, coûts DFM, `manifest.json` et `chunks.jsonl` pré-découpé pour faciliter la revue technique par une IA.
- **Portail public GitHub Pages** *(sur `main`)* : rend l'iBoM interactive, le schéma PDF (ouverts dans un nouvel onglet), le statut DRC, les rendus 3D statiques (PNG) complétés d'une **vue 3D interactive Three.js** (chargée automatiquement dans l'onglet *Rendus 3D*), le stock, les coûts estimés, le pack IA/RAG et les Gerbers accessibles à **tout le monde sans compte GitHub** (`https://<user>.github.io/<repo>/`).
- **GitHub Releases automatiques** *(sur tag `v*`)* : archive de façon permanente les fichiers figés de fabrication pour chaque révision matérielle.

---

## Architecture

```text
Ton dépôt matériel (ex: Avionic-Mastodonte)
└── .github/workflows/kibot.yml   (~30 lignes : appelle KiLaunch)
                │
                ▼  uses: axpaul/KiLaunch/.github/workflows/kicad10-ci.yml@v1
┌──────────────────────────────────────────────────────────────────────────┐
│  axpaul/KiLaunch                                                         │
│  ├── .github/workflows/kicad10-ci.yml   (Workflow réutilisable, 0 inline)│
│  ├── .github/workflows/test.yml         (Tests unitaires & Docker KiBot) │
│  ├── kibot/kibot.yaml                   (Config KiBot unifiée 2/4/6/8+L) │
│  ├── scripts/check_pcb_hygiene.py       (Stackup, synchro SCH/PCB, CPL)  │
│  ├── scripts/drc_summary.py             (Analyse DRC JSON -> MD/JSON)    │
│  ├── scripts/check_lcsc_stock.py        (Sourcing & coûts JLCPCB)        │
│  ├── scripts/suppliers/                 (JLCPCB, Mouser, DigiKey, Nexar) │
│  ├── scripts/build_ai_context.py        (Générateur pack IA / RAG)       │
│  └── scripts/build_pages_site.py        (Générateur portail Pages)       │
└──────────────────────────────────────────────────────────────────────────┘
        │                        │                        │
        ▼                        ▼                        ▼
  Artefacts CI           GitHub Pages (main)       GitHub Release (v*)
  (Build, Stock, AI)     Portail public 1-clic     Pack fab immuable
```

---

## Démarrage rapide (brancher un projet KiCad en 2 étapes)

### Étape 1 — Ajouter `.github/workflows/kibot.yml` dans ton projet KiCad

Copie [`examples/hardware-ci.yml`](examples/hardware-ci.yml) dans `.github/workflows/kibot.yml` de ton projet matériel et remplace simplement `project_name` :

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
    # Optionnel : décommenter pour activer Mouser / DigiKey / Octopart via Secrets GitHub
    # secrets: inherit
```

### Étape 2 — Dépôt public vs dépôt privé / confidentiel

- **Dépôt public** : activer GitHub Pages une seule fois dans **Settings -> Pages -> Build and deployment -> Source -> `GitHub Actions`**. Le portail public sera déployé sur `https://<ton-compte>.github.io/<ton-repo>/`.
- **Dépôt privé ou `confidential: true`** : ne rien activer dans GitHub Pages. KiLaunch détecte automatiquement les dépôts privés (mode *fail-closed*), désactive GitHub Pages et les Releases publiques, n'expose aucun lien externe et laisse l'ensemble des livrables accessibles dans les **artefacts GitHub Actions** du run. Lorsque `confidential: true` est actif et `providers` vaut `auto`, tous les appels aux API fournisseurs externes sont également coupés par défaut (`providers: none`).

---

## Paramètres (`with:`) et Secrets optionnels (`secrets:`)

### Paramètres (`with:`)

| Paramètre | Défaut | Description |
| :--- | :---: | :--- |
| `project_name` | *(requis)* | Nom de base des fichiers `<project_name>.kicad_sch` et `.kicad_pcb` |
| `project_dir` | `'.'` | Sous-dossier contenant le projet KiCad (utile pour mono-repos multi-cartes) |
| `jlcpcb_assembly_mode` | `'smt'` | `'smt'` (CMS uniquement dans BOM+CPL JLCPCB) ou `'all'` (CMS + traversants THT) |
| `strict_drc` | `false` | `true` pour faire échouer la CI s'il reste des erreurs DRC / ratsnest (**toujours bloquant sur les tags `v*`**) |
| `strict_sync` | `false` | `true` pour faire échouer la CI en cas d'écart Valeur/Empreinte entre SCH et PCB |
| `providers` | `'auto'` | `'auto'` (JLCPCB + fournisseurs dont les secrets sont définis), `'none'` (hors ligne), ou liste (`jlcpcb,mouser,digikey,octopart`) |
| `cost_quantities` | `'5,10,50'` | Quantités de cartes pour l'ordre de grandeur des coûts JLCPCB |
| `low_stock_threshold` | `500` | Seuil d'avertissement stock faible JLCPCB / LCSC |
| `fail_on_oos` | `false` | `true` pour bloquer la CI si un composant monté est à `0` en stock ou si l'API JLCPCB/LCSC est indisponible |
| `generate_ai_context` | `true` | Génère l'artefact `AI-Review/` (Markdown, JSON, `chunks.jsonl`, ZIP) |
| `export_3d_glb` | `true` | Exporte le modèle 3D Web `3D/<project_name>.glb` (vernis, sérigraphie, pistes, pads, zones, composants) pour la vue Three.js du portail |
| `confidential` | `false` | `true` pour forcer le mode confidentiel (artefacts Actions uniquement, sans Pages, sans Releases et sans appels API fournisseurs par défaut) |
| `publish_pages` | `true` | Déploie le portail statique sur GitHub Pages sur `main` (ignoré automatiquement si dépôt privé ou `confidential=true`) |
| `publish_release` | `true` | Crée une GitHub Release immuable sur tag `v*` (ignoré automatiquement si dépôt privé ou `confidential=true`) |
| `docker_image` | `ghcr.io/inti-cmnb/kicad10_auto_full:1.9.1` | Image Docker KiCad 10 + KiBot épinglée pour garantir la reproductibilité |
| `kilaunch_ref` | `'v1'` | Branche, tag ou SHA de `KiLaunch` utilisé pour les scripts & configs (**à garder aligné avec la référence `@<ref>` du workflow**) |
| `layers` | `'auto'` | *(Déprécié, conservé pour compatibilité)* — toutes les couches cuivre actives (2, 4, 6, 8+) sont exportées via `layers: copper` |

### Secrets optionnels (multi-fournisseurs)

À définir dans **Settings -> Secrets and variables -> Actions** du dépôt matériel (avec `secrets: inherit`) :

| Secret | Fournisseur | Notes |
| :--- | :--- | :--- |
| `MOUSER_API_KEY` | Mouser Search API v1 | Clé gratuite sur compte Mouser |
| `DIGIKEY_CLIENT_ID` / `DIGIKEY_CLIENT_SECRET` | DigiKey API v4 | OAuth2 Client Credentials |
| `NEXAR_CLIENT_ID` / `NEXAR_CLIENT_SECRET` | Octopart / Nexar GraphQL | Agrégateur multi-distributeurs (quota gratuit limité) |

> **Surcharge locale :** si ton dépôt matériel possède `.kibot/kibot.yaml` (à la racine ou dans `<project_dir>/.kibot/kibot.yaml`), KiLaunch l'utilise automatiquement à la place de la config centrale [`kibot/kibot.yaml`](kibot/kibot.yaml).

> **Zones de cuivre :** `check_zone_fills: true` dans [`kibot/kibot.yaml`](kibot/kibot.yaml) recalcule les zones avant l'export des Gerbers, et `kicad-cli pcb drc --refill-zones` fait de même avant le DRC afin que le contrôle porte sur les mêmes remplissages que la fabrication. Penser malgré tout à recalculer les zones (touche `B` dans KiCad) avant de committer pour garder le `.kicad_pcb` propre.

> **Épinglage de version :** si tu épingles l'appel du workflow sur un SHA précis (`uses: axpaul/KiLaunch/.github/workflows/kicad10-ci.yml@<SHA>`), renseigne également `kilaunch_ref: <SHA>` afin que les scripts Python et la config KiBot proviennent exactement du même commit.

---

## Pack d'artefacts IA / RAG (`build/AI-Review/`)

À chaque exécution CI (lorsque `generate_ai_context: true`), KiLaunch publie un artefact `<project_name>-ai-review` (ainsi qu'une archive `<project_name>-ai-review.zip`) optimisé pour la revue technique par une IA ou l'indexation RAG :

| Fichier | Rôle |
| :--- | :--- |
| `manifest.json` | Métadonnées projet, métriques clés (couches, dimensions, ERC/DRC, ruptures, coût estimé) et index des fichiers |
| `00_overview.md` | Dossier synthétique (feuilles, PCB, notes extraites des schémas, datasheets, guide de revue) |
| `01_bom_sourcing.md` + `bom_sourcing.json` | BOM complète, stock/prix/cycle de vie multi-fournisseurs, DNP et lint de propriétés |
| `02_netlist_topology.md` + `netlist.json` | Netlist XML nettoyée : rails d'alimentation, bus (I2C/SPI/UART/CAN/USB), nets à 1 broche et connectivité par composant |
| `03_erc_drc_findings.md` + `erc_drc.json` | Synthèse structurée des erreurs/warnings ERC & DRC et éléments ratsnest |
| `04_pcb_dfm_cost.md` | Géométrie PCB, faces SMD/THT, audit des composants Extended et estimation des coûts JLCPCB |
| `chunks.jsonl` | Chunks JSONL pré-découpés (`id`, `source_file`, `title`, `metadata`, `text`) prêts pour ingestion RAG |

---

## Convention des champs symboles KiCad 10

Pour tirer parti du BOM automatique, de la fabrication JLCPCB et du suivi multi-fournisseurs, chaque symbole placé dans les `.kicad_sch` utilise les 8 propriétés standard (+ `Mouser` / `DigiKey` optionnelles) :

| Propriété | Exemple | Rôle |
| :--- | :--- | :--- |
| `Reference` | `R12` | Repère topographique |
| `Value` | `10k` | Valeur normalisée (minuscule `k`, `uF`, `nF`, `R`) |
| `Footprint` | `Resistor_SMD:R_0603_1608Metric` | Empreinte PCB |
| `Datasheet` | `Document/Datasheet/DRV8872.pdf` ou `~` | Chemin relatif local (actifs) ou `~` (passifs) |
| `Description` | `Resistor 10k 1% 1/10W 0603` | Description normalisée |
| `Manufacturer` | `UNI-ROYAL` | Fabricant |
| `MPN` | `0603WAF1002T5E` | Référence fabricant exacte |
| `LCSC` | `C25804` *(ou vide si hors LCSC)* | Code JLCPCB / LCSC |
| `Mouser` *(optionnel)* | `603-RC0603FR-0710KL` | Référence Mouser (sinon recherche par `MPN`) |
| `DigiKey` *(optionnel)* | `497-STM32G431CBU6-ND` | Référence DigiKey (sinon recherche par `MPN`) |

Les composants non montés utilisent le flag natif KiCad **`(dnp yes)`** et les éléments purement PCB (jumpers, trous de fixation) **`(in_bom no)`**.

---

## Utilisation en local (sans GitHub Actions)

```bash
# Vérifier le stock, les coûts JLCPCB et exporter les paniers Mouser/DigiKey
python3 scripts/check_lcsc_stock.py \
  --project-dir /chemin/vers/mon-projet \
  --providers auto \
  --quantities 5,10,50 \
  --summary-file build/Reports/lcsc_stock_report.md \
  --json-out build/Reports/bom_sourcing.json \
  --export-carts-dir build/BOM/Carts

# Analyser un rapport DRC JSON KiCad 10
python3 scripts/drc_summary.py \
  --drc-json build/Reports/drc.json \
  --summary-file build/Reports/drc_summary.md \
  --json-out build/Reports/drc_summary.json

# Générer le pack d'analyse IA / RAG
python3 scripts/build_ai_context.py \
  --project-dir /chemin/vers/mon-projet \
  --build-dir build \
  --output-dir build/AI-Review \
  --project-name MonProjet \
  --zip-out build/AI-Review/MonProjet-ai-review.zip

# Lancer la suite de tests unitaires KiLaunch
python3 -m unittest discover -s tests -p "test_*.py" -v
```

---

## Plan de développement

Voir [`ROADMAP.md`](ROADMAP.md) pour les prochaines évolutions planifiées et le suivi des tâches.
