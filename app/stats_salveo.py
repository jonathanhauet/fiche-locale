"""
Page de statistiques Google de Salvéo Forme & Détente (client, Loubens), sur le modele de l'onglet Statistiques de Que faire a Royan.

- /salveo/<jeton> : page publique sans mot de passe, par lien secret (pour Julien). Le jeton est derive de SECRET_KEY : rien dans le depot.
- /stats-salveo : la meme page pour Jonathan connecte, avec le lien a partager et la connexion Google.

Sources : Search Console, et Brevo pour les newsletters (meme cle que les Actus Salvéo, lecture seule ; chiffres gardes a part dans
StatsSalveoBrevo pour qu'une panne de l'un n'efface pas l'autre ; les campagnes archivees dans Brevo ne sont pas montrees, demande du
08/12/2026), et allmysms pour les campagnes SMS (StatsSalveoSms ; lecture seulement : seules les routes GET /campaign sont appelees,
jamais un envoi, jamais le detail par numero de telephone), et la fiche Google de Salvéo (Business Profile : client de la plateforme dont le nom
contient Salveo, lu avec le compte Google de l'agence qui gere la fiche ; StatsSalveoFiche). Les envois (newsletters, SMS) sont marques sous
la courbe jour par jour. Les demandes recues viennent du Google Sheet « Demandes Salvéo » : un script du Sheet envoie seulement
leur nombre par jour et par type (StatsSalveoDemandes, POST /api/salveo/demandes). Le compte Google de Salvéo peut etre different de celui de l'agence : il a donc sa propre connexion
(ConnexionSalveo, meme adresse de retour /search-console/callback que l'agence). Si elle n'existe pas, celle de l'agence est essayee.

Les chiffres sont gardes en base et relus en arriere-plan au plus toutes les DUREE_CACHE ; une lecture ratee garde les anciens chiffres.
"""

import csv
import hashlib
import io
import hmac
import json
import os
import re
import threading
import unicodedata

import requests
from datetime import date, datetime, timedelta
from urllib.parse import quote, unquote, urlparse
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request as RequeteGoogle
from google.oauth2.credentials import Credentials
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import Session

from . import actus_salveo, google_oauth, google_performance, liens_publics, models, search_console
from .database import Base, SessionLocal, obtenir_session

URL_SITE = "https://salveo-forme-detente.fr/"
NB_JOURS = 28
NB_JOURS_QUESTIONS = 90
DUREE_CACHE = timedelta(hours=12)                 # Google publie ses chiffres une fois par jour
DELAI_APRES_ERREUR = timedelta(minutes=30)
NB_JOURS_BREVO = 365                              # newsletters des 12 derniers mois
MAX_MAILS = 40
MIN_DELIVRES = 5                                  # en dessous : envoi de test, pas montre
MAX_RAPPORTS = 15                                 # campagnes sans chiffres dans la liste : rapport complet demande une a une
MAX_PAGES_SMS = 40                                # 4 000 envois au plus sur 12 mois (les SMS un par un comptent chacun)
MAX_DETAILS_SMS = 30                              # une lecture par campagne SMS (allmysms peut limiter le nombre d'appels)
API_ALLMYSMS = "https://api.allmysms.com"
DELAI_ACTUALISER = timedelta(minutes=10)          # garde-fou du bouton « Actualiser »
ENTETES = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
APPAREILS = {"MOBILE": "Téléphone", "DESKTOP": "Ordinateur", "TABLET": "Tablette"}
JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")
# Recherches tapees comme une question (syntaxe RE2 de Google), meme regle que royan_actu/search_console.py
REGEX_QUESTIONS = (r"(^|\s)((qui|que|quoi|quand|quel|quelle|quels|quelles|où|pourquoi|comment|combien|lequel|laquelle|lesquels|lesquelles|"
                   r"est-ce|peut-on|faut-il|doit-on|y a-t-il|a quelle heure|à quelle heure)(\s|$)|qu')|\?")

