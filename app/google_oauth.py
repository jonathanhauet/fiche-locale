"""
Connexion Google pour la plateforme web : flux OAuth via redirection
navigateur (au lieu du serveur local utilise par les scripts en ligne de
commande), et gestion du refresh token stocke en base de donnees.
"""

import os

import requests
from dotenv import load_dotenv
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from sqlalchemy.orm import Session

from . import models

SCOPES = [
    "https://www.googleapis.com/auth/business.manage",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
]

# Scope Google Ads (Keyword Planner) : autorisation separee de celle des
# fiches Business Profile ci-dessus, un seul compte pour toute l'agence
# (voir models.ParametreGoogleAds).
SCOPES_ADS = ["https://www.googleapis.com/auth/adwords"]

# Google Search Console (lecture seule) : autorisation separee, un seul compte pour
# toute l'agence (voir models.ParametreSearchConsole).
SCOPES_SEARCH_CONSOLE = [
    "https://www.googleapis.com/auth/webmasters.readonly",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
]

# Google Analytics (lecture seule) : demande dans le MEME consentement que la Search Console (voir construire_flow_search_console),
# pour l'onglet « Fréquentation » de la page de suivi AssoRH (frequentation_assorh.py). Les jetons Search Console sont toujours
# rafraichis avec SCOPES_SEARCH_CONSOLE seul (sous-ensemble autorise par Google) : un jeton emis avant cet ajout continue de
# fonctionner pour la Search Console, seul Google Analytics reste indisponible tant que le compte n'est pas reconnecte.
SCOPE_ANALYTICS = "https://www.googleapis.com/auth/analytics.readonly"

# Google Sheets : autorisation separee (un seul compte pour toute l'agence, voir models.ParametreGoogleSheets). Ce compte cree
# ou modifie le Sheet du reporting mensuel automatique.
SCOPES_SHEETS = [
    "https://www.googleapis.com/auth/spreadsheets",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
]

# Libelle place sur le compte cree automatiquement lors de la migration depuis
# l'ancien modele mono-compte (voir main.py, _migrer_vers_multi_comptes). Son
# refresh token a ete emis avant l'ajout des scopes openid/userinfo.email et ne
# peut donc plus etre rafraichi : on le "guerit" en le remplacant en place des
# la premiere reconnexion, pour ne pas casser le rattachement des clients
# existants avec une ligne fantome supplementaire.
LIBELLE_COMPTE_MIGRE = "(compte principal)"

DOSSIER_APP = os.path.dirname(os.path.abspath(__file__))
DOSSIER_PLATEFORME = os.path.dirname(DOSSIER_APP)
# Chaque module qui a besoin de .env le charge lui-meme : on ne peut pas
# compter sur l'ordre des imports pour garantir que main.py l'a deja fait.
load_dotenv(os.path.join(DOSSIER_PLATEFORME, ".env"))

CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")


