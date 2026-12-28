"""
Publication sur un profil LinkedIn (scope w_member_social, voir
linkedin_oauth.py) ou sur une page entreprise (w_organization_social, voir
linkedin_pages.py) via l'API Posts (REST). Image ou video optionnelle : flux
d'upload en plusieurs etapes (Images/Videos API) - LinkedIn fournit une ou
plusieurs URL de televersement pre-signees, pas besoin d'heberger le fichier
soi-meme au prealable (contrairement a Meta/Instagram).
"""

import re
import time

import requests

URL_POSTS = "https://api.linkedin.com/rest/posts"
URL_IMAGES = "https://api.linkedin.com/rest/images"
URL_VIDEOS = "https://api.linkedin.com/rest/videos"
URL_DOCUMENTS = "https://api.linkedin.com/rest/documents"
VERSION_API = "202606"  # LinkedIn ne garde une version active qu'environ 1 an ; a avancer periodiquement (voir "LinkedIn-Version" dans la doc developer LinkedIn)
ATTENTE_VIDEO_SECONDES = 3
TENTATIVES_MAX_VIDEO = 60  # jusqu'a 3 minutes : traitement LinkedIn plus lent qu'une image


PREFIXE_PAGE = "urn:li:organization:"
# Le champ « commentary » est au format « little text » de LinkedIn : ces signes doivent etre precedes d'une barre oblique inverse, sinon le post peut etre
# coupe (a la premiere parenthese, par exemple). Les « #mot » restent tels quels : ce sont les hashtags.
_SIGNES_RESERVES = re.compile(r"(#\w+)|([\\|{}@\[\]()<>#*_~])")


def est_page(identifiant: str) -> bool:
    return str(identifiant or "").startswith(PREFIXE_PAGE)


def urn_auteur(identifiant: str) -> str:
    """Une page est deja enregistree avec son URN complet ; un profil, avec son seul identifiant de membre."""
    return identifiant if str(identifiant or "").startswith("urn:li:") else f"urn:li:person:{identifiant}"


def echapper_texte(texte: str) -> str:
    return _SIGNES_RESERVES.sub(lambda m: m.group(1) or "\\" + m.group(2), texte or "")


def _entetes(access_token: str) -> dict:
    return {
        "Authorization": f"Bearer {access_token}",
        "LinkedIn-Version": VERSION_API,
        "X-Restli-Protocol-Version": "2.0.0",
        "Content-Type": "application/json",
    }


def _initialiser_upload_image(access_token: str, identifiant_membre: str) -> tuple[str, str]:
    """Renvoie (url_televersement, urn_image)."""
    reponse = requests.post(
        f"{URL_IMAGES}?action=initializeUpload",
        json={"initializeUploadRequest": {"owner": urn_auteur(identifiant_membre)}},
        headers=_entetes(access_token),
        timeout=30,
    )
    if reponse.status_code not in (200, 201):
        raise RuntimeError(f"Echec de l'initialisation de l'upload d'image LinkedIn (code {reponse.status_code}) : {reponse.text}")
    valeur = reponse.json()["value"]
    return valeur["uploadUrl"], valeur["image"]


def _televerser_image(url_televersement: str, octets_image: bytes):
    reponse = requests.put(url_televersement, data=octets_image, timeout=60)
    if reponse.status_code not in (200, 201):
        raise RuntimeError(f"Echec du televersement de l'image LinkedIn (code {reponse.status_code})")


def _initialiser_upload_video(access_token: str, identifiant_membre: str, taille_octets: int) -> tuple[list[dict], str, str]:
    """Renvoie (instructions_televersement, urn_video, jeton_televersement). Une video (contrairement a une image) peut etre decoupee en plusieurs tranches par LinkedIn : une seule pour un fichier de taille modeste comme les notres."""
    reponse = requests.post(
        f"{URL_VIDEOS}?action=initializeUpload",
        json={"initializeUploadRequest": {
            "owner": urn_auteur(identifiant_membre), "fileSizeBytes": taille_octets,
            "uploadCaptions": False, "uploadThumbnail": False,
        }},
        headers=_entetes(access_token), timeout=30,
    )
    if reponse.status_code not in (200, 201):
        raise RuntimeError(f"Echec de l'initialisation de l'upload video LinkedIn (code {reponse.status_code}) : {reponse.text}")
    valeur = reponse.json()["value"]
    return valeur["uploadInstructions"], valeur["video"], valeur["uploadToken"]