_verrou = threading.Lock()
_en_cours = threading.Event()
routeur = APIRouter()
_templates = Jinja2Templates(directory=os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates"))


class ConnexionSalveo(Base):
    """Compte Google qui a acces a la Search Console de Salvéo (une seule ligne)."""

    __tablename__ = "stats_salveo_connexion"

    id = Column(Integer, primary_key=True)
    refresh_token = Column(Text, default="")
    libelle = Column(String, default="")


class StatsSalveo(Base):
    """Derniere lecture des chiffres (une seule ligne)."""

    __tablename__ = "stats_salveo"

    id = Column(Integer, primary_key=True)
    donnees_json = Column(Text, default="")
    erreur = Column(Text, default="")
    maj_le = Column(DateTime, nullable=True)                   # derniere lecture reussie
    essai_le = Column(DateTime, nullable=True)                 # derniere tentative


class StatsSalveoBrevo(Base):
    """Derniere lecture des chiffres des newsletters Brevo (une seule ligne)."""

    __tablename__ = "stats_salveo_brevo"

    id = Column(Integer, primary_key=True)
    donnees_json = Column(Text, default="")
    erreur = Column(Text, default="")
    maj_le = Column(DateTime, nullable=True)
    essai_le = Column(DateTime, nullable=True)


class StatsSalveoSms(Base):
    """Derniere lecture des chiffres des campagnes SMS allmysms (une seule ligne)."""

    __tablename__ = "stats_salveo_sms"

    id = Column(Integer, primary_key=True)
    donnees_json = Column(Text, default="")
    erreur = Column(Text, default="")
    maj_le = Column(DateTime, nullable=True)
    essai_le = Column(DateTime, nullable=True)


class StatsSalveoFiche(Base):
    """Derniere lecture des chiffres de la fiche Google de Salvéo (Business Profile, une seule ligne)."""

    __tablename__ = "stats_salveo_fiche"

    id = Column(Integer, primary_key=True)
    donnees_json = Column(Text, default="")
    erreur = Column(Text, default="")
    maj_le = Column(DateTime, nullable=True)
    essai_le = Column(DateTime, nullable=True)


class StatsSalveoDemandes(Base):
    """Nombre de demandes par jour et par type, envoye par le script du Google Sheet « Demandes Salvéo » (une seule ligne).
    Jamais de nom, de telephone ni d'e-mail : le script ne lit que les colonnes de la date et du type."""

    __tablename__ = "stats_salveo_demandes"

    id = Column(Integer, primary_key=True)
    donnees_json = Column(Text, default="")
    erreur = Column(Text, default="")
    maj_le = Column(DateTime, nullable=True)                   # dernier envoi accepte
    essai_le = Column(DateTime, nullable=True)                 # dernier envoi recu


class LienDemandesSalveo(Base):
    """Lien de publication CSV de l'onglet des totaux du Google Sheet des demandes (une seule ligne). Methode retenue le 09/12/2026 :
    le script Apps Script est bloque par Google sur le compte de Jonathan (« Cette appli est bloquée »)."""

    __tablename__ = "stats_salveo_demandes_lien"

    id = Column(Integer, primary_key=True)
    adresse = Column(Text, default="")


class PeriodeSalveo(Base):
    """Chiffres d'une periode choisie sur la page (autre que les 28 derniers jours), gardes DUREE_CACHE."""

    __tablename__ = "stats_salveo_periodes"

    id = Column(Integer, primary_key=True)
    cle = Column(String, index=True)                           # « 2026-10-01_2026-10-31 »
    donnees_json = Column(Text, default="")
    lu_le = Column(DateTime, nullable=True)


class ErreurSms(RuntimeError):
    """Phrase claire affichee a Jonathan seulement."""


# ---------- acces

def jeton() -> str:
    return hmac.new(os.getenv("SECRET_KEY", "").encode(), b"stats-salveo", hashlib.sha256).hexdigest()[:40]


def _jeton_valide(valeur: str) -> bool:
    return bool(os.getenv("SECRET_KEY")) and hmac.compare_digest((valeur or "").encode(), jeton().encode())


def _introuvable():
    return HTMLResponse("Page introuvable.", status_code=404, headers=ENTETES)


# ---------- connexion Google

def _identifiants_depuis(refresh_token: str):
    identifiants = Credentials(
        token=None, refresh_token=refresh_token, token_uri="https://oauth2.googleapis.com/token",
        client_id=google_oauth.CLIENT_ID, client_secret=google_oauth.CLIENT_SECRET, scopes=google_oauth.SCOPES_SEARCH_CONSOLE,
    )
    identifiants.refresh(RequeteGoogle())
    return identifiants


def site_salveo(identifiants) -> str:
    """Propriete Search Console de Salvéo visible par ce compte (domaine entier de preference), ou ''."""
    return search_console.suggerer_site(search_console.lister_sites(identifiants), URL_SITE)


def enregistrer_connexion(db: Session, refresh_token: str) -> str:
    """Garde le compte choisi s'il voit Salvéo. Renvoie '' si c'est bon, sinon le message a afficher (l'ancienne connexion est conservee)."""
    identifiants = _identifiants_depuis(refresh_token)
    email = google_oauth._recuperer_email(identifiants.token) or "ce compte"
    if not site_salveo(identifiants):
        return f"Le compte {email} ne voit pas Salvéo dans la Search Console. Recommence en choisissant l'autre compte Google."
    connexion = db.query(ConnexionSalveo).first() or ConnexionSalveo()
    connexion.refresh_token, connexion.libelle = refresh_token, email
    db.add(connexion)
    db.commit()
    return ""


def acces_search_console(db: Session) -> tuple:
    """(identifiants, propriete). Leve RuntimeError avec une phrase claire si Salvéo n'est pas lisible."""
    connexion = db.query(ConnexionSalveo).first()
    if connexion and connexion.refresh_token:
        compte = connexion.libelle
        try:
            identifiants = _identifiants_depuis(connexion.refresh_token)
        except GoogleAuthError:
            raise RuntimeError(f"Google ne reconnaît plus l'accès de {compte} : reconnecte le compte Google de Salvéo.")
    else:
        compte = "connecté à la plateforme"
        identifiants = google_oauth.obtenir_identifiants_search_console(db)
        if not identifiants:
            raise RuntimeError("Aucun compte Google connecté pour Salvéo.")
    site = site_salveo(identifiants)
    if not site:
        raise RuntimeError(f"Le compte Google {compte} ne voit pas Salvéo dans la Search Console.")
    return identifiants, site


# ---------- lecture Search Console

def _lire(identifiants, site: str, debut: date, fin: date, dimensions: list, limite: int, regex: str = "") -> list:
    corps = {"startDate": debut.isoformat(), "endDate": fin.isoformat(), "dimensions": dimensions, "rowLimit": limite}
    if regex:
        corps["dimensionFilterGroups"] = [{"filters": [{"dimension": "query", "operator": "includingRegex", "expression": regex}]}]
    return search_console._appeler(identifiants, "POST", f"/sites/{quote(site, safe='')}/searchAnalytics/query", json=corps).get("rows", [])


def _ligne(r: dict) -> dict:
    return {"cle": r["keys"][0], "clics": int(r.get("clicks", 0)), "affichages": int(r.get("impressions", 0)), "position": float(r.get("position", 0))}


def _sans_accents(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if unicodedata.category(c) != "Mn")


def est_recherche_marque(requete: str) -> bool:
    """« salvéo », « salveo loubens », « sal veo », « forme et détente loubens »…"""
    colle = re.sub(r"[^a-z0-9]", "", _sans_accents(requete))
    return any(m in colle for m in ("salveo", "salveau", "salvea", "formedetente", "formeetdetente"))


COMPARAISONS = (("an", "la même période l'an dernier"), ("avant", "la période juste avant"))


def _an_dernier(d: date) -> date:
    """Meme jour un an plus tot (le 29 fevrier devient le 28)."""
    try:
        return d.replace(year=d.year - 1)
    except ValueError:
        return d.replace(year=d.year - 1, day=28)


def periode_reference(debut: date, fin: date, comparer: str) -> tuple:
    """(debut, fin) de la periode de comparaison : memes dates un an plus tot (« an ») ou meme longueur juste avant (« avant »)."""
    if comparer == "an":
        return _an_dernier(debut), _an_dernier(fin)
    nb = (fin - debut).days + 1
    return debut - timedelta(days=nb), debut - timedelta(days=1)


def choisir_comparaison(premier: date, debut: date, comparer: str = "an") -> tuple:
    """(comparaison, repli). Par defaut la meme periode l'an dernier : perimetre constant, les saisons ne faussent rien (demande de Jonathan,
    08/12/2026). La periode juste avant si elle est demandee, ou si Google n'a plus les chiffres d'il y a un an (repli = True)."""
    if comparer == "avant":
        return "avant", False
    if _an_dernier(debut) < premier:
        return "avant", True
    return "an", False


def _textes_comparaison(comparer: str, nb: int, debut_ref: date, fin_ref: date, repli: bool = False, garde: str = "16 mois") -> dict:
    if comparer == "an":
        return {"ref": "la même période l'an dernier", "de": "de la même période l'an dernier", "vs": "Même période l'an dernier : ",
                "vs7": "Mêmes 7 jours l'an dernier : ",
                "phrase": f"comparé à la même période un an plus tôt (du {_jour(debut_ref.isoformat())} {debut_ref.year} au {_jour(fin_ref.isoformat())} {fin_ref.year})"}
    return {"ref": f"les {nombre(nb)} jours d'avant", "de": f"des {nombre(nb)} jours d'avant", "vs": f"{nombre(nb)} jours d'avant : ", "vs7": "7 jours d'avant : ",
            "phrase": f"comparé aux {nombre(nb)} jours juste avant" + (f" (Google ne garde que {garde} de chiffres : impossible de comparer cette période "
                                                                     "à l'an dernier)" if repli else "")}


def lire(identifiants, site: str, aujourd_hui: date) -> dict:
    """Tout ce qu'il faut pour la page : 8 lectures chez Google."""
    rang = aujourd_hui.year * 12 + aujourd_hui.month - 1 - 15                    # premier jour du mois, 15 mois plus tot (Google garde 16 mois)
    jours = [_ligne(r) for r in _lire(identifiants, site, date(rang // 12, rang % 12 + 1, 1), aujourd_hui, ["date"], 600)]
    jours.sort(key=lambda j: j["cle"])
    fin = date.fromisoformat(jours[-1]["cle"]) if jours else aujourd_hui - timedelta(days=search_console.RETARD_DONNEES_JOURS)
    debut = fin - timedelta(days=NB_JOURS - 1)
    comparer = choisir_comparaison(date.fromisoformat(jours[0]["cle"]) if jours else fin, debut)[0]
    return {"site": site, "fin": fin.isoformat(), "jours": jours, **lire_periode(identifiants, site, debut, fin, comparer)}


def lire_periode(identifiants, site: str, debut: date, fin: date, comparer: str = "an") -> dict:
    """Recherches, pages, appareils et questions d'une periode, plus la periode de comparaison (periode_reference) : 7 lectures chez Google."""
    debut_prec, fin_prec = periode_reference(debut, fin, comparer)

    def lignes(dimension, d, f, limite):
        return [_ligne(r) for r in _lire(identifiants, site, d, f, [dimension], limite)]

    page_de = {}                                               # recherche -> page de Salvéo la plus affichee pour elle
    for r in _lire(identifiants, site, debut, fin, ["query", "page"], 2000):
        recherche, page = r["keys"]
        if r.get("impressions", 0) > page_de.get(recherche, ("", 0))[1]:
            page_de[recherche] = (page, r.get("impressions", 0))
    debut_q = min(debut, fin - timedelta(days=NB_JOURS_QUESTIONS - 1))        # au moins 3 mois : les questions sont rares
    return {
        "requetes": lignes("query", debut, fin, 1000), "requetes_prec": lignes("query", debut_prec, fin_prec, 1000),
        "pages": lignes("page", debut, fin, 300), "pages_prec": lignes("page", debut_prec, fin_prec, 300),
        "appareils": lignes("device", debut, fin, 5), "page_de": {q: p for q, (p, _) in page_de.items()},
        "questions": [_ligne(r) for r in _lire(identifiants, site, debut_q, fin, ["query"], 300, REGEX_QUESTIONS)], "comparer": comparer,
    }


# ---------- lecture Brevo (newsletters)

def _chiffres_campagne(c: dict) -> dict:
    """Totaux d'une campagne : globalStats, sinon la somme des listes (campaignStats)."""
    stats = c.get("statistics") or {}
    totaux = dict(stats.get("globalStats") or {})
    if not totaux.get("delivered"):
        totaux = {}
        for par_liste in stats.get("campaignStats") or []:
            for cle, valeur in par_liste.items():
                if cle != "listId" and isinstance(valeur, (int, float)) and not cle.lower().endswith("rate"):
                    totaux[cle] = totaux.get(cle, 0) + valeur
    return totaux


def lire_brevo(aujourd_hui: date) -> dict:
    """Newsletters envoyees ces 12 derniers mois, avec leurs chiffres. Leve actus_salveo.ErreurActus avec une phrase claire."""
    depuis = aujourd_hui - timedelta(days=NB_JOURS_BREVO)
    liste = actus_salveo._brevo("emailCampaigns", type="classic", status="sent", limit=50, sort="desc", excludeHtmlContent="true")
    archivees = {str(c.get("id")) for c in (actus_salveo._brevo("emailCampaigns", type="classic", status="archive", limit=100, sort="desc",
                                                                excludeHtmlContent="true").get("campaigns") or [])}
    mails, rapports = [], 0
    for c in liste.get("campaigns") or []:
        if not c.get("id"):
            continue
        if c.get("status") != "sent" or str(c["id"]) in archivees:          # archivee dans Brevo : jamais montree (demande du 08/12/2026)
            continue
        envoyee = actus_salveo._date_brevo(c.get("sentDate"))
        if not envoyee or envoyee.date() < depuis:
            continue
        chiffres = _chiffres_campagne(c)
        if not chiffres.get("delivered") and rapports < MAX_RAPPORTS:
            rapports += 1
            chiffres = _chiffres_campagne(actus_salveo._brevo(f"emailCampaigns/{int(c['id'])}", excludeHtmlContent="true"))
        n = lambda cle: int(chiffres.get(cle) or 0)
        mails.append({"id": int(c["id"]), "nom": str(c.get("name") or "").strip(), "sujet": str(c.get("subject") or "").strip(),
                      "envoyee_le": envoyee.isoformat(timespec="minutes"), "envoyes": n("sent"), "delivres": n("delivered"),
                      "ouvertures": n("uniqueViews"), "clics": n("uniqueClicks"), "desinscrits": n("unsubscriptions"),
                      "rebonds": n("hardBounces") + n("softBounces"), "apple": n("appleMppOpens")})
    mails.sort(key=lambda m: m["envoyee_le"], reverse=True)
    return {"lu_le": aujourd_hui.isoformat(), "mails": mails[:MAX_MAILS], "archivees": len(archivees)}


# ---------- lecture allmysms (SMS)

def identifiants_sms():
    login, cle = (os.getenv("SALVEO_ALLMYSMS_LOGIN") or "").strip(), (os.getenv("SALVEO_ALLMYSMS_API_KEY") or "").strip()
    return (login, cle) if login and cle else None


def _allmysms(chemin: str, corps: dict) -> dict:
    """GET seulement (l'API allmysms lit ses parametres dans un corps JSON, meme en GET)."""
    identifiants = identifiants_sms()
    if not identifiants:
        raise ErreurSms("Les identifiants allmysms de Salvéo ne sont pas installés (SALVEO_ALLMYSMS_LOGIN et SALVEO_ALLMYSMS_API_KEY dans Railway).")
    try:
        r = requests.get(f"{API_ALLMYSMS}/{chemin}", json=corps, auth=identifiants, headers={"accept": "application/json"}, timeout=25)
    except requests.RequestException as erreur:
        raise ErreurSms("allmysms ne répond pas. Nouvel essai plus tard.") from erreur
    if r.status_code in (401, 403):
        raise ErreurSms("allmysms refuse l'accès : vérifie dans Railway SALVEO_ALLMYSMS_LOGIN (l'identifiant de connexion allmysms) et SALVEO_ALLMYSMS_API_KEY "
                        "(espace client allmysms, rubrique API / Clé d'api et Paramètres).")
    if r.status_code == 429:
        raise ErreurSms("allmysms limite le nombre de lectures. Nouvel essai plus tard.")
    if r.status_code == 404:
        return {}
    if r.status_code != 200:
        raise ErreurSms(f"allmysms a répondu une erreur (code {r.status_code}).")
    try:
        reponse = r.json()
        if isinstance(reponse, str):                           # JSON encode deux fois
            reponse = json.loads(reponse)
    except ValueError as erreur:
        raise ErreurSms(f"Réponse illisible d'allmysms : « {r.text[:150]} ».") from erreur
    if isinstance(reponse, list):
        return {"campaigns": reponse}
    if not isinstance(reponse, dict):
        raise ErreurSms(f"Réponse inattendue d'allmysms : « {str(reponse)[:150]} ».")
    return reponse


def _liste_campagnes(page: dict) -> list:
    """« campaigns » en liste, ou en dictionnaire {id: campagne} ; les elements qui ne sont pas des campagnes sont ignores."""
    brut = page.get("campaigns") or page.get("campaign") or []
    if isinstance(brut, dict):
        brut = [dict(c, id=c.get("id") or cle) for cle, c in brut.items() if isinstance(c, dict)]
    return [c for c in brut if isinstance(c, dict)] if isinstance(brut, list) else []


def _date_sms(valeur):
    try:
        return datetime.fromisoformat(str(valeur or "").strip().replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def lire_sms(aujourd_hui: date) -> dict:
    """Campagnes SMS envoyees ces 12 derniers mois (tests de l'espace client caches), avec leurs accuses de reception, STOP et clics."""
    corps = {"startDate": (aujourd_hui - timedelta(days=NB_JOURS_BREVO)).isoformat(), "endDate": (aujourd_hui + timedelta(days=1)).isoformat(),
             "status": "sent", "hideTestCampaigns": 1, "limit": 100}
    campagnes, annonce, forme = [], None, {}
    for decalage in range(0, 100 * MAX_PAGES_SMS, 100):          # classees de la plus ancienne a la plus recente : tout lire
        page = _allmysms("campaign/", dict(corps, offset=decalage))
        if annonce is None:
            annonce = page.get("total")
            forme = {"cles": sorted(page)[:12], "type_campagnes": type(page.get("campaigns")).__name__}
        lot = _liste_campagnes(page)
        campagnes += lot
        if len(lot) < 100:
            break
    groupees = [c for c in campagnes if int(c.get("nbContacts") or 0) >= MIN_DELIVRES]   # pas les SMS envoyes un par un (rappels...)
    lues = []
    for c in groupees:
        envoyee = _date_sms(c.get("sendingDate")) or _date_sms(c.get("commandDate"))
        if c.get("id") and envoyee and str(c.get("status") or "sent") == "sent":
            lues.append((envoyee, c))
    lues.sort(key=lambda x: x[0], reverse=True)
    sms = []
    for envoyee, c in lues[:MAX_DETAILS_SMS]:
        d = _allmysms(f"campaign/{quote(str(c['id']), safe='')}", {"deliveryStats": 1}) or c
        d = d.get("campaign") if isinstance(d.get("campaign"), dict) else d
        n = lambda cle: int(d.get(cle) or 0)
        sms.append({"id": str(c["id"]), "nom": str(d.get("name") or c.get("name") or "").strip(), "message": str(d.get("message") or c.get("message") or "").strip(),
                    "envoye_le": envoyee.isoformat(timespec="minutes"), "contacts": n("nbContacts"), "nb_sms": n("nbSms"), "recus": n("nbDelivered"),
                    "non_recus": n("nbUndelivered") + n("nbRefused") + n("nbError"), "sans_accuse": n("nbSent"), "stops": n("nbStops"),
                    "reponses": n("nbReplies"), "clics": n("nbClicksUnique"), "suivi": bool(d.get("tracking") or c.get("tracking"))})
    statuts = {}
    for c in campagnes:
        statuts[str(c.get("status"))] = statuts.get(str(c.get("status")), 0) + 1
    diag = {"forme": forme, "individuels": len(campagnes) - len(groupees), "annonce": annonce, "recues": len(campagnes), "datees": len(lues), "statuts": statuts,      # pour Jonathan seulement : aucune donnee personnelle
            "exemple_date": str((campagnes[0].get("sendingDate") or campagnes[0].get("commandDate")) if campagnes else "")[:40]}
    return {"lu_le": aujourd_hui.isoformat(), "sms": sms, "diag": diag, "individuels": len(campagnes) - len(groupees)}


# ---------- lecture de la fiche Google (Business Profile)

def client_salveo(db: Session):
    """Le client Salvéo de la plateforme avec sa fiche Google reliee (nom contenant « Salveo », accents, espaces et casse ignores), ou None."""
    clients = (db.query(models.Client).filter(models.Client.location_id != "", models.Client.compte_google_id.isnot(None))
               .order_by(models.Client.id).all())
    return next((c for c in clients if "salveo" in re.sub(r"[^a-z]", "", _sans_accents(c.nom or ""))), None)


def _mois_decale(jour: date, decalage: int) -> date:
    """1er jour du mois situe `decalage` mois avant celui de `jour`."""
    rang = jour.year * 12 + jour.month - 1 - decalage
    return date(rang // 12, rang % 12 + 1, 1)


def lire_fiche(db: Session, aujourd_hui: date, client=None, nom: str = "Salvéo") -> dict:
    """Chiffres jour par jour de la fiche Google (18 mois, le maximum garde par Google) et recherches qui l'ont fait voir (3 derniers mois complets).
    `client` : un autre client de la plateforme (page generique suivi_site.py) ; par defaut celui de Salvéo."""
    client = client or client_salveo(db)
    if not client:
        raise RuntimeError(f"Aucune fiche Google de {nom} n'est reliée à la plateforme.")
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        raise RuntimeError(f"La connexion Google qui gère la fiche de {nom} a expiré : reconnecte ce compte dans la plateforme (Comptes Google).")
    par_jour = google_performance.recuperer_statistiques_par_jour(identifiants, client.location_id, _mois_decale(aujourd_hui, 17), aujourd_hui)
    lib = google_performance.LIBELLES
    jours = []
    for d, valeurs in sorted(par_jour.items()):
        g = lambda m: int(valeurs.get(lib[m], 0) or 0)
        jours.append({"cle": d.isoformat(), "appels": g("CALL_CLICKS"), "itineraires": g("BUSINESS_DIRECTION_REQUESTS"), "site": g("WEBSITE_CLICKS"),
                      "messages": g("BUSINESS_CONVERSATIONS"),
                      "maps": g("BUSINESS_IMPRESSIONS_DESKTOP_MAPS") + g("BUSINESS_IMPRESSIONS_MOBILE_MAPS"),
                      "recherche": g("BUSINESS_IMPRESSIONS_DESKTOP_SEARCH") + g("BUSINESS_IMPRESSIONS_MOBILE_SEARCH"),
                      "mobile": g("BUSINESS_IMPRESSIONS_MOBILE_MAPS") + g("BUSINESS_IMPRESSIONS_MOBILE_SEARCH")})
    while jours and not any(v for k, v in jours[-1].items() if k != "cle"):
        jours.pop()                                            # derniers jours pas encore publies par Google (renvoyes a 0)
    fin_m = aujourd_hui.replace(day=1) - timedelta(days=1)
    debut_m, erreur_mots = _mois_decale(fin_m, 2), ""
    try:
        mots = google_performance.recuperer_mots_cles_recherche(identifiants, client.location_id, debut_m, fin_m, limite=20)
    except Exception as erreur:                                # noqa: BLE001 - les chiffres de la fiche restent utiles sans les recherches
        mots, erreur_mots = [], str(erreur)[:300]
    return {"lu_le": aujourd_hui.isoformat(), "nom": client.nom, "jours": jours, "mots": mots, "mots_du": debut_m.isoformat(),
            "mots_au": fin_m.isoformat(), "erreur_mots": erreur_mots}


def _rafraichir_source(db: Session, modele, lecture, active: bool, aujourd_hui: date) -> str:
    """Relit une source (Brevo, allmysms) et garde le resultat a part ; les anciens chiffres restent en cas d'erreur."""
    if not active:
        return ""
    ligne = db.query(modele).first() or modele()
    ligne.essai_le = datetime.utcnow()
    try:
        ligne.donnees_json = json.dumps(lecture(aujourd_hui), ensure_ascii=False)
        ligne.maj_le, ligne.erreur = datetime.utcnow(), ""
    except Exception as erreur:                                # noqa: BLE001 - affichee a Jonathan seulement ; les anciens chiffres restent
        ligne.erreur = str(erreur)[:500]
    db.add(ligne)
    db.commit()
    return ligne.erreur


def _rafraichir_brevo(db: Session, aujourd_hui: date) -> str:
    return _rafraichir_source(db, StatsSalveoBrevo, lire_brevo, bool(actus_salveo.cle_brevo()), aujourd_hui)


def _rafraichir_sms(db: Session, aujourd_hui: date) -> str:
    return _rafraichir_source(db, StatsSalveoSms, lire_sms, bool(identifiants_sms()), aujourd_hui)


def lien_demandes(db: Session) -> str:
    ligne = db.query(LienDemandesSalveo).first()
    return ligne.adresse if ligne else ""


def _rafraichir_demandes(db: Session, aujourd_hui: date) -> str:
    adresse = lien_demandes(db)
    return _rafraichir_source(db, StatsSalveoDemandes, lambda jour: lire_demandes_csv(adresse), bool(adresse), aujourd_hui)


def _rafraichir_fiche(db: Session, aujourd_hui: date) -> str:
    return _rafraichir_source(db, StatsSalveoFiche, lambda jour: lire_fiche(db, jour), client_salveo(db) is not None, aujourd_hui)


def rafraichir(db: Session, aujourd_hui: date = None) -> str:
    """Relit la Search Console et garde le resultat. Renvoie '' ou l'erreur (les anciens chiffres restent alors en place)."""
    with _verrou:
        _en_cours.set()
        try:
            ligne = db.query(StatsSalveo).first() or StatsSalveo()
            ligne.essai_le = datetime.utcnow()
            try:
                identifiants, site = acces_search_console(db)
                ligne.donnees_json = json.dumps(lire(identifiants, site, aujourd_hui or date.today()), ensure_ascii=False)
                ligne.maj_le, ligne.erreur = datetime.utcnow(), ""
            except Exception as erreur:                        # noqa: BLE001 - affichee a Jonathan seulement (/stats-salveo)
                ligne.erreur = str(erreur)[:500]
            db.add(ligne)
            db.commit()
            erreur_google = ligne.erreur
            _rafraichir_brevo(db, aujourd_hui or date.today())
            _rafraichir_sms(db, aujourd_hui or date.today())
            _rafraichir_fiche(db, aujourd_hui or date.today())
            _rafraichir_demandes(db, aujourd_hui or date.today())
            return erreur_google
        finally:
            _en_cours.clear()


def _rafraichir_silencieux():
    db = SessionLocal()
    try:
        rafraichir(db)
    except Exception:                                          # noqa: BLE001 - tache de fond : la page garde l'ancien cache
        _en_cours.clear()
    finally:
        db.close()


def relancer_si_perime(db: Session) -> bool:
    """Lance une relecture en arriere-plan si les chiffres sont vieux. True si une lecture est en cours."""
    if _en_cours.is_set():
        return True
    def perime(ligne):
        attente = DELAI_APRES_ERREUR if ligne and ligne.erreur else DUREE_CACHE
        return not (ligne and ligne.essai_le and datetime.utcnow() - ligne.essai_le < attente)

    if (not perime(db.query(StatsSalveo).first()) and not (actus_salveo.cle_brevo() and perime(db.query(StatsSalveoBrevo).first()))
            and not (identifiants_sms() and perime(db.query(StatsSalveoSms).first()))
            and not (client_salveo(db) is not None and perime(db.query(StatsSalveoFiche).first()))
            and not (lien_demandes(db) and perime(db.query(StatsSalveoDemandes).first()))):
        return False
    _en_cours.set()
    threading.Thread(target=_rafraichir_silencieux, daemon=True).start()
    return True


# ---------- mise en forme

def nombre(valeur, decimales: int = 0) -> str:
    """1 234 (espace fine insecable) ; 3,4 avec une decimale."""
    return f"{valeur:,.{decimales}f}".replace(",", " ").replace(".", ",")


def _jour(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day}{'er' if d.day == 1 else ''} {MOIS[d.month - 1]}"


def nom_page(url: str) -> str:
    """« /cours/yoga-doux/ » -> « Cours › Yoga doux »."""
    chemin = unquote(urlparse(url).path).strip("/")
    if not chemin:
        return "Accueil"
    morceaux = [m.replace("-", " ").replace("_", " ").strip() for m in chemin.split("/")]
    return " › ".join(m[:1].upper() + m[1:] for m in morceaux if m)


def _totaux(jours: list) -> dict:
    clics, affichages = sum(j["clics"] for j in jours), sum(j["affichages"] for j in jours)
    return {"clics": clics, "affichages": affichages, "taux": 100 * clics / affichages if affichages else None,
            "position": sum(j["position"] * j["affichages"] for j in jours) / affichages if affichages else None}


def evolution(actuel, avant):
    """{"texte", "lecture"} ; None si la periode d'avant est vide."""
    if actuel is None or not avant:
        return None
    ecart = round(100 * (actuel - avant) / avant)
    if not ecart:
        return {"texte": "= stable", "lecture": "neutre"}
    return {"texte": f"{'▲ +' if ecart > 0 else '▼ −'}{nombre(abs(ecart))} %", "lecture": "bon" if ecart > 0 else "mauvais"}


def _evolution_taux(actuel, avant):
    if actuel is None or avant is None:
        return None
    ecart = round(actuel - avant, 1)
    if not ecart:
        return {"texte": "= stable", "lecture": "neutre"}
    return {"texte": f"{'▲ +' if ecart > 0 else '▼ −'}{nombre(abs(ecart), 1)} point{'s' if abs(ecart) >= 2 else ''}", "lecture": "bon" if ecart > 0 else "mauvais"}


def _evolution_position(actuel, avant):
    """Une position plus basse est meilleure : on le dit avec des mots."""
    if actuel is None or avant is None:
        return None
    ecart = round(avant - actuel, 1)
    if not ecart:
        return {"texte": "= stable", "lecture": "neutre"}
    places = f"{nombre(abs(ecart), 1)} place{'s' if abs(ecart) >= 2 else ''}"
    return {"texte": f"▲ gain de {places}", "lecture": "bon"} if ecart > 0 else {"texte": f"▼ recul de {places}", "lecture": "mauvais"}


def _format(lignes: list, maxi_cle: str = "clics") -> list:
    maxi = max((l[maxi_cle] for l in lignes), default=0) or 1
    return [dict(l, clics_txt=nombre(l["clics"]), affichages_txt=nombre(l["affichages"]), position_txt=nombre(l["position"], 1),
                 taux_txt=f"{nombre(100 * l['clics'] / l['affichages'], 1) if l['affichages'] else '0'} %",
                 largeur=round(100 * l[maxi_cle] / maxi, 1)) for l in lignes]


def _regrouper_pages(lignes: list) -> dict:
    """Regroupe les variantes d'une meme page (#ancre, ?parametre, www) : cle = nom lisible."""
    pages = {}
    for l in lignes:
        nom = nom_page(l["cle"])
        p = pages.setdefault(nom, {"cle": nom, "url": l["cle"].split("#")[0].split("?")[0], "clics": 0, "affichages": 0, "somme": 0.0})
        p["clics"] += l["clics"]
        p["affichages"] += l["affichages"]
        p["somme"] += l["position"] * l["affichages"]
    for p in pages.values():
        somme = p.pop("somme")
        p["position"] = somme / p["affichages"] if p["affichages"] else 0.0
    return pages


def _mouvements(actuels: list, avant: list, hausse: bool) -> list:
    """Plus fortes variations de clics (3 clics d'ecart au moins)."""
    apres = {l["cle"]: l["clics"] for l in actuels}
    avant = {l["cle"]: l["clics"] for l in avant}
    ecarts = [{"cle": c, "avant": avant.get(c, 0), "apres": apres.get(c, 0), "ecart": apres.get(c, 0) - avant.get(c, 0)} for c in {*apres, *avant}]
    choisis = [x for x in ecarts if (x["ecart"] >= 3 if hausse else x["ecart"] <= -3)]
    choisis.sort(key=lambda x: (-abs(x["ecart"]), x["cle"]))
    return [dict(x, ecart_txt=f"{'+' if hausse else '−'}{nombre(abs(x['ecart']))}") for x in choisis[:8]]


def _mois(jours: list, fin: date) -> list:
    """Mois par mois, du plus recent au plus ancien, compare au meme mois de l'an dernier (meme nombre de jours si le mois est en cours)."""
    par_mois = {}
    for j in jours:
        par_mois.setdefault(j["cle"][:7], []).append(j)
    resultat = []
    for cle, liste in sorted(par_mois.items(), reverse=True):
        annee, numero = int(cle[:4]), int(cle[5:])
        t = _totaux(liste)
        commence_tard = cle == min(par_mois) and liste[0]["cle"][8:] != "01"
        en_cours = cle == fin.isoformat()[:7] and (fin + timedelta(days=1)).month == fin.month
        an_dernier = par_mois.get(f"{annee - 1}-{numero:02d}", [])
        if en_cours:
            an_dernier = [j for j in an_dernier if int(j["cle"][8:]) <= fin.day]
        comparable = bool(an_dernier) and not commence_tard and an_dernier[0]["cle"][8:] == "01"
        resultat.append({
            "nom": f"{MOIS[numero - 1].capitalize()} {annee}", "clics": t["clics"], "clics_txt": nombre(t["clics"]),
            "affichages_txt": nombre(t["affichages"]), "position_txt": nombre(t["position"], 1) if t["position"] else "—",
            "note": f"jusqu'au {_jour(fin.isoformat())}" if en_cours else ("mois incomplet" if commence_tard else ""),
            "clics_an_dernier": sum(j["clics"] for j in an_dernier),
            "evo": evolution(t["clics"], sum(j["clics"] for j in an_dernier)) if comparable else None,
        })
    maxi = max((m["clics"] for m in resultat), default=0) or 1
    return [dict(m, largeur=round(100 * m["clics"] / maxi, 1)) for m in resultat]


def _compare(actuel, avant) -> str:
    """« 18 % de moins que » ; '' si rien a comparer."""
    if actuel is None or not avant:
        return ""
    ecart = round(100 * (actuel - avant) / avant)
    return f"{nombre(abs(ecart))} % de {'plus' if ecart > 0 else 'moins'} que" if ecart else "presque autant que"


def _s(n: int, mot: str) -> str:
    """« 1 clic », « 12 clics »."""
    return f"{nombre(n)} {mot}{'s' if n > 1 else ''}"


def _place(position: float) -> str:
    n = max(1, round(position))
    return "1re" if n == 1 else f"{n}e"


def _en_clair(t28: dict, p28: dict, semaine: list, appareils: list, marque: list, decouverte: list, portee: list, pages: list, listes: dict,
              questions: list, mois: list, nb: int = NB_JOURS, ref: str = "", nom: str = "Salvéo") -> dict:
    """Une phrase simple par section, ecrite avec les chiffres du moment. Une section sans chiffre n'a pas de phrase.
    `nom` : le client nomme dans les phrases (la page generique suivi_site.py s'en sert pour d'autres clients)."""
    r = {}
    if t28["clics"]:
        r["resume"] = (f"En {nombre(nb)} jours, Google a montré {nom} {nombre(t28['affichages'])} fois et {nombre(t28['clics'])} "
                       f"clic{'s' if t28['clics'] > 1 else ''} ont amené quelqu'un sur le site : environ 1 clic pour "
                       f"{nombre(max(1, round(t28['affichages'] / t28['clics'])))} affichages.")
        ecart = _compare(t28["clics"], p28["clics"])
        if ecart:
            ref = ref or f"les {nombre(nb)} jours d'avant"
            r["resume"] += f" C'est {ecart} {ref} ({nombre(p28['clics'])} clics)."
    fort, calme = max(semaine, key=lambda s: s["moyenne"]), min(semaine, key=lambda s: s["moyenne"])
    if fort["moyenne"] > calme["moyenne"]:
        r["semaine"] = (f"Le {fort['nom'].lower()} est le jour le plus fort (environ {nombre(fort['moyenne'])} clics), "
                        f"le {calme['nom'].lower()} le plus calme (environ {nombre(calme['moyenne'])}).")
    total_app = sum(a["clics"] for a in appareils)
    if total_app:
        dix = round(10 * sum(a["clics"] for a in appareils if a["cle"].upper() == "MOBILE") / total_app)
        r["appareils"] = f"Environ {dix} clic{'s' if dix > 1 else ''} sur 10 vien{'nent' if dix > 1 else 't'} d'un téléphone."
    clics_m, clics_d = sum(x["clics"] for x in marque), sum(x["clics"] for x in decouverte)
    if clics_m + clics_d:
        part = round(100 * clics_m / (clics_m + clics_d))
        if part >= 70:
            r["marque"] = f"La plupart des gens connaissaient déjà {nom} avant de chercher. Google amène encore peu de nouvelles personnes."
        elif part >= 40:
            r["marque"] = f"Google amène à la fois des gens qui connaissent {nom} et de nouvelles personnes."
        else:
            r["marque"] = f"La plupart des gens ne tapent pas le nom {nom} : Google fait découvrir le club à de nouvelles personnes."
        if t28["clics"] > clics_m + clics_d:
            r["detail_marque"] = (f"Google n'a détaillé que {nombre(clics_m + clics_d)} clics sur {nombre(t28['clics'])}. Il cache les recherches "
                                  "les plus rares pour protéger la vie privée : la vraie répartition peut donc être différente.")
    if portee:
        x = portee[0]
        clics = "personne n'a cliqué" if not x["clics"] else f"il y a eu {_s(x['clics'], 'clic')}"
        r["portee"] = f"Pour « {x['cle']} », Google a montré {nom} {nombre(x['affichages'])} fois, vers la {_place(x['position'])} place, et {clics}."
    vues = [p for p in pages if p["affichages"] >= 100 and p["clics"]]
    if len(vues) > 1:
        haut, bas = (f(vues, key=lambda p: p["clics"] / p["affichages"]) for f in (max, min))
        r["pages"] = (f"Sur 100 affichages, la page « {haut['cle']} » reçoit environ {nombre(100 * haut['clics'] / haut['affichages'])} clics, "
                      f"et la page « {bas['cle']} » {nombre(100 * bas['clics'] / bas['affichages'], 1)}.")
    morceaux = []
    for cle, mot, sens in (("pages_hausse", "la page", "gagne"), ("pages_baisse", "la page", "perd"), ("requetes_hausse", "la recherche", "gagne"), ("requetes_baisse", "la recherche", "perd")):
        if listes[cle]:
            x = listes[cle][0]
            morceaux.append(f"{mot} « {x['cle']} » {sens} {_s(abs(x['ecart']), 'clic')}")
    if morceaux:
        phrase = " ; ".join(morceaux)
        r["mouvements"] = f"Les plus gros changements : {phrase}."
    if questions:
        r["questions"] = (f"La question la plus vue est « {questions[0]['cle']} » : {_s(questions[0]['affichages'], 'affichage')}" + (" en 3 mois." if nb < NB_JOURS_QUESTIONS else " sur la période.")
                          + (" C'est peu : ces chiffres donnent surtout des idées de sujets." if questions[0]["affichages"] < 50 else ""))
    complets = [m for m in mois if not m["note"]]
    if complets:
        m = complets[0]
        r["mois"] = f"Dernier mois complet : {m['nom'].lower()}, avec {_s(m['clics'], 'clic')}."
        if m["evo"]:
            ecart = _compare(m["clics"], m["clics_an_dernier"])
            r["mois"] += f" C'est {ecart} le même mois un an plus tôt ({nombre(m['clics_an_dernier'])})."
    return r


def _barres(jours: list) -> tuple:
    """Une barre par jour jusqu'a 2 mois, par semaine jusqu'a 200 jours, sinon par mois. Renvoie (barres, unite)."""
    if len(jours) <= 62:
        groupes = [(date.fromisoformat(j["cle"]), [j]) for j in jours]
        unite = "jour"
    else:
        unite = "semaine" if len(jours) <= 200 else "mois"
        par = {}
        for j in jours:
            d = date.fromisoformat(j["cle"])
            cle = d - timedelta(days=d.weekday()) if unite == "semaine" else d.replace(day=1)
            par.setdefault(cle, []).append(j)
        groupes = sorted(par.items())
    barres = []
    for d, liste in groupes:
        clics, affichages = sum(j["clics"] for j in liste), sum(j["affichages"] for j in liste)
        if unite == "jour":
            nom, haut, bas = f"{JOURS[d.weekday()]} {_jour(d.isoformat())}", JOURS[d.weekday()][:2], str(d.day)
        elif unite == "semaine":
            nom, haut, bas = f"semaine du {_jour(liste[0]['cle'])} {d.year}", str(d.day), MOIS[d.month - 1][:4]
        else:
            nom, haut, bas = f"{MOIS[d.month - 1]} {d.year}", MOIS[d.month - 1][:4], f"{d.year % 100:02d}"
        barres.append({"valeur": clics, "clics": nombre(clics), "affichages": nombre(affichages), "jour": nom, "initiale": haut, "numero": bas,
                       "du": liste[0]["cle"], "au": liste[-1]["cle"]})
    return barres, unite


PERIODES = (("7", "7 derniers jours", 7), ("28", "28 derniers jours", 28), ("90", "3 derniers mois", 91), ("180", "6 derniers mois", 182),
            ("365", "12 derniers mois", 365), ("16m", "16 derniers mois (le maximum gardé par Google)", 0))


def choisir_periode(donnees: dict, periode: str = "", du: str = "", au: str = "") -> tuple:
    """(debut, fin, choix) de la periode demandee, bornee aux jours que Google a gardes. Par defaut : les 28 derniers jours."""
    fin_donnees = date.fromisoformat(donnees["fin"])
    premier = date.fromisoformat(donnees["jours"][0]["cle"]) if donnees.get("jours") else fin_donnees - timedelta(days=NB_JOURS - 1)
    borne = lambda d: min(max(d, premier), fin_donnees)
    try:
        debut, fin = date.fromisoformat(du), date.fromisoformat(au)
    except (TypeError, ValueError):
        debut = fin = None
    if debut and fin:
        debut, fin = sorted((borne(debut), borne(fin)))
        return debut, fin, "choix"
    nb = dict((c, n) for c, _, n in PERIODES).get(periode)
    if nb is None:
        periode, nb = "28", NB_JOURS
    return (borne(fin_donnees - timedelta(days=nb - 1)) if nb else premier), fin_donnees, periode


def vue(donnees: dict, envois: list = None, nom: str = "Salvéo", est_marque=None) -> dict:
    """Tout ce que le gabarit affiche, deja calcule. `envois` : newsletters et SMS (envois_salveo) marques sous les barres.
    `nom` et `est_marque` (recherche avec le nom du client) servent a la page generique suivi_site.py."""
    est_marque = est_marque or est_recherche_marque
    if not donnees:
        return {}
    fin_donnees, jours = date.fromisoformat(donnees["fin"]), donnees["jours"]
    fin = date.fromisoformat(donnees.get("periode_fin") or donnees["fin"])      # periode choisie (28 derniers jours par defaut)
    nb = int(donnees.get("periode_nb") or NB_JOURS)
    par_date = {j["cle"]: j for j in jours}
    vide = {"clics": 0, "affichages": 0, "position": 0.0}

    def tranche(decalage, longueur, bout=None):
        bout = bout or fin
        dates = [(bout - timedelta(days=decalage + i)).isoformat() for i in range(longueur - 1, -1, -1)]
        return [dict(par_date.get(c, vide), cle=c) for c in dates]

    def mesure(liste):                                         # on ne compare qu'a une periode entierement mesuree
        return bool(jours) and liste[0]["cle"] >= jours[0]["cle"]

    def entre(d0, d1):
        return [dict(par_date.get(c, vide), cle=c) for c in ((d0 + timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1))]

    comparer = donnees.get("comparer", "avant")
    debut_ref, fin_ref = periode_reference(fin - timedelta(days=nb - 1), fin, comparer)
    textes = _textes_comparaison(comparer, nb, debut_ref, fin_ref, bool(donnees.get("repli")))
    t28j, p28j, t7j = tranche(0, nb), entre(debut_ref, fin_ref), tranche(0, 7)
    p7j = entre(*periode_reference(fin - timedelta(days=6), fin, comparer))
    compare = mesure(p28j)
    t28, t7 = _totaux(t28j), _totaux(t7j)
    p28, p7 = _totaux(p28j if compare else []), _totaux(p7j if mesure(p7j) else [])
    appareils = [dict(a, nom=APPAREILS.get(a["cle"].upper(), a["cle"])) for a in sorted(donnees["appareils"], key=lambda a: -a["clics"])]
    total_app = sum(a["clics"] for a in appareils)
    mobile = sum(a["clics"] for a in appareils if a["cle"].upper() == "MOBILE")
    avant28, avant7 = textes["vs"], textes["vs7"]
    tuiles = [
        {"valeur": nombre(t7["clics"]), "titre": "clics sur 7 jours", "aide": "Arrivées sur le site depuis Google, les 7 derniers jours de la période.",
         "evo": evolution(t7["clics"], p7["clics"]), "vs": avant7 + nombre(p7["clics"])},
        {"valeur": nombre(t28["clics"]), "titre": f"clics sur {nombre(nb)} jours",
         "aide": ("La même chose sur 4 semaines." if nb == NB_JOURS else "La même chose sur toute la période choisie.") + " C'est le chiffre le plus important.",
         "evo": evolution(t28["clics"], p28["clics"]), "vs": avant28 + nombre(p28["clics"])},
        {"valeur": nombre(t28["affichages"]), "titre": "affichages dans Google", "aide": "Nombre de fois où le site est apparu dans les résultats, même sans clic.",
         "evo": evolution(t28["affichages"], p28["affichages"]), "vs": avant28 + nombre(p28["affichages"])},
        {"valeur": f"{nombre(t28['taux'], 1)} %" if t28["taux"] is not None else "—", "titre": "taux de clic", "aide": "Sur 100 affichages, le nombre de clics. Plus c'est haut, plus le résultat donne envie.",
         "evo": _evolution_taux(t28["taux"], p28["taux"]), "vs": avant28 + (f"{nombre(p28['taux'], 1)} %" if p28["taux"] is not None else "—")},
        {"valeur": nombre(t28["position"], 1) if t28["position"] else "—", "titre": "position moyenne", "aide": "La place du site dans Google. 1 = tout en haut : un petit chiffre est un bon chiffre.",
         "evo": _evolution_position(t28["position"], p28["position"]), "vs": avant28 + (nombre(p28["position"], 1) if p28["position"] else "—")},
        {"valeur": f"{round(100 * mobile / total_app)} %" if total_app else "—", "titre": "des clics sur téléphone", "aide": "Le reste vient d'un ordinateur ou d'une tablette.", "evo": None, "vs": ""},
    ]
    if nb <= 7:
        tuiles = tuiles[1:]                                    # la tuile « 7 jours » redirait la meme chose
    barres, unite = _barres(t28j)
    maxi = max((b["valeur"] for b in barres), default=0)
    barres = [dict(b, hauteur=round(100 * b["valeur"] / (maxi or 1), 1)) for b in barres]
    envois = [e for e in (envois or []) if t28j[0]["cle"] <= e["jour"] <= t28j[-1]["cle"]]
    for b in barres:
        b["envois"] = [e for e in envois if b["du"] <= e["jour"] <= b["au"]]
        b["bulle"] = (f"{b['jour'].capitalize()} : {b['clics']} clics, {b['affichages']} affichages"
                      + "".join(f" · {e['nature']} « {e['titre']} »" for e in b["envois"][:3])
                      + (f" · et {len(b['envois']) - 3} autres envois" if len(b["envois"]) > 3 else ""))

    recents = [j for j in tranche(0, 84, fin_donnees) if jours and j["cle"] >= jours[0]["cle"]]                  # 12 semaines
    semaine = []
    for i, jour_nom in enumerate(JOURS):
        valeurs = [j["clics"] for j in recents if date.fromisoformat(j["cle"]).weekday() == i]
        semaine.append({"nom": jour_nom.capitalize(), "moyenne": sum(valeurs) / len(valeurs) if valeurs else 0.0})
    maxi_s = max(s["moyenne"] for s in semaine)
    semaine = [dict(s, largeur=round(100 * s["moyenne"] / (maxi_s or 1), 1), txt=nombre(s["moyenne"], 1)) for s in semaine]

    requetes = sorted(donnees["requetes"], key=lambda r: (-r["clics"], -r["affichages"]))
    marque = [r for r in requetes if est_marque(r["cle"])]
    decouverte = [r for r in requetes if not est_marque(r["cle"])]
    clics_m, clics_d = sum(r["clics"] for r in marque), sum(r["clics"] for r in decouverte)
    # a portee : vues souvent, mais juste sous les premieres places (4e a 20e)
    portee = sorted([r for r in decouverte if 4 <= r["position"] <= 20 and r["affichages"] >= 20], key=lambda r: -r["affichages"])[:15]
    portee = [dict(r, url=donnees["page_de"].get(r["cle"], ""), page=nom_page(donnees["page_de"][r["cle"]]) if donnees["page_de"].get(r["cle"]) else "")
              for r in portee]
    pages, pages_prec = list(_regrouper_pages(donnees["pages"]).values()), list(_regrouper_pages(donnees["pages_prec"]).values())
    questions = sorted(donnees["questions"], key=lambda q: (-q["affichages"], -q["clics"]))[:20]
    listes = {"pages_hausse": _mouvements(pages, pages_prec, True) if compare else [], "pages_baisse": _mouvements(pages, pages_prec, False) if compare else [],
              "requetes_hausse": _mouvements(requetes, donnees["requetes_prec"], True) if compare else [],
              "requetes_baisse": _mouvements(requetes, donnees["requetes_prec"], False) if compare else []}
    mois = _mois(jours, fin_donnees)
    debut = date.fromisoformat(t28j[0]["cle"])
    annees = debut.year != fin.year
    clair = _en_clair(t28, p28, semaine, appareils, marque, decouverte, portee, pages, listes, questions, mois, nb, textes["ref"], nom)
    effet = _effet_envois(t28j, envois)
    if effet:
        clair["envois"] = effet
    return {
        "clair": clair, **listes, "avec_envois": bool(envois), "comparer": comparer,
        "compare_txt": textes["phrase"] if compare else "sans comparaison : Google ne garde que 16 mois de chiffres, pas assez pour comparer une période aussi longue", "ref_de": textes["de"],
        "avec_newsletter": any(e["type"] == "newsletter" for e in envois), "avec_sms": any(e["type"] == "sms" for e in envois),
        "debut": _jour(debut.isoformat()) + (f" {debut.year}" if annees else ""), "fin": _jour(fin.isoformat()) + (f" {fin.year}" if annees else ""),
        "nb": nb, "nb_txt": nombre(nb), "unite": unite, "du": debut.isoformat(), "au": fin.isoformat(),
        "premier_jour": jours[0]["cle"] if jours else fin_donnees.isoformat(), "dernier_jour": fin_donnees.isoformat(),
        "questions_3_mois": nb < NB_JOURS_QUESTIONS,
        "vide": not t28["affichages"], "tuiles": tuiles,
        "barres": barres, "barres_max": nombre(maxi), "semaine": semaine, "compare": compare,
        "part_marque": round(100 * clics_m / (clics_m + clics_d)) if clics_m + clics_d else None,
        "clics_marque": nombre(clics_m), "clics_decouverte": nombre(clics_d),
        "marque": _format(marque[:8]), "decouverte": _format(decouverte[:20]),
        "portee": _format(portee, "affichages"), "pages": _format(sorted(pages, key=lambda p: (-p["clics"], -p["affichages"]))[:15]),
        "appareils": [dict(a, part=round(100 * a["clics"] / (total_app or 1))) for a in _format(appareils)],
        "questions": _format(questions, "affichages"), "mois": mois,
    }


def _court(texte: str, longueur: int = 70) -> str:
    texte = " ".join((texte or "").split())
    return texte if len(texte) <= longueur else texte[:longueur - 1].rstrip() + "…"


def _titre_sms(c: dict) -> tuple:
    """(titre, texte) d'une campagne SMS : son nom, ou son message quand le nom est automatique (« SMS 19/11/2026 10h46 »)."""
    message = re.sub(r"#pr[ée]nom#", "[prénom]", c.get("message") or "", flags=re.I)
    texte = message if len(message) <= 110 else message[:107].rstrip() + "…"
    nom = "" if re.fullmatch(r"(sms|campagne)?\s*[\d/.:hH -]*", c.get("nom") or "", flags=re.I) else c["nom"]
    return (nom, texte) if nom else (texte, "")


def envois_salveo(brevo: dict, sms: dict) -> list:
    """Newsletters et campagnes SMS (memes que celles des sections du bas) : reperes sous les barres et cartes d'apercu au survol."""
    liste = []
    for m in (brevo or {}).get("mails", []):
        if m.get("delivres", 0) < MIN_DELIVRES:
            continue
        titre = m["sujet"] or m["nom"]
        liste.append({"cle": f"n{m['id']}", "id": m["id"], "jour": m["envoyee_le"][:10], "type": "newsletter", "nature": "Newsletter",
                      "titre": _court(titre, 60), "titre_long": _court(titre, 140), "date_txt": _date_mail(m["envoyee_le"]),
                      "chiffres": (f"Reçu par {nombre(m['delivres'])} personnes · ouvert {_pct(_taux(m['ouvertures'], m['delivres']), 0)}"
                                   f" · cliqué {_pct(_taux(m['clics'], m['delivres']))}")})
    for c in (sms or {}).get("sms", []):
        if c.get("contacts", 0) < MIN_DELIVRES:
            continue
        envoyes = _base_sms(c)
        message = re.sub(r"#pr[ée]nom#", "[prénom]", c.get("message") or "", flags=re.I)
        liste.append({"cle": f"s{c['id']}", "id": c["id"], "jour": c["envoye_le"][:10], "type": "sms", "nature": "SMS",
                      "titre": _court(_titre_sms(c)[0], 60), "titre_long": _court(c["nom"], 140) if _titre_sms(c)[1] else "",    # nom automatique : le message suffit
                      "date_txt": _date_mail(c["envoye_le"]), "texte": message.strip()[:2000],
                      "chiffres": f"Envoyé à {nombre(envoyes)} personnes · arrivé {_pct(_taux(c['recus'], envoyes), 0)} · {nombre(c['stops'])} STOP"})
    return sorted(liste, key=lambda e: e["jour"])


def _effet_envois(jours: list, envois: list) -> str:
    """Clics Google moyens les jours d'envoi et leurs lendemains, contre les autres jours de la periode."""
    if len({e["jour"] for e in envois}) < 2:
        return ""
    marques = set()
    for e in envois:
        d = date.fromisoformat(e["jour"])
        marques |= {d.isoformat(), (d + timedelta(days=1)).isoformat()}
    avec = [j["clics"] for j in jours if j["cle"] in marques]
    sans = [j["clics"] for j in jours if j["cle"] not in marques]
    if not avec or len(sans) < 7:
        return ""
    return (f"Les jours d'envoi d'une newsletter ou d'un SMS et leurs lendemains, le site a reçu en moyenne {nombre(sum(avec) / len(avec), 1)} clics "
            f"Google par jour, contre {nombre(sum(sans) / len(sans), 1)} les autres jours de la période. À lire avec prudence : le jour de la semaine "
            "et la saison jouent aussi.")


def _taux(partie: int, total: int):
    return 100 * partie / total if total else None


def _pct(valeur, decimales: int = 1) -> str:
    return "—" if valeur is None else f"{nombre(valeur, decimales)} %"


def _date_mail(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{_jour(d.date().isoformat())} {d.year}"


def vue_brevo(donnees: dict, maintenant: datetime = None) -> dict:
    """Section Newsletters : un mail par ligne (le plus recent en haut), moyennes ponderees, phrases « En clair »."""
    mails = [m for m in (donnees or {}).get("mails", []) if m["delivres"] >= MIN_DELIVRES]
    if not mails:
        return {}
    maintenant = maintenant or datetime.now(ZoneInfo("Europe/Paris")).replace(tzinfo=None)
    lignes = []
    for m in mails:
        ouv, clic = _taux(m["ouvertures"], m["delivres"]), _taux(m["clics"], m["delivres"])
        recent = maintenant - datetime.fromisoformat(m["envoyee_le"]) < timedelta(days=3)
        lignes.append(dict(m, taux_ouv=ouv, taux_clic=clic, ouv_txt=_pct(ouv, 0), clic_txt=_pct(clic), delivres_txt=nombre(m["delivres"]),
                           desinscrits_txt=nombre(m["desinscrits"]), date_txt=_date_mail(m["envoyee_le"]), titre=m["sujet"] or m["nom"],
                           note="envoyé il y a moins de 3 jours : les chiffres montent encore" if recent else ""))
    delivres = sum(m["delivres"] for m in mails)
    ouv_moy, clic_moy = _taux(sum(m["ouvertures"] for m in mails), delivres), _taux(sum(m["clics"] for m in mails), delivres)
    desinscrits, apple = sum(m["desinscrits"] for m in mails), sum(m["apple"] for m in mails)
    maxi_ouv = max(l["taux_ouv"] for l in lignes) or 1
    lignes = [dict(l, largeur=round(100 * l["taux_ouv"] / maxi_ouv, 1)) for l in lignes]
    tuiles = [
        {"valeur": nombre(len(mails)), "titre": f"newsletter{'s' if len(mails) > 1 else ''} envoyée{'s' if len(mails) > 1 else ''}",
         "aide": "Sur les 12 derniers mois (les envois de test ne sont pas comptés)."},
        {"valeur": _pct(ouv_moy, 0), "titre": "taux d'ouverture moyen", "aide": "Sur 100 personnes qui ont reçu le mail, combien l'ont ouvert."},
        {"valeur": _pct(clic_moy), "titre": "taux de clic moyen", "aide": "Sur 100 personnes qui ont reçu le mail, combien ont cliqué sur un lien. C'est le chiffre le plus fiable."},
        {"valeur": nombre(desinscrits), "titre": f"désinscription{'s' if desinscrits > 1 else ''}", "aide": f"Personnes qui ont demandé à ne plus recevoir les mails, sur {nombre(delivres)} mails reçus en tout."},
    ]
    clair = {"resume": f"En 12 mois, Salvéo a envoyé {_s(len(mails), 'newsletter')}. En moyenne, environ {nombre(round(ouv_moy / 10))} personnes sur 10 "
                       f"les ouvrent et {nombre(clic_moy, 1)} sur 100 cliquent sur un lien."}
    if len(lignes) > 1:
        haut_ouv, haut_clic = max(lignes, key=lambda l: l["taux_ouv"]), max(lignes, key=lambda l: l["taux_clic"])
        clair["meilleurs"] = (f"Le plus ouvert : « {haut_ouv['titre']} » ({haut_ouv['ouv_txt']}). "
                              f"Celui qui a fait le plus cliquer : « {haut_clic['titre']} » ({haut_clic['clic_txt']}).")
        dernier = lignes[0]
        if not dernier["note"]:
            ecart = round(dernier["taux_ouv"] - ouv_moy)
            sens = "autant que la moyenne" if abs(ecart) < 3 else ("mieux que la moyenne" if ecart > 0 else "moins que la moyenne")
            clair["dernier"] = f"Le dernier mail, « {dernier['titre']} », a été ouvert par {dernier['ouv_txt']} des gens : c'est {sens} ({_pct(ouv_moy, 0)})."
    if apple:
        clair["apple"] = (f"Environ {nombre(round(100 * apple / max(1, sum(m['ouvertures'] for m in mails))))} % des ouvertures viennent d'iPhone ou de Mac "
                          "qui ouvrent le mail tout seuls. Le taux d'ouverture est donc un peu trop beau ; le taux de clic, lui, ne triche pas.")
    return {"tuiles": tuiles, "mails": lignes, "clair": clair, "ouv_moy": ouv_moy, "clic_moy": clic_moy}


def _base_sms(c: dict) -> int:
    """SMS envoyes : un par destinataire (nbSent d'allmysms compte aussi les SMS deja arrives, il ne s'additionne pas)."""
    return max(c["contacts"], c["recus"] + c["non_recus"])


def vue_sms(donnees: dict) -> dict:
    """Section SMS : une campagne par ligne (la plus recente en haut). Pas de taux d'ouverture : un SMS ne dit pas s'il a ete lu."""
    campagnes = [c for c in (donnees or {}).get("sms", []) if c["contacts"] >= MIN_DELIVRES]
    if not campagnes:
        return {}
    lignes = []
    for c in campagnes:
        envoyes = _base_sms(c)
        clic = _taux(c["clics"], c["recus"]) if c["suivi"] else None
        titre, texte = _titre_sms(c)
        lignes.append(dict(c, taux_recus=_taux(c["recus"], envoyes), taux_clic=clic, recus_txt=_pct(_taux(c["recus"], envoyes), 0),
                           clic_txt=_pct(clic) if clic is not None else "pas de lien suivi", contacts_txt=nombre(c["contacts"]),
                           stops_txt=nombre(c["stops"]), reponses_txt=nombre(c["reponses"]), date_txt=_date_mail(c["envoye_le"]),
                           titre=titre, texte=texte, nom=titre if texte else "",
                           message_txt=re.sub(r"#pr[ée]nom#", "[prénom]", c.get("message") or "", flags=re.I).strip()[:2000]))
    contacts, stops = sum(c["contacts"] for c in campagnes), sum(c["stops"] for c in campagnes)
    envoyes = sum(_base_sms(c) for c in campagnes)
    recus_moy = _taux(sum(c["recus"] for c in campagnes), envoyes)
    tuiles = [
        {"valeur": nombre(len(campagnes)), "titre": f"campagne{'s' if len(campagnes) > 1 else ''} SMS",
         "aide": f"Sur les 12 derniers mois, {nombre(contacts)} SMS en tout. Ne sont pas comptés : les tests et les SMS envoyés à une seule personne (rappels, messages individuels)."},
        {"valeur": _pct(recus_moy, 0), "titre": "SMS bien arrivés", "aide": "Sur 100 SMS envoyés, combien sont arrivés sur le téléphone (numéros faux ou éteints longtemps exclus)."},
        {"valeur": nombre(stops), "titre": "STOP", "aide": "Personnes qui ont répondu STOP : elles ne reçoivent plus les SMS de Salvéo."},
    ]
    clair = {"resume": f"En 12 mois, Salvéo a envoyé {_s(len(campagnes), 'campagne')} SMS, soit {nombre(contacts)} SMS en tout."
                       + (f" {nombre(round(recus_moy))} % sont bien arrivés." if recus_moy is not None else "")}
    if stops:                                                  # pas de clics : les liens des SMS de Salvéo ne sont jamais suivis (decision du 08/12/2026)
        pire = max(lignes, key=lambda l: (l["stops"] / max(1, _base_sms(l)), l["stops"]))
        clair["stops"] = (f"Le SMS qui a fait le plus répondre STOP (en proportion) : « {pire['titre']} », avec {nombre(pire['stops'])} STOP "
                          f"pour {nombre(_base_sms(pire))} envois.")
    return {"tuiles": tuiles, "sms": lignes, "clair": clair}


FICHE = ("appels", "itineraires", "site", "messages", "maps", "recherche", "mobile")


def vue_fiche(donnees: dict, du: str = "", au: str = "", comparer: str = "an", nom: str = "Salvéo") -> dict:
    """Section « Fiche Google » : meme periode que le haut de la page (decalee si Google n'a pas encore publie les derniers jours)."""
    jours = (donnees or {}).get("jours") or []
    if not jours:
        return {}
    par = {j["cle"]: j for j in jours}
    premiere, derniere = date.fromisoformat(jours[0]["cle"]), date.fromisoformat(jours[-1]["cle"])
    try:
        debut, fin = date.fromisoformat(du), date.fromisoformat(au)
    except (TypeError, ValueError):
        fin = derniere
        debut = fin - timedelta(days=NB_JOURS - 1)
    nb = (fin - debut).days + 1
    decalee = fin > derniere
    if decalee:
        fin = derniere
        debut = fin - timedelta(days=nb - 1)
    debut = max(debut, premiere)
    nb = (fin - debut).days + 1

    def somme(depart, longueur):
        cles = [(depart + timedelta(days=i)).isoformat() for i in range(longueur)]
        t = {k: sum(par.get(c, {}).get(k, 0) for c in cles) for k in FICHE}
        return dict(t, vues=t["maps"] + t["recherche"], actions=t["appels"] + t["itineraires"] + t["site"])

    t = somme(debut, nb)
    comparer, repli = choisir_comparaison(premiere, debut, comparer)
    debut_ref, fin_ref = periode_reference(debut, fin, comparer)
    compare = debut_ref >= premiere
    p = somme(debut_ref, (fin_ref - debut_ref).days + 1) if compare else {k: 0 for k in (*FICHE, "vues", "actions")}
    textes = _textes_comparaison(comparer, nb, debut_ref, fin_ref, repli, "18 mois")
    avant = textes["vs"]

    def tuile(cle, titre, aide):
        return {"valeur": nombre(t[cle]), "titre": titre, "aide": aide, "evo": evolution(t[cle], p[cle]) if compare else None, "vs": avant + nombre(p[cle])}

    tuiles = [
        tuile("appels", "appels depuis la fiche", "Personnes qui ont touché « Appeler » sur la fiche (sur téléphone, l'appel part tout de suite)."),
        tuile("itineraires", "demandes d'itinéraire", "Personnes qui ont demandé le chemin jusqu'au club."),
        tuile("site", "clics vers le site", "Personnes qui sont allées sur le site depuis la fiche."),
        tuile("vues", "vues de la fiche", "Personnes qui ont vu la fiche sur Google Maps ou dans les résultats de Google (une personne comptée une fois par jour)."),
    ]
    annees = debut.year != fin.year
    du_txt, au_txt = _jour(debut.isoformat()) + (f" {debut.year}" if annees else ""), _jour(fin.isoformat()) + (f" {fin.year}" if annees else "")
    clair = {}
    if t["vues"] or t["actions"]:
        clair["resume"] = (f"Du {du_txt} au {au_txt}, la fiche Google de {nom} a été vue {nombre(t['vues'])} fois. Elle a amené "
                           f"{_s(t['appels'], 'appel')}, {_s(t['itineraires'], 'demande')} d'itinéraire et {_s(t['site'], 'clic')} vers le site.")
        ecart = _compare(t["actions"], p["actions"]) if compare else ""
        if ecart:
            clair["resume"] += f" En tout, {_s(t['actions'], 'action')} : c'est {ecart} {textes['ref']} ({nombre(p['actions'])})."
        if t["messages"]:
            clair["resume"] += f" Et {_s(t['messages'], 'message')} reçu{'s' if t['messages'] > 1 else ''} par la fiche."
    part_maps = round(100 * t["maps"] / t["vues"]) if t["vues"] else None
    if t["vues"]:
        clair["vues"] = (f"{part_maps} % des vues viennent de Google Maps, le reste des résultats de recherche Google. "
                         f"{round(100 * t['mobile'] / t['vues'])} % viennent d'un téléphone.")

    par_mois = {}
    for j in jours:
        par_mois.setdefault(j["cle"][:7], []).append(j)
    mois = []
    for cle, liste in sorted(par_mois.items(), reverse=True)[:13]:
        annee, numero = int(cle[:4]), int(cle[5:])
        actions = sum(j["appels"] + j["itineraires"] + j["site"] for j in liste)
        an_dernier = par_mois.get(f"{annee - 1}-{numero:02d}", [])
        complet = lambda l: bool(l) and l[0]["cle"].endswith("-01")
        dernier_jour = int(liste[-1]["cle"][8:])
        entier = complet(liste) and (date.fromisoformat(liste[-1]["cle"]) + timedelta(days=1)).month != numero
        if complet(an_dernier) and complet(liste):
            base = sum(j["appels"] + j["itineraires"] + j["site"] for j in an_dernier if entier or int(j["cle"][8:]) <= dernier_jour)
        else:
            base = 0
        mois.append({"nom": f"{MOIS[numero - 1].capitalize()} {annee}", "actions": actions,
                     "appels_txt": nombre(sum(j["appels"] for j in liste)), "itineraires_txt": nombre(sum(j["itineraires"] for j in liste)),
                     "site_txt": nombre(sum(j["site"] for j in liste)), "vues_txt": nombre(sum(j["maps"] + j["recherche"] for j in liste)),
                     "note": "" if entier else (f"jusqu'au {_jour(liste[-1]['cle'])}" if complet(liste) else "mois incomplet"),
                     "evo": evolution(actions, base) if base else None})
    maxi = max((m["actions"] for m in mois), default=0) or 1
    mois = [dict(m, largeur=round(100 * m["actions"] / maxi, 1), actions_txt=nombre(m["actions"])) for m in mois]

    mots = donnees.get("mots") or []
    maxi_m = max((m["impressions"] for m in mots), default=0) or 1
    mots = [{"cle": m["mot_cle"], "txt": ("moins de " if m.get("est_seuil") else "") + nombre(m["impressions"]),
             "largeur": round(100 * m["impressions"] / maxi_m, 1)} for m in mots]
    mots_periode = ""
    if donnees.get("mots_du") and donnees.get("mots_au"):
        d0, d1 = date.fromisoformat(donnees["mots_du"]), date.fromisoformat(donnees["mots_au"])
        mots_periode = f"de {MOIS[d0.month - 1]} à {MOIS[d1.month - 1]} {d1.year}"
    return {"tuiles": tuiles, "clair": clair, "du_txt": du_txt, "au_txt": au_txt, "nb_txt": nombre(nb), "decalee": decalee, "compare": compare, "compare_txt": textes["phrase"],
            "part_maps": part_maps, "vues_maps": nombre(t["maps"]), "vues_recherche": nombre(t["recherche"]),
            "mois": mois, "mots": mots, "mots_periode": mots_periode}


# ---------- demandes (Google Sheet « Demandes Salvéo », demande de Jonathan du 09/12/2026)
# Le Sheet garde les demandes (formulaires du site et autres) avec nom, telephone et e-mail. Un script Apps Script installe dans le Sheet
# lit seulement les colonnes de la date et du type et envoie ici le nombre de demandes par jour et par type (pas de connexion Google
# a donner : l'acces Google Sheets est une autorisation « sensible » que Google a deja bloquee pour Analytics le 02/12/2026).

MAX_TYPES_DEMANDES = 40
MAX_CORPS_DEMANDES = 2_000_000
COLONNES_DEMANDES = 6                             # types montres dans le tableau mois par mois, le reste dans « Autres »
SCRIPT_DEMANDES = """/** @OnlyCurrentDoc */
// Envoie à la page de statistiques de Salvéo le nombre de demandes par jour et par type.
// Seules les colonnes de la date et du type sont lues : aucun nom, téléphone ni e-mail ne quitte ce Google Sheet.
var ONGLET = "";          // nom de l'onglet des demandes ; vide = le premier onglet
var COLONNE_DATE = "B";   // lettre de la colonne de la date de la demande
var COLONNE_TYPE = "I";   // lettre de la colonne du type (Tarifs, Essai, DEMANDE SDF...)
var ADRESSE = "__ADRESSE__";
var CLE = "__CLE__";

// À lancer une seule fois : envoie les chiffres maintenant, puis toutes les heures.
function installer() {
  ScriptApp.getProjectTriggers().forEach(function (t) { if (t.getHandlerFunction() === "envoyer") ScriptApp.deleteTrigger(t); });
  ScriptApp.newTrigger("envoyer").timeBased().everyHours(1).create();
  envoyer();
}

function envoyer() {
  var classeur = SpreadsheetApp.getActive();
  var feuille = ONGLET ? classeur.getSheetByName(ONGLET) : classeur.getSheets()[0];
  var n = feuille.getLastRow(), fuseau = classeur.getSpreadsheetTimeZone();
  var dates = feuille.getRange(COLONNE_DATE + "1:" + COLONNE_DATE + n).getValues();
  var types = feuille.getRange(COLONNE_TYPE + "1:" + COLONNE_TYPE + n).getDisplayValues();
  var jours = {}, lignes = 0, sansDate = 0;
  for (var i = 0; i < n; i++) {
    var t = String(types[i][0] || "").trim(), jour = lireDate(dates[i][0], fuseau);
    if (dates[i][0] === "" && t === "") continue;
    if (!jour) { if (i > 0) sansDate++; continue; }
    lignes++;
    jours[jour] = jours[jour] || {};
    jours[jour][t] = (jours[jour][t] || 0) + 1;
  }
  var reponse = UrlFetchApp.fetch(ADRESSE, {method: "post", contentType: "application/json", headers: {"X-Cle-Demandes": CLE}, muteHttpExceptions: true,
    payload: JSON.stringify({jours: jours, lignes: lignes, sans_date: sansDate, onglet: feuille.getName()})});
  if (reponse.getResponseCode() !== 200) throw new Error("Page de statistiques : " + reponse.getContentText());
  Logger.log(reponse.getContentText());
}

function lireDate(v, fuseau) {
  if (Object.prototype.toString.call(v) === "[object Date]") return isNaN(v) ? "" : Utilities.formatDate(v, fuseau, "yyyy-MM-dd");
  var m = String(v).trim().match(/^(\\d{1,2})\\/(\\d{1,2})\\/(\\d{4})/);
  if (m) return m[3] + "-" + ("0" + m[2]).slice(-2) + "-" + ("0" + m[1]).slice(-2);
  m = String(v).trim().match(/^\\d{4}-\\d{2}-\\d{2}/);
  return m ? m[0] : "";
}
"""


def cle_demandes() -> str:
    """Cle du script du Sheet, derivee de SECRET_KEY (rien dans le depot ; montree a Jonathan connecte seulement)."""
    return hmac.new(os.getenv("SECRET_KEY", "").encode(), b"salveo-demandes", hashlib.sha256).hexdigest()[:40]


def script_demandes(adresse: str) -> str:
    return SCRIPT_DEMANDES.replace("__ADRESSE__", adresse).replace("__CLE__", cle_demandes())


def _cle_type(texte: str) -> str:
    return re.sub(r"\s+", " ", _sans_accents(texte).lower()).strip()


def nettoyer_demandes(corps: dict, maintenant: datetime = None) -> dict:
    """Controle l'envoi du script : seulement des nombres par jour et par type. Leve ValueError avec une phrase claire sinon
    (dont une colonne de type qui contiendrait des adresses e-mail ou des numeros : on ne garde jamais de donnee personnelle)."""
    maintenant = maintenant or datetime.utcnow()
    if not isinstance(corps, dict) or not isinstance(corps.get("jours"), dict):
        raise ValueError("Envoi illisible : il manque le nombre de demandes par jour.")
    limite = (maintenant + timedelta(days=1)).date()
    comptes, ecritures, hors = {}, {}, 0
    for cle_jour, types in corps["jours"].items():
        try:
            jour = date.fromisoformat(str(cle_jour))
        except ValueError:
            jour = None
        if not jour or not (date(2015, 1, 1) <= jour <= limite) or not isinstance(types, dict):
            hors += 1
            continue
        for libelle, n in types.items():
            libelle = re.sub(r"\s+", " ", str(libelle or "")).strip()[:60] or "Sans type"
            if "@" in libelle or re.search(r"\d{6}", re.sub(r"[\s.\-]", "", libelle)):
                raise ValueError("La colonne du type contient des adresses e-mail ou des numéros : vérifie COLONNE_TYPE dans le script du Sheet. Rien n'a été gardé.")
            if not isinstance(n, int) or isinstance(n, bool) or not 0 < n <= 10000:
                raise ValueError("Envoi illisible : un nombre de demandes n'est pas un nombre entier.")
            cle = _cle_type(libelle)
            ecritures.setdefault(cle, {}).setdefault(libelle, 0)
            ecritures[cle][libelle] += n
            comptes.setdefault(jour.isoformat(), {}).setdefault(cle, 0)
            comptes[jour.isoformat()][cle] += n
    if len(ecritures) > MAX_TYPES_DEMANDES:
        raise ValueError(f"Plus de {MAX_TYPES_DEMANDES} types de demande différents : la colonne choisie n'est sans doute pas celle du type "
                         "(vérifie COLONNE_TYPE dans le script du Sheet). Rien n'a été gardé.")
    noms = {cle: max(e.items(), key=lambda x: (x[1], x[0]))[0] for cle, e in ecritures.items()}            # l'ecriture la plus courante
    jours = {j: {noms[c]: n for c, n in sorted(t.items())} for j, t in sorted(comptes.items())}
    entier = lambda v: v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
    return {"recu_le": maintenant.isoformat(timespec="seconds"), "jours": jours, "lignes": entier(corps.get("lignes")),
            "sans_date": entier(corps.get("sans_date")) + hors, "onglet": str(corps.get("onglet") or "")[:100]}


FORMULE_DEMANDES = """=QUERY('Demandes'!B:I; "select B, I, count(B) where B is not null group by B, I"; 1)"""
REGEX_LIEN_PUBLIE = re.compile(r"^https://docs\.google\.com/spreadsheets/d/e/[A-Za-z0-9_-]+/pub\?[^\s<>\"']*$")


def verifier_lien_demandes(adresse: str) -> str:
    """Lien « Publier sur le Web » au format CSV, remis en forme ; leve ValueError avec une phrase claire sinon."""
    adresse = (adresse or "").strip()
    if not REGEX_LIEN_PUBLIE.match(adresse):
        raise ValueError("Ce n'est pas un lien « Publier sur le Web » de Google Sheets (il commence par https://docs.google.com/spreadsheets/d/e/).")
    if "output=csv" not in adresse:
        raise ValueError("Le lien doit être au format CSV : dans « Publier sur le Web », choisis « Valeurs séparées par des virgules (.csv) ».")
    if "gid=" not in adresse:
        raise ValueError("Le lien publie tout le document : dans « Publier sur le Web », choisis seulement l'onglet des totaux (jamais « Document entier »).")
    return adresse


def _date_cellule(texte: str):
    texte = (texte or "").strip()
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", texte)
    try:
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", texte)
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
    except ValueError:
        return None


def demandes_depuis_csv(texte: str, maintenant: datetime = None) -> dict:
    """Totaux publies (date, type, nombre) -> memes donnees que nettoyer_demandes. Refuse un onglet qui contient autre chose que des totaux."""
    lignes = [l for l in csv.reader(io.StringIO(texte)) if any(c.strip() for c in l)]
    if any(c.lstrip().startswith("<") for c in (lignes[0] if lignes else [])):
        raise ValueError("Le lien ne renvoie pas un tableau CSV : vérifie qu'il est toujours publié.")
    jours, sans_date, total = {}, 0, 0
    for i, ligne in enumerate(lignes):
        cellules = [c.strip() for c in ligne]
        while cellules and not cellules[-1]:
            cellules.pop()
        if len(cellules) > 3 or any("@" in c for c in cellules):
            raise ValueError("L'onglet publié contient plus que les totaux (date, type, nombre) : publie seulement l'onglet des totaux, "
                             "et arrête la publication de tout autre onglet. Rien n'a été gardé.")
        jour = _date_cellule(cellules[0] if cellules else "")
        if not jour:
            if i > 0:
                sans_date += 1
            continue
        typ = cellules[1] if len(cellules) > 1 else ""
        brut = cellules[2].replace("\u202f", "").replace("\xa0", "").replace(" ", "") if len(cellules) > 2 else "1"
        try:
            n = int(float(brut.replace(",", "."))) if brut else 1
        except ValueError:
            n = 1
        if n <= 0:
            continue
        jours.setdefault(jour.isoformat(), {}).setdefault(typ, 0)
        jours[jour.isoformat()][typ] += n
        total += n
    if not jours:
        raise ValueError("L'onglet publié ne contient aucune date lisible : vérifie la formule (date, type, nombre).")
    return nettoyer_demandes({"jours": jours, "lignes": total, "sans_date": sans_date, "onglet": "onglet publié"}, maintenant)


def lire_demandes_csv(adresse: str) -> dict:
    try:
        reponse = requests.get(adresse, timeout=30)
    except requests.RequestException as erreur:
        raise ValueError(f"Google Sheets ne répond pas ({erreur.__class__.__name__}).")
    if reponse.status_code != 200:
        raise ValueError(f"Google Sheets refuse le lien (code {reponse.status_code}) : la publication a peut-être été arrêtée.")
    reponse.encoding = "utf-8"
    return demandes_depuis_csv(reponse.text)


def vue_demandes(donnees: dict, du: str = "", au: str = "", comparer: str = "an") -> dict:
    """Section « Demandes reçues » : meme periode que le haut de la page, comparee comme lui ; mois par mois sur 13 mois."""
    jours = (donnees or {}).get("jours") or {}
    if not jours:
        return {}
    cles = sorted(jours)
    premiere, derniere = date.fromisoformat(cles[0]), date.fromisoformat(cles[-1])
    recu = date.fromisoformat(donnees["recu_le"][:10]) if donnees.get("recu_le") else derniere
    try:
        debut, fin = date.fromisoformat(du), date.fromisoformat(au)
    except (TypeError, ValueError):
        fin = recu
        debut = fin - timedelta(days=NB_JOURS - 1)
    nb = (fin - debut).days + 1

    def somme(d0, d1):
        t = {}
        for cle in cles:
            if d0.isoformat() <= cle <= d1.isoformat():
                for libelle, n in jours[cle].items():
                    t[libelle] = t.get(libelle, 0) + n
        return t

    t = somme(debut, fin)
    comparer, repli = choisir_comparaison(premiere, debut, comparer)
    debut_ref, fin_ref = periode_reference(debut, fin, comparer)
    compare = debut_ref >= premiere
    p = somme(debut_ref, fin_ref) if compare else {}
    textes = _textes_comparaison(comparer, nb, debut_ref, fin_ref)
    total, total_p = sum(t.values()), sum(p.values())
    if not compare:
        compare_txt = "sans comparaison : le tableau des demandes ne remonte pas assez loin"
    else:
        compare_txt = textes["phrase"] + (" (le tableau des demandes ne remonte pas à l'an dernier)" if repli else "")
    tuiles = [{"valeur": nombre(total), "titre": "demandes reçues", "aide": "Toutes les demandes notées dans le tableau, quel que soit leur type.",
               "evo": evolution(total, total_p) if compare else None, "vs": textes["vs"] + nombre(total_p)}]
    for libelle, n in sorted(t.items(), key=lambda x: (-x[1], x[0]))[:3]:
        tuiles.append({"valeur": nombre(n), "titre": libelle, "aide": f"Demandes « {libelle} » sur la période.",
                       "evo": evolution(n, p.get(libelle, 0)) if compare else None, "vs": textes["vs"] + nombre(p.get(libelle, 0))})
    annees = debut.year != fin.year
    du_txt, au_txt = _jour(debut.isoformat()) + (f" {debut.year}" if annees else ""), _jour(fin.isoformat()) + (f" {fin.year}" if annees else "")
    clair = ""
    if total:
        detail = ", ".join(f"{nombre(n)} « {l} »" for l, n in sorted(t.items(), key=lambda x: (-x[1], x[0]))[:4])
        clair = f"Du {du_txt} au {au_txt}, Salvéo a reçu {_s(total, 'demande')} : {detail}" + (" et d'autres." if len(t) > 4 else ".")
        ecart = _compare(total, total_p) if compare else ""
        if ecart:
            clair += f" C'est {ecart} {textes['ref']} ({nombre(total_p)})."
    elif debut <= derniere:
        clair = f"Aucune demande notée dans le tableau du {du_txt} au {au_txt}."

    par_mois = {}
    for cle in cles:
        par_mois.setdefault(cle[:7], {})
        for libelle, n in jours[cle].items():
            par_mois[cle[:7]][libelle] = par_mois[cle[:7]].get(libelle, 0) + n
    recents = sorted(par_mois, reverse=True)[:13]
    poids = {}
    for m in recents:
        for libelle, n in par_mois[m].items():
            poids[libelle] = poids.get(libelle, 0) + n
    ordre = [l for l, _ in sorted(poids.items(), key=lambda x: (-x[1], x[0]))]
    colonnes, autres = ordre[:COLONNES_DEMANDES], ordre[COLONNES_DEMANDES:]
    if len(autres) == 1:
        colonnes, autres = ordre, []
    mois = []
    for m in recents:
        annee, numero = int(m[:4]), int(m[5:])
        valeurs = par_mois[m]
        tot = sum(valeurs.values())
        fin_mois = (date(annee + numero // 12, numero % 12 + 1, 1) - timedelta(days=1))
        partiel = recu < fin_mois and recu.strftime("%Y-%m") == m
        debut_an = date(annee - 1, numero, 1)
        base = 0
        if debut_an >= premiere:
            borne = _an_dernier(recu) if partiel else _an_dernier(fin_mois)
            base = sum(n for cle in cles if debut_an.isoformat() <= cle <= borne.isoformat() for n in jours[cle].values())
        cellules = [nombre(valeurs[c]) if valeurs.get(c) else "—" for c in colonnes]
        if autres:
            reste = sum(valeurs.get(c, 0) for c in autres)
            cellules.append(nombre(reste) if reste else "—")
        mois.append({"nom": f"{MOIS[numero - 1].capitalize()} {annee}", "total": tot, "cellules": cellules,
                     "note": f"jusqu'au {_jour(recu.isoformat())}" if partiel else "", "evo": evolution(tot, base) if base else None})
    maxi = max((m["total"] for m in mois), default=0) or 1
    mois = [dict(m, largeur=round(100 * m["total"] / maxi, 1), total_txt=nombre(m["total"])) for m in mois]
    return {"tuiles": tuiles, "clair": clair, "du_txt": du_txt, "au_txt": au_txt, "nb_txt": nombre(nb), "compare": compare, "compare_txt": compare_txt,
            "colonnes": colonnes + (["Autres"] if autres else []), "autres": autres, "mois": mois,
            "depuis": f"{_jour(premiere.isoformat())} {premiere.year}"}


# ---------- pages

_mails_lus = {}                                   # id de campagne -> (lu le, html) : apercus des newsletters, relus au plus toutes les DUREE_CACHE
ENTETES_MAIL = dict(ENTETES, **{"Cache-Control": "private, max-age=3600",
                                "Content-Security-Policy": "sandbox; default-src 'none'; img-src https: http: data:; style-src 'unsafe-inline' https:; font-src https: data:"})


def contenu_newsletter(db: Session, id_mail: int) -> str:
    """HTML d'une newsletter montree sur la page (lu chez Brevo, lecture seule). KeyError si elle n'est pas dans la liste (archivee, test...)."""
    brevo = db.query(StatsSalveoBrevo).first()
    mails = json.loads(brevo.donnees_json).get("mails", []) if brevo and brevo.donnees_json else []
    if id_mail not in {m["id"] for m in mails if m.get("delivres", 0) >= MIN_DELIVRES}:
        raise KeyError(id_mail)
    garde = _mails_lus.get(id_mail)
    if garde and datetime.utcnow() - garde[0] < DUREE_CACHE:
        return garde[1]
    html = str(actus_salveo._brevo(f"emailCampaigns/{int(id_mail)}").get("htmlContent") or "")
    html = re.sub(r"\{\{\s*contact\.(PRENOM|FIRSTNAME)[^{}]*\}\}", "[prénom]", html, flags=re.I)
    html = re.sub(r"\{\{[^{}]*\}\}|\{%[^%]*%\}", "", html)                 # autres variables Brevo (lien de desinscription...)
    if len(_mails_lus) >= MAX_MAILS:
        _mails_lus.clear()
    _mails_lus[id_mail] = (datetime.utcnow(), html)
    return html

def donnees_periode(db: Session, donnees: dict, debut: date, fin: date, comparer: str = "an") -> dict:
    """Chiffres de la periode choisie : ceux du cache pour les 28 derniers jours, sinon lus chez Google (gardes 12 h).
    Les jours viennent toujours du cache (16 mois) ; seules les recherches, pages, appareils et questions sont relus."""
    fin_donnees = date.fromisoformat(donnees["fin"])
    nb = (fin - debut).days + 1
    if fin == fin_donnees and nb == NB_JOURS and donnees.get("comparer", "avant") == comparer:
        return donnees
    cle = f"{debut.isoformat()}_{fin.isoformat()}_{comparer}"
    limite = datetime.utcnow() - DUREE_CACHE
    gardee = db.query(PeriodeSalveo).filter(PeriodeSalveo.cle == cle, PeriodeSalveo.lu_le >= limite).first()
    if gardee:
        lue = json.loads(gardee.donnees_json)
    else:
        identifiants, site = acces_search_console(db)
        lue = lire_periode(identifiants, site, debut, fin, comparer)
        db.query(PeriodeSalveo).filter((PeriodeSalveo.lu_le < limite) | (PeriodeSalveo.cle == cle)).delete(synchronize_session=False)
        db.add(PeriodeSalveo(cle=cle, donnees_json=json.dumps(lue, ensure_ascii=False), lu_le=datetime.utcnow()))
        db.commit()
    return dict(donnees, **dict(lue, comparer=comparer), periode_fin=fin.isoformat(), periode_nb=nb)


def _date_heure(moment) -> str:
    if not moment:
        return ""
    local = moment.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Europe/Paris"))
    return f"{_jour(local.date().isoformat())} à {local.hour}h{local.minute:02d}"


def _page(request: Request, db: Session, admin: bool, message: str = ""):
    en_lecture = relancer_si_perime(db)
    ligne = db.query(StatsSalveo).first()
    donnees = json.loads(ligne.donnees_json) if ligne and ligne.donnees_json else {}
    choix, alerte_periode = "28", ""
    comparer_choisi = "avant" if request.query_params.get("comparer") == "avant" else "an"
    if donnees:
        q = request.query_params
        debut, fin, choix = choisir_periode(donnees, q.get("periode", ""), q.get("du", ""), q.get("au", ""))
        premier = date.fromisoformat(donnees["jours"][0]["cle"]) if donnees.get("jours") else fin
        comparer, repli = choisir_comparaison(premier, debut, comparer_choisi)
        try:
            donnees = dict(donnees_periode(db, donnees, debut, fin, comparer), repli=repli)
        except Exception as erreur:                            # noqa: BLE001 - on montre les 28 derniers jours plutot qu'une page cassee
            db.rollback()
            choix = "28"
            alerte_periode = "Google n'a pas pu lire cette période pour l'instant : voici les 28 derniers jours." + (f" ({str(erreur)[:200]})" if admin else "")
    maj = ""
    if ligne and ligne.maj_le:
        local = ligne.maj_le.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Europe/Paris"))
        maj = f"{_jour(local.date().isoformat())} à {local.hour}h{local.minute:02d}"
    connexion = db.query(ConnexionSalveo).first()
    brevo, sms, fiche = db.query(StatsSalveoBrevo).first(), db.query(StatsSalveoSms).first(), db.query(StatsSalveoFiche).first()
    brevo_d = json.loads(brevo.donnees_json) if brevo and brevo.donnees_json else {}
    sms_d = json.loads(sms.donnees_json) if sms and sms.donnees_json else {}
    fiche_d = json.loads(fiche.donnees_json) if fiche and fiche.donnees_json else {}
    demandes = db.query(StatsSalveoDemandes).first()
    demandes_d = json.loads(demandes.donnees_json) if demandes and demandes.donnees_json else {}
    envois = envois_salveo(brevo_d, sms_d)
    v = vue(donnees, envois)
    client_fiche = client_salveo(db) if admin else None
    return _templates.TemplateResponse(request, "stats_salveo.html", {
        "v": v, "cartes": {e["cle"]: e for e in envois}, "f": vue_fiche(fiche_d, v.get("du", ""), v.get("au", ""), comparer_choisi), "choix": choix,
        "comparaisons": COMPARAISONS, "comparer_choisi": comparer_choisi,
        "dm": vue_demandes(demandes_d, v.get("du", ""), v.get("au", ""), comparer_choisi),
        "demandes_etat": ({"recu_le": _date_heure(demandes.maj_le), "lignes": demandes_d.get("lignes", 0), "sans_date": demandes_d.get("sans_date", 0),
                           "onglet": demandes_d.get("onglet", ""), "erreur": demandes.erreur, "lien": lien_demandes(db), "ancien": bool(demandes.maj_le and datetime.utcnow() - demandes.maj_le > timedelta(days=2))}
                          if demandes else None) if admin else None,
        "lien_demandes": lien_demandes(db) if admin else "", "formule_demandes": FORMULE_DEMANDES,
        "fiche_reliee": client_fiche.nom if client_fiche else "", "erreur_fiche": (fiche.erreur if fiche else "") if admin else "",
        "erreur_mots": fiche_d.get("erreur_mots", "") if admin else "", "periodes": PERIODES, "alerte_periode": alerte_periode, "b": vue_brevo(brevo_d), "s": vue_sms(sms_d), "sms_cle": bool(identifiants_sms()),
        "erreur_sms": (sms.erreur if sms else "") if admin else "",
        "diag_sms": (json.loads(sms.donnees_json).get("diag") if sms and sms.donnees_json else None) if admin else None,
        "sms_individuels": (json.loads(sms.donnees_json).get("individuels", 0) if sms and sms.donnees_json else 0) if admin else 0,
        "archivees": (json.loads(brevo.donnees_json).get("archivees", 0) if brevo and brevo.donnees_json else 0) if admin else 0,
        "brevo_cle": bool(actus_salveo.cle_brevo()), "erreur_brevo": (brevo.erreur if brevo else "") if admin else "", "maj": maj, "en_lecture": en_lecture, "admin": admin, "jeton": jeton(), "url_site": URL_SITE, "nb_jours": NB_JOURS,
        "lien": liens_publics.lien(request, f"/salveo/{jeton()}") if admin else "",
        "compte": connexion.libelle if admin and connexion else "", "erreur": (ligne.erreur if ligne else "") if admin else "",
        "message": message if admin else "",
    }, headers=ENTETES)


@routeur.get("/salveo/{valeur}", response_class=HTMLResponse, name="stats_salveo_publique")
def page_publique(valeur: str, request: Request, db: Session = Depends(obtenir_session)):
    return _page(request, db, admin=False) if _jeton_valide(valeur) else _introuvable()


@routeur.get("/salveo/{valeur}/etat")
def etat(valeur: str):
    """La page demande ici si la lecture en arriere-plan est finie, pour se recharger toute seule."""
    if not _jeton_valide(valeur):
        return _introuvable()
    return JSONResponse({"en_lecture": _en_cours.is_set()}, headers=ENTETES)


@routeur.get("/salveo/{valeur}/newsletter/{id_mail}", response_class=HTMLResponse)
def newsletter(valeur: str, id_mail: int, db: Session = Depends(obtenir_session)):
    """Une newsletter telle qu'envoyee : apercu au survol de sa pastille, page entiere au clic. Isolee (CSP sandbox : aucun script)."""
    if not _jeton_valide(valeur):
        return _introuvable()
    try:
        html = contenu_newsletter(db, id_mail)
    except KeyError:
        return _introuvable()
    except actus_salveo.ErreurActus:
        return HTMLResponse("<p style=\"font:16px sans-serif;padding:20px\">Ce mail n'a pas pu être lu chez Brevo pour l'instant.</p>",
                            status_code=502, headers=dict(ENTETES_MAIL, **{"Cache-Control": "no-store"}))
    return HTMLResponse(html or "<p style=\"font:16px sans-serif;padding:20px\">Mail vide.</p>", headers=ENTETES_MAIL)


@routeur.post("/salveo/{valeur}/actualiser")
def actualiser(valeur: str, request: Request, db: Session = Depends(obtenir_session)):
    """Bouton « Actualiser » : relit Google tout de suite, au plus une fois toutes les 10 minutes."""
    if not _jeton_valide(valeur):
        return _introuvable()
    ligne = db.query(StatsSalveo).first()
    if not _en_cours.is_set() and not (ligne and ligne.essai_le and datetime.utcnow() - ligne.essai_le < DELAI_ACTUALISER):
        _en_cours.set()                                        # lecture en arriere-plan : la page se recharge toute seule a la fin
        threading.Thread(target=_rafraichir_silencieux, daemon=True).start()
    return RedirectResponse("/stats-salveo" if request.session.get("user_id") else f"/salveo/{valeur}", status_code=303, headers=ENTETES)


@routeur.post("/api/salveo/demandes", name="recevoir_demandes_salveo")
async def recevoir_demandes(request: Request, db: Session = Depends(obtenir_session)):
    """Appelee toutes les heures par le script du Google Sheet des demandes (en-tete X-Cle-Demandes). Ne garde que des nombres."""
    if not os.getenv("SECRET_KEY") or not hmac.compare_digest(request.headers.get("X-Cle-Demandes", "").encode(), cle_demandes().encode()):
        return JSONResponse({"erreur": "Clé absente ou fausse : recopie le script depuis /stats-salveo."}, status_code=403)
    corps = await request.body()
    if len(corps) > MAX_CORPS_DEMANDES:
        return JSONResponse({"erreur": "Envoi trop gros."}, status_code=413)
    ligne = db.query(StatsSalveoDemandes).first() or StatsSalveoDemandes()
    ligne.essai_le = datetime.utcnow()
    try:
        donnees = nettoyer_demandes(json.loads(corps or b"{}"))
    except (ValueError, UnicodeDecodeError) as erreur:
        ligne.erreur = str(erreur)[:500]
        db.add(ligne)
        db.commit()
        return JSONResponse({"erreur": ligne.erreur}, status_code=400)
    ligne.donnees_json, ligne.maj_le, ligne.erreur = json.dumps(donnees, ensure_ascii=False), datetime.utcnow(), ""
    db.add(ligne)
    db.commit()
    return JSONResponse({"ok": True, "jours": len(donnees["jours"]), "demandes": sum(sum(t.values()) for t in donnees["jours"].values()),
                         "types": len({l for t in donnees["jours"].values() for l in t})})


@routeur.post("/stats-salveo/demandes-lien")
async def enregistrer_lien_demandes(request: Request, db: Session = Depends(obtenir_session)):
    """Jonathan colle le lien CSV de l'onglet des totaux : il est controle, lu tout de suite, puis relu avec le reste de la page."""
    if not request.session.get("user_id"):
        return RedirectResponse("/connexion", status_code=303)
    formulaire = await request.form()
    try:
        adresse = verifier_lien_demandes(str(formulaire.get("adresse", "")))
        donnees = lire_demandes_csv(adresse)
    except ValueError as erreur:
        request.session["stats_salveo_message"] = f"Demandes : {erreur}"[:400]
        return RedirectResponse("/stats-salveo#reglage-demandes", status_code=303)
    lien = db.query(LienDemandesSalveo).first() or LienDemandesSalveo()
    lien.adresse = adresse
    ligne = db.query(StatsSalveoDemandes).first() or StatsSalveoDemandes()
    ligne.donnees_json, ligne.maj_le, ligne.essai_le, ligne.erreur = json.dumps(donnees, ensure_ascii=False), datetime.utcnow(), datetime.utcnow(), ""
    db.add_all([lien, ligne])
    db.commit()
    nb = sum(sum(t.values()) for t in donnees["jours"].values())
    request.session["stats_salveo_message"] = f"Demandes : lien enregistré, {nombre(nb)} demandes lues. La page les relit toute seule avec le reste."
    return RedirectResponse("/stats-salveo#demandes", status_code=303)


@routeur.get("/stats-salveo", response_class=HTMLResponse)
def page_admin(request: Request, db: Session = Depends(obtenir_session)):
    if not request.session.get("user_id"):
        return RedirectResponse("/connexion")
    return _page(request, db, admin=True, message=request.session.pop("stats_salveo_message", ""))


@routeur.get("/stats-salveo/connecter")
def connecter(request: Request):
    """Choix du compte Google qui a acces a Salvéo ; le retour passe par /search-console/callback (seule adresse declaree chez Google)."""
    if not request.session.get("user_id"):
        return RedirectResponse("/connexion")
    flow = google_oauth.construire_flow_search_console(str(request.url_for("search_console_callback")), avec_analytics=False)      # Analytics = acces sensible, bloque par Google
    adresse, state = flow.authorization_url(access_type="offline", prompt="select_account consent")
    request.session["oauth_sc_state"] = state
    request.session["oauth_sc_code_verifier"] = flow.code_verifier
    request.session["oauth_sc_cible"] = "salveo"
    return RedirectResponse(adresse)


def retour_connexion(request: Request, db: Session, refresh_token: str):
    """Suite de /search-console/callback quand la connexion vient de /stats-salveo/connecter."""
    try:
        message = enregistrer_connexion(db, refresh_token)
    except (RuntimeError, GoogleAuthError) as erreur:
        message = f"Connexion impossible : {erreur}"
    if not message:
        rafraichir(db)
        message = "Compte Google connecté."
    request.session["stats_salveo_message"] = message[:400]
    return RedirectResponse("/stats-salveo", status_code=303)
