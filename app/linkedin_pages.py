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
from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from . import claude_generation, linkedin_oauth, linkedin_publish, models

journal = logging.getLogger(__name__)

URL_ACLS = "https://api.linkedin.com/rest/organizationAcls"
URL_ORGANISATIONS = "https://api.linkedin.com/rest/organizations"
URL_RECHERCHE_ORGANISATIONS = "https://api.linkedin.com/rest/organizationsLookup"
SCOPES = "rw_organization_admin w_organization_social"
ROLES_QUI_PUBLIENT = ("ADMINISTRATOR", "CONTENT_ADMIN", "CONTENT_ADMINISTRATOR")    # la doc LinkedIn ecrit le 2e role de deux facons
NOM_PAR_DEFAUT = "Page LinkedIn "
# Deux « reseaux » : le profil personnel et la page entreprise. Meme file de publication, chacun son compte sur la fiche client.
RESEAU_PAGE = "linkedin_page"
RESEAUX_LINKEDIN = ("linkedin", RESEAU_PAGE)
CHAMPS_CLIENT = {"linkedin": "compte_linkedin_id", RESEAU_PAGE: "compte_linkedin_page_id"}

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


def connecter_pages(db: Session, access_token: str, expire_le, refresh_token: str = "", refresh_expire_le=None) -> list:
    """Enregistre ou renouvelle une ligne par page. Une page deja connue garde ses clients, ses posts programmes et, faute de nom lu, son nom actuel."""
    comptes = []
    for page in lister_pages(access_token):
        nom = nom_de_page(access_token, page)
        if not nom:
            connu = db.query(models.CompteLinkedIn).filter(models.CompteLinkedIn.identifiant_membre == page).order_by(models.CompteLinkedIn.id).first()
            nom = connu.libelle if connu else NOM_PAR_DEFAUT + page.rsplit(":", 1)[-1]
        comptes.append(linkedin_oauth.enregistrer_compte(db, access_token, expire_le, {"sub": page, "name": nom}, refresh_token, refresh_expire_le))
    return comptes


def est_page(compte) -> bool:
    return bool(compte) and linkedin_publish.est_page(compte.identifiant_membre)


def champ_de(compte) -> str:
    """La case de la fiche client ou se range ce compte."""
    return CHAMPS_CLIENT[RESEAU_PAGE if est_page(compte) else "linkedin"]


def compte_id(client, reseau: str = "linkedin"):
    return getattr(client, CHAMPS_CLIENT[reseau])


def comptes_du_client(client) -> list:
    return [i for i in (client.compte_linkedin_id, client.compte_linkedin_page_id) if i]


def clients_du_compte(db: Session, identifiant: int):
    """Requete des fiches reliees a ce profil ou a cette page."""
    return db.query(models.Client).filter(or_(models.Client.compte_linkedin_id == identifiant, models.Client.compte_linkedin_page_id == identifiant))


def ranger_les_pages(connexion) -> None:
    """Une seule fois, a la creation de la 2e case : une page reliee avant etait rangee dans la case du profil."""
    connexion.execute(text(
        "UPDATE clients SET compte_linkedin_page_id = compte_linkedin_id, compte_linkedin_id = NULL "
        "WHERE compte_linkedin_id IN (SELECT id FROM comptes_linkedin WHERE identifiant_membre LIKE :page)"
    ), {"page": "urn:li:organization:%"})


def voix_du_client(db: Session, client) -> dict:
    """
    « Qui parle sur chaque reseau » (charte du client). Sans reglage explicite, une page parle au nom de l'entreprise (« nous », sauf si tous les textes du
    client sont ecrits en « je »), et le profil d'un client qui a aussi une page parle en « je » : les deux textes ne doivent pas se ressembler.
    """
    voix = claude_generation.lire_voix_reseaux(client.voix_reseaux)
    if not client.compte_linkedin_page_id:
        return voix
    if not voix.get(RESEAU_PAGE):
        voix = {**voix, RESEAU_PAGE: "fondateur" if client.personne_ecriture == "je" else "entreprise"}
    if client.compte_linkedin_id and not voix.get("linkedin"):
        voix = {**voix, "linkedin": "fondateur"}
    return voix