def _televerser_video(instructions: list[dict], octets_video: bytes) -> list[str]:
    """Televerse chaque tranche indiquee par LinkedIn et renvoie les ETag (a fournir tels quels a finalizeUpload, dans le meme ordre)."""
    etags = []
    for instruction in instructions:
        premier_octet, dernier_octet = instruction["firstByte"], instruction["lastByte"]
        reponse = requests.put(instruction["uploadUrl"], data=octets_video[premier_octet:dernier_octet + 1], timeout=120)
        if reponse.status_code not in (200, 201):
            raise RuntimeError(f"Echec du televersement de la video LinkedIn (code {reponse.status_code})")
        etags.append(reponse.headers.get("ETag", "").strip('"'))
    return etags


def _finaliser_upload_video(access_token: str, urn_video: str, jeton_televersement: str, etags: list[str]):
    reponse = requests.post(
        f"{URL_VIDEOS}?action=finalizeUpload",
        json={"finalizeUploadRequest": {"video": urn_video, "uploadToken": jeton_televersement, "uploadedPartIds": etags}},
        headers=_entetes(access_token), timeout=30,
    )
    if reponse.status_code not in (200, 201):
        raise RuntimeError(f"Echec de la finalisation de l'upload video LinkedIn (code {reponse.status_code}) : {reponse.text}")


def _attendre_video_prete(access_token: str, urn_video: str) -> None:
    """LinkedIn traite la video apres finalizeUpload (encodage) : on interroge son statut jusqu'a AVAILABLE avant de creer le post, sous peine d'une video invisible/cassee cote LinkedIn."""
    url = f"{URL_VIDEOS}/{urn_video.replace(':', '%3A')}"
    for _ in range(TENTATIVES_MAX_VIDEO):
        reponse = requests.get(url, headers=_entetes(access_token), timeout=15)
        if reponse.status_code == 200:
            statut = reponse.json().get("status")
            if statut == "AVAILABLE":
                return
            if statut == "PROCESSING_FAILED":
                raise RuntimeError("Echec du traitement de la video LinkedIn (statut PROCESSING_FAILED).")
        time.sleep(ATTENTE_VIDEO_SECONDES)
    raise RuntimeError("La video LinkedIn n'est pas devenue disponible a temps.")


def _televerser_document(access_token: str, identifiant_membre: str, octets_pdf: bytes) -> str:
    """Envoie un PDF (carrousel : chaque page devient une slide) et renvoie son URN, une fois traite par LinkedIn."""
    reponse = requests.post(
        f"{URL_DOCUMENTS}?action=initializeUpload",
        json={"initializeUploadRequest": {"owner": urn_auteur(identifiant_membre)}},
        headers=_entetes(access_token), timeout=30,
    )
    if reponse.status_code not in (200, 201):
        raise RuntimeError(f"Echec de l'initialisation de l'upload de document LinkedIn (code {reponse.status_code}) : {reponse.text}")
    valeur = reponse.json()["value"]
    envoi = requests.put(valeur["uploadUrl"], data=octets_pdf, timeout=120)
    if envoi.status_code not in (200, 201):
        raise RuntimeError(f"Echec du televersement du document LinkedIn (code {envoi.status_code})")
    urn = valeur["document"]
    # LinkedIn traite le PDF quelques instants : on attend qu'il soit disponible (au mieux, sans bloquer).
    for _ in range(20):
        statut = requests.get(f"{URL_DOCUMENTS}/{urn}", headers=_entetes(access_token), timeout=30)
        if statut.status_code == 200 and statut.json().get("status") == "AVAILABLE":
            break
        time.sleep(2)
    return urn


