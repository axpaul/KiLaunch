# Plan de développement — KiLaunch

Feuille de route technique et pédagogique pour faire évoluer `axpaul/KiLaunch` proprement tout en pratiquant Python, KiCad CLI et GitHub Actions.

---

## Contexte & conventions pour la suite

- **Objectif pédagogique** : ce dépôt sert aussi de terrain de pratique (Python, GitHub Actions, KiBot, KiCad CLI). Ne pas implémenter automatiquement les tâches marquées comme exercices sans validation préalable.
- **Style** : sobre et technique — **pas d'emojis** dans la documentation, les résumés CI, les scripts ni le portail HTML (utiliser des libellés texte ou des badges CSS).
- **Release & versioning** : après validation d'une évolution sur `main`, créer un tag sémantique (`v1.0.x` ou `v1.x.0`) et avancer le tag flottant `v1` (`git tag -f v1 && git push -f origin v1`) pour que les dépôts appelants branchés sur `@v1` en bénéficient automatiquement.
- **Projet pilote actuel** : `axpaul/Avionic-Mastodonte` (`BR-Motor`, 4 couches), branché sur `axpaul/KiLaunch/.github/workflows/kicad10-ci.yml@v1` avec portail public GitHub Pages actif (`https://axpaul.github.io/Avionic-Mastodonte/`).

---

## À faire — Prioritaire

### 1. Extraire le résumé DRC dans `scripts/drc_summary.py`
- **État** : À faire *(premier exercice pratique autonome)*
- **Contexte** : dans [`.github/workflows/kicad10-ci.yml`](.github/workflows/kicad10-ci.yml#L100-L145), l'analyse du fichier `build/Reports/drc.json` est actuellement écrite en Python inline (*heredoc* `python3 - << 'EOF'`).
- **Objectif** : sortir cette logique dans un script autonome `scripts/drc_summary.py`, au même niveau que [`scripts/check_lcsc_stock.py`](scripts/check_lcsc_stock.py) et [`scripts/build_pages_site.py`](scripts/build_pages_site.py).
- **Spécification attendue** :
  - Interface CLI via `argparse` :
    - `--drc-json` (requis) : chemin vers le rapport JSON produit par `kicad-cli pcb drc --format json`.
    - `--strict` (drapeau optionnel) : retourne un code de sortie `1` s'il reste des erreurs DRC ou des pistes non connectées (`unconnected_items`).
    - `--summary-file` (optionnel) : enregistre le résumé Markdown sur disque (en plus de `GITHUB_STEP_SUMMARY` si la variable est définie).
  - Génère le tableau Markdown des erreurs regroupées par type (`collections.Counter`).
  - Émet les annotations GitHub Actions (`::error::` ou `::warning::`) uniquement lorsque `GITHUB_ACTIONS == 'true'`.
- **Intégration dans [`.github/workflows/kicad10-ci.yml`](.github/workflows/kicad10-ci.yml#L100-L145)** :
  - Remplacer le bloc *heredoc* par un appel direct à `python3 .kilaunch/scripts/drc_summary.py ...`.
- **Critères de validation** :
  - Exécution locale réussie sur un `drc.json` (avec et sans `--strict`).
  - Run complet vert sur `axpaul/Avionic-Mastodonte` après publication du tag `v1.0.3` et mise à jour du tag flottant `v1`.

---

## Backlog (évolutions futures)

### 2. Ajouter une CI interne de tests sur `KiLaunch`
- **État** : Idée
- **Objectif** : ajouter un workflow `.github/workflows/test.yml` dans `KiLaunch` qui lance des tests Python (`unittest` ou `pytest`) sur `scripts/drc_summary.py`, `scripts/check_lcsc_stock.py` (sur des fixtures locales sans appel réseau) et `scripts/build_pages_site.py` à chaque PR.

### 3. Afficher le statut DRC dans le portail GitHub Pages
- **État** : Idée
- **Objectif** : passer le résumé généré par `scripts/drc_summary.py` à [`scripts/build_pages_site.py`](scripts/build_pages_site.py) pour afficher un encart synthétique DRC (erreurs / warnings / ratsnest) directement sur le portail public.

### 4. Mettre à jour les versions d'actions GitHub (transition Node 24)
- **État** : Idée
- **Objectif** : mettre à jour `actions/checkout`, `actions/setup-python`, `actions/upload-artifact` et `actions/download-artifact` dans [`.github/workflows/kicad10-ci.yml`](.github/workflows/kicad10-ci.yml) vers les majeures compatibles Node 24 pour supprimer les avertissements de dépréciation Node 20 dans les logs.

### 5. Détection automatique des polices non portables (optionnel)
- **État** : Idée
- **Objectif** : signaler en CI les polices système non portables (`Arial`, `Calibri`, etc.) dans les `.kicad_sch` / `.kicad_pcb` qui provoquent des substitutions sous Linux Docker.
- **Note côté `Avionic-Mastodonte`** : les 11 `text_box` en `Arial` des schémas ont été passés en police vectorielle native KiCad (PR #3) ; il reste 46 textes de sérigraphie (`gr_text`) en `Calibri` dans `BR-Motor.kicad_pcb`, volontairement non modifiés tant que la mise en page sérigraphie n'est pas revue.

### 6. Brancher un second projet KiCad sur `KiLaunch@v1`
- **État** : Idée
- **Objectif** : appliquer [`examples/hardware-ci.yml`](examples/hardware-ci.yml) à un autre dépôt matériel (ex. `KinetiCoreDC-Light` ou une carte 2 couches) pour valider en conditions réelles le profil [`kibot/kibot-2layer.yaml`](kibot/kibot-2layer.yaml).

---

## Réalisé

- [x] Création du dépôt central réutilisable `axpaul/KiLaunch` (`v1.0.0` -> `v1.0.2`, tag `v1`).
- [x] Migration de `axpaul/Avionic-Mastodonte` vers `KiLaunch@v1` et nettoyage des fichiers obsolètes (PR #1 et PR #2).
- [x] Déploiement du portail public GitHub Pages (iBoM, schéma PDF, rendus 3D, Gerbers, stock LCSC).
- [x] Suppression des emojis dans la documentation, les rapports CI et le portail (remplacés par des badges CSS).
- [x] Correction du modèle 3D `J1` sur `BR-Motor.kicad_pcb` (passage au modèle officiel KiCad 10 `PinSocket_1x20_P2.54mm_Vertical.step`).
- [x] Séparation des jobs `build-pages` et `deploy-pages` dans [`.github/workflows/kicad10-ci.yml`](.github/workflows/kicad10-ci.yml#L202-L270) pour fiabiliser les déploiements GitHub Pages.
- [x] Suppression de `(face "Arial")` sur les 11 `text_box` des schémas `Avionic-Mastodonte` (PR #3, commit `7d812e8`).