def _configuration_client():
    return {
        "web": {
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }


def construire_flow(redirect_uri: str, code_verifier: str = None) -> Flow:
    # En local (http://localhost), Google/oauthlib refuse par defaut un
    # echange de jeton sur une connexion non chiffree. On desactive cette
    # verification uniquement pour localhost (jamais en production, ou
    # l'adresse sera en https).
    if redirect_uri.startswith("http://localhost") or redirect_uri.startswith("http://127.0.0.1"):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

    # code_verifier (PKCE) : genere lors de l'etape /google/connecter, doit
    # etre reutilise tel quel a l'etape /google/callback (deux requetes HTTP
    # distinctes = deux objets Flow distincts, d'ou le besoin de le faire
    # transiter par la session).
    return Flow.from_client_config(
        _configuration_client(), scopes=SCOPES, redirect_uri=redirect_uri, code_verifier=code_verifier
    )


def construire_flow_ads(redirect_uri: str, code_verifier: str = None) -> Flow:
    if redirect_uri.startswith("http://localhost") or redirect_uri.startswith("http://127.0.0.1"):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

    return Flow.from_client_config(
        _configuration_client(), scopes=SCOPES_ADS, redirect_uri=redirect_uri, code_verifier=code_verifier
    )


def construire_flow_search_console(redirect_uri: str, code_verifier: str = None, avec_analytics: bool = True) -> Flow:
    if redirect_uri.startswith("http://localhost") or redirect_uri.startswith("http://127.0.0.1"):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

    # Google peut renvoyer les scopes dans un autre ordre, ou sans Google Analytics si la case a ete decochee a l'ecran de
    # consentement : oauthlib leverait alors « Scope has changed ». La Search Console seule suffit au reste de la plateforme.
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"
    return Flow.from_client_config(
        _configuration_client(), scopes=SCOPES_SEARCH_CONSOLE + ([SCOPE_ANALYTICS] if avec_analytics else []), redirect_uri=redirect_uri, code_verifier=code_verifier
    )


def construire_flow_sheets(redirect_uri: str, code_verifier: str = None) -> Flow:
    if redirect_uri.startswith("http://localhost") or redirect_uri.startswith("http://127.0.0.1"):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

    return Flow.from_client_config(
        _configuration_client(), scopes=SCOPES_SHEETS, redirect_uri=redirect_uri, code_verifier=code_verifier
    )


def _recuperer_email(access_token: str) -> str:
    """Recupere l'adresse e-mail du compte Google connecte, pour servir de libelle."""
    try:
        reponse = requests.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        reponse.raise_for_status()
        return reponse.json().get("email", "")
    except requests.RequestException:
        return ""


def enregistrer_refresh_token(db: Session, refresh_token: str) -> "models.CompteGoogle":
    """
    Ajoute un nouveau compte Google connecte (flux additif : n'ecrase jamais
    un compte deja connecte, meme si c'est le meme compte Google reconnecte).
    """
    identifiants = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        scopes=SCOPES,
    )
    identifiants.refresh(Request())
    libelle = _recuperer_email(identifiants.token) or "(compte sans adresse e-mail)"

    placeholder_migre = db.query(models.CompteGoogle).filter_by(libelle=LIBELLE_COMPTE_MIGRE).first()
    if placeholder_migre and db.query(models.CompteGoogle).count() == 1:
        placeholder_migre.libelle = libelle
        placeholder_migre.refresh_token = refresh_token
        db.commit()
        db.refresh(placeholder_migre)
        return placeholder_migre

    compte = models.CompteGoogle(libelle=libelle, refresh_token=refresh_token)
    db.add(compte)
    db.commit()
    db.refresh(compte)
    return compte


def google_est_connecte(db: Session) -> bool:
    return db.query(models.CompteGoogle).first() is not None


def lister_comptes(db: Session):
    return db.query(models.CompteGoogle).order_by(models.CompteGoogle.cree_le).all()


def obtenir_identifiants(db: Session, compte_google_id: int = None):
    """Renvoie des identifiants Google valides pour le compte donne, ou None."""
    if compte_google_id is not None:
        compte = db.get(models.CompteGoogle, compte_google_id)
    else:
        compte = db.query(models.CompteGoogle).first()

    if not compte or not compte.refresh_token:
        return None

    identifiants = Credentials(
        token=None,
        refresh_token=compte.refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        scopes=SCOPES,
    )
    try:
        identifiants.refresh(Request())
    except RefreshError:
        # Jeton revoque ou emis avec des scopes desormais incompatibles (ex :
        # compte migre depuis l'ancien modele mono-compte, pas encore
        # reconnecte) : on traite comme "non connecte" plutot que de planter.
        return None
    return identifiants


def obtenir_parametre_ads(db: Session) -> "models.ParametreGoogleAds":
    """Une seule ligne attendue - la cree si absente pour simplifier les appelants."""
    parametre = db.query(models.ParametreGoogleAds).first()
    if not parametre:
        parametre = models.ParametreGoogleAds()
        db.add(parametre)
        db.commit()
        db.refresh(parametre)
    return parametre


def enregistrer_identifiants_ads(db: Session, developer_token: str, customer_id: str) -> "models.ParametreGoogleAds":
    parametre = obtenir_parametre_ads(db)
    parametre.developer_token = developer_token.strip()
    parametre.customer_id = customer_id.strip().replace("-", "").replace(" ", "")
    db.commit()
    db.refresh(parametre)
    return parametre


