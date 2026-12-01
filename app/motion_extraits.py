"""
Extraits video des videos de motion design : une video importee depuis l'ordinateur ou recuperee sur la fiche Google du client, dont on garde un
morceau (debut et fin choisis dans la page), joue en plein cadre dans une scene « video » (voir motion_video.scene_video), avec ou sans son.

Les fichiers restent sur le disque du serveur quelques heures (le temps de relire et generer la video), puis sont supprimes. Pour le rendu, le morceau
choisi est decoupe en images a la taille de la video finale (une seule fois par rendu), que le dessin lit ensuite image par image.
"""

import base64
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from urllib.parse import urlparse

import requests

from .montage_video import FFMPEG, sonde_ffmpeg

DOSSIER = os.path.join(tempfile.gettempdir(), "fiche_locale_motion_extraits")
TAILLE_MAX = 400 * 1024 * 1024                 # 400 Mo par fichier
DUREE_MAX_SOURCE = 15 * 60                      # une source de 15 minutes au plus (on n'en garde que quelques secondes)
DUREE_MIN_EXTRAIT, DUREE_MAX_EXTRAIT = 0.5, 15.0
CONSERVATION = 6 * 3600
EXTENSIONS = (".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv", ".3gp")
HOTES_FICHE = (".googleusercontent.com", ".ggpht.com")
VIDEOS = {}                                     # identifiant -> {"chemin", "duree", "audio", "largeur", "hauteur", "instant", "nom"}
_VERROU = threading.Lock()


class ErreurExtrait(Exception):
    pass


def purger() -> None:
    """Supprime les videos importees depuis plus de CONSERVATION secondes."""
    limite = time.time() - CONSERVATION
    with _VERROU:
        for identifiant in [i for i, v in VIDEOS.items() if v["instant"] < limite]:
            info = VIDEOS.pop(identifiant)
            try:
                os.remove(info["chemin"])
            except OSError:
                pass


def vignette(chemin: str, instant: float, taille: int = 360) -> str:
    """Image de la video a l'instant donne, en data URL JPEG (pour la page), ou '' si impossible."""
    try:
        sortie = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{max(0.0, instant):.2f}", "-i", chemin, "-frames:v", "1", "-vf", f"scale={taille}:-2",
                                 "-f", "image2", "-c:v", "mjpeg", "-q:v", "5", "pipe:1"], capture_output=True, timeout=60)
        return "data:image/jpeg;base64," + base64.b64encode(sortie.stdout).decode() if sortie.returncode == 0 and sortie.stdout else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def enregistrer(chemin_source: str, nom: str = "") -> dict:
    """
    Garde une video (deja ecrite sur le disque) pour les scenes « video » : verifie que c'est bien une video lisible, de duree raisonnable.
    Renvoie {"id", "duree", "audio", "largeur", "hauteur", "vignette"} ; ErreurExtrait si le fichier n'est pas utilisable.
    """
    purger()
    infos = sonde_ffmpeg(chemin_source)
    if not infos["largeur"] or not infos["duree"]:
        raise ErreurExtrait("Ce fichier n'est pas une vidéo lisible.")
    if infos["duree"] > DUREE_MAX_SOURCE:
        raise ErreurExtrait("Vidéo trop longue (15 minutes au plus) : coupez-la d'abord.")
    os.makedirs(DOSSIER, exist_ok=True)
    identifiant = uuid.uuid4().hex[:16]
    extension = os.path.splitext(nom or chemin_source)[1].lower()
    chemin = os.path.join(DOSSIER, identifiant + (extension if extension in EXTENSIONS else ".mp4"))
    shutil.move(chemin_source, chemin)
    with _VERROU:
        VIDEOS[identifiant] = {"chemin": chemin, "duree": round(infos["duree"], 2), "audio": bool(infos["audio"]), "largeur": infos["largeur"],
                               "hauteur": infos["hauteur"], "instant": time.time(), "nom": os.path.basename(nom or "")[:80]}
    return {"id": identifiant, "duree": round(infos["duree"], 2), "audio": bool(infos["audio"]), "largeur": infos["largeur"], "hauteur": infos["hauteur"],
            "vignette": vignette(chemin, min(1.0, infos["duree"] / 2))}


