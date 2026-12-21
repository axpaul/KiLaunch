#!/usr/bin/env python3
"""
French descriptions of KiCad DRC violation types, shared by drc_summary.py and
build_pages_site.py.

Each entry gives a short title, what the check means, and how to fix it. The
`scope` key separates findings that describe the board itself ("design") from
findings produced by the CI environment rather than by the design
("environment"), such as footprint libraries that are not configured inside
the KiCad container. Unknown types fall back to the KiCad description.
"""

from __future__ import annotations

from typing import Any

DESIGN = "design"
ENVIRONMENT = "environment"

CATALOG: dict[str, dict[str, str]] = {
    # Electrical
    "clearance": {
        "title": "Isolation cuivre insuffisante",
        "why": "Deux objets cuivre de nets differents sont plus proches que la regle d isolation.",
        "fix": "Ecarter les pistes ou pads concernes, ou ajuster la classe de net si la regle est trop severe.",
    },
    "shorting_items": {
        "title": "Court-circuit entre nets",
        "why": "Deux objets de nets differents se touchent.",
        "fix": "Supprimer ou rerouter le cuivre en cause, puis relancer le DRC.",
    },
    "tracks_crossing": {
        "title": "Pistes qui se croisent",
        "why": "Deux pistes de nets differents se croisent sur la meme couche.",
        "fix": "Rerouter l une des pistes ou passer par un via.",
    },
    "unconnected_items": {
        "title": "Connexion manquante",
        "why": "Un chevelu (ratsnest) n est pas route : le circuit fabrique sera ouvert.",
        "fix": "Router la connexion ou verifier la zone de cuivre qui devait la realiser.",
    },
    "zones_intersect": {
        "title": "Zones de cuivre qui se chevauchent",
        "why": "Deux zones de nets differents avec la meme priorite se recouvrent.",
        "fix": "Donner des priorites differentes aux zones ou redessiner leurs contours.",
    },
    "isolated_copper": {
        "title": "Ilot de cuivre isole",
        "why": "Une portion de zone n est reliee a rien.",
        "fix": "Activer la suppression des ilots dans la zone ou ajouter un via de couture.",
    },
    "starved_thermal": {
        "title": "Pastille thermique incomplete",
        "why": "Le pad a moins de rayons thermiques que le minimum demande.",
        "fix": "Elargir l espace autour du pad ou reduire le minimum de rayons dans la zone.",
    },
    "net_conflict": {
        "title": "Conflit de net",
        "why": "Le net d un pad ne correspond pas a celui du schema.",
        "fix": "Mettre a jour le PCB depuis le schema (F8).",
    },
    "via_dangling": {
        "title": "Via non connecte",
        "why": "Un via n est relie qu a une couche ou a aucune.",
        "fix": "Supprimer le via ou le relier, sauf s il s agit d un via de couture volontaire.",
    },
    "track_dangling": {
        "title": "Piste en l air",
        "why": "Une extremite de piste n est reliee a rien.",
        "fix": "Supprimer le troncon inutile ou terminer la connexion.",
    },
    "copper_sliver": {
        "title": "Languette de cuivre fine",
        "why": "Une pointe de cuivre tres etroite peut se decoller a la fabrication.",
        "fix": "Retoucher le contour de la zone ou augmenter la largeur minimale.",
    },
    "solder_mask_bridge": {
        "title": "Pont de vernis insuffisant",
        "why": "L ouverture de vernis expose du cuivre de deux nets differents.",
        "fix": "Augmenter l ecart entre pads ou reduire l expansion du vernis.",
    },
    # Board edge and holes
    "copper_edge_clearance": {
        "title": "Cuivre trop proche du bord",
        "why": "Du cuivre est plus proche du contour de carte que la regle.",
        "fix": "Eloigner le cuivre du bord ou reculer le retrait de la zone.",
    },
    "hole_clearance": {
        "title": "Percage trop proche du cuivre",
        "why": "Un trou est trop proche d un objet cuivre d un autre net.",
        "fix": "Deplacer le trou ou le cuivre concerne.",
    },
    "hole_to_hole": {
        "title": "Trous trop proches",
        "why": "L ecart entre deux percages est sous le minimum du fabricant.",
        "fix": "Espacer les trous.",
    },
    "holes_co_located": {
        "title": "Trous superposes",
        "why": "Deux percages sont au meme endroit.",
        "fix": "Supprimer le doublon.",
    },
    "drill_out_of_range": {
        "title": "Diametre de percage hors limites",
        "why": "Un trou est plus petit ou plus grand que les limites definies.",
        "fix": "Ajuster le diametre ou les contraintes de la carte.",
    },
    "annular_width": {
        "title": "Couronne trop fine",
        "why": "L anneau de cuivre autour d un trou est sous la largeur minimale.",
        "fix": "Augmenter le diametre du pad ou du via, ou reduire le percage.",
    },
    "via_diameter": {
        "title": "Diametre de via hors limites",
        "why": "Le diametre d un via ne respecte pas les contraintes.",
        "fix": "Corriger la taille du via ou la regle de la classe de net.",
    },
    "track_width": {
        "title": "Largeur de piste hors limites",
        "why": "Une piste est plus fine ou plus large que la regle.",
        "fix": "Corriger la largeur ou la classe de net.",
    },
    "connection_width": {
        "title": "Section de cuivre trop etroite",
        "why": "Le passage de cuivre entre deux points est plus etroit que la regle.",
        "fix": "Elargir le passage dans la zone ou la piste.",
    },
    "invalid_outline": {
        "title": "Contour de carte invalide",
        "why": "Le contour Edge.Cuts n est pas ferme ou se recoupe.",
        "fix": "Fermer le contour sur Edge.Cuts.",
    },
    "pad_th_with_no_hole": {
        "title": "Pad traversant sans trou",
        "why": "Un pad traversant n a pas de percage.",
        "fix": "Corriger l empreinte.",
    },
    # Footprints and courtyards
    "courtyards_overlap": {
        "title": "Zones d encombrement qui se chevauchent",
        "why": "Les courtyards de deux empreintes se recouvrent : risque de collision a l assemblage.",
        "fix": "Ecarter les composants ou corriger le courtyard de l empreinte.",
    },
    "missing_courtyard": {
        "title": "Courtyard absent",
        "why": "L empreinte n a pas de zone d encombrement.",
        "fix": "Ajouter un courtyard dans l editeur d empreintes.",
    },
    "malformed_courtyard": {
        "title": "Courtyard mal forme",
        "why": "Le contour du courtyard n est pas ferme.",
        "fix": "Fermer le contour dans l editeur d empreintes.",
    },
    "missing_footprint": {
        "title": "Empreinte manquante sur le PCB",
        "why": "Un symbole du schema n a pas d empreinte placee.",
        "fix": "Mettre a jour le PCB depuis le schema (F8).",
    },
    "duplicate_footprints": {
        "title": "Empreinte en double",
        "why": "Deux empreintes portent la meme reference.",
        "fix": "Reannoter le schema puis mettre a jour le PCB.",
    },
    "extra_footprint": {
        "title": "Empreinte absente du schema",
        "why": "Une empreinte du PCB n a pas de symbole correspondant.",
        "fix": "Ajouter le symbole ou supprimer l empreinte.",
    },
    "footprint_type_mismatch": {
        "title": "Type d empreinte incoherent",
        "why": "L attribut CMS / traversant ne correspond pas aux pads.",
        "fix": "Corriger l attribut dans les proprietes de l empreinte.",
    },
    "lib_footprint_mismatch": {
        "title": "Empreinte differente de la librairie",
        "why": "La copie de l empreinte sur le PCB ne correspond plus a la version de la librairie.",
        "fix": "Verifier la difference, puis mettre a jour l empreinte depuis la librairie si elle est voulue.",
    },
    "lib_footprint_issues": {
        "title": "Librairie d empreintes introuvable",
        "why": "KiCad ne trouve pas la librairie d origine de l empreinte dans sa configuration.",
        "fix": "Verifier la table fp-lib-table du projet. Dans la CI, ce message vient en general d une table globale absente.",
    },
    # Silkscreen and text
    "silk_overlap": {
        "title": "Serigraphie qui se chevauche",
        "why": "Deux elements de serigraphie (texte, contour) se touchent ou sont trop proches.",
        "fix": "Deplacer les references ou reduire leur taille. Sans effet electrique.",
    },
    "silk_over_copper": {
        "title": "Serigraphie sur cuivre expose",
        "why": "De la serigraphie passe sur un pad : elle sera rognee par le fabricant.",
        "fix": "Deplacer le texte ou le trait hors des pads.",
    },
    "silk_edge_clearance": {
        "title": "Serigraphie trop proche du bord",
        "why": "De la serigraphie est coupee ou trop proche du contour de carte.",
        "fix": "Eloigner le texte ou le trait du bord. Sans effet electrique.",
    },
    "text_height": {
        "title": "Texte trop petit",
        "why": "La hauteur d un texte est sous le minimum lisible du fabricant.",
        "fix": "Augmenter la taille du texte.",
    },
    "text_thickness": {
        "title": "Trait de texte trop fin",
        "why": "L epaisseur du trait est sous le minimum du fabricant.",
        "fix": "Augmenter l epaisseur du texte.",
    },
    "mirrored_text_on_front_layer": {
        "title": "Texte en miroir sur la face avant",
        "why": "Un texte de la face avant est retourne.",
        "fix": "Desactiver le miroir du texte.",
    },
    "nonmirrored_text_on_back_layer": {
        "title": "Texte non retourne sur la face arriere",
        "why": "Un texte de la face arriere sera illisible une fois la carte retournee.",
        "fix": "Activer le miroir du texte.",
    },
    # Length tuning and rules
    "length_out_of_range": {
        "title": "Longueur hors tolerance",
        "why": "La longueur d un net ne respecte pas la regle d accord.",
        "fix": "Ajuster le routage ou la regle.",
    },
    "skew_out_of_range": {
        "title": "Decalage de longueur hors tolerance",
        "why": "L ecart de longueur entre nets d un groupe depasse la regle.",
        "fix": "Accorder les longueurs.",
    },
    "diff_pair_gap_out_of_range": {
        "title": "Ecart de paire differentielle hors limites",
        "why": "L espacement d une paire differentielle ne respecte pas la regle.",
        "fix": "Corriger l espacement de la paire.",
    },
    "diff_pair_uncoupled_length_too_long": {
        "title": "Paire differentielle trop longtemps decouplee",
        "why": "Les deux pistes de la paire sont separees sur une trop grande longueur.",
        "fix": "Router la paire au plus pres sur tout son trajet.",
    },
    "too_many_vias": {
        "title": "Trop de vias",
        "why": "Un net utilise plus de vias que la regle ne l autorise.",
        "fix": "Simplifier le routage du net.",
    },
    "assertion_failure": {
        "title": "Regle personnalisee non respectee",
        "why": "Une assertion d une regle DRC personnalisee a echoue.",
        "fix": "Lire la regle dans le fichier .kicad_dru du projet.",
    },
}

# Substrings in KiCad descriptions that identify findings produced by the CI
# container configuration rather than by the board itself.
_ENVIRONMENT_MARKERS = (
    "does not include the footprint library",
    "is not in the current library table",
    "footprint library not found",
    "library not found",
)


def classify_scope(vtype: str, description: str) -> str:
    """Return ENVIRONMENT when the finding comes from the CI setup, else DESIGN."""
    desc = (description or "").lower()
    if vtype == "lib_footprint_issues" and any(m in desc for m in _ENVIRONMENT_MARKERS):
        return ENVIRONMENT
    return DESIGN


def describe(vtype: str, fallback: str = "") -> dict[str, Any]:
    """Return title / why / fix for a DRC type, with a generic fallback."""
    entry = CATALOG.get(vtype)
    if entry:
        return {"known": True, **entry}
    return {
        "known": False,
        "title": fallback or vtype.replace("_", " "),
        "why": "Type de controle sans description dans KiLaunch. Voir le message KiCad ci-dessous.",
        "fix": "Ouvrir le PCB dans KiCad et lancer Inspecter > Controleur DRC pour localiser l element.",
    }
