"""
Rapport Google Ads pour un client, mis a jour tout seul (demande de Jonathan du 18/12/2026 : « un rapport mis a jour automatiquement a partir
d'aujourd'hui pour que l'entreprise comprenne la campagne Google Ads », 1er client : French Habitat).

Un client = une entree de RAPPORTS (compte Google Ads, campagne suivie, date de depart, couleurs, journal de ce qui a ete fait).
- /rapport-ads/<cle>/<jeton> : page publique sans mot de passe, par lien secret (jeton derive de SECRET_KEY et de la cle), noindex ;
- /rapport-ads/<cle> : la meme page pour Jonathan connecte, avec le lien a partager, les erreurs de lecture et le classement des conversions.

Lecture EN LECTURE SEULE (requetes GAQL « SELECT » uniquement) avec la connexion Google Ads de la plateforme (models.ParametreGoogleAds,
compte gestionnaire 669-130-6801). Chaque partie est lue a part : une erreur sur l'une (villes, part de visibilite…) n'empeche pas les autres.
Les chiffres sont gardes en base (RapportAdsCache) et relus au plus toutes les DUREE_CACHE ; une lecture ratee garde les anciens chiffres.

Frequentation du site et fiche Google (demande de Jonathan du 18/12/2026 : « est-ce qu'on peut avoir d'autres donnees, comme la frequentation
du site ») : `ga4` (propriete Google Analytics, lue avec la connexion Search Console de l'agence, comme suivi_site.py) et `fiches` (motif du nom
des clients de la plateforme dont la fiche Google est reliee, toutes additionnees). Lues a chaque relecture, chacune a part (erreur montree
a Jonathan seulement). Periode : depuis le depart jusqu'a hier, comparee aux 28 jours d'avant le depart ; avant le lancement, les 28 derniers
jours comparés aux 28 d'avant. La section « Ce qui a ete fait » n'est plus montree (demande de Jonathan du 18/12/2026) : `journal` reste
comme memoire interne.

Campagnes Facebook et Instagram (demande de Jonathan du 21/12/2026 : Clos des Camellias et Les Amandiers, « le meme client ») : cle `meta`,
lue par meta_ads.py (lecture seule). La partie n'apparait chez le client qu'une fois Meta lu ; le refus eventuel est montre a Jonathan seulement.
"""

import hashlib
import hmac
import json
import os
import re
import threading
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import Session

from . import frequentation_assorh, google_ads_keywords, google_oauth, google_performance, meta_ads, models, suivi_ads, suivi_site
from . import liens_publics, stats_salveo
from .database import Base, obtenir_session

