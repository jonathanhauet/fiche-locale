"""
Pages entreprise LinkedIn (demande de Jonathan du 28/12/2026).

LinkedIn a accorde la « Community Management API » (niveau Development) a une application a part, « Fiche Locale - Pages » : une application qui a ce produit
ne peut pas en avoir d'autres, d'ou une 2e paire d'identifiants (LINKEDIN_PAGES_APP_ID / LINKEDIN_PAGES_APP_SECRET). Jonathan se connecte UNE fois avec son profil ;
chaque page dont il est super administrateur ou administrateur de contenu devient une ligne de comptes_linkedin, avec « urn:li:organization:<id> » comme
identifiant. Tout le reste de la plateforme (liaison a un client, publication, programmation) la traite comme un compte LinkedIn ordinaire.

Limites du niveau Development : 500 appels par jour pour l'application, 100 par personne, pas d'appels groupes (BATCH_GET). Le nom d'une page est donc lu
une page a la fois.
"""

import logging
import os
from urllib.parse import urlencode

import requests
from sqlalchemy.orm import Session

from . import claude_generation, linkedin_oauth, linkedin_publish, models

journal = logging.getLogger(__name__)

URL_ACLS = "https://api.linkedin.com/rest/organizationAcls"
URL_ORGANISATIONS = "https://api.linkedin.com/rest/organizations"
URL_RECHERCHE_ORGANISATIONS = "https://api.linkedin.com/rest/organizationsLookup"
SCOPES = "rw_organization_admin w_organization_social"
ROLES_QUI_PUBLIENT = ("ADMINISTRATOR", "CONTENT_ADMIN", "CONTENT_ADMINISTRATOR")    # la doc LinkedIn ecrit le 2e role de deux facons
NOM_PAR_DEFAUT = "Page LinkedIn "

APP_ID = os.getenv("LINKEDIN_PAGES_APP_ID")
APP_SECRET = os.getenv("LINKEDIN_PAGES_APP_SECRET")


def identifiants_configures() -> bool:
    return bool(APP_ID and APP_SECRET)


def construire_url_autorisation(redirect_uri: str, state: str) -> str:
    parametres = {"response_type": "code", "client_id": APP_ID, "redirect_uri": redirect_uri, "state": state, "scope": SCOPES}
    return f"{linkedin_oauth.URL_DIALOGUE}?{urlencode(parametres)}"


def echanger_code(code: str, redirect_uri: str) -> dict:
    return linkedin_oauth.echanger_code(code, redirect_uri, APP_ID, APP_SECRET)


def lister_pages(access_token: str) -> list:
    """Identifiants « urn:li:organization:<id> » des pages ou le membre connecte a le droit de publier."""
    pages, debut = [], 0
    while True:
        reponse = requests.get(
            f"{URL_ACLS}?q=roleAssignee&state=APPROVED&count=100&start={debut}",
            headers=linkedin_publish._entetes(access_token), timeout=30,
        )
        if reponse.status_code != 200:
            raise RuntimeError(f"Echec de la lecture de vos pages LinkedIn (code {reponse.status_code}) : {reponse.text}")
        elements = reponse.json().get("elements") or []
        for element in elements:
            page = element.get("organization") or element.get("organizationTarget") or ""     # les deux noms de champ existent dans la doc
            if page and element.get("role") in ROLES_QUI_PUBLIENT and page not in pages:
                pages.append(page)
        if len(elements) < 100:
            return pages
        debut += 100


def nom_de_page(access_token: str, page: str) -> str:
    """
    Nom de la page, "" si LinkedIn ne le donne pas. La lecture directe est reservee aux super administrateurs ; un administrateur de contenu (le role
    qu'un client donne normalement) passe par la recherche publique.
    """
    numero = page.rsplit(":", 1)[-1]
    for url, extraire in (
        (f"{URL_ORGANISATIONS}/{numero}", lambda d: d),
        (f"{URL_RECHERCHE_ORGANISATIONS}?ids=List({numero})", lambda d: (d.get("results") or {}).get(numero) or {}),
    ):
        try:
            reponse = requests.get(url, headers=linkedin_publish._entetes(access_token), timeout=20)
            if reponse.status_code == 200:
                donnees = extraire(reponse.json())
                nom = donnees.get("localizedName") or donnees.get("vanityName")
                if nom:
                    return nom
            else:
                journal.warning("Nom de la page %s : code %s %s", numero, reponse.status_code, reponse.text[:200])
        except (requests.RequestException, ValueError) as erreur:
            journal.warning("Nom de la page %s : %s", numero, erreur)
    return ""


def connecter_pages(db: Session, access_token: str, expire_le) -> list:
    """Enregistre ou renouvelle une ligne par page. Une page deja connue garde ses clients, ses posts programmes et, faute de nom lu, son nom actuel."""
    comptes = []
    for page in lister_pages(access_token):
        nom = nom_de_page(access_token, page)
        if not nom:
            connu = db.query(models.CompteLinkedIn).filter(models.CompteLinkedIn.identifiant_membre == page).order_by(models.CompteLinkedIn.id).first()
            nom = connu.libelle if connu else NOM_PAR_DEFAUT + page.rsplit(":", 1)[-1]
        comptes.append(linkedin_oauth.enregistrer_compte(db, access_token, expire_le, {"sub": page, "name": nom}))
    return comptes


def est_page(compte) -> bool:
    return bool(compte) and linkedin_publish.est_page(compte.identifiant_membre)


def voix_du_client(db: Session, client) -> dict:
    """« Qui parle sur chaque reseau » (charte du client). Sur une page entreprise, sans reglage explicite, LinkedIn parle au nom de l'entreprise (« nous »)."""
    voix = claude_generation.lire_voix_reseaux(client.voix_reseaux)
    if not voix.get("linkedin") and client.compte_linkedin_id and est_page(db.get(models.CompteLinkedIn, client.compte_linkedin_id)):
        voix = {**voix, "linkedin": "entreprise"}
    return voix
