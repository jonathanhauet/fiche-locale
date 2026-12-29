"""
Modeles de style du montage video : un jeu de reglages (sous-titres animes, zooms, bruitages, transitions...) applique en un clic. Quatre
modeles prets a l'emploi, plus les modeles enregistres par l'utilisateur (models.StyleMontage).
"""

import json

from . import models

TRANSITIONS_VALIDES = ("aucune", "melange", "flash", "zoom", "balayage", "glitch", "secousse")
CLES_BOOLEENNES = ("zooms", "mots", "accroche", "barre", "visage", "bruitages", "alterne", "pastille", "editorial", "partage")
HABILLAGES = ("vitrine", "preuve")                 # styles qui redessinent toute l'image (voir montage_habillage.py)

STYLES_PREDEFINIS = [
    {"id": "dynamique", "nom": "Dynamique", "description": "Zooms, sous-titres animés, bruitages et transitions variées : le style réseaux sociaux complet.",
     "reglages": {"style": "tendance", "zooms": True, "mots": True, "accroche": True, "barre": True, "visage": True, "bruitages": True, "transition": "melange", "alterne": False, "pastille": True}},
    {"id": "punchy", "nom": "Punchy", "description": "Cadrage alterné à chaque coupe, flash sur les jonctions et bruitages : très rythmé.",
     "reglages": {"style": "tendance", "zooms": False, "mots": True, "accroche": True, "barre": True, "visage": True, "bruitages": True, "transition": "flash", "alterne": True, "pastille": True}},
    {"id": "storytelling", "nom": "Storytelling", "description": "Zooms doux et sous-titres animés, sans bruitage ni transition : posé, pour raconter.",
     "reglages": {"style": "tendance", "zooms": True, "mots": True, "accroche": True, "barre": False, "visage": True, "bruitages": False, "transition": "aucune", "alterne": False, "pastille": True}},
    {"id": "editorial", "nom": "Éditorial (écran coupé)", "description": "Écran coupé en deux : illustrations et cartes en haut, vous en bas. Sous-titres en minuscules avec mots-clés en serif italique, transitions sobres.",
     "reglages": {"style": "tendance", "zooms": True, "mots": True, "accroche": True, "barre": False, "visage": True, "bruitages": True, "transition": "flash", "alterne": False,
                  "pastille": False, "editorial": True, "partage": True}},
    {"id": "sobre_pro", "nom": "Sobre pro", "description": "Sous-titres classiques, aucun effet : pour une vidéo institutionnelle.",
     "reglages": {"style": "sobre", "zooms": False, "mots": False, "accroche": False, "barre": False, "visage": True, "bruitages": False, "transition": "aucune", "alterne": False, "pastille": False}},
    {"id": "vitrine", "nom": "Vitrine (fond clair, moi détouré)",
     "description": "Fond clair, vous dans un cadre d'où votre tête dépasse, un objet en 3D qui illustre ce que vous dites, les mots quand ils sont prononcés. Vertical, 1 minute au plus, plus long à fabriquer.",
     "reglages": {"style": "tendance", "zooms": False, "mots": True, "accroche": True, "barre": False, "visage": True, "bruitages": True, "transition": "aucune", "alterne": False,
                  "pastille": False, "editorial": False, "partage": False, "habillage": "vitrine"}},
    {"id": "preuve", "nom": "Preuve (plein écran, la fiche Google)",
     "description": "Vous en plein écran, un titre lisible sans le son, et la fiche Google (note, horaires, photos) affichée et entourée quand vous en parlez. Vertical.",
     "reglages": {"style": "tendance", "zooms": False, "mots": True, "accroche": True, "barre": False, "visage": True, "bruitages": True, "transition": "aucune", "alterne": False,
                  "pastille": False, "editorial": False, "partage": False, "habillage": "preuve"}},
]


def nettoyer_reglages(brut) -> dict:
    """Ne garde que les reglages connus, avec le bon type (jamais de valeur libre venue du navigateur)."""
    brut = brut if isinstance(brut, dict) else {}
    propre = {cle: bool(brut[cle]) for cle in CLES_BOOLEENNES if cle in brut}
    if brut.get("style") in ("tendance", "sobre"):
        propre["style"] = brut["style"]
    if brut.get("transition") in TRANSITIONS_VALIDES:
        propre["transition"] = brut["transition"]
    if brut.get("habillage") in HABILLAGES:
        propre["habillage"] = brut["habillage"]
    return propre


def lister(db) -> list:
    """Modeles prets a l'emploi puis modeles enregistres : [{"id", "nom", "description", "reglages", "perso"}]."""
    liste = [{**style, "perso": False} for style in STYLES_PREDEFINIS]
    for ligne in db.query(models.StyleMontage).order_by(models.StyleMontage.nom).all():
        try:
            reglages = nettoyer_reglages(json.loads(ligne.reglages_json or "{}"))
        except ValueError:
            reglages = {}
        liste.append({"id": f"perso-{ligne.id}", "nom": ligne.nom, "description": "Votre style enregistré.", "reglages": reglages, "perso": True})
    return liste


def enregistrer(db, nom: str, reglages: dict):
    """Cree ou met a jour (meme nom) un modele personnel."""
    nom = " ".join(str(nom or "").split())[:60]
    if not nom:
        raise ValueError("Donnez un nom à ce style.")
    if nom.lower() in {s["nom"].lower() for s in STYLES_PREDEFINIS}:
        raise ValueError("Ce nom est déjà celui d'un modèle prêt à l'emploi : choisissez-en un autre.")
    ligne = db.query(models.StyleMontage).filter(models.StyleMontage.nom == nom).first() or models.StyleMontage(nom=nom)
    ligne.reglages_json = json.dumps(nettoyer_reglages(reglages))
    db.add(ligne)
    db.commit()
    return ligne


def supprimer(db, identifiant: str) -> bool:
    if not identifiant.startswith("perso-") or not identifiant[6:].isdigit():
        return False
    ligne = db.get(models.StyleMontage, int(identifiant[6:]))
    if not ligne:
        return False
    db.delete(ligne)
    db.commit()
    return True