RAPPORTS = {
    "french-habitat": {
        "nom": "French Habitat", "metier": "traitement de l'humidité", "compte": "2605387280", "campagne": 23843325733,
        "depart": "2026-12-18",                 # jour des reglages : les chiffres du rapport partent de ce jour
        "conversions_avant_fiables": False,     # avant le depart, les demandes du formulaire n'etaient pas comptees (faute dans la page merci)
        "logo": "https://www.french-habitat.fr/wp-content/uploads/2025/10/cropped-Logo-French-Habitat.png",   # logo de l'en-tete du site (fond sombre)
        "site": "https://www.french-habitat.fr/",
        "ga4": "513042487",                     # propriete Google Analytics de french-habitat.fr (Site Kit, compte ARDIGITAL, 18/12/2026)
        "fiches": "frenchhabitat",              # fiches Google de la plateforme dont le nom contient ce motif (Thionville, Ludres…)
        "merci": {"/merci-diagnostic-humidite": "Diagnostic humidité"},
        "couleurs": {"fonce": "#1B3760", "nuit": "#191B32", "vert": "#93BA39", "vert_fonce": "#5E7F1F", "fond": "#F7F9FC", "bord": "#E5E9F0"},
        # classement force d'une action de conversion (nom exact -> « demande », « appel » ou « autre ») ; sinon par categorie et par nom
        "actions": {},
        "journal": [
            {"date": "2026-12-18", "titre": "Les demandes sont de nouveau comptées",
             "texte": "Les demandes de diagnostic envoyées par le formulaire du site n'arrivaient plus jusqu'à Google Ads, à cause d'une faute de frappe "
                      "dans le code de la page de remerciement. C'est corrigé et testé : chaque demande venue d'une annonce est maintenant comptée."},
            {"date": "2026-12-18", "titre": "Le budget va aux bonnes recherches",
             "texte": "Google règle désormais les enchères pour amener le plus de visites possible, avec un plafond de 4 € par clic. "
                      "24 mots clés qui attiraient surtout des bricoleurs (« comment enlever la moisissure », « vinaigre »…) ou des villes hors zone "
                      "sont en pause, et 33 types de recherches inutiles sont exclus."},
            {"date": "2026-12-18", "titre": "La bonne zone et les bons horaires",
             "texte": "Le Luxembourg, l'Allemagne et la Belgique sont exclus. Le bouton « Appeler » de l'annonce ne s'affiche que quand quelqu'un peut "
                      "décrocher : du lundi au vendredi, de 9 h à 12 h et de 14 h à 17 h 30."},
            {"date": "2026-12-18", "titre": "Des annonces et une page d'arrivée plus justes",
             "texte": "Les annonces, leurs liens et la page « Diagnostic humidité gratuit » disent la même chose que le site : plus de 150 avis Google "
                      "à 4,9/5, entreprise RGE Qualibat, intervention en Moselle et en Meurthe-et-Moselle, garantie décennale possible selon les travaux."},
        ],
        "prochaine_etape": "Après 3 à 4 semaines de demandes bien comptées (vers la mi-janvier), Google aura assez d'exemples pour viser directement "
                           "les personnes les plus susceptibles de demander un diagnostic, plutôt que de chercher seulement des clics.",
        "lies": ["meereen-habitat"],            # rapports des memes dirigeants, lies entre eux (lien en haut de page)
        # programmes immobiliers du meme client, annonces sur Facebook et Instagram (compte publicitaire « Meereen Habitat ») ;
        # depart = nouvelles pubs et suivi des demandes repare ; toute nouvelle campagne s'ajoute a la liste de son programme
        "meta": {
            "compte": "944204241463866", "depart": "2026-12-22",
            "programmes": [
                {"cle": "camellias", "nom": "Clos des Caméllias", "detail": "maisons neuves à Hettange-Grande", "site": "https://closdescamellias.com/",
                 "campagnes": ["120243507112280123"]},
                {"cle": "amandiers", "nom": "Résidence Les Amandiers", "detail": "appartements neufs à Apach", "site": "https://residence-les-amandiers.com/",
                 "campagnes": ["120243506688280123", "120253314890440123"]},
            ],
            "annonces": {"Proximite": "Proximité du Luxembourg", "Dernieres maisons": "Dernières maisons"},    # noms lisibles des pubs
        },
    },
    # Meereen Habitat (demande de Jonathan du 18/12/2026) : societe soeur de French Habitat au Luxembourg, deux campagnes (humidite, combles),
    # budget total de 1 500 EUR du 10 au 31/01/2027. Toutes les campagnes du compte sont suivies (pas de "campagne").
    "meereen-habitat": {
        "nom": "Meereen Habitat", "metier": "humidité, caves et isolation des combles au Luxembourg", "compte": "8552036042", "campagne": None,
        "depart": "2027-01-10",
        "conversions_avant_fiables": True,      # compte neuf : rien avant le depart
        "logo": "https://meereen-habitat.lu/wp-content/uploads/2021/07/MEEREEN-HABITAT_logo-noir-1-e1732015188223.png",
        "logo_clair": True,                     # logo noir : pose sur un fond blanc dans l'en-tete sombre
        "site": "https://meereen-habitat.lu/",
        "ga4": "354091887",                     # propriete Google Analytics de meereen-habitat.lu (Site Kit, 18/12/2026)
        "fiches": "meereen",
        "merci": {"/merci-demande-humidite": "Humidité", "/merci-demande-combles": "Combles"},
        "couleurs": {"fonce": "#1F2E4D", "nuit": "#141D31", "vert": "#C8102E", "vert_fonce": "#A30D25", "fond": "#FBFAF7", "bord": "#ECE8E0"},
        "actions": {},
        "lies": ["french-habitat"],
        "journal": [
            {"date": "2026-12-18", "titre": "Deux pages d'arrivée dédiées",
             "texte": "Une page pour l'humidité et les caves, une pour l'isolation des combles, chacune avec son formulaire court, le numéro "
                      "+352 661 555 418, des photos de vos chantiers, vos avis Google et la garantie de 10 ans sur vos travaux."},
            {"date": "2026-12-18", "titre": "Chaque demande est comptée",
             "texte": "Un formulaire envoyé ou un clic sur le numéro depuis ces pages est compté dans Google Ads, testé le jour même. "
                      "L'ancien code, qui envoyait les demandes vers un autre compte, est retiré."},
            {"date": "2026-12-18", "titre": "Deux campagnes prêtes pour le 10 janvier",
             "texte": "« Humidité et étanchéité des caves » (880 €) et « Isolation des combles » (620 €), du 10 au 31 janvier, sur tout le Luxembourg, "
                      "avec un plafond de 4 € par clic. Les recherches de bricoleurs, d'emploi ou de magasins de bricolage sont exclues."},
        ],
        "prochaine_etape": "Lancement le 10 janvier. Les premiers jours servent à repérer les recherches inutiles, exclues au fur et à mesure ; "
                           "un premier bilan est possible après 2 à 3 semaines.",
    },
}
DUREE_CACHE = timedelta(hours=3)                # Google Ads met a jour ses chiffres plusieurs fois par jour
DELAI_APRES_ERREUR = timedelta(minutes=20)
JOURS_AVANT = 28                                # periode de comparaison juste avant le depart
NB_RECHERCHES, NB_VILLES = 15, 10
FUSEAU = ZoneInfo("Europe/Paris")
ENTETES = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
JOURS_SEMAINE = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]

CATEGORIES_DEMANDE = {"SUBMIT_LEAD_FORM", "REQUEST_QUOTE", "CONTACT", "BOOK_APPOINTMENT", "QUALIFIED_LEAD", "CONVERTED_LEAD", "IMPORTED_LEAD", "SIGNUP"}
CATEGORIES_APPEL = {"PHONE_CALL_LEAD"}

