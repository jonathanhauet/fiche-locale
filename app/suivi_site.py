"""
Page de suivi du site d'un client (generique, demande de Jonathan du 11/12/2026 : « un tableau de suivi comme Salvéo » pour Jaëvi).

Un client = une entree de SITES (nom, adresse du site, propriete Google Analytics, pages merci, couleurs). Premier client : Jaëvi.
- /suivi/<cle>/<jeton> : page publique sans mot de passe, par lien secret (jeton derive de SECRET_KEY et de la cle du client).
- /suivi-site/<cle> : la meme page pour Jonathan connecte, avec le lien a partager et les erreurs de lecture.

Sources, toutes lues avec les connexions de l'agence (rien a demander au client) :
- Search Console (connexion Search Console de l'agence) : meme moteur que la page de Salvéo (stats_salveo.lire, vue…), avec le nom
  du client et sa propre regle « recherche avec le nom » ;
- Google Analytics 4 (meme jeton, scope analytics.readonly, comme la page de Franck : frequentation_assorh.identifiants_analytics) :
  visites, provenance, pages, appareils, villes, et les demandes comptees par les visites des pages merci (aucune donnee personnelle) ;
  ne compte que les visiteurs qui acceptent les cookies, la page le dit ;
- la fiche Google (Business Profile) : client de la plateforme dont le nom contient le motif du client, fiche reliee.

Les chiffres sont gardes en base (SuiviSiteCache, une ligne par client et par source ou periode) et relus en arriere-plan au plus
toutes les 12 h ; une lecture ratee garde les anciens chiffres. Une autre periode que le defaut est lue a la demande et gardee 12 h.
"""

import hashlib
import hmac
import json
import os
import re
import threading
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import Session

from . import frequentation_assorh, google_oauth, liens_publics, models, search_console
from . import stats_salveo as moteur
from .database import Base, SessionLocal, obtenir_session

SITES = {
    "jaevi": {
        "nom": "Jaëvi", "nom_long": "Jaëvi, club sport et santé à Mâcon", "url": "https://www.jaevi.fr/",
        "ga4": os.getenv("JAEVI_GA4_PROPRIETE", "352133645"),           # identifiant numerique de la propriete « Jaevi - GA4 » (11/12/2026)
        "marque": ("jaevi", "jaevy", "jaevie", "jaevii"),               # « jaëvi », « jaevi mâcon », « jaëvi club »… (sans accents ni espaces)
        "fiche": "jaevi",                                               # client de la plateforme dont le nom contient ce motif
        "exemple": "salle de sport Mâcon",
        "logo": "https://www.jaevi.fr/wp-content/uploads/2026/04/JAEVI-logo-15-TRANSPARENT-300x87.png", "logo_clair": True,
        "merci": {"/merci-seance-decouverte": "Séance découverte", "/merci-tarifs": "Tarifs", "/merci-contact": "Contact"},
        # bleu nuit et anis de jaevi.fr ; l'anis ne sert que de fond (boutons, part du cercle), jamais de couleur de texte
        "couleurs": {"nuit": "#1B2B45", "vert": "#1B2B45", "barre": "#3A5A8C", "menthe": "#2E5590", "or": "#C7D540", "jauge": "#eef1e3"},
    },
    # Le site de Jonathan : detail de la page de decision /mon-site (mon_site.py). « prive » : pas de lien public.
    "jonathan": {
        "nom": "Jonathan Hauët", "nom_long": "jonathanhauet.com", "url": "https://www.jonathanhauet.com/", "prive": True, "mot": "site",
        "ga4": os.getenv("JONATHAN_GA4_PROPRIETE", "365214593"),        # propriete « Jonathan Hauet - GA4 »
        "marque": ("hauet", "hauett", "jonathanh"), "fiche": "jonathanhauet", "exemple": "expert google business",
        "logo": "https://www.jonathanhauet.com/wp-content/uploads/2026/12/logo-jonathan-hauet.png",
        "merci": {"/confirmation-demande": "Formulaire"}, "merci_debut": "/confirmation-demande",
        "cookies": "Google Analytics ne compte que les visiteurs qui acceptent les cookies, et le bandeau date du 16 décembre 2026 : une comparaison avec avant cette date montre une fausse baisse.",
        "couleurs": {"nuit": "#0B1626", "vert": "#0E1A2B", "barre": "#1A73E8", "menthe": "#1A73E8", "or": "#FFD21F", "jauge": "#e8f0fe"},
    },
}
DUREE_CACHE = timedelta(hours=12)
DELAI_APRES_ERREUR = timedelta(minutes=30)
DELAI_ACTUALISER = timedelta(minutes=10)
URL_GA4 = "https://analyticsdata.googleapis.com/v1beta/properties/{}:runReport"
ENTETES = moteur.ENTETES
CANAUX = frequentation_assorh.CANAUX
APPAREILS = frequentation_assorh.APPAREILS

