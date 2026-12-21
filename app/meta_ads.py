"""
Campagnes Facebook et Instagram (Meta) dans le rapport d'un client (demande de Jonathan du 21/12/2026 : « est-ce que la page de suivi pourrait
ajouter le Clos des Camellias et les Amandiers, car ca reste le meme client »). Utilise par rapport_ads.py, cle `meta` d'un rapport.

LECTURE SEULE : uniquement des GET sur /act_<compte>/insights (API Marketing), avec les connexions Meta de la plateforme (models.CompteMeta),
essayees de la plus recente a la plus ancienne. Il faut l'autorisation `ads_read` ET que la connexion ait acces au compte publicitaire.
Le jeton part dans l'en-tete Authorization, jamais dans l'adresse : une erreur reseau ne peut donc pas le recopier dans un message.

Demandes = evenement Prospect (Lead) du pixel, tel que Meta l'attribue a ses pubs. Avant `depart`, il etait compte plusieurs fois
(anciennes regles de l'outil de configuration de Meta, corrigees le 21/12/2026) : jamais montre au client.
"""

import json
import re
from datetime import date, datetime, timedelta

import requests

from . import models
from .meta_oauth import URL_GRAPH

JOURS_AVANT = 28
CHAMPS = "campaign_id,spend,impressions,inline_link_clicks,actions"
TYPES_DEMANDE = ("offsite_conversion.fb_pixel_lead", "lead")      # le premier trouve : « lead » reprend deja le pixel
MAX_PAGES = 40


class ErreurMetaAds(RuntimeError):
    pass


def appeler(chemin: str, parametres: dict, token: str) -> dict:
    try:
        reponse = requests.get(f"{URL_GRAPH}/{chemin}", params=parametres, headers={"Authorization": f"Bearer {token}"}, timeout=40)
    except requests.RequestException as erreur:
        raise ErreurMetaAds(f"Meta ne répond pas ({type(erreur).__name__}).")
    try:
        contenu = reponse.json()
    except ValueError:
        contenu = {}
    if reponse.status_code != 200:
        detail = (contenu.get("error") or {}) if isinstance(contenu, dict) else {}
        raise ErreurMetaAds(f"{detail.get('message') or 'réponse illisible'} (code {detail.get('code') or reponse.status_code})")
    return contenu


def _demandes(ligne: dict) -> float:
    valeurs = {a.get("action_type"): float(a.get("value") or 0) for a in ligne.get("actions") or []}
    return next((valeurs[t] for t in TYPES_DEMANDE if t in valeurs), 0.0)


def _insights(appel, token: str, compte: str, campagnes: list, du: date, au: date, **options) -> list:
    parametres = {"time_range": json.dumps({"since": du.isoformat(), "until": au.isoformat()}), "limit": 200,
                  "filtering": json.dumps([{"field": "campaign.id", "operator": "IN", "value": campagnes}]), **options}
    lignes = []
    for _ in range(MAX_PAGES):
        contenu = appel(f"act_{compte}/insights", parametres, token)
        lignes += contenu.get("data") or []
        pagination = contenu.get("paging") or {}
        suite = (pagination.get("cursors") or {}).get("after") if pagination.get("next") else None
        if not suite:
            return lignes
        parametres = dict(parametres, after=suite)
    raise ErreurMetaAds("trop de lignes renvoyées par Meta")


def _cumuler(cible: dict, ligne: dict):
    cible["cout"] = round(cible["cout"] + float(ligne.get("spend") or 0), 2)
    cible["affichages"] += int(ligne.get("impressions") or 0)
    cible["clics"] += int(ligne.get("inline_link_clicks") or 0)
    cible["demandes"] += _demandes(ligne)


def _vide(**autres) -> dict:
    return {**autres, "cout": 0.0, "affichages": 0, "clics": 0, "demandes": 0.0}