REQUETE_CAMPAGNE = """
SELECT campaign.id, campaign.name, campaign.status, campaign.bidding_strategy_type, campaign_budget.amount_micros{total}
FROM campaign WHERE campaign.status != 'REMOVED'{filtre}
"""
REQUETE_JOURS = """
SELECT campaign.name, segments.date, metrics.impressions, metrics.clicks, metrics.cost_micros
FROM campaign WHERE segments.date BETWEEN '{du}' AND '{au}'{filtre}
"""
REQUETE_APPELS = """
SELECT campaign.name, segments.date, metrics.phone_calls
FROM campaign WHERE segments.date BETWEEN '{du}' AND '{au}'{filtre}
"""
REQUETE_CONVERSIONS = """
SELECT campaign.name, segments.date, segments.conversion_action_name, segments.conversion_action_category, metrics.all_conversions
FROM campaign WHERE segments.date BETWEEN '{du}' AND '{au}' AND metrics.all_conversions > 0{filtre}
"""
REQUETE_RECHERCHES = """
SELECT search_term_view.search_term, metrics.impressions, metrics.clicks, metrics.cost_micros
FROM search_term_view WHERE segments.date BETWEEN '{du}' AND '{au}' AND metrics.impressions > 0{filtre}
"""
# a part : le detail par action de conversion ne peut pas etre demande avec les clics et le cout ; seules les vraies demandes et les appels comptent
REQUETE_RECHERCHES_CONVERSIONS = """
SELECT search_term_view.search_term, segments.conversion_action_name, segments.conversion_action_category, metrics.all_conversions
FROM search_term_view WHERE segments.date BETWEEN '{du}' AND '{au}' AND metrics.all_conversions > 0{filtre}
"""
REQUETE_PART = """
SELECT metrics.search_impression_share, metrics.search_budget_lost_impression_share, metrics.search_rank_lost_impression_share
FROM campaign WHERE segments.date BETWEEN '{du}' AND '{au}'{filtre}
"""
REQUETE_VILLES = """
SELECT campaign.id, segments.geo_target_city, metrics.impressions, metrics.clicks, metrics.cost_micros
FROM user_location_view WHERE segments.date BETWEEN '{du}' AND '{au}' AND metrics.impressions > 0{filtre}
"""
REQUETE_ACTIONS = """
SELECT conversion_action.name, conversion_action.category, conversion_action.primary_for_goal
FROM conversion_action WHERE conversion_action.status = 'ENABLED'
"""