routeur = APIRouter()
_templates = Jinja2Templates(directory=os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates"))
_verrou = threading.Lock()
_en_cours = {cle: threading.Event() for cle in SITES}


class SuiviSiteCache(Base):
    """Derniers chiffres lus pour un client : source « google » (Search Console, 16 mois), « fiche », « ga4:<du>_<au>_<comparer> »,
    « sc:<du>_<au>_<comparer> » (periode choisie sur la page)."""

    __tablename__ = "suivi_site_cache"

    id = Column(Integer, primary_key=True)
    site = Column(String, index=True)
    cle = Column(String, index=True)
    donnees_json = Column(Text, default="")
    erreur = Column(Text, default="")
    maj_le = Column(DateTime, nullable=True)                   # derniere lecture reussie
    essai_le = Column(DateTime, nullable=True)                 # derniere tentative


# ---------- acces

def jeton(cle: str) -> str:
    return hmac.new(os.getenv("SECRET_KEY", "").encode(), f"suivi-site-{cle}".encode(), hashlib.sha256).hexdigest()[:40]


def _jeton_valide(cle: str, valeur: str) -> bool:
    return cle in SITES and bool(os.getenv("SECRET_KEY")) and hmac.compare_digest((valeur or "").encode(), jeton(cle).encode())


def _introuvable():
    return HTMLResponse("Page introuvable.", status_code=404, headers=ENTETES)


def est_marque(cle: str):
    """Regle « la recherche contient le nom du client » (accents, espaces et tirets ignores)."""
    motifs = SITES[cle]["marque"]

    def test(requete: str) -> bool:
        colle = re.sub(r"[^a-z0-9]", "", moteur._sans_accents(requete))
        return any(m in colle for m in motifs)
    return test


def client_fiche(db: Session, cle: str):
    """Le client de la plateforme avec sa fiche Google reliee dont le nom contient le motif du site, ou None."""
    motif = SITES[cle]["fiche"]
    clients = (db.query(models.Client).filter(models.Client.location_id != "", models.Client.compte_google_id.isnot(None))
               .order_by(models.Client.id).all())
    return next((c for c in clients if motif in re.sub(r"[^a-z]", "", moteur._sans_accents(c.nom or ""))), None)


# ---------- cache

def _ligne(db: Session, cle: str, source: str, creer: bool = False):
    ligne = db.query(SuiviSiteCache).filter(SuiviSiteCache.site == cle, SuiviSiteCache.cle == source).first()
    if not ligne and creer:
        ligne = SuiviSiteCache(site=cle, cle=source)
    return ligne


def _donnees(ligne) -> dict:
    return json.loads(ligne.donnees_json) if ligne and ligne.donnees_json else {}


def _garder(db: Session, cle: str, source: str, lecture) -> str:
    """Lit une source et garde le resultat ; en cas d'erreur, les anciens chiffres restent. Renvoie '' ou l'erreur."""
    ligne = _ligne(db, cle, source, creer=True)
    ligne.essai_le = datetime.utcnow()
    try:
        ligne.donnees_json = json.dumps(lecture(), ensure_ascii=False)
        ligne.maj_le, ligne.erreur = datetime.utcnow(), ""
    except Exception as erreur:                                # noqa: BLE001 - affichee a Jonathan seulement
        ligne.erreur = str(erreur)[:500]
    db.add(ligne)
    db.commit()
    return ligne.erreur


def _periode_gardee(db: Session, cle: str, source: str, lecture) -> dict:
    """Chiffres d'une periode choisie : gardes DUREE_CACHE, sinon lus tout de suite (une erreur remonte a l'appelant)."""
    ligne = _ligne(db, cle, source)
    if ligne and ligne.maj_le and datetime.utcnow() - ligne.maj_le < DUREE_CACHE and ligne.donnees_json:
        return _donnees(ligne)
    donnees = lecture()
    limite = datetime.utcnow() - DUREE_CACHE
    (db.query(SuiviSiteCache).filter(SuiviSiteCache.site == cle, SuiviSiteCache.maj_le < limite,
                                     SuiviSiteCache.cle.like("%:%")).delete(synchronize_session=False))
    ligne = _ligne(db, cle, source, creer=True)
    ligne.donnees_json, ligne.maj_le, ligne.essai_le, ligne.erreur = json.dumps(donnees, ensure_ascii=False), datetime.utcnow(), datetime.utcnow(), ""
    db.add(ligne)
    db.commit()
    return donnees


# ---------- Search Console

def acces_search_console(db: Session, cle: str) -> tuple:
    """(identifiants, propriete) avec la connexion Search Console de l'agence. RuntimeError avec une phrase claire sinon."""
    identifiants = google_oauth.obtenir_identifiants_search_console(db)
    if not identifiants:
        raise RuntimeError("Aucun compte Google connecté à la Search Console sur la plateforme (ou connexion expirée) : reconnecte-le depuis une fiche client.")
    sites = search_console.lister_sites(identifiants)
    site = search_console.suggerer_site(sites, SITES[cle]["url"])
    if not site:
        parametre = google_oauth.obtenir_parametre_search_console(db)
        compte = f" ({parametre.libelle})" if parametre and parametre.libelle else ""
        vus = ", ".join(s["site"].replace("sc-domain:", "") for s in sites[:12]) or "aucun site"
        raise RuntimeError(f"Le compte Google connecté à la plateforme{compte} ne voit pas {SITES[cle]['url']} dans la Search Console "
                           f"(il voit : {vus}{' …' if len(sites) > 12 else ''}). Ajoute ce compte comme utilisateur de la propriété "
                           "(Search Console › Paramètres › Utilisateurs et autorisations), ou connecte le compte qui y a accès.")
    return identifiants, site


# ---------- Google Analytics 4

def _ga4(identifiants, propriete: str, corps: dict) -> list:
    """Lignes d'un rapport GA4 : [(dimensions, metriques)], metriques en nombres."""
    reponse = requests.post(URL_GA4.format(propriete), headers={"Authorization": f"Bearer {identifiants.token}"}, json=corps, timeout=30)
    if reponse.status_code == 403:
        raise RuntimeError(f"Accès refusé par Google Analytics : le compte Google connecté à la plateforme n'a pas accès à la propriété {propriete}. "
                           "Dans Google Analytics : Administration › Gestion des accès à la propriété › + › ajoute ce compte en « Lecteur ».")
    if reponse.status_code != 200:
        raise RuntimeError(f"Échec de Google Analytics (code {reponse.status_code}) : {reponse.text[:300]}")
    return [([d.get("value", "") for d in l.get("dimensionValues", [])], [float(m.get("value") or 0) for m in l.get("metricValues", [])])
            for l in reponse.json().get("rows", []) or []]


def chemin_propre(chemin: str) -> str:
    """« /merci-tarifs/?x=1 » -> « /merci-tarifs »."""
    chemin = re.sub(r"^https?://[^/]+", "", chemin or "").split("?")[0].split("#")[0] or "/"
    return chemin.rstrip("/") or "/"


def lire_ga4(identifiants, propriete: str, debut: date, fin: date, debut_ref: date, fin_ref: date, merci_debut: str = "/merci") -> dict:
    """Tout ce que la partie « Visites du site » affiche, pour la periode et sa periode de comparaison (9 lectures)."""
    plage = lambda d, f: {"startDate": d.isoformat(), "endDate": f.isoformat()}
    metriques = [{"name": "activeUsers"}, {"name": "sessions"}, {"name": "screenPageViews"}, {"name": "engagedSessions"}]

    def totaux(d, f):
        lignes = _ga4(identifiants, propriete, {"dateRanges": [plage(d, f)], "metrics": metriques})
        m = lignes[0][1] if lignes else [0, 0, 0, 0]
        return {"visiteurs": int(m[0]), "visites": int(m[1]), "pages_vues": int(m[2]), "engagees": int(m[3])}

    def classement(dimension, metrique, limite, d=debut, f=fin):
        return [{"cle": dims[0], "valeur": int(m[0])} for dims, m in _ga4(identifiants, propriete, {
            "dateRanges": [plage(d, f)], "dimensions": [{"name": dimension}], "metrics": [{"name": metrique}],
            "orderBys": [{"metric": {"metricName": metrique}, "desc": True}], "limit": limite}) if m[0] > 0]

    def merci(d, f):
        lignes = _ga4(identifiants, propriete, {
            "dateRanges": [plage(d, f)], "dimensions": [{"name": "pagePath"}], "metrics": [{"name": "sessions"}],
            "dimensionFilter": {"filter": {"fieldName": "pagePath", "stringFilter": {"matchType": "BEGINS_WITH", "value": merci_debut}}}, "limit": 100})
        total = {}
        for dims, m in lignes:
            c = chemin_propre(dims[0])
            total[c] = total.get(c, 0) + int(m[0])
        return total

    par_jour = {dims[0]: int(m[0]) for dims, m in _ga4(identifiants, propriete, {
        "dateRanges": [plage(debut, fin)], "dimensions": [{"name": "date"}], "metrics": [{"name": "sessions"}], "limit": 1000})}
    return {
        "du": debut.isoformat(), "au": fin.isoformat(), "du_ref": debut_ref.isoformat(), "au_ref": fin_ref.isoformat(),
        "actuel": totaux(debut, fin), "ref": totaux(debut_ref, fin_ref),
        "jours": [{"cle": (debut + timedelta(days=i)).isoformat(), "visites": par_jour.get((debut + timedelta(days=i)).strftime("%Y%m%d"), 0)}
                  for i in range((fin - debut).days + 1)],
        "canaux": classement("sessionDefaultChannelGroup", "sessions", 12), "canaux_ref": classement("sessionDefaultChannelGroup", "sessions", 12, debut_ref, fin_ref),
        "sources": classement("sessionSourceMedium", "sessions", 12), "pages": classement("pagePath", "screenPageViews", 40),
        "appareils": classement("deviceCategory", "activeUsers", 5), "villes": classement("city", "activeUsers", 10),
        "merci": merci(debut, fin), "merci_ref": merci(debut_ref, fin_ref),
    }


def nom_source(valeur: str) -> str:
    """« google / cpc » -> « google · pub » ; « (direct) / (none) » -> « accès direct »."""
    source, _, support = (valeur or "").partition(" / ")
    if source == "(direct)":
        return "Accès direct"
    supports = {"organic": "recherche", "cpc": "publicité", "referral": "lien", "email": "e-mail", "(none)": "", "social": "réseau social"}
    support = supports.get(support, support)
    return f"{source} · {support}" if support else source


def vue_ga4(donnees: dict, site: dict, comparer: str, textes: dict) -> dict:
    """Partie « Visites du site » (Google Analytics), deja calculee pour le gabarit."""
    if not donnees:
        return {}
    a, r = donnees["actuel"], donnees["ref"]
    compare = bool(r["visites"])
    vs = textes["vs"]
    evo = lambda x, y: moteur.evolution(x, y) if compare else None
    taux = lambda t: round(100 * t["engagees"] / t["visites"]) if t["visites"] else None
    merci, merci_ref = donnees.get("merci", {}), donnees.get("merci_ref", {})
    types = [{"nom": nom, "valeur": merci.get(chemin, 0), "ref": merci_ref.get(chemin, 0)} for chemin, nom in site["merci"].items()]
    demandes, demandes_ref = sum(t["valeur"] for t in types), sum(t["ref"] for t in types)
    tuiles = [
        {"valeur": moteur.nombre(a["visites"]), "titre": "visites", "aide": "Nombre de visites du site, d'où qu'elles viennent (Google, pub, Facebook, e-mails…).",
         "evo": evo(a["visites"], r["visites"]), "vs": vs + moteur.nombre(r["visites"])},
        {"valeur": moteur.nombre(a["visiteurs"]), "titre": "personnes", "aide": "Personnes différentes (une personne qui revient 3 fois compte une fois).",
         "evo": evo(a["visiteurs"], r["visiteurs"]), "vs": vs + moteur.nombre(r["visiteurs"])},
        {"valeur": f"{taux(a)} %" if taux(a) is not None else "—", "titre": "visites actives",
         "aide": "Sur 100 visites, celles où la personne est restée plus de 10 secondes, a vu 2 pages ou a rempli un formulaire.",
         "evo": moteur._evolution_taux(taux(a), taux(r)) if compare else None, "vs": vs + (f"{taux(r)} %" if taux(r) is not None else "—")},
        {"valeur": moteur.nombre(demandes), "titre": "demandes envoyées", "aide": "Formulaires envoyés (" + ", ".join(t["nom"] for t in types) + "), comptés par la page de remerciement.",
         "evo": evo(demandes, demandes_ref), "vs": vs + moteur.nombre(demandes_ref)},
    ]
    total_canaux = sum(c["valeur"] for c in donnees["canaux"]) or 1
    ref_canaux = {c["cle"]: c["valeur"] for c in donnees.get("canaux_ref", [])}
    canaux = [{"nom": CANAUX.get(c["cle"], c["cle"]), "txt": moteur.nombre(c["valeur"]), "part": round(100 * c["valeur"] / total_canaux),
               "evo": evo(c["valeur"], ref_canaux.get(c["cle"], 0)) if ref_canaux.get(c["cle"]) else None} for c in donnees["canaux"]]
    maxi = lambda l: max((x["valeur"] for x in l), default=0) or 1

    def liste(lignes, nommer):
        m = maxi(lignes)
        return [{"nom": nommer(x["cle"]), "txt": moteur.nombre(x["valeur"]), "largeur": round(100 * x["valeur"] / m, 1)} for x in lignes]

    pages = {}
    for p in donnees["pages"]:
        chemin = chemin_propre(p["cle"])
        if chemin in site["merci"]:
            continue                                           # deja comptees dans les demandes
        pages[chemin] = pages.get(chemin, 0) + p["valeur"]
    pages = [{"cle": c, "valeur": v} for c, v in sorted(pages.items(), key=lambda x: -x[1])[:15]]
    total_app = sum(x["valeur"] for x in donnees["appareils"]) or 1
    appareils = [{"nom": APPAREILS.get(x["cle"].lower(), x["cle"]), "txt": moteur.nombre(x["valeur"]), "part": round(100 * x["valeur"] / total_app)}
                 for x in donnees["appareils"]]
    m_types = max((t["valeur"] for t in types), default=0) or 1
    types = [dict(t, txt=moteur.nombre(t["valeur"]), ref_txt=moteur.nombre(t["ref"]), largeur=round(100 * t["valeur"] / m_types, 1),
                  evo=evo(t["valeur"], t["ref"]) if t["ref"] else None) for t in types]
    clair = {}
    if a["visites"]:
        premier = canaux[0] if canaux else None
        clair["resume"] = (f"{moteur._s(a['visites'], 'visite')} sur le site, par {moteur._s(a['visiteurs'], 'personne')}"
                           + (f". La première source : {premier['nom'][:1].lower() + premier['nom'][1:]} ({premier['part']} % des visites)." if premier else "."))
        ecart = moteur._compare(a["visites"], r["visites"]) if compare else ""
        if ecart:
            clair["resume"] += f" C'est {ecart} {textes['ref']} ({moteur.nombre(r['visites'])})."
    if demandes:
        detail = ", ".join(f"{t['txt']} {t['nom'].lower()}" for t in types if t["valeur"])
        clair["demandes"] = (f"{moteur._s(demandes, 'formulaire')} envoyé{'s' if demandes > 1 else ''} : {detail}. Environ 1 visite sur "
                             f"{moteur.nombre(max(1, round(a['visites'] / demandes)))} se termine par une demande.")
    jours = donnees.get("jours") or []
    mj = max((j["visites"] for j in jours), default=0) or 1
    barres = []
    for j in jours:
        d = date.fromisoformat(j["cle"])
        barres.append({"hauteur": round(100 * j["visites"] / mj, 1), "bulle": f"{moteur.JOURS[d.weekday()].capitalize()} {moteur._jour(j['cle'])} : {moteur._s(j['visites'], 'visite')}",
                       "initiale": moteur.JOURS[d.weekday()][:2], "numero": str(d.day)})
    return {"tuiles": tuiles, "clair": clair, "canaux": canaux, "sources": liste(donnees["sources"], nom_source),
            "pages": liste(pages, lambda c: moteur.nom_page(c)), "pages_url": [site["url"].rstrip("/") + p["cle"] for p in pages],
            "appareils": appareils, "villes": liste(donnees["villes"], lambda v: v if v and v != "(not set)" else "Ville inconnue"),
            "types": types, "barres": barres if len(barres) <= 62 else [], "compare": compare}


# ---------- lecture en arriere-plan

def _periode_defaut(donnees: dict) -> tuple:
    """(debut, fin, comparer) des 28 derniers jours du haut de la page (memes regles que la page de Salvéo)."""
    debut, fin, _ = moteur.choisir_periode(donnees)
    premier = date.fromisoformat(donnees["jours"][0]["cle"]) if donnees.get("jours") else fin
    return debut, fin, moteur.choisir_comparaison(premier, debut, "an")[0]


def _periode_sans_search_console(aujourd_hui: date = None) -> tuple:
    """Sans chiffres de la Search Console : les 28 jours jusqu'a hier, compares a l'an dernier."""
    fin = (aujourd_hui or date.today()) - timedelta(days=1)
    return fin - timedelta(days=moteur.NB_JOURS - 1), fin, "an"


def _cle_ga4(debut: date, fin: date, comparer: str) -> str:
    return f"ga4:{debut.isoformat()}_{fin.isoformat()}_{comparer}"


def _lire_ga4_periode(db: Session, cle: str, debut: date, fin: date, comparer: str) -> dict:
    identifiants = frequentation_assorh.identifiants_analytics(db)
    if not identifiants:
        raise RuntimeError("Google Analytics n'est pas autorisé sur la connexion Search Console de la plateforme : reconnecte-la en laissant la case Analytics cochée.")
    debut_ref, fin_ref = moteur.periode_reference(debut, fin, comparer)
    return lire_ga4(identifiants, SITES[cle]["ga4"], debut, fin, debut_ref, fin_ref, SITES[cle].get("merci_debut", "/merci"))


def rafraichir(db: Session, cle: str, aujourd_hui: date = None) -> str:
    """Relit la Search Console, la fiche Google et Google Analytics (periode par defaut). Renvoie '' ou l'erreur Search Console."""
    aujourd_hui = aujourd_hui or date.today()
    with _verrou:
        _en_cours[cle].set()
        try:
            def google():
                identifiants, propriete = acces_search_console(db, cle)
                return moteur.lire(identifiants, propriete, aujourd_hui)
            erreur = _garder(db, cle, "google", google)
            client = client_fiche(db, cle)
            if client:
                _garder(db, cle, "fiche", lambda: moteur.lire_fiche(db, aujourd_hui, client, SITES[cle]["nom"]))
            donnees = _donnees(_ligne(db, cle, "google"))
            debut, fin, comparer = _periode_defaut(donnees) if donnees else _periode_sans_search_console(aujourd_hui)
            _garder(db, cle, _cle_ga4(debut, fin, comparer), lambda: _lire_ga4_periode(db, cle, debut, fin, comparer))
            return erreur
        finally:
            _en_cours[cle].clear()


def _rafraichir_silencieux(cle: str):
    db = SessionLocal()
    try:
        rafraichir(db, cle)
    except Exception:                                          # noqa: BLE001 - tache de fond : la page garde l'ancien cache
        _en_cours[cle].clear()
    finally:
        db.close()


def _lancer(cle: str):
    _en_cours[cle].set()
    threading.Thread(target=_rafraichir_silencieux, args=(cle,), daemon=True).start()


def relancer_si_perime(db: Session, cle: str) -> bool:
    """Lance une relecture en arriere-plan si les chiffres sont vieux. True si une lecture est en cours."""
    if _en_cours[cle].is_set():
        return True
    ligne = _ligne(db, cle, "google")
    attente = DELAI_APRES_ERREUR if ligne and ligne.erreur else DUREE_CACHE
    if ligne and ligne.essai_le and datetime.utcnow() - ligne.essai_le < attente:
        return False
    _lancer(cle)
    return True


# ---------- page

def _date_heure(moment) -> str:
    if not moment:
        return ""
    local = moment.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Europe/Paris"))
    return f"{moteur._jour(local.date().isoformat())} à {local.hour}h{local.minute:02d}"


def _page(request: Request, db: Session, cle: str, admin: bool, message: str = ""):
    site = SITES[cle]
    en_lecture = relancer_si_perime(db, cle)
    ligne = _ligne(db, cle, "google")
    donnees = _donnees(ligne)
    choix, alerte, erreur_ga4 = "28", "", ""
    comparer_choisi = "avant" if request.query_params.get("comparer") == "avant" else "an"
    a = {}
    if donnees:
        q = request.query_params
        debut, fin, choix = moteur.choisir_periode(donnees, q.get("periode", ""), q.get("du", ""), q.get("au", ""))
        premier = date.fromisoformat(donnees["jours"][0]["cle"]) if donnees.get("jours") else fin
        comparer, repli = moteur.choisir_comparaison(premier, debut, comparer_choisi)
        fin_donnees = date.fromisoformat(donnees["fin"])
        nb = (fin - debut).days + 1
        if not (fin == fin_donnees and nb == moteur.NB_JOURS and donnees.get("comparer", "avant") == comparer):
            try:
                lue = _periode_gardee(db, cle, f"sc:{debut.isoformat()}_{fin.isoformat()}_{comparer}",
                                      lambda: moteur.lire_periode(*acces_search_console(db, cle), debut, fin, comparer))
                donnees = dict(donnees, **dict(lue, comparer=comparer), periode_fin=fin.isoformat(), periode_nb=nb)
            except Exception as erreur:                        # noqa: BLE001 - on montre les 28 derniers jours plutot qu'une page cassee
                db.rollback()
                choix, debut, fin, comparer = "28", *_periode_defaut(donnees)
                alerte = "Google n'a pas pu lire cette période pour l'instant : voici les 28 derniers jours." + (f" ({str(erreur)[:200]})" if admin else "")
        donnees = dict(donnees, repli=repli)
    else:
        debut, fin, comparer = _periode_sans_search_console()
    source = _cle_ga4(debut, fin, comparer)
    gardee = _ligne(db, cle, source)
    if gardee and gardee.donnees_json:
        a = _donnees(gardee)
        erreur_ga4 = gardee.erreur
    elif gardee and gardee.erreur:
        erreur_ga4 = gardee.erreur
    elif not en_lecture:
        try:
            a = _periode_gardee(db, cle, source, lambda: _lire_ga4_periode(db, cle, debut, fin, comparer))
        except Exception as erreur:                        # noqa: BLE001 - la partie Analytics ne s'affiche pas, le reste oui
            db.rollback()
            erreur_ga4 = str(erreur)[:400]
    v = moteur.vue(donnees, None, site["nom"], est_marque(cle))
    if v and site.get("mot") and v["clair"].get("marque"):
        v["clair"]["marque"] = v["clair"]["marque"].replace("le club", f"le {site['mot']}")
    if v:
        debut, fin, comparer = date.fromisoformat(v["du"]), date.fromisoformat(v["au"]), v.get("comparer", "an")
    textes = moteur._textes_comparaison(comparer, (fin - debut).days + 1, *moteur.periode_reference(debut, fin, comparer))
    seule_ga4 = "" if v else f"Du {moteur._jour(debut.isoformat())} au {moteur._jour(fin.isoformat())} ({(fin - debut).days + 1} jours), comparé à {textes['ref']}."
    fiche = _ligne(db, cle, "fiche")
    client = client_fiche(db, cle) if admin else None
    lien = liens_publics.lien(request, f"/suivi/{cle}/{jeton(cle)}") if admin else ""
    base = f"/suivi/{cle}/{jeton(cle)}"
    return _templates.TemplateResponse(request, "suivi_site.html", {
        "s": site, "cle": cle, "v": v, "f": moteur.vue_fiche(_donnees(fiche), v.get("du", ""), v.get("au", ""), comparer_choisi, site["nom"]),
        "a": vue_ga4(a, site, comparer, textes), "seule_ga4": seule_ga4, "choix": choix, "comparaisons": moteur.COMPARAISONS,
        "comparer_choisi": comparer_choisi, "periodes": moteur.PERIODES, "alerte_periode": alerte, "en_lecture": en_lecture,
        "maj": _date_heure(ligne.maj_le) if ligne else "", "admin": admin, "base": base, "cartes": {},
        "erreur": (ligne.erreur if ligne else "") if admin else "", "erreur_ga4": erreur_ga4 if admin else "",
        "erreur_fiche": (fiche.erreur if fiche else "") if admin else "", "fiche_reliee": client.nom if client else "",
        "erreur_mots": _donnees(fiche).get("erreur_mots", "") if admin else "", "lien": lien, "message": message if admin else "",
    }, headers=ENTETES)


@routeur.get("/suivi/{cle}/{valeur}", response_class=HTMLResponse, name="suivi_site_public")
def page_publique(cle: str, valeur: str, request: Request, db: Session = Depends(obtenir_session)):
    return _page(request, db, cle, admin=False) if _jeton_valide(cle, valeur) and not SITES[cle].get("prive") else _introuvable()


@routeur.get("/suivi/{cle}/{valeur}/etat")
def etat(cle: str, valeur: str):
    """La page demande ici si la lecture en arriere-plan est finie, pour se recharger toute seule."""
    if not _jeton_valide(cle, valeur):
        return _introuvable()
    return JSONResponse({"en_lecture": _en_cours[cle].is_set()}, headers=ENTETES)


@routeur.post("/suivi/{cle}/{valeur}/actualiser")
def actualiser(cle: str, valeur: str, request: Request, db: Session = Depends(obtenir_session)):
    """Bouton « Actualiser » : relit tout de suite, au plus une fois toutes les 10 minutes."""
    if not _jeton_valide(cle, valeur):
        return _introuvable()
    ligne = _ligne(db, cle, "google")
    if not _en_cours[cle].is_set() and not (ligne and ligne.essai_le and datetime.utcnow() - ligne.essai_le < DELAI_ACTUALISER):
        (db.query(SuiviSiteCache).filter(SuiviSiteCache.site == cle, SuiviSiteCache.cle.like("ga4:%"))
         .delete(synchronize_session=False))                   # Analytics relu aussi pour les periodes choisies
        db.commit()
        _lancer(cle)
    return RedirectResponse(f"/suivi-site/{cle}" if request.session.get("user_id") else f"/suivi/{cle}/{valeur}", status_code=303, headers=ENTETES)


@routeur.get("/suivi-site/{cle}", response_class=HTMLResponse)
def page_admin(cle: str, request: Request, db: Session = Depends(obtenir_session)):
    if not request.session.get("user_id"):
        return RedirectResponse("/connexion")
    if cle not in SITES:
        return _introuvable()
    return _page(request, db, cle, admin=True)
