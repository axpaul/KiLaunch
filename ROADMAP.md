# Plan de développement — KiLaunch

Feuille de route technique et pédagogique pour faire évoluer `axpaul/KiLaunch` proprement tout en pratiquant Python, KiCad CLI et GitHub Actions.

---

## Contexte & conventions pour la suite

- **Objectif pédagogique** : ce dépôt sert aussi de terrain de pratique (Python, GitHub Actions, KiBot, KiCad CLI). Ne pas implémenter automatiquement les tâches marquées comme exercices sans validation préalable.
- **Zéro Python inline dans le YAML** : toute logique d'analyse, de requête API ou de génération de rapport vit dans `scripts/*.py` ; les workflows YAML ne font que de l'orchestration et des appels CLI.
- **Style** : sobre et technique — **pas d'emojis** dans la documentation, les résumés CI, les scripts ni le portail HTML (utiliser des libellés texte ou des badges CSS).
- **Release & versioning** : après validation d'une évolution sur `main`, créer un tag sémantique (`v1.0.x` ou `v1.x.0`) et avancer le tag flottant `v1` (`git tag -f v1 && git push -f origin v1`) pour que les dépôts appelants branchés sur `@v1` en bénéficient automatiquement.
- **Projet pilote actuel** : `axpaul/Avionic-Mastodonte` (`BR-Motor`, 4 couches), branché sur `axpaul/KiLaunch/.github/workflows/kicad10-ci.yml@v1` avec portail public GitHub Pages actif (`https://axpaul.github.io/Avionic-Mastodonte/`).

---

## Backlog (prochaines évolutions)

### 1. Mettre à jour les versions d'actions GitHub (transition Node 24 & épinglage SHA)
- **État** : Idée
- **Objectif** : mettre à jour `actions/checkout`, `actions/setup-python`, `actions/upload-artifact` et `actions/download-artifact` dans [`.github/workflows/kicad10-ci.yml`](.github/workflows/kicad10-ci.yml) vers les majeures compatibles Node 24 (et épingler par SHA) pour supprimer les avertissements de dépréciation Node 20 et renforcer la sécurité supply-chain.

### 2. Détection automatique des polices non portables (optionnel)
- **État** : Idée
- **Objectif** : signaler en CI les polices système non portables (`Arial`, `Calibri`, etc.) dans les `.kicad_sch` / `.kicad_pcb` qui provoquent des substitutions sous Linux Docker.
- **Note côté `Avionic-Mastodonte`** : les 11 `text_box` en `Arial` des schémas ont été passés en police vectorielle native KiCad (PR #3) ; il reste 46 textes de sérigraphie (`gr_text`) en `Calibri` dans `BR-Motor.kicad_pcb`, volontairement non modifiés tant que la mise en page sérigraphie n'est pas revue.

### 3. Commentaire automatique de diff BOM & coût sur les Pull Requests
- **État** : Idée
- **Objectif** : comparer `bom_sourcing.json` de la branche PR avec celui de `main` pour commenter la PR avec les composants ajoutés/supprimés et la variation de coût estimée.

### 4. Brancher un second projet KiCad sur `KiLaunch@v1`
- **État** : Idée
- **Objectif** : appliquer [`examples/hardware-ci.yml`](examples/hardware-ci.yml) à un autre dépôt matériel (ex. `KinetiCoreDC-Light` ou une carte 2 couches) pour valider en conditions réelles le profil unifié [`kibot/kibot.yaml`](kibot/kibot.yaml).

---

## Réalisé

- [x] Création du dépôt central réutilisable `axpaul/KiLaunch` (`v1.0.0` -> `v1.0.2`, tag `v1`).
- [x] Migration de `axpaul/Avionic-Mastodonte` vers `KiLaunch@v1` et nettoyage des fichiers obsolètes (PR #1 et PR #2).
- [x] Déploiement du portail public GitHub Pages (iBoM, schéma PDF, rendus 3D, Gerbers, stock LCSC).
- [x] Suppression des emojis dans la documentation, les rapports CI et le portail (remplacés par des badges CSS).
- [x] Correction du modèle 3D `J1` sur `BR-Motor.kicad_pcb` (passage au modèle officiel KiCad 10 `PinSocket_1x20_P2.54mm_Vertical.step`).
- [x] Séparation des jobs `build-pages` et `deploy-pages` dans [`.github/workflows/kicad10-ci.yml`](.github/workflows/kicad10-ci.yml) pour fiabiliser les déploiements GitHub Pages.
- [x] Suppression de `(face "Arial")` sur les 11 `text_box` des schémas `Avionic-Mastodonte` (PR #3, commit `7d812e8`).
- [x] Extraction du résumé DRC hors du YAML dans [`scripts/drc_summary.py`](scripts/drc_summary.py) (zéro Python inline dans [`.github/workflows/kicad10-ci.yml`](.github/workflows/kicad10-ci.yml)).
- [x] Support multi-fournisseurs modulaire en Python pur ([`scripts/suppliers/`](scripts/suppliers/)) : **JLCPCB / LCSC**, **Mouser**, **DigiKey** et **Octopart (Nexar)** + export paniers CSV Mouser/DigiKey.
- [x] Estimation des coûts BOM + PCB + PCBA JLCPCB ([`scripts/suppliers/cost_estimator.py`](scripts/suppliers/cost_estimator.py)) par lots (`5, 10, 50`).
- [x] Générateur d'artefacts IA / RAG ([`scripts/build_ai_context.py`](scripts/build_ai_context.py)) : `manifest.json`, dossiers `00_overview.md`..`04_pcb_dfm_cost.md`, netlist XML nettoyée, `chunks.jsonl` et archive ZIP.
- [x] Affichage du statut DRC, des coûts estimés, des paniers Mouser/DigiKey et du pack IA/RAG sur le portail GitHub Pages ([`scripts/build_pages_site.py`](scripts/build_pages_site.py)).
- [x] Unification des profils KiBot dans [`kibot/kibot.yaml`](kibot/kibot.yaml) (couches cuivre automatiques 2/4/6/8+ via `layers: copper`, modes d'assemblage `smt`/`all`) et tests d'intégration Docker sur cartes 2 et 6 couches (PR #2).
- [x] Durcissement `v1.2` : BOM KiCad CLI source de vérité unique + support hiérarchie multi-instance, DRC bloquant sur tags `v*` + `--refill-zones`, Releases immuables (sans `--clobber`), gestion explicite des pannes API et composants non sourcés, cache fournisseurs inter-runs, correction boîte englobante PCB (`Edge.Cuts`) + MOQ + fourchettes indicatives, rendu portail directement depuis `bom_sourcing.json`, coupure API en mode `confidential` et hygiène CI (`env:`, `concurrency`, `timeout-minutes`).
- [x] CI interne de tests unitaires ([`.github/workflows/test.yml`](.github/workflows/test.yml) et [`tests/`](tests/)).
