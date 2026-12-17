# KiLaunch

Pipeline **CI/CD matérielle réutilisable** pour projets **KiCad 10** sur GitHub Actions.

Au lieu de dupliquer les fichiers KiBot, scripts Python et workflows dans chaque carte électronique, **KiLaunch** centralise toute la chaîne en un seul dépôt :

- **Contrôles automatiques** : ERC schéma (bloquant) + rapport DRC PCB dans le *Job Summary*.
- **Exports de fabrication (KiBot / KiCad 10)** : schéma PDF, **iBoM interactive**, BOM ingénierie CSV/HTML, pack **JLCPCB** (Gerbers + Drill `.zip`, BOM LCSC, CPL avec rotations), modèle **STEP 3D** et rendus **PNG Top/Bottom**.
- **Suivi live du stock JLCPCB / LCSC** : interroge les APIs publiques à chaque commit et chaque lundi à 8h UTC.
- **Portail public GitHub Pages** *(sur `main`)* : rend l'iBoM interactive, le schéma PDF, les rendus 3D, le stock et les Gerbers accessibles à **tout le monde sans compte GitHub** (`https://<user>.github.io/<repo>/`).
- **GitHub Releases automatiques** *(sur tag `v*`)* : archive de façon permanente les fichiers figés de fabrication pour chaque révision matérielle.

---

## Architecture

```text
Ton dépôt matériel (ex: Avionic-Mastodonte)
└── .github/workflows/kibot.yml   (~25 lignes : appelle KiLaunch)
                │
                ▼  uses: axpaul/KiLaunch/.github/workflows/kicad10-ci.yml@v1
┌──────────────────────────────────────────────────────────────────────┐
│  axpaul/KiLaunch                                                     │
│  ├── .github/workflows/kicad10-ci.yml   (Workflow réutilisable)      │
│  ├── kibot/kibot-4layer.yaml            (Config KiBot 4 couches)     │
│  ├── kibot/kibot-2layer.yaml            (Config KiBot 2 couches)     │
│  ├── scripts/check_lcsc_stock.py        (Stock live JLCPCB / LCSC)   │
│  └── scripts/build_pages_site.py        (Générateur portail Pages)   │
└──────────────────────────────────────────────────────────────────────┘
        │                        │                        │
        ▼                        ▼                        ▼
  Artefacts CI           GitHub Pages (main)       GitHub Release (v*)
  (30 jours)             Portail public 1-clic     Pack fab permanent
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
      publish_pages: true
      publish_release: true
      kilaunch_ref: v1
```

### Étape 2 — Activer GitHub Pages (1 seule fois par dépôt)

Dans ton dépôt matériel sur GitHub :
**Settings → Pages → Build and deployment → Source → `GitHub Actions`**.

Au prochain push sur `main`, le portail public sera déployé sur :
`https://<ton-compte>.github.io/<ton-repo>/`

---

## Paramètres disponibles (`with:`)

| Paramètre | Défaut | Description |
| :--- | :---: | :--- |
| `project_name` | *(requis)* | Nom de base des fichiers `<project_name>.kicad_sch` et `.kicad_pcb` |
| `layers` | `'auto'` | `'auto'` (détecte `In1.Cu` dans le `.kicad_pcb`), `'2'` ou `'4'` |
| `strict_drc` | `false` | `true` pour faire échouer la CI s'il reste des erreurs DRC / ratsnest |
| `low_stock_threshold` | `500` | Seuil d'avertissement stock faible JLCPCB / LCSC |
| `fail_on_oos` | `false` | `true` pour bloquer la CI si un composant monté est à `0` en stock |
| `publish_pages` | `true` | Déploie le portail statique public sur GitHub Pages (sur `main`) |
| `publish_release` | `true` | Crée/met à jour une GitHub Release lors d'un tag `v*` |
| `kilaunch_ref` | `'main'` | Branche ou tag de `KiLaunch` utilisé pour les scripts & configs (ex. `v1`) |

> **Surcharge locale :** si ton dépôt matériel possède son propre fichier `.kibot/kibot.yaml`, KiLaunch l'utilise automatiquement à la place de la config centrale.

---

## Convention des champs symboles KiCad 10

Pour tirer parti du BOM automatique, de la fabrication JLCPCB et du suivi de stock, chaque symbole placé dans les `.kicad_sch` utilise les 8 propriétés standard :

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

Les composants non montés utilisent le flag natif KiCad **`(dnp yes)`** et les éléments purement PCB (jumpers, trous de fixation) **`(in_bom no)`**.

---

## Utilisation en local (sans GitHub Actions)

```bash
# Vérifier le stock JLCPCB / LCSC d'un projet KiCad en local
python3 scripts/check_lcsc_stock.py --project-dir /chemin/vers/mon-projet

# Générer un rapport Markdown + mode strict
python3 scripts/check_lcsc_stock.py --project-dir /chemin/vers/mon-projet --fail-on-oos --summary-file stock.md
```

---

## Plan de développement

Voir [`ROADMAP.md`](ROADMAP.md) pour les prochaines évolutions planifiées et le suivi des tâches.