def lire(meta: dict, tokens: list, aujourd_hui: date, appel=appeler) -> dict:
    """Chiffres par programme et par jour (28 jours avant le depart compris), puis par publicite depuis le depart.
    `tokens` = [(nom de la connexion, jeton)] : la premiere qui peut lire le compte est utilisee."""
    if not tokens:
        raise ErreurMetaAds("Aucun compte Meta n'est connecté à la plateforme (page Comptes Meta).")
    depart = date.fromisoformat(meta["depart"])
    programme_de = {c: p["cle"] for p in meta["programmes"] for c in p["campagnes"]}
    refus = {}                                                  # motif -> connexions (la plateforme en a beaucoup, souvent avec le meme refus)
    for nom, token in tokens:
        try:
            lignes = _insights(appel, token, meta["compte"], list(programme_de), depart - timedelta(days=JOURS_AVANT), aujourd_hui,
                               level="campaign", time_increment=1, fields=CHAMPS)
        except ErreurMetaAds as erreur:
            refus.setdefault(f"{erreur}{_droit_manquant(appel, token)}", []).append(nom)
            continue
        jours = {p["cle"]: {} for p in meta["programmes"]}
        for l in lignes:
            cle = programme_de.get(str(l.get("campaign_id")))
            if cle:
                _cumuler(jours[cle].setdefault(l["date_start"], _vide(date=l["date_start"])), l)
        annonces, erreur_annonces = {p["cle"]: {} for p in meta["programmes"]}, ""
        if aujourd_hui >= depart:
            try:
                for l in _insights(appel, token, meta["compte"], list(programme_de), depart, aujourd_hui, level="ad",
                                   fields=CHAMPS + ",ad_id,ad_name"):
                    cle = programme_de.get(str(l.get("campaign_id")))
                    if cle:
                        _cumuler(annonces[cle].setdefault(l.get("ad_id"), _vide(nom=l.get("ad_name") or "")), l)
            except ErreurMetaAds as erreur:                    # le detail par pub manque : les totaux restent
                erreur_annonces = f"détail par publicité : {erreur}"
        return {"aujourd_hui": aujourd_hui.isoformat(), "maj": datetime.utcnow().isoformat(timespec="seconds"), "erreur": erreur_annonces,
                "programmes": {p["cle"]: {"jours": [jours[p["cle"]][d] for d in sorted(jours[p["cle"]])],
                                          "annonces": sorted(annonces[p["cle"]].values(), key=lambda a: -a["cout"])} for p in meta["programmes"]}}
    raise ErreurMetaAds(f"compte publicitaire {meta['compte']} illisible. " + " ; ".join(
        f"« {noms[0]} »{f' et {len(noms) - 1} autre(s) connexion(s)' if len(noms) > 1 else ''} : {motif}" for motif, noms in refus.items()))


def _droit_manquant(appel, token: str) -> str:
    """Dit si l'autorisation de lire les publicites manque, ou si c'est l'acces au compte."""
    try:
        droits = {p.get("permission") for p in appel("me/permissions", {}, token).get("data") or [] if p.get("status") == "granted"}
    except ErreurMetaAds:
        return ""
    if not droits:
        return ""
    if droits & {"ads_read", "ads_management"}:
        return " [autorisation ads_read présente : c'est l'accès au compte publicitaire qui manque]"
    return " [autorisation ads_read absente de cette connexion]"


def lire_ou_garder(db, meta: dict, anciens: dict, aujourd_hui: date) -> dict:
    """Jamais d'erreur levee : en cas de refus, les anciens chiffres restent et « erreur » est montree a Jonathan seulement."""
    comptes = db.query(models.CompteMeta).order_by(models.CompteMeta.id.desc()).all()
    try:
        return lire(meta, [(c.libelle or f"compte {c.id}", c.access_token) for c in comptes if c.access_token], aujourd_hui)
    except Exception as erreur:                                # noqa: BLE001 - une source en panne n'empeche pas le reste du rapport
        return dict(anciens or {}, erreur=str(erreur)[:900])


# ---------- mise en forme

def _total(jours: list) -> dict:
    t = {k: sum(j[k] for j in jours) for k in ("cout", "affichages", "clics", "demandes")}
    t["cpc"] = t["cout"] / t["clics"] if t["clics"] else None
    t["cout_demande"] = t["cout"] / t["demandes"] if t["demandes"] else None
    return t


def vue(meta: dict, d: dict) -> dict:
    """Ce que la page affiche ; None tant que Meta n'a jamais ete lu (la partie n'apparait alors pas chez le client)."""
    if not meta or not (d or {}).get("programmes"):
        return None
    depart, aujourd_hui = date.fromisoformat(meta["depart"]), date.fromisoformat(d["aujourd_hui"])
    a_venir = aujourd_hui < depart
    nb = max((aujourd_hui - depart).days + 1, 0)
    programmes = []
    for p in meta["programmes"]:
        lu = d["programmes"].get(p["cle"]) or {}
        jours = lu.get("jours") or []
        avant = _total([j for j in jours if j["date"] < meta["depart"]])
        nb_avant = min((aujourd_hui - depart).days + JOURS_AVANT + 1, JOURS_AVANT)      # avant le depart, la periode n'est pas complete
        t = _total([j for j in jours if j["date"] >= meta["depart"]])
        annonces = [dict(a, nom=_nom_annonce(meta, a["nom"]), cout_demande=a["cout"] / a["demandes"] if a["demandes"] else None)
                    for a in lu.get("annonces") or [] if a["cout"] > 0 or a["clics"]]
        programmes.append({"cle": p["cle"], "nom": p["nom"], "detail": p["detail"], "site": p["site"], "t": t, "avant": avant, "nb_avant": nb_avant,
                           "cout_jour": t["cout"] / nb if nb else None, "clics_jour": t["clics"] / nb if nb else None,
                           "cout_jour_avant": avant["cout"] / nb_avant if nb_avant else 0, "clics_jour_avant": avant["clics"] / nb_avant if nb_avant else 0,
                           "annonces": annonces})
    return {"depart": depart, "a_venir": a_venir, "nb": nb, "programmes": programmes, "t": _total([p["t"] for p in programmes])}


def _nom_annonce(meta: dict, nom: str) -> str:
    propre = re.sub(r"^\d+\s*-\s*", "", nom or "").strip()
    return (meta.get("annonces") or {}).get(propre, propre) or "Publicité"
