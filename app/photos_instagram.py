"""
Photos Instagram vers la fiche Google (demande de Jonathan, 08/12/2026) : on lit les photos du compte Instagram du client, on les compare a celles
de sa fiche, et Jonathan choisit lesquelles y mettre, avec une description proposee par l'IA. Rien ne part sans son clic.

Instagram ne permet de lire que les comptes connectes a la plateforme (connexion Instagram, voir instagram_oauth.py) : une adresse seule ne suffit
pas, et on ne lit jamais les pages d'Instagram « a la main » (interdit par ses conditions).

Comparaison : empreinte visuelle (dHash) de chaque photo et de quelques recadrages centres, car Instagram et Google ne gardent pas toujours le meme
cadre. Proche = « sur la fiche » ; assez proche = « ressemble » (la photo de la fiche est montree a cote, Jonathan juge) ; sinon « absente ».
"""

import base64
import io
import logging
import os
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests
from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from PIL import Image, ImageOps
from sqlalchemy.orm import Session

from . import claude_generation, google_business, google_oauth, instagram_oauth, models, ovh_upload, stories
from .database import obtenir_session
from .instagram_oauth import URL_GRAPH

journal = logging.getLogger("photos_instagram")

MAX_PHOTOS_INSTAGRAM = 150                  # les plus recentes
MAX_PAGES_FICHE = 10                        # pages de 100 photos
MAX_PAR_ENVOI = 30
MAX_PAR_DESCRIPTION = 6                     # le navigateur enchaine
TAILLE_MAX = 15 * 1024 * 1024
SEUIL_MEME = 30                             # sur 256 bits
SEUIL_RESSEMBLE = 60
CADRES = (None, 1.0, 0.8, 0.75, 4 / 3)      # largeur / hauteur
HOTES_INSTAGRAM = (".cdninstagram.com", ".fbcdn.net")
NOM_COMPTE = re.compile(r"^(?:https?://)?(?:www\.)?(?:instagram\.com/)?@?([A-Za-z0-9._]{1,30})/?(?:\?.*)?$", re.I)


class ErreurInstagram(RuntimeError):
    pass


def nom_de_compte(adresse: str) -> str:
    """« https://www.instagram.com/exemple/ », « @exemple » ou « exemple » -> « exemple » ; "" si illisible."""
    trouve = NOM_COMPTE.match((adresse or "").strip())
    return trouve.group(1).lower().strip(".") if trouve else ""


def comptes_connectes(db: Session) -> dict:
    return {c.libelle.rsplit("@", 1)[-1].strip().lower(): c for c in db.query(models.CompteInstagram).order_by(models.CompteInstagram.id) if "@" in (c.libelle or "")}


def compte_du_client(client) -> str:
    return (client.instagram_nom_meta or "").strip().lstrip("@").lower() if client.token_instagram else ""


def lire_publications(jeton: str, identifiant: str) -> tuple:
    """(photos les plus recentes d'abord, nombre de videos laissees). Une publication a plusieurs images donne une photo par image."""
    photos, videos = [], 0
    adresse = f"{URL_GRAPH}/{identifiant}/media"
    parametres = {"fields": "id,caption,media_type,media_url,permalink,timestamp,children{id,media_type,media_url}", "limit": 50, "access_token": jeton}
    while adresse and len(photos) < MAX_PHOTOS_INSTAGRAM:
        try:
            reponse = requests.get(adresse, params=parametres, timeout=30)
        except requests.RequestException:
            raise ErreurInstagram("Instagram ne répond pas : réessaie dans un instant.")
        if reponse.status_code != 200:
            journal.warning("Lecture Instagram refusee (%s) : %s", reponse.status_code, reponse.text[:300])
            raise ErreurInstagram("Instagram refuse la lecture : reconnecte ce compte (Comptes Instagram), puis relance.")
        donnees = reponse.json()
        for media in donnees.get("data", []):
            elements = (media.get("children") or {}).get("data") or [media]
            for element in elements:
                if element.get("media_type") == "VIDEO":
                    videos += 1
                elif element.get("media_url"):
                    photos.append({"id": str(element.get("id")), "url": element["media_url"], "date": media.get("timestamp", "")[:10],
                                   "texte": " ".join((media.get("caption") or "").split())[:300], "lien": media.get("permalink", "")})
        adresse, parametres = (donnees.get("paging") or {}).get("next"), None
    return photos[:MAX_PHOTOS_INSTAGRAM], videos


def telecharger(url: str):
    """Image ouverte et redressee, ou None."""
    try:
        reponse = requests.get(url, timeout=20)
        if reponse.status_code != 200 or len(reponse.content) > TAILLE_MAX:
            return None
        image = Image.open(io.BytesIO(reponse.content))
        image.load()
        return ImageOps.exif_transpose(image).convert("RGB")
    except Exception:
        return None


