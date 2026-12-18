"""
Hébergement de secours des images et vidéos envoyées à Instagram (incident du 18/12/2026 : trois publications en échec, « Media download has failed »,
alors que les fichiers hébergés chez OVH répondaient bien).

Instagram télécharge lui-même le média depuis son adresse publique, normalement chez OVH (`ovh_upload`). Quand il n'y arrive pas après les essais habituels,
la plateforme récupère le fichier chez OVH (le serveur, lui, y arrive), le garde ici sous un nom secret et redonne à Instagram une adresse de Fiche Locale
(`/media-secours/<nom>`). Les copies sont effacées au bout de 24 h. Seules les adresses d'OVH (`OVH_URL_PUBLIQUE_BASE`) sont copiées.
"""

import os
import re
import secrets
import tempfile
import time

import requests

DOSSIER = os.getenv("MEDIA_SECOURS_DOSSIER") or os.path.join(tempfile.gettempdir(), "fiche_locale_media_secours")
DUREE_GARDE_SECONDES = 24 * 3600
TAILLE_MAX_IMAGE = 15 * 1024 * 1024
TAILLE_MAX_VIDEO = 150 * 1024 * 1024
EXTENSIONS = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp", "mp4": "video/mp4"}
MOTIF_NOM = re.compile(r"^[0-9a-f]{24}\.(jpg|jpeg|png|webp|mp4)$")
CLES_MEDIA = ("image_url", "video_url")


def _base_ovh() -> str:
    return (os.getenv("OVH_URL_PUBLIQUE_BASE") or "").rstrip("/")


def _url_plateforme() -> str:
    return (os.getenv("URL_PLATEFORME") or "https://web-production-bf59a.up.railway.app").rstrip("/")


def purger() -> None:
    """Efface les copies de plus de 24 h."""
    if not os.path.isdir(DOSSIER):
        return
    limite = time.time() - DUREE_GARDE_SECONDES
    for nom in os.listdir(DOSSIER):
        chemin = os.path.join(DOSSIER, nom)
        try:
            if os.path.isfile(chemin) and os.path.getmtime(chemin) < limite:
                os.remove(chemin)
        except OSError:
            pass


def copier(url: str):
    """Copie le média d'une adresse OVH et renvoie l'adresse de secours ; None si ce n'est pas possible (autre hébergeur, fichier absent, trop gros)."""
    base = _base_ovh()
    if not base or not str(url or "").startswith(base + "/"):
        return None
    extension = str(url).split("?")[0].rsplit(".", 1)[-1].lower()
    if extension not in EXTENSIONS:
        return None
    maximum = TAILLE_MAX_VIDEO if extension == "mp4" else TAILLE_MAX_IMAGE
    os.makedirs(DOSSIER, exist_ok=True)
    purger()
    nom = f"{secrets.token_hex(12)}.{extension}"
    chemin = os.path.join(DOSSIER, nom)
    try:
        with requests.get(url, timeout=40, stream=True) as reponse:
            if reponse.status_code != 200 or not str(reponse.headers.get("Content-Type", "")).lower().startswith(("image/", "video/")):
                return None
            taille = 0
            with open(chemin, "wb") as fichier:
                for morceau in reponse.iter_content(1024 * 256):
                    taille += len(morceau)
                    if taille > maximum:
                        raise ValueError("fichier trop gros")
                    fichier.write(morceau)
        if taille == 0:
            raise ValueError("fichier vide")
    except Exception:
        try:
            os.remove(chemin)
        except OSError:
            pass
        return None
    return f"{_url_plateforme()}/media-secours/{nom}"


def chemin(nom: str):
    """Chemin d'une copie à servir (nom au format secret attendu), sinon None."""
    if not MOTIF_NOM.match(nom or ""):
        return None
    complet = os.path.join(DOSSIER, nom)
    return complet if os.path.isfile(complet) else None


def type_mime(nom: str) -> str:
    return EXTENSIONS.get(nom.rsplit(".", 1)[-1].lower(), "application/octet-stream")


def donnees_de_secours(donnees: dict):
    """Les mêmes données de conteneur Instagram avec le média remplacé par sa copie de secours ; None si rien n'a pu être copié."""
    for cle in CLES_MEDIA:
        if donnees.get(cle):
            copie = copier(donnees[cle])
            return {**donnees, cle: copie} if copie else None
    return None
