"""
Photo de la fiche Google mise par defaut sur les posts ecrits par l'IA : pour chaque post, la photo de la fiche qui l'illustre le mieux (l'IA regarde
les photos), une photo differente par post, et jamais une photo deja mise sur l'un des 10 derniers posts du client. Logo, photo de profil et videos
sont ecartes. Sans fiche reliee, sans photo libre ou si Google refuse la lecture : le post reste sans photo (jamais d'erreur pour la generation).
"""

import base64
import io
import re
from concurrent.futures import ThreadPoolExecutor

import requests
from PIL import Image

from . import claude_generation, google_business, google_oauth, models

NB_POSTS_SANS_REPETITION = 10           # une photo ne revient pas avant 10 posts du meme client
NB_CANDIDATES_MAX = 24                  # photos montrees a l'IA (les plus recentes encore libres)
NB_PAGES_PHOTOS = 3                     # pages de 100 photos lues sur la fiche
CATEGORIES_EXCLUES = {"LOGO", "PROFILE"}
LARGEUR_MIN = 400                       # en dessous, la photo serait floue sur un post
TAILLE_VIGNETTE = 384


def cle_photo(url: str) -> str:
    """Identite d'une photo, sans les reglages de taille ajoutes par Google (« =w400-h300 ») : la meme photo a plusieurs tailles reste la meme."""
    adresse = (url or "").strip()
    if "googleusercontent.com" in adresse or "ggpht.com" in adresse:
        adresse = re.sub(r"=[^/=]*$", "", adresse)
    return adresse.split("?")[0].lower()


def photos_recemment_utilisees(db, client_id: int, nombre: int = NB_POSTS_SANS_REPETITION) -> set:
    """Photos des `nombre` derniers posts du client (supprimes exclus)."""
    posts = (db.query(models.Post).filter(models.Post.client_id == client_id, models.Post.statut != "SUPPRIME")
             .order_by(models.Post.cree_le.desc(), models.Post.id.desc()).limit(nombre).all())
    return {cle_photo(p.image_url) for p in posts if p.image_url}


def candidates(photos: list, exclues: set) -> list:
    """Photos utilisables, les plus recentes d'abord : ni logo, ni profil, ni video, ni trop petite, ni deja utilisee recemment, sans doublon."""
    vues, retenues = set(), []
    for photo in sorted(photos, key=lambda p: p.get("date_publication") or "", reverse=True):
        cle = cle_photo(photo.get("url"))
        if not cle or cle in vues or cle in exclues:
            continue
        if photo.get("format") == "VIDEO" or photo.get("categorie") in CATEGORIES_EXCLUES:
            continue
        if photo.get("largeur") and photo["largeur"] < LARGEUR_MIN:
            continue
        vues.add(cle)
        retenues.append(photo)
    return retenues[:NB_CANDIDATES_MAX]


def _vignette(photo: dict):
    """Petite version JPEG (base64) de la photo, pour que l'IA la regarde ; None si elle ne se telecharge pas."""
    for adresse in (photo.get("miniature"), photo.get("url")):
        if not adresse:
            continue
        try:
            reponse = requests.get(adresse, timeout=10)
            if reponse.status_code != 200:
                continue
            image = Image.open(io.BytesIO(reponse.content)).convert("RGB")
            image.thumbnail((TAILLE_VIGNETTE, TAILLE_VIGNETTE))
            tampon = io.BytesIO()
            image.save(tampon, "JPEG", quality=75)
            return base64.b64encode(tampon.getvalue()).decode()
        except Exception:
            continue
    return None


def attribuer(posts: list, photos: list, exclues: set, choisir=None) -> list:
    """Adresse de photo pour chaque post ("" quand il n'y a plus de photo libre) : voir attribuer_photos."""
    return [(p or {}).get("url", "") for p in attribuer_photos(posts, photos, exclues, choisir)]


def attribuer_photos(posts: list, photos: list, exclues: set, choisir=None) -> list:
    """
    Photo (dictionnaire de la fiche, ou None quand il n'y a plus de photo libre) pour chaque post. choisir(posts, vignettes) -> [indice de photo ou -1
    par post] : l'IA ; un choix absent, invalide ou deja pris est remplace par la photo libre la plus recente. Jamais deux fois la meme photo.
    """
    libres = candidates(photos, exclues)
    if not posts or not libres:
        return [None] * len(posts or [])
    with ThreadPoolExecutor(max_workers=8) as groupe:
        vignettes = list(groupe.map(_vignette, libres))
    lisibles = [(p, v) for p, v in zip(libres, vignettes) if v]
    choix = []
    if lisibles and choisir:
        try:
            choix = list(choisir(posts, [v for _, v in lisibles]))
        except Exception:
            choix = []                       # IA indisponible : les photos libres dans l'ordre, la generation des posts ne doit pas echouer
    reserve = [p for p, _ in lisibles] or libres
    resultat, prises = [], set()
    for k in range(len(posts)):
        indice = choix[k] if k < len(choix) else -1
        if not isinstance(indice, int) or not 0 <= indice < len(reserve) or indice in prises:
            indice = next((i for i in range(len(reserve)) if i not in prises), -1)
        if indice < 0:
            resultat.append(None)
            continue
        prises.add(indice)
        resultat.append(reserve[indice])
    return resultat


def preparer(db, client):
    """Ce qu'il faut lire en base AVANT de travailler en parallele (identifiants Google, photos deja utilisees) ; None sans fiche reliee."""
    if not (client.account_id and client.location_id and client.compte_google_id):
        return None
    try:
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    except Exception:
        return None
    if not identifiants:
        return None
    return {"identifiants": identifiants, "account_id": client.account_id, "location_id": client.location_id, "exclues": photos_recemment_utilisees(db, client.id)}


def choisir_pour(contexte, posts: list, details: bool = False) -> list:
    """
    Photos des posts pour un client prepare (voir preparer) : lecture des photos de la fiche, puis attribution par l'IA. Adresses ("" sans photo),
    ou, avec details=True, les dictionnaires des photos (None sans photo).
    """
    vide = None if details else ""
    if not contexte or not posts:
        return [vide] * len(posts or [])
    photos, jeton = [], None
    try:
        for _ in range(NB_PAGES_PHOTOS):
            page, jeton = google_business.lister_photos_page(contexte["identifiants"], contexte["account_id"], contexte["location_id"], jeton, 100)
            photos += page
            if not jeton:
                break
    except Exception:
        if not photos:
            return [vide] * len(posts)
    if details:
        return attribuer_photos(posts, photos, contexte["exclues"], claude_generation.associer_photos_posts)
    return attribuer(posts, photos, contexte["exclues"], claude_generation.associer_photos_posts)


def photos_pour_posts(db, client, posts: list) -> list:
    """Raccourci pour un seul client : une adresse de photo (ou "") par post, dans l'ordre."""
    return choisir_pour(preparer(db, client), posts)