def enregistrer_refresh_token_ads(db: Session, refresh_token: str) -> "models.ParametreGoogleAds":
    parametre = obtenir_parametre_ads(db)
    parametre.refresh_token = refresh_token
    db.commit()
    db.refresh(parametre)
    return parametre


def obtenir_parametre_search_console(db: Session):
    """La ligne unique de connexion Search Console, ou None si jamais connectee."""
    return db.query(models.ParametreSearchConsole).first()


def search_console_connecte(db: Session) -> bool:
    parametre = obtenir_parametre_search_console(db)
    return bool(parametre and parametre.refresh_token)


def enregistrer_refresh_token_search_console(db: Session, refresh_token: str) -> "models.ParametreSearchConsole":
    identifiants = Credentials(
        token=None, refresh_token=refresh_token, token_uri="https://oauth2.googleapis.com/token",
        client_id=CLIENT_ID, client_secret=CLIENT_SECRET, scopes=SCOPES_SEARCH_CONSOLE,
    )
    identifiants.refresh(Request())
    parametre = obtenir_parametre_search_console(db)
    if not parametre:
        parametre = models.ParametreSearchConsole()
        db.add(parametre)
    parametre.refresh_token = refresh_token
    parametre.libelle = _recuperer_email(identifiants.token) or "(compte sans adresse e-mail)"
    db.commit()
    db.refresh(parametre)
    return parametre


def obtenir_identifiants_search_console(db: Session):
    """Identifiants Search Console valides, ou None (jamais connecte, ou jeton revoque)."""
    parametre = obtenir_parametre_search_console(db)
    if not parametre or not parametre.refresh_token:
        return None
    identifiants = Credentials(
        token=None, refresh_token=parametre.refresh_token, token_uri="https://oauth2.googleapis.com/token",
        client_id=CLIENT_ID, client_secret=CLIENT_SECRET, scopes=SCOPES_SEARCH_CONSOLE,
    )
    try:
        identifiants.refresh(Request())
    except RefreshError:
        return None
    return identifiants


def obtenir_parametre_sheets(db: Session, creer: bool = False):
    """La ligne unique du reporting Google Sheets ; None si absente (sauf creer=True)."""
    parametre = db.query(models.ParametreGoogleSheets).first()
    if not parametre and creer:
        parametre = models.ParametreGoogleSheets()
        db.add(parametre)
        db.commit()
        db.refresh(parametre)
    return parametre


def sheets_connecte(db: Session) -> bool:
    parametre = obtenir_parametre_sheets(db)
    return bool(parametre and parametre.refresh_token)


def enregistrer_refresh_token_sheets(db: Session, refresh_token: str) -> "models.ParametreGoogleSheets":
    identifiants = Credentials(
        token=None, refresh_token=refresh_token, token_uri="https://oauth2.googleapis.com/token",
        client_id=CLIENT_ID, client_secret=CLIENT_SECRET, scopes=SCOPES_SHEETS,
    )
    identifiants.refresh(Request())
    parametre = obtenir_parametre_sheets(db, creer=True)
    parametre.refresh_token = refresh_token
    parametre.libelle = _recuperer_email(identifiants.token) or "(compte sans adresse e-mail)"
    db.commit()
    db.refresh(parametre)
    return parametre


def obtenir_identifiants_sheets(db: Session):
    """Identifiants Google Sheets valides, ou None (jamais connecte, ou acces revoque)."""
    parametre = obtenir_parametre_sheets(db)
    if not parametre or not parametre.refresh_token:
        return None
    identifiants = Credentials(
        token=None, refresh_token=parametre.refresh_token, token_uri="https://oauth2.googleapis.com/token",
        client_id=CLIENT_ID, client_secret=CLIENT_SECRET, scopes=SCOPES_SHEETS,
    )
    try:
        identifiants.refresh(Request())
    except RefreshError:
        return None
    return identifiants


def ads_configure(db: Session) -> bool:
    parametre = db.query(models.ParametreGoogleAds).first()
    return bool(parametre and parametre.developer_token and parametre.customer_id and parametre.refresh_token)