routeur = APIRouter()
_templates = Jinja2Templates(directory=os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates"))
_verrou = threading.Lock()


class RapportAdsCache(Base):
    """Derniers chiffres lus pour un rapport (une ligne par client)."""

    __tablename__ = "rapport_ads_cache"

    id = Column(Integer, primary_key=True)
    rapport = Column(String, index=True, unique=True)
    donnees_json = Column(Text, default="")
    erreur = Column(Text, default="")
    maj_le = Column(DateTime, nullable=True)                   # derniere lecture reussie
    essai_le = Column(DateTime, nullable=True)                 # derniere tentative


# ---------- acces

def jeton(cle: str) -> str:
    return hmac.new(os.getenv("SECRET_KEY", "").encode(), f"rapport-ads-{cle}".encode(), hashlib.sha256).hexdigest()[:40]


def _jeton_valide(cle: str, valeur: str) -> bool:
    return cle in RAPPORTS and bool(os.getenv("SECRET_KEY")) and hmac.compare_digest((valeur or "").encode(), jeton(cle).encode())


def _introuvable():
    return HTMLResponse("Page introuvable.", status_code=404, headers=ENTETES)


# ---------- lecture

def _micros(valeur) -> float:
    return (valeur or 0) / 1_000_000


def classer_action(rapport: dict, nom: str, categorie: str) -> str:
    """« demande » (formulaire, devis…), « appel » ou « autre » (pages vues, clics…), d'apres la configuration, la categorie puis le nom."""
    force = (rapport.get("actions") or {}).get(nom)
    if force:
        return force
    if categorie in CATEGORIES_APPEL or re.search(r"appel|call|t[ée]l[ée]phone", nom or "", re.I):
        return "appel"
    if categorie in CATEGORIES_DEMANDE or re.search(r"formulaire|form|diagnostic|devis|contact|demande|lead|merci", nom or "", re.I):
        return "demande"
    return "autre"


def message_erreur(erreur) -> str:
    """Le vrai motif d'un refus de Google Ads (GoogleAdsException.failure), sinon le texte de l'erreur."""
    try:
        details = [f"{e.error_code} {e.message}".strip() for e in erreur.failure.errors]
        if details:
            return " ; ".join(details)[:400]
    except AttributeError:
        pass
    return str(erreur)[:400]


def lire(rapport: dict, parametre_ads=None, aujourd_hui: date = None, executer=None) -> dict:
    """Lit le compte : jours (depuis JOURS_AVANT jours avant le depart), demandes et appels par jour, recherches, villes, part de visibilite.
    `executer(requete)` renvoie les lignes d'une requete GAQL : par defaut la vraie API (lecture seule) ; injecte dans les tests."""
    aujourd_hui = aujourd_hui or datetime.now(FUSEAU).date()
    depart = date.fromisoformat(rapport["depart"])
    debut = depart - timedelta(days=JOURS_AVANT)
    if executer is None:
        if not parametre_ads or not parametre_ads.refresh_token or not parametre_ads.developer_token:
            raise RuntimeError("La connexion Google Ads de la plateforme n'est pas faite (page Suivi Google Ads).")
        compte = suivi_ads.normaliser_id(rapport["compte"])
        service = google_ads_keywords.construire_client(parametre_ads).get_service("GoogleAdsService")
        executer = lambda requete: list(service.search(customer_id=compte, query=requete))
    filtre = f" AND campaign.id = {int(rapport['campagne'])}" if rapport.get("campagne") else ""
    plage = {"du": debut.isoformat(), "au": aujourd_hui.isoformat(), "filtre": filtre}
    depuis = {"du": depart.isoformat(), "au": aujourd_hui.isoformat(), "filtre": filtre}
    erreurs = {}

    campagnes = []
    try:                                                       # budget total de la campagne (campagnes a dates), lu s'il existe
        lignes_campagnes = executer(REQUETE_CAMPAGNE.format(filtre=filtre, total=", campaign_budget.total_amount_micros"))
    except Exception:                                          # noqa: BLE001 - champ inconnu de cette version de l'API : sans le total
        lignes_campagnes = executer(REQUETE_CAMPAGNE.format(filtre=filtre, total=""))
    for l in lignes_campagnes:
        campagnes.append({"nom": l.campaign.name, "statut": l.campaign.status.name, "budget_jour": round(_micros(l.campaign_budget.amount_micros), 2),
                          "budget_total": round(_micros(getattr(l.campaign_budget, "total_amount_micros", 0)), 2),
                          "encheres": l.campaign.bidding_strategy_type.name})

    jours = {}
    def jour(d):
        return jours.setdefault(d, {"date": d, "affichages": 0, "clics": 0, "cout": 0.0, "demandes": 0.0, "appels_conv": 0.0, "appels": 0})
    par_campagne = {}                                          # totaux depuis le depart, par campagne (utile quand le compte en a plusieurs)
    def camp(l):
        nom = getattr(getattr(l, "campaign", None), "name", None)
        if not nom or l.segments.date < depart.isoformat():
            return None
        return par_campagne.setdefault(nom, {"nom": nom, "affichages": 0, "clics": 0, "cout": 0.0, "formulaires": 0.0, "appels": 0.0})
    for l in executer(REQUETE_JOURS.format(**plage)):
        j = jour(l.segments.date)
        j["affichages"] += int(l.metrics.impressions); j["clics"] += int(l.metrics.clicks); j["cout"] += _micros(l.metrics.cost_micros)
        c = camp(l)
        if c:
            c["affichages"] += int(l.metrics.impressions); c["clics"] += int(l.metrics.clicks); c["cout"] += _micros(l.metrics.cost_micros)

    def partie(nom, fonction):
        try:
            return fonction()
        except Exception as erreur:                            # noqa: BLE001 - une partie en panne n'empeche pas les autres
            erreurs[nom] = message_erreur(erreur)
            return None

    def appels():
        for l in executer(REQUETE_APPELS.format(**plage)):
            jour(l.segments.date)["appels"] += int(l.metrics.phone_calls)
            c = camp(l)
            if c:
                c["appels"] += int(l.metrics.phone_calls)
    partie("appels", appels)

    actions = {}
    def conversions():
        for l in executer(REQUETE_CONVERSIONS.format(**plage)):
            nom, categorie = l.segments.conversion_action_name or "(sans nom)", l.segments.conversion_action_category.name
            genre = classer_action(rapport, nom, categorie)
            a = actions.setdefault(nom, {"nom": nom, "categorie": categorie, "genre": genre, "total": 0.0})
            n = float(l.metrics.all_conversions)
            a["total"] += n
            if genre == "demande":
                jour(l.segments.date)["demandes"] += n
            elif genre == "appel":
                jour(l.segments.date)["appels_conv"] += n
            c = camp(l)
            if c and genre == "demande":
                c["formulaires"] += n
    partie("conversions", conversions)

    def toutes_actions():
        for l in executer(REQUETE_ACTIONS):
            nom, categorie = l.conversion_action.name, l.conversion_action.category.name
            a = actions.setdefault(nom, {"nom": nom, "categorie": categorie, "genre": classer_action(rapport, nom, categorie), "total": 0.0})
            a["principale"] = bool(l.conversion_action.primary_for_goal)
    partie("actions", toutes_actions)

    def recherches():
        cumul = {}
        for l in executer(REQUETE_RECHERCHES.format(**depuis)):
            r = cumul.setdefault(l.search_term_view.search_term, {"recherche": l.search_term_view.search_term, "affichages": 0, "clics": 0, "cout": 0.0, "demandes": 0.0})
            r["affichages"] += int(l.metrics.impressions); r["clics"] += int(l.metrics.clicks)
            r["cout"] += _micros(l.metrics.cost_micros)
        def demandes():                                        # itineraires, pages vues... ne sont pas des demandes (constat du 28/12/2026)
            for l in executer(REQUETE_RECHERCHES_CONVERSIONS.format(**depuis)):
                genre = classer_action(rapport, l.segments.conversion_action_name or "(sans nom)", l.segments.conversion_action_category.name)
                if genre in ("demande", "appel") and l.search_term_view.search_term in cumul:
                    cumul[l.search_term_view.search_term]["demandes"] += float(l.metrics.all_conversions)
        partie("demandes par recherche", demandes)
        return sorted(cumul.values(), key=lambda r: (-r["clics"], -r["affichages"], r["recherche"]))[:60]
    liste_recherches = partie("recherches", recherches) or []

    def part():
        lignes = executer(REQUETE_PART.format(**depuis))
        if not lignes:
            return {}
        m = lignes[0].metrics
        return {"visibilite": float(m.search_impression_share or 0), "perdue_budget": float(m.search_budget_lost_impression_share or 0),
                "perdue_classement": float(m.search_rank_lost_impression_share or 0)}
    part_visibilite = partie("part", part) or {}

    def villes():
        cumul = {}
        for l in executer(REQUETE_VILLES.format(**depuis)):
            ressource = l.segments.geo_target_city
            if not ressource:
                continue
            v = cumul.setdefault(ressource, [0, 0, 0.0])
            v[0] += int(l.metrics.impressions); v[1] += int(l.metrics.clicks); v[2] += _micros(l.metrics.cost_micros)
        noms = suivi_ads._noms_par_lots(executer, set(cumul)) if cumul else {}
        lignes = [{"ville": ((noms.get(r) or {}).get("nom") or r).split(",")[0], "affichages": v[0], "clics": v[1], "cout": round(v[2], 2)} for r, v in cumul.items()]
        return sorted(lignes, key=lambda x: (-x["clics"], -x["affichages"]))[:30]
    liste_villes = partie("villes", villes) or []

    for j in jours.values():
        j["cout"] = round(j["cout"], 2)
    for c in par_campagne.values():
        c["cout"] = round(c["cout"], 2)
    return {"maj": datetime.utcnow().isoformat(timespec="seconds"), "aujourd_hui": aujourd_hui.isoformat(), "campagnes": campagnes,
            "par_campagne": sorted(par_campagne.values(), key=lambda c: (-c["cout"], c["nom"])),
            "jours": sorted(jours.values(), key=lambda j: j["date"]), "actions": sorted(actions.values(), key=lambda a: -a["total"]),
            "recherches": liste_recherches, "villes": liste_villes, "part": part_visibilite, "erreurs": erreurs}


# ---------- site (Google Analytics) et fiches Google

NB_JOURS_SITE = 28


def periodes(rapport: dict, aujourd_hui: date) -> tuple:
    """(debut, fin, debut_ref, fin_ref, lance) : jours complets jusqu'a hier."""
    depart = date.fromisoformat(rapport["depart"])
    hier = aujourd_hui - timedelta(days=1)
    if hier >= depart:
        return depart, hier, depart - timedelta(days=JOURS_AVANT), depart - timedelta(days=1), True
    debut = hier - timedelta(days=NB_JOURS_SITE - 1)
    return debut, hier, debut - timedelta(days=NB_JOURS_SITE), debut - timedelta(days=1), False


def clients_fiches(db: Session, motif: str) -> list:
    """Clients de la plateforme avec une fiche Google reliee dont le nom (sans accents, espaces ni ponctuation) contient le motif."""
    clients = (db.query(models.Client).filter(models.Client.location_id != "", models.Client.compte_google_id.isnot(None))
               .order_by(models.Client.id).all())
    return [c for c in clients if motif in re.sub(r"[^a-z]", "", stats_salveo._sans_accents(c.nom or ""))]


def lire_fiches(db: Session, rapport: dict, debut: date, fin: date) -> dict:
    """Appels, itineraires, clics vers le site et vues de toutes les fiches du client, additionnes jour par jour."""
    clients = clients_fiches(db, rapport["fiches"])
    if not clients:
        raise RuntimeError(f"Aucune fiche Google dont le nom contient « {rapport['fiches']} » n'est reliée à la plateforme.")
    lib = google_performance.LIBELLES
    jours = {}
    for client in clients:
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
        if not identifiants:
            raise RuntimeError(f"La connexion Google qui gère la fiche « {client.nom} » a expiré : reconnecte ce compte (Comptes Google).")
        for d, valeurs in google_performance.recuperer_statistiques_par_jour(identifiants, client.location_id, debut, fin).items():
            g = lambda m: int(valeurs.get(lib[m], 0) or 0)
            j = jours.setdefault(d.isoformat(), {"cle": d.isoformat(), "appels": 0, "itineraires": 0, "site": 0, "vues": 0})
            j["appels"] += g("CALL_CLICKS"); j["itineraires"] += g("BUSINESS_DIRECTION_REQUESTS"); j["site"] += g("WEBSITE_CLICKS")
            j["vues"] += sum(g(m) for m in ("BUSINESS_IMPRESSIONS_DESKTOP_MAPS", "BUSINESS_IMPRESSIONS_MOBILE_MAPS",
                                            "BUSINESS_IMPRESSIONS_DESKTOP_SEARCH", "BUSINESS_IMPRESSIONS_MOBILE_SEARCH"))
    liste = [jours[c] for c in sorted(jours)]
    while liste and not any(v for k, v in liste[-1].items() if k != "cle"):
        liste.pop()                                            # derniers jours pas encore publies par Google (renvoyes a 0)
    return {"noms": [c.nom for c in clients], "jours": liste}


def lire_site(db: Session, rapport: dict, aujourd_hui: date = None) -> dict:
    """Frequentation du site et fiches Google, chacune lue a part : ne leve jamais d'erreur (elles vont dans « erreurs »)."""
    aujourd_hui = aujourd_hui or datetime.now(FUSEAU).date()
    debut, fin, debut_ref, fin_ref, lance = periodes(rapport, aujourd_hui)
    resultat = {"du": debut.isoformat(), "au": fin.isoformat(), "du_ref": debut_ref.isoformat(), "au_ref": fin_ref.isoformat(),
                "lance": lance, "erreurs": {}}
    if rapport.get("ga4"):
        try:
            identifiants = frequentation_assorh.identifiants_analytics(db)
            if not identifiants:
                raise RuntimeError("Google Analytics n'est pas autorisé sur la connexion Search Console de la plateforme : "
                                   "reconnecte-la en laissant la case Analytics cochée.")
            resultat["ga4"] = suivi_site.lire_ga4(identifiants, rapport["ga4"], debut, fin, debut_ref, fin_ref)
        except Exception as erreur:                            # noqa: BLE001 - montree a Jonathan seulement
            resultat["erreurs"]["site"] = (f"propriété Analytics {rapport['ga4']} : " + str(erreur))[:500]
    if rapport.get("fiches"):
        try:
            resultat["fiche"] = lire_fiches(db, rapport, debut_ref, fin)
        except Exception as erreur:                            # noqa: BLE001 - montree a Jonathan seulement
            resultat["erreurs"]["fiche"] = str(erreur)[:500]
    return resultat


# ---------- cache

def _ligne(db: Session, cle: str, creer: bool = False):
    ligne = db.query(RapportAdsCache).filter(RapportAdsCache.rapport == cle).first()
    if not ligne and creer:
        ligne = RapportAdsCache(rapport=cle)
    return ligne


def donnees(db: Session, cle: str, forcer: bool = False, executer=None) -> tuple:
    """(chiffres gardes ou relus, erreur de la derniere lecture). Relit si les chiffres ont plus de DUREE_CACHE (20 min apres une erreur)."""
    ligne = _ligne(db, cle)
    attente = DELAI_APRES_ERREUR if ligne and ligne.erreur else DUREE_CACHE
    if forcer or not ligne or not ligne.essai_le or datetime.utcnow() - ligne.essai_le >= attente:
        with _verrou:
            ligne = _ligne(db, cle, creer=True)
            ligne.essai_le = datetime.utcnow()
            anciens = json.loads(ligne.donnees_json) if ligne.donnees_json else {}
            try:
                parametre = None if executer else db.query(models.ParametreGoogleAds).first()
                nouveaux = lire(RAPPORTS[cle], parametre, executer=executer)
                ligne.maj_le, ligne.erreur = datetime.utcnow(), ""
            except Exception as erreur:                        # noqa: BLE001 - affichee a Jonathan seulement ; les anciens chiffres restent
                nouveaux = {k: v for k, v in anciens.items() if k not in ("site", "meta")}
                ligne.erreur = str(erreur)[:500]
            if executer is None:                               # vraie lecture : site et fiches aussi (jamais d'erreur levee)
                nouveaux["site"] = lire_site(db, RAPPORTS[cle])
                if RAPPORTS[cle].get("meta"):
                    nouveaux["meta"] = meta_ads.lire_ou_garder(db, RAPPORTS[cle]["meta"], anciens.get("meta"), datetime.now(FUSEAU).date())
            else:
                nouveaux.update({k: anciens[k] for k in ("site", "meta") if k in anciens})
            ligne.donnees_json = json.dumps(nouveaux, ensure_ascii=False) if nouveaux else ""
            db.add(ligne)
            db.commit()
    return (json.loads(ligne.donnees_json) if ligne.donnees_json else {}), ligne.erreur or ""


# ---------- mise en forme

def _jour_long(d: date) -> str:
    return f"{d.day if d.day > 1 else '1er'} {MOIS[d.month - 1]} {d.year}"


def _jour_court(d: date) -> str:
    return f"{d.day if d.day > 1 else '1er'} {MOIS[d.month - 1]}"


def euros(valeur, decimales: int = 0) -> str:
    texte = f"{valeur:,.{decimales}f}".replace(",", " ").replace(".", ",")
    return f"{texte} €"


def nombre(valeur) -> str:
    return f"{round(valeur):,}".replace(",", " ")


def _total(jours: list) -> dict:
    t = {"affichages": sum(j["affichages"] for j in jours), "clics": sum(j["clics"] for j in jours), "cout": sum(j["cout"] for j in jours),
         "formulaires": sum(j["demandes"] for j in jours), "appels": sum(max(j["appels"], j["appels_conv"]) for j in jours), "nb_jours": len(jours)}
    t["demandes"] = t["formulaires"] + t["appels"]
    t["cpc"] = t["cout"] / t["clics"] if t["clics"] else None
    t["cout_demande"] = t["cout"] / t["demandes"] if t["demandes"] else None
    t["taux_clic"] = t["clics"] / t["affichages"] if t["affichages"] else None
    t["taux_demande"] = t["demandes"] / t["clics"] if t["clics"] else None
    return t


def _semaines(jours: list) -> list:
    semaines = {}
    for j in jours:
        d = date.fromisoformat(j["date"])
        lundi = d - timedelta(days=d.weekday())
        semaines.setdefault(lundi, []).append(j)
    resultat = []
    for lundi, liste in sorted(semaines.items()):
        premier, dernier = date.fromisoformat(liste[0]["date"]), date.fromisoformat(liste[-1]["date"])
        libelle = f"du {_jour_court(premier)} au {_jour_court(dernier)}" if premier != dernier else f"le {_jour_court(premier)}"
        resultat.append(dict(_total(liste), libelle=libelle))
    return resultat


def vue(rapport: dict, d: dict) -> dict:
    """Tout ce que la page affiche, calcule a partir des chiffres gardes."""
    depart = date.fromisoformat(rapport["depart"])
    aujourd_hui = date.fromisoformat(d.get("aujourd_hui") or datetime.now(FUSEAU).date().isoformat())
    tous = d.get("jours") or []
    jours_par_date = {j["date"]: j for j in tous}
    vide = {"affichages": 0, "clics": 0, "cout": 0.0, "demandes": 0.0, "appels_conv": 0.0, "appels": 0}
    depuis, cur = [], depart
    while cur <= aujourd_hui:
        depuis.append({**vide, **jours_par_date.get(cur.isoformat(), {}), "date": cur.isoformat()})
        cur += timedelta(days=1)
    avant = [j for j in tous if j["date"] < depart.isoformat()]
    t, ta = _total(depuis), _total(avant)
    nb = len(depuis)

    if aujourd_hui < depart:
        en_clair = (f"La campagne démarre le {_jour_long(depart)}. Les premiers chiffres apparaîtront ici dès les premiers jours : "
                    "Google les met à jour plusieurs fois par jour.")
    elif t["clics"] == 0 and t["affichages"] == 0:
        en_clair = (f"Les réglages ont été faits le {_jour_long(depart)}. Les premiers chiffres apparaissent ici dans les heures qui suivent : "
                    "Google les met à jour plusieurs fois par jour.")
    else:
        morceaux = [f"Depuis le {_jour_long(depart)} ({nb} jour{'s' if nb > 1 else ''}), la campagne a coûté {euros(t['cout'])}.",
                    f"L'annonce a été vue {nombre(t['affichages'])} fois sur Google et {nombre(t['clics'])} personne{'s ont' if t['clics'] > 1 else ' a'} cliqué pour venir sur le site."]
        if t["demandes"]:
            detail = []
            if t["formulaires"]:
                detail.append(f"{nombre(t['formulaires'])} par le formulaire")
            if t["appels"]:
                detail.append(f"{nombre(t['appels'])} par téléphone")
            morceaux.append(f"Cela a donné {nombre(t['demandes'])} demande{'s' if t['demandes'] >= 2 else ''} ({' et '.join(detail)}), "
                            f"soit environ {euros(t['cout_demande'])} par demande.")
        else:
            morceaux.append("Aucune demande n'a encore été comptée : c'est normal les premiers jours, il faut en général 2 à 3 semaines pour juger.")
        if nb < 14:
            morceaux.append("Ces premiers chiffres bougent encore beaucoup d'un jour à l'autre : il vaut mieux juger sur plusieurs semaines.")
        en_clair = " ".join(morceaux)

    avant_apres = None
    if ta["nb_jours"]:
        n_avant, n_depuis = ta["nb_jours"], max(nb, 1)
        avant_apres = {
            "nb_avant": n_avant, "du_avant": _jour_court(date.fromisoformat(avant[0]["date"])), "au_avant": _jour_court(date.fromisoformat(avant[-1]["date"])),
            "lignes": [
                {"libelle": "Clics par jour", "avant": f"{ta['clics'] / n_avant:.1f}".replace(".", ","), "depuis": f"{t['clics'] / n_depuis:.1f}".replace(".", ",") if t["clics"] else "—"},
                {"libelle": "Budget dépensé par jour", "avant": euros(ta["cout"] / n_avant), "depuis": euros(t["cout"] / n_depuis) if t["cout"] else "—"},
                {"libelle": "Prix moyen d'un clic", "avant": euros(ta["cpc"], 2) if ta["cpc"] else "—", "depuis": euros(t["cpc"], 2) if t["cpc"] else "—"},
                {"libelle": "Demandes comptées", "avant": nombre(ta["demandes"]) if rapport.get("conversions_avant_fiables", True) else "non comptées",
                 "depuis": nombre(t["demandes"])},
            ],
        }

    max_clics = max([j["clics"] for j in depuis] + [1])
    barres = [{"jour": f"{JOURS_SEMAINE[date.fromisoformat(j['date']).weekday()]} {date.fromisoformat(j['date']).day}", "clics": j["clics"],
               "demandes": round(j["demandes"] + max(j["appels"], j["appels_conv"])), "hauteur": round(100 * j["clics"] / max_clics),
               "aujourd_hui": j["date"] == aujourd_hui.isoformat()} for j in depuis[-42:]]

    part = d.get("part") or {}
    visibilite = None
    if part.get("visibilite"):
        visibilite = {"vue": round(100 * part["visibilite"]), "budget": round(100 * part.get("perdue_budget", 0)), "classement": round(100 * part.get("perdue_classement", 0))}

    campagnes = d.get("campagnes") or []
    suivies = [c for c in campagnes if c.get("statut") == "ENABLED"] or campagnes
    par_campagne = []
    for c in d.get("par_campagne") or []:
        demandes = c["formulaires"] + c["appels"]
        par_campagne.append(dict(c, demandes=demandes, cout_demande=c["cout"] / demandes if demandes else None))
    return {
        "depart": _jour_long(depart), "nb_jours": nb, "t": t, "en_clair": en_clair, "avant_apres": avant_apres, "barres": barres,
        "semaines": list(reversed(_semaines(depuis))), "recherches": [r for r in d.get("recherches") or [] if r["clics"] > 0][:NB_RECHERCHES],
        "villes": [v for v in d.get("villes") or [] if v["clics"] > 0][:NB_VILLES], "visibilite": visibilite,
        "budget_jour": sum(c.get("budget_jour") or 0 for c in suivies) if not any(c.get("budget_total") for c in suivies) else 0,
        "budget_total": sum(c.get("budget_total") or 0 for c in suivies), "actif": any(c.get("statut") == "ENABLED" for c in campagnes),
        "par_campagne": par_campagne if len(par_campagne) > 1 else [], "a_venir": aujourd_hui < depart, "actions": d.get("actions") or [],
        "erreurs": d.get("erreurs") or {},
    }


def _moyenne(x, nb) -> str:
    return f"{x / nb:.1f}".replace(".", ",").replace(",0", "") if nb else "—"


def vue_site(rapport: dict, s: dict) -> dict:
    """Parties « Le site internet » et « La fiche Google » ; {} sans aucune donnee."""
    if not s or not (s.get("ga4") or s.get("fiche")):
        return {"erreurs": (s or {}).get("erreurs") or {}} if s else {}
    du, au, du_ref, au_ref = (date.fromisoformat(s[k]) for k in ("du", "au", "du_ref", "au_ref"))
    lance = s.get("lance")
    nb, nb_ref = (au - du).days + 1, (au_ref - du_ref).days + 1
    periode = f"du {_jour_court(du)} au {_jour_court(au)}" if not lance else f"depuis le {_jour_long(du)}"

    def comparer(x, xr, nb_x=nb, nb_r=nb_ref):
        if lance:
            return f"soit {_moyenne(x, nb_x)} par jour, contre {_moyenne(xr, nb_r)} par jour les {nb_r} jours avant le lancement"
        return f"contre {nombre(xr)} les {nb_r} jours d'avant"

    resultat = {"periode": periode, "lance": lance, "erreurs": s.get("erreurs") or {}, "ga4": None, "fiche": None}
    g = s.get("ga4")
    if g:
        a, r = g["actuel"], g["ref"]
        canal = lambda liste, cle: sum(c["valeur"] for c in liste if c["cle"] in cle)
        pub, pub_ref = canal(g["canaux"], ("Paid Search", "Cross-network")), canal(g.get("canaux_ref", []), ("Paid Search", "Cross-network"))
        merci = rapport.get("merci") or {}
        form = sum(v for c, v in (g.get("merci") or {}).items() if c in merci)
        form_ref = sum(v for c, v in (g.get("merci_ref") or {}).items() if c in merci)
        total = sum(c["valeur"] for c in g["canaux"]) or 1
        canaux = [{"nom": suivi_site.CANAUX.get(c["cle"], c["cle"]), "txt": nombre(c["valeur"]), "part": round(100 * c["valeur"] / total)}
                  for c in g["canaux"][:6]]
        pages = {}
        for p in g.get("pages") or []:
            chemin = suivi_site.chemin_propre(p["cle"])
            if chemin not in merci:
                pages[chemin] = pages.get(chemin, 0) + p["valeur"]
        pages = [{"nom": stats_salveo.nom_page(c), "txt": nombre(v)} for c, v in sorted(pages.items(), key=lambda x: -x[1])[:6]]
        total_app = sum(x["valeur"] for x in g.get("appareils") or []) or 0
        mobile = next((x["valeur"] for x in g.get("appareils") or [] if x["cle"].lower() == "mobile"), 0)
        resultat["ga4"] = {
            "tuiles": [
                {"lib": "Visites du site", "val": nombre(a["visites"]), "exp": comparer(a["visites"], r["visites"])},
                {"lib": "Personnes", "val": nombre(a["visiteurs"]), "exp": comparer(a["visiteurs"], r["visiteurs"])},
                {"lib": "Visites venues de la publicité", "val": nombre(pub), "exp": comparer(pub, pub_ref)},
                {"lib": "Formulaires envoyés", "val": nombre(form), "exp": comparer(form, form_ref)},
            ],
            "canaux": canaux, "pages": pages,
            "mobile": round(100 * mobile / total_app) if total_app else None,
        }
    f = s.get("fiche")
    if f and f.get("jours"):
        dans = lambda j, d1, d2: d1.isoformat() <= j["cle"] <= d2.isoformat()
        cur = [j for j in f["jours"] if dans(j, du, au)]
        ref = [j for j in f["jours"] if dans(j, du_ref, au_ref)]
        t = {k: sum(j[k] for j in cur) for k in ("appels", "itineraires", "site", "vues")}
        tr = {k: sum(j[k] for j in ref) for k in ("appels", "itineraires", "site", "vues")}
        n_cur, n_ref = len(cur) or 1, len(ref) or 1
        dernier = date.fromisoformat(cur[-1]["cle"]) if cur else None
        resultat["fiche"] = {
            "noms": f.get("noms") or [], "jusqu_au": _jour_court(dernier) if dernier and dernier < au else "",
            "tuiles": [{"lib": lib, "val": nombre(t[k]), "exp": comparer(t[k], tr[k], n_cur, n_ref)} for k, lib in
                       (("appels", "Appels depuis la fiche"), ("itineraires", "Demandes d'itinéraire"), ("site", "Clics vers le site"), ("vues", "Vues de la fiche"))],
        } if cur else None
    return resultat


def _date_heure(iso: str) -> str:
    if not iso:
        return ""
    local = datetime.fromisoformat(iso).replace(tzinfo=ZoneInfo("UTC")).astimezone(FUSEAU)
    return f"{_jour_long(local.date())} à {local.hour} h {local.minute:02d}"


def _avant_depart(rapport: dict) -> bool:
    """Campagne pas encore lancee : la page annonce la date de depart (le compte peut encore etre illisible, ex. desactive)."""
    return datetime.now(FUSEAU).date() < date.fromisoformat(rapport["depart"])


def _page(request: Request, db: Session, cle: str, admin: bool):
    rapport = RAPPORTS[cle]
    d, erreur = donnees(db, cle)
    lien = liens_publics.lien(request, f"/rapport-ads/{cle}/{jeton(cle)}") if admin else ""
    journal = [dict(e, date=_jour_long(date.fromisoformat(e["date"]))) for e in sorted(rapport.get("journal") or [], key=lambda e: e["date"], reverse=True)]
    lies = [{"nom": RAPPORTS[k]["nom"], "lien": liens_publics.lien(request, f"/rapport-ads/{k}/{jeton(k)}")}
            for k in rapport.get("lies") or [] if k in RAPPORTS]
    m = meta_ads.vue(rapport.get("meta"), d.get("meta"))
    if m:
        m["depart"] = _jour_long(m["depart"])
    return _templates.TemplateResponse(request, "rapport_ads.html", {
        "m": m, "erreur_meta": (d.get("meta") or {}).get("erreur", "") if admin else "",
        "r": rapport, "c": rapport["couleurs"], "v": vue(rapport, d) if d.get("maj") or _avant_depart(rapport) else None,
        "s": vue_site(rapport, d.get("site")), "maj": _date_heure(d.get("maj", "")), "journal": journal, "lies": lies,
        "admin": admin, "lien": lien, "erreur": erreur if admin else "", "euros": euros, "nombre": nombre,
    }, headers=ENTETES)


@routeur.get("/rapport-ads/{cle}/{valeur}", response_class=HTMLResponse, name="rapport_ads_public")
def page_publique(cle: str, valeur: str, request: Request, db: Session = Depends(obtenir_session)):
    return _page(request, db, cle, admin=False) if _jeton_valide(cle, valeur) else _introuvable()


@routeur.get("/rapport-ads/{cle}", response_class=HTMLResponse)
def page_admin(cle: str, request: Request, db: Session = Depends(obtenir_session)):
    if not request.session.get("user_id"):
        return RedirectResponse("/connexion")
    if cle not in RAPPORTS:
        return _introuvable()
    if request.query_params.get("relire") == "1":
        donnees(db, cle, forcer=True)
    return _page(request, db, cle, admin=True)