def adresse_fiche(url: str) -> str:
    """Adresse du fichier video d'origine d'une video de fiche Google (« =dv »), ou ErreurExtrait si l'adresse n'est pas celle de Google."""
    analyse = urlparse(url or "")
    hote = (analyse.hostname or "").lower()
    if analyse.scheme != "https" or not any(hote.endswith(suffixe) for suffixe in HOTES_FICHE):
        raise ErreurExtrait("Adresse de vidéo non autorisée.")
    return re.sub(r"=[a-z0-9-]*$", "", url, flags=re.I) + "=dv"


def importer_fiche(url: str) -> dict:
    """Telecharge une video de la fiche Google du client (fichier d'origine) puis la garde comme une video importee."""
    adresse = adresse_fiche(url)
    temporaire = tempfile.NamedTemporaryFile(prefix="extrait_", suffix=".mp4", delete=False)
    try:
        with temporaire:
            reponse = requests.get(adresse, stream=True, timeout=60)
            if reponse.status_code != 200:
                raise ErreurExtrait(f"Vidéo de la fiche indisponible (code {reponse.status_code}).")
            total = 0
            for morceau in reponse.iter_content(1024 * 1024):
                total += len(morceau)
                if total > TAILLE_MAX:
                    raise ErreurExtrait("Vidéo de la fiche trop lourde.")
                temporaire.write(morceau)
        return enregistrer(temporaire.name, "fiche.mp4")
    except requests.RequestException as erreur:
        raise ErreurExtrait("Vidéo de la fiche indisponible pour le moment.") from erreur
    finally:
        if os.path.exists(temporaire.name):
            try:
                os.remove(temporaire.name)
            except OSError:
                pass


def chemin(identifiant: str) -> str:
    """Fichier d'une video importee (et prolonge sa conservation), ou '' si elle n'existe plus."""
    with _VERROU:
        info = VIDEOS.get(str(identifiant or ""))
        if not info or not os.path.exists(info["chemin"]):
            return ""
        info["instant"] = time.time()
        return info["chemin"]


def extrait(identifiant: str, debut, fin, son: bool = False) -> dict:
    """Morceau choisi d'une video importee : {"chemin", "debut", "fin", "son"} (bornes ramenees dans la video, 15 s au plus), ou None."""
    fichier = chemin(identifiant)
    if not fichier:
        return None
    info = VIDEOS[str(identifiant)]
    try:
        debut, fin = float(debut or 0), float(fin if fin not in (None, "") else info["duree"])
    except (TypeError, ValueError):
        debut, fin = 0.0, info["duree"]
    debut = max(0.0, min(debut, max(0.0, info["duree"] - DUREE_MIN_EXTRAIT)))
    fin = max(debut + DUREE_MIN_EXTRAIT, min(fin, info["duree"], debut + DUREE_MAX_EXTRAIT))
    return {"chemin": fichier, "debut": round(debut, 2), "fin": round(fin, 2), "son": bool(son) and info["audio"]}


def decouper_images(morceau: dict, largeur: int, hauteur: int, dossier: str, fps: int, prefixe: str) -> list:
    """
    Images du morceau a la taille de la video finale (recadrage « plein cadre », sans bandes noires), une par image de la video finale.
    Renvoie la liste des fichiers JPEG, vide si ffmpeg n'a pas pu lire la video.
    """
    modele = os.path.join(dossier, prefixe + "_%05d.jpg")
    filtre = f"fps={fps},scale={largeur}:{hauteur}:force_original_aspect_ratio=increase,crop={largeur}:{hauteur},setsar=1"
    try:
        subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", f"{morceau['debut']:.3f}", "-t", f"{morceau['fin'] - morceau['debut']:.3f}", "-i", morceau["chemin"],
                        "-vf", filtre, "-q:v", "3", modele], capture_output=True, timeout=600)
    except (OSError, subprocess.SubprocessError):
        return []
    return sorted(os.path.join(dossier, f) for f in os.listdir(dossier) if f.startswith(prefixe + "_") and f.endswith(".jpg"))
