"""
Connexion LinkedIn pour la plateforme web : OAuth 2.0 standard, produits
"Sign In with LinkedIn using OpenID Connect" (identification) + "Share on
LinkedIn" (publication au nom du membre authentifie, scope w_member_social).

Contrairement au token systeme Meta (n'expire jamais), le token LinkedIn
expire (~60 jours, voir expires_in renvoye par LinkedIn). LinkedIn n'envoie
un jeton de renouvellement (« programmatic refresh token », valable un an)
qu'a certaines applications : quand il y en a un, il est garde et le compte se
renouvelle seul (planificateur.renouveler_jetons_linkedin), sinon il faut le
reconnecter a la main.

Ce module connecte les profils personnels. Les pages entreprise passent par une
autre application LinkedIn (Community Management API) : voir linkedin_pages.py.
"""

import logging
import os
from datetime import datetime, timedelta
from urllib.parse import urlencode

import requests
from dotenv import load_dotenv
from sqlalchemy.orm import Session

from . import models

URL_DIALOGUE = "https://www.linkedin.com/oauth/v2/authorization"
journal = logging.getLogger(__name__)

URL_ECHANGE = "https://www.linkedin.com/oauth/v2/accessToken"
URL_USERINFO = "https://api.linkedin.com/v2/userinfo"

SCOPES = "openid profile w_member_social"

DOSSIER_APP = os.path.dirname(os.path.abspath(__file__))
DOSSIER_PLATEFORME = os.path.dirname(DOSSIER_APP)
load_dotenv(os.path.join(DOSSIER_PLATEFORME, ".env"))

APP_ID = os.getenv("LINKEDIN_APP_ID")
APP_SECRET = os.getenv("LINKEDIN_APP_SECRET")


def identifiants_configures() -> bool:
    return bool(APP_ID and APP_SECRET)


def construire_url_autorisation(redirect_uri: str, state: str) -> str:
    parametres = {
        "response_type": "code",
        "client_id": APP_ID,
        "redirect_uri": redirect_uri,
        "state": state,
        "scope": SCOPES,
    }
    return f"{URL_DIALOGUE}?{urlencode(parametres)}"


def _lire_jetons(donnees: dict) -> dict:
    """{"access_token", "expire_le", "refresh_token" ("" sans), "refresh_expire_le"} d'apres la reponse de LinkedIn."""
    refresh = donnees.get("refresh_token") or ""
    return {
        "access_token": donnees["access_token"],
        "expire_le": datetime.utcnow() + timedelta(seconds=donnees.get("expires_in", 60 * 24 * 3600)),
        "refresh_token": refresh,
        "refresh_expire_le": datetime.utcnow() + timedelta(seconds=donnees.get("refresh_token_expires_in", 365 * 24 * 3600)) if refresh else None,
    }


def phrase_renouvellement(jetons: dict) -> str:
    if jetons.get("refresh_token"):
        return f"LinkedIn a envoyé un jeton de renouvellement : la connexion se renouvellera toute seule jusqu'au {jetons['refresh_expire_le']:%d/%m/%Y}."
    return f"LinkedIn n'a pas envoyé de jeton de renouvellement : à reconnecter avant le {jetons['expire_le']:%d/%m/%Y}."


def renouveler(refresh_token: str, app_id: str, app_secret: str) -> dict:
    """Nouveau jeton d'acces a partir du jeton de renouvellement (celui-ci garde sa date de fin)."""
    reponse = requests.post(
        URL_ECHANGE,
        data={"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": app_id, "client_secret": app_secret},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=30,
    )
    if reponse.status_code != 200:
        raise RuntimeError(f"Echec du renouvellement LinkedIn (code {reponse.status_code}) : {reponse.text[:300]}")
    return _lire_jetons(reponse.json())


def echeance(compte):
    """Date a laquelle il faudra reconnecter a la main : la fin du renouvellement automatique s'il y en a un, sinon celle du jeton."""
    if compte.refresh_token and compte.refresh_expire_le and (not compte.expire_le or compte.refresh_expire_le > compte.expire_le):
        return compte.refresh_expire_le
    return compte.expire_le


def echanger_code(code: str, redirect_uri: str, app_id: str = None, app_secret: str = None) -> dict:
    """Voir _lire_jetons."""
    reponse = requests.post(
        URL_ECHANGE,
        data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
            "client_id": app_id or APP_ID, "client_secret": app_secret or APP_SECRET,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=30,
    )
    if reponse.status_code != 200:
        raise RuntimeError(f"Echec de l'echange du code LinkedIn (code {reponse.status_code}) : {reponse.text}")

    jetons = _lire_jetons(reponse.json())
    journal.info("Connexion LinkedIn : jeton de renouvellement %s", "recu" if jetons["refresh_token"] else "non envoye")
    return jetons


def obtenir_userinfo(access_token: str) -> dict:
    """Renvoie {"sub", "name", ...} - "sub" est l'identifiant du membre, utilise pour publier (urn:li:person:{sub})."""
    reponse = requests.get(URL_USERINFO, headers={"Authorization": f"Bearer {access_token}"}, timeout=15)
    if reponse.status_code != 200:
        raise RuntimeError(f"Echec de la recuperation du profil LinkedIn (code {reponse.status_code}) : {reponse.text}")
    return reponse.json()


def enregistrer_compte(db: Session, access_token: str, expire_le, userinfo: dict, refresh_token: str = "", refresh_expire_le=None) -> "models.CompteLinkedIn":
    """
    Connexion d'un profil LinkedIn. Un profil deja connu (meme identifiant_membre) est RENOUVELE : nouveau jeton, nouvelle date d'expiration, meme ligne, donc ses
    liens avec les clients et ses posts programmes sont conserves. S'il existe plusieurs lignes pour ce profil (anciennes reconnexions), la plus ancienne est
    gardee et les autres sont fusionnees dedans (clients et posts programmes rattaches a la ligne gardee) puis supprimees. Un profil nouveau cree une ligne.
    """
    libelle = userinfo.get("name") or "(profil LinkedIn sans nom)"
    existants = (
        db.query(models.CompteLinkedIn).filter(models.CompteLinkedIn.identifiant_membre == userinfo["sub"])
        .order_by(models.CompteLinkedIn.cree_le, models.CompteLinkedIn.id).all()
    )
    if not existants:
        compte = models.CompteLinkedIn(libelle=libelle, identifiant_membre=userinfo["sub"], access_token=access_token, expire_le=expire_le,
                                        refresh_token=refresh_token, refresh_expire_le=refresh_expire_le)
        db.add(compte)
        db.commit()
        db.refresh(compte)
        return compte
    compte, doublons = existants[0], existants[1:]
    compte.libelle, compte.access_token, compte.expire_le = libelle, access_token, expire_le
    compte.refresh_token, compte.refresh_expire_le = refresh_token, refresh_expire_le
    for doublon in doublons:
        db.query(models.Client).filter(models.Client.compte_linkedin_id == doublon.id).update({"compte_linkedin_id": compte.id})
        db.query(models.Client).filter(models.Client.compte_linkedin_page_id == doublon.id).update({"compte_linkedin_page_id": compte.id})
        db.query(models.PostLinkedInProgramme).filter(models.PostLinkedInProgramme.compte_linkedin_id == doublon.id).update({"compte_linkedin_id": compte.id})
        db.delete(doublon)
    db.commit()
    db.refresh(compte)
    return compte


def lister_comptes(db: Session):
    return db.query(models.CompteLinkedIn).order_by(models.CompteLinkedIn.cree_le).all()