def _recadrer(image, cadre):
    if cadre is None:
        return image
    largeur, hauteur = image.size
    if largeur / hauteur > cadre:
        voulu = round(hauteur * cadre)
        return image.crop(((largeur - voulu) // 2, 0, (largeur - voulu) // 2 + voulu, hauteur))
    voulu = round(largeur / cadre)
    return image.crop((0, (hauteur - voulu) // 2, largeur, (hauteur - voulu) // 2 + voulu))


def empreintes(image) -> list:
    """dHash 256 bits de l'image entiere et de ses recadrages centres."""
    resultat = []
    base = image.convert("L")
    base.thumbnail((256, 256))
    for cadre in CADRES:
        points = list(_recadrer(base, cadre).resize((17, 16), Image.LANCZOS).getdata())
        bits = 0
        for y in range(16):
            for x in range(16):
                bits = (bits << 1) | (points[y * 17 + x] > points[y * 17 + x + 1])
        resultat.append(bits)
    return resultat


def ecart(a: list, b: list) -> int:
    return min(bin(x ^ y).count("1") for x in a for y in b)


def _vignette(image) -> str:
    petite = image.copy()
    petite.thumbnail((360, 360))
    tampon = io.BytesIO()
    petite.save(tampon, "JPEG", quality=74)
    return "data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode()


def photos_de_la_fiche(db: Session, client) -> tuple:
    """([{"miniature", "etat"}] : photos en ligne sur la fiche puis en preparation ici, True si la fiche a ete lue en entier)."""
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        raise ErreurInstagram("Compte Google à reconnecter pour ce client : impossible de lire les photos de sa fiche.")
    photos, jeton = [], None
    try:
        for _ in range(MAX_PAGES_FICHE):
            page, jeton = google_business.lister_photos_page(identifiants, client.account_id, client.location_id, jeton, 100)
            photos += [{"miniature": p.get("miniature") or p.get("url"), "etat": "sur_la_fiche"} for p in page if p.get("format") != "VIDEO"]
            if not jeton:
                break
    except Exception as erreur:
        journal.warning("Photos de la fiche illisibles pour %s : %s", client.nom, erreur)
        raise ErreurInstagram("Les photos de la fiche Google n'ont pas pu être lues : réessaie dans un instant.")
    for p in db.query(models.PhotoFiche).filter(models.PhotoFiche.client_id == client.id, models.PhotoFiche.statut.notin_(("PUBLIE_LIVE", "SUPPRIME"))):
        photos.append({"miniature": p.url_image, "etat": "en_preparation"})
    return photos, not jeton


def comparer(db: Session, client, jeton: str, identifiant: str) -> dict:
    publications, videos = lire_publications(jeton, identifiant)
    fiche, complete = photos_de_la_fiche(db, client)
    with ThreadPoolExecutor(max_workers=8) as groupe:
        images_fiche = list(groupe.map(lambda p: telecharger(p["miniature"]), fiche))
        images_insta = list(groupe.map(lambda p: telecharger(p["url"]), publications))
    connues = [(p, image, empreintes(image)) for p, image in zip(fiche, images_fiche) if image is not None]
    resultat, illisibles = [], 0
    for publication, image in zip(publications, images_insta):
        if image is None:
            illisibles += 1
            continue
        siennes = empreintes(image)
        proche = min(((ecart(siennes, e), p, i) for p, i, e in connues), key=lambda t: t[0], default=None)
        etat, semblable = "absente", ""
        if proche and proche[0] <= SEUIL_MEME:
            etat = proche[1]["etat"]
        elif proche and proche[0] <= SEUIL_RESSEMBLE:
            etat, semblable = "ressemble", _vignette(proche[2])
        resultat.append({**publication, "miniature": _vignette(image), "etat": etat, "semblable": semblable, "petite": min(image.size) < 400})
    avertissements = []
    manquees = len(fiche) - len(connues)
    if manquees:
        avertissements.append(f"{manquees} photo(s) de la fiche n'ont pas pu être comparées.")
    if not complete:
        avertissements.append("La fiche a plus de photos que ce qui a été comparé (les 1 000 premières).")
    if illisibles:
        avertissements.append(f"{illisibles} photo(s) Instagram illisibles.")
    return {"photos": resultat, "videos": videos, "sur_la_fiche": len(connues), "avertissement": " ".join(avertissements)}


def adresse_instagram_valide(url: str) -> bool:
    """Seules les images servies par Instagram sont reprises (l'adresse revient du navigateur)."""
    analyse = urlparse(str(url or ""))
    return analyse.scheme == "https" and (analyse.hostname or "").endswith(HOTES_INSTAGRAM)


def lien_pour_client(request: Request, client) -> str:
    """Lien public (valable 14 jours) que le client ouvre pour connecter lui-meme son Instagram."""
    cle = os.getenv("SECRET_KEY") or ""
    if not cle:
        return ""
    protocole = request.headers.get("x-forwarded-proto") or request.url.scheme
    hote = request.headers.get("host") or request.url.netloc
    return f"{protocole}://{hote}/connexion-instagram/{instagram_oauth.fabriquer_jeton_client(client.id, cle)}"


def creer_routeur(templates, utilisateur_connecte, rediriger_si_non_connecte, jpeg_normalise, proposer_legendes) -> APIRouter:
    routeur = APIRouter(prefix="/clients/{client_id:int}/photos-instagram")

    def refus(texte: str, code: int = 400):
        return JSONResponse({"erreur": texte}, status_code=code)

    def client_ou_erreur(request, db, client_id):
        if not utilisateur_connecte(request):
            return None, refus("Session expirée : recharge la page.", 401)
        client = db.get(models.Client, client_id)
        if not client:
            return None, refus("Client introuvable.", 404)
        if not (client.account_id and client.location_id and client.compte_google_id):
            return None, refus("Ce client n'a pas de fiche Google reliée.")
        return client, None

    @routeur.get("", response_class=HTMLResponse)
    def page(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        client = db.get(models.Client, client_id)
        if not client:
            return HTMLResponse("Client introuvable.", status_code=404)
        return templates.TemplateResponse(request, "photos_instagram.html", {
            "client": client, "compte": compte_du_client(client), "fiche": bool(client.account_id and client.location_id and client.compte_google_id),
            "lien_client": lien_pour_client(request, client) if not compte_du_client(client) else "",
            "connectes": sorted(comptes_connectes(db)), "max_legende": claude_generation.MAX_LEGENDE_PHOTO,
            "categories": [(c, google_business.LIBELLES_CATEGORIE_PHOTO.get(c, c)) for c in google_business.CATEGORIES_PHOTO]})

    @routeur.post("/comparer")
    def comparaison(client_id: int, request: Request, corps: dict = Body(default={}), db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        nom = nom_de_compte(str(corps.get("adresse") or "")) or compte_du_client(client)
        if not nom:
            return refus("Écris l'adresse du compte, par exemple https://www.instagram.com/exemple/")
        if nom == compte_du_client(client):
            jeton, identifiant = client.token_instagram, client.instagram_id_meta
        else:
            compte = comptes_connectes(db).get(nom)
            if not compte:
                return refus(f"Le compte @{nom} n'est pas connecté à la plateforme. Instagram ne permet pas de lire un compte avec sa seule adresse : "
                             "connecte-le d'abord (Comptes Instagram, avec les identifiants du client ; compte professionnel ou créateur), puis relance.")
            jeton, identifiant = compte.access_token, compte.identifiant_instagram
        try:
            return {"compte": nom, **comparer(db, client, jeton, identifiant)}
        except ErreurInstagram as e:
            return refus(str(e), 502)

    @routeur.post("/descriptions")
    def descriptions(client_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        urls = [u for u in (corps.get("urls") or []) if adresse_instagram_valide(u)][:MAX_PAR_DESCRIPTION]
        lues, vignettes = [], []
        for url in urls:
            image = telecharger(url)
            if image is not None:
                image.thumbnail((768, 768))
                tampon = io.BytesIO()
                image.save(tampon, "JPEG", quality=82)
                lues.append(url)
                vignettes.append(base64.b64encode(tampon.getvalue()).decode())
        if not lues:
            return refus("Photo illisible : relance la comparaison.")
        deja = [str(t)[:claude_generation.MAX_LEGENDE_PHOTO] for t in (corps.get("deja") or [])[:30]]
        try:
            legendes = proposer_legendes(db, client, vignettes, deja)
        except Exception as e:
            return refus(f"Impossible de proposer les descriptions : {e}", 502)
        resultat = {url: legende for url, legende in zip(lues, legendes) if legende}
        return {"legendes": resultat, "a_verifier": [u for u, t in resultat.items() if stories._MOTS_A_RISQUE.search(t)]}

    @routeur.post("/ajouter")
    def ajouter(client_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        """Copie les photos choisies dans « En preparation » sur la fiche du client (rien n'est envoye a Google ici)."""
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        choisies = [p for p in (corps.get("photos") or []) if isinstance(p, dict)][:MAX_PAR_ENVOI]
        if not choisies:
            return refus("Aucune photo choisie.")
        categorie = corps.get("categorie") if corps.get("categorie") in google_business.CATEGORIES_PHOTO else "ADDITIONAL"
        ids, urls, echecs = [], [], 0
        for choisie in choisies:
            url = str(choisie.get("url") or "")
            try:
                if not adresse_instagram_valide(url):
                    raise ValueError("adresse refusee")
                reponse = requests.get(url, timeout=30)
                if reponse.status_code != 200 or len(reponse.content) > TAILLE_MAX:
                    raise ValueError("photo illisible")
                hebergee = ovh_upload.envoyer_octets(jpeg_normalise(reponse.content), f"fiche_{client.id}_insta_{uuid.uuid4().hex[:12]}.jpg")
            except Exception as e:
                journal.info("Photo Instagram non reprise : %s", e)
                echecs += 1
                continue
            photo = models.PhotoFiche(client_id=client.id, url_image=hebergee, categorie=categorie, statut="BROUILLON",
                                      legende=" ".join(str(choisie.get("legende") or "").split())[:claude_generation.MAX_LEGENDE_PHOTO])
            db.add(photo)
            db.commit()
            ids.append(photo.id)
            urls.append(url)
        if not ids:
            return refus("Aucune photo n'a pu être reprise : relance la comparaison puis réessaie.", 502)
        return {"ok": True, "ids": ids, "urls": urls, "echecs": echecs}

    return routeur