def _publier_post(
    access_token: str, identifiant_membre: str, texte: str, octets_image: bytes = None, octets_video: bytes = None,
    octets_document: bytes = None, titre_document: str = "", octets_images: list = None,
) -> str:
    """
    Publie un post (texte, avec image, video, carrousel PDF ou plusieurs images - exclusifs) sur le profil du
    membre, ou sur la page entreprise quand identifiant_membre est un URN d'organisation. Renvoie l'URN du post cree. octets_document : PDF publie comme carrousel a faire glisser (si
    LinkedIn le refuse, repli sur octets_images puis sur la premiere image, pour ne jamais bloquer la publication).
    octets_images : plusieurs images (grille de photos, 2 a 20).
    """
    if octets_document and not octets_image and octets_images:
        octets_image = octets_images[0]
    corps = {
        "author": urn_auteur(identifiant_membre),
        "commentary": echapper_texte(texte),
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }

    if octets_video:
        instructions, urn_video, jeton_televersement = _initialiser_upload_video(access_token, identifiant_membre, len(octets_video))
        etags = _televerser_video(instructions, octets_video)
        _finaliser_upload_video(access_token, urn_video, jeton_televersement, etags)
        _attendre_video_prete(access_token, urn_video)
        corps["content"] = {"media": {"id": urn_video}}
    else:
        contenu = None
        if octets_document:
            try:
                urn_document = _televerser_document(access_token, identifiant_membre, octets_document)
                contenu = {"media": {"title": (titre_document or "Carrousel")[:200], "id": urn_document}}
            except Exception:
                contenu = None  # repli ci-dessous : images plutot que rien
        if contenu is None and octets_images and len(octets_images) >= 2:
            urns = []
            for octets in octets_images[:20]:
                url_televersement, urn_image = _initialiser_upload_image(access_token, identifiant_membre)
                _televerser_image(url_televersement, octets)
                urns.append({"id": urn_image, "altText": (titre_document or "")[:120]})
            contenu = {"multiImage": {"images": urns}}
        if contenu is None and octets_image:
            url_televersement, urn_image = _initialiser_upload_image(access_token, identifiant_membre)
            _televerser_image(url_televersement, octets_image)
            contenu = {"media": {"id": urn_image}}
        if contenu is not None:
            corps["content"] = contenu

    reponse = requests.post(URL_POSTS, json=corps, headers=_entetes(access_token), timeout=30)
    if reponse.status_code not in (200, 201):
        raise RuntimeError(f"Echec de la publication LinkedIn (code {reponse.status_code}) : {reponse.text}")

    return reponse.headers.get("x-restli-id", "")


MESSAGE_JETON_EXPIRE = (
    "Le jeton de connexion LinkedIn a expiré ou a été révoqué (il dure environ 60 jours et ne se renouvelle pas tout seul). "
    "Reconnectez le profil LinkedIn (ou vos pages) : menu Comptes & sécurité → Comptes LinkedIn, bouton de connexion, puis relancez la publication."
)
MESSAGE_DROITS_PAGE = (
    "LinkedIn refuse la publication sur cette page : il faut y être super administrateur ou administrateur de contenu. "
    "Faites vérifier ce rôle sur la page, puis reconnectez vos pages dans Comptes LinkedIn."
)


def message_lisible(erreur) -> str:
    """Erreur LinkedIn en français clair : un jeton expiré (code 401, EXPIRED_ACCESS_TOKEN) donne la marche a suivre au lieu du JSON brut de l'API."""
    texte = str(erreur)
    if "EXPIRED_ACCESS_TOKEN" in texte or "REVOKED_ACCESS_TOKEN" in texte or "65602" in texte or "(code 401)" in texte:
        return MESSAGE_JETON_EXPIRE
    return texte


def publier_post(*args, **kwargs) -> str:
    """Publie un post (voir _publier_post) ; une erreur de jeton expire est remplacee par un message qui explique quoi faire."""
    try:
        return _publier_post(*args, **kwargs)
    except RuntimeError as erreur:
        lisible = message_lisible(erreur)
        if lisible is MESSAGE_JETON_EXPIRE:
            raise RuntimeError(lisible) from erreur
        identifiant = args[1] if len(args) > 1 else kwargs.get("identifiant_membre")
        if est_page(identifiant) and "(code 403)" in str(erreur):
            raise RuntimeError(f"{MESSAGE_DROITS_PAGE} Réponse de LinkedIn : {str(erreur)[-300:]}") from erreur
        raise
