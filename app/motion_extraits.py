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
DUREE_MIN_EXTRAIT, DUREE_MAX_EXTRAIT = 0.5, 300.0       # jusqu'a 5 minutes (enregistrement d'ecran d'un tutoriel)
VITESSES = (1.0, 1.5, 2.0, 3.0, 4.0)                    # passages acceleres d'un tutoriel
CADRAGES = ("remplir", "entier")                         # plein cadre recadre, ou video entiere sur un fond floute (ecran d'ordinateur)
TYPES_ANNOTATIONS = ("cadre", "fleche", "numero", "clic", "zoom", "texte")
VOIX = {}                                                # voix enregistrees par l'utilisateur : identifiant -> {"chemin", "duree", "instant"}
CONSERVATION = 6 * 3600
EXTENSIONS = (".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv", ".3gp")
HOTES_FICHE = (".googleusercontent.com", ".ggpht.com")
VIDEOS = {}                                     # identifiant -> {"chemin", "duree", "audio", "largeur", "hauteur", "instant", "nom"}
_VERROU = threading.Lock()


class ErreurExtrait(Exception):
    pass


def purger() -> None:
    """Supprime les videos et les voix importees depuis plus de CONSERVATION secondes."""
    limite = time.time() - CONSERVATION
    with _VERROU:
        for registre in (VIDEOS, VOIX):
            for identifiant in [i for i, v in registre.items() if v["instant"] < limite]:
                info = registre.pop(identifiant)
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


def _nombre(valeur, defaut: float, mini: float, maxi: float) -> float:
    try:
        return max(mini, min(maxi, float(valeur)))
    except (TypeError, ValueError):
        return defaut


def nettoyer_annotations(brutes, debut: float, fin: float) -> list:
    """
    Annotations posees sur l'extrait dans la page : {"type", "x", "y", "l", "h" (fractions de l'image source, 0 a 1), "t" (seconde de la video source ou
    elle apparait), "duree" (secondes a l'ecran), "texte"}. Les annotations hors du morceau ou mal formees sont ignorees ; 20 au plus.
    """
    propres = []
    for brute in (brutes or [])[:20]:
        if not isinstance(brute, dict) or brute.get("type") not in TYPES_ANNOTATIONS:
            continue
        t = _nombre(brute.get("t"), -1.0, -1.0, 10 ** 6)
        if not debut - 0.05 <= t <= fin:
            continue
        annotation = {"type": brute["type"], "x": _nombre(brute.get("x"), 0.5, 0.0, 1.0), "y": _nombre(brute.get("y"), 0.5, 0.0, 1.0),
                      "t": round(t, 2), "duree": round(_nombre(brute.get("duree"), 2.5, 0.5, 30.0), 2), "texte": " ".join(str(brute.get("texte") or "").split())[:60]}
        if brute["type"] in ("cadre", "zoom"):
            annotation["l"] = _nombre(brute.get("l"), 0.3, 0.02, 1.0 - annotation["x"]) if annotation["x"] < 0.98 else 0.02
            annotation["h"] = _nombre(brute.get("h"), 0.2, 0.02, 1.0 - annotation["y"]) if annotation["y"] < 0.98 else 0.02
        propres.append(annotation)
    return sorted(propres, key=lambda a: a["t"])


def extrait(identifiant: str, debut, fin, son: bool = False, vitesse=1.0, cadrage: str = "remplir", annotations=None) -> dict:
    """
    Morceau choisi d'une video importee : {"chemin", "debut", "fin", "son", "vitesse", "cadrage", "largeur", "hauteur", "annotations"} (bornes ramenees dans la
    video, 5 minutes au plus), ou None. Un passage accelere (vitesse 2 : deux fois plus vite) est joue sans son.
    """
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
    vitesse = min(VITESSES, key=lambda v: abs(v - _nombre(vitesse, 1.0, 1.0, 4.0)))
    return {"chemin": fichier, "debut": round(debut, 2), "fin": round(fin, 2), "son": bool(son) and info["audio"] and vitesse == 1.0, "vitesse": vitesse,
            "cadrage": cadrage if cadrage in CADRAGES else "remplir", "largeur": info["largeur"], "hauteur": info["hauteur"],
            "annotations": nettoyer_annotations(annotations, debut, fin)}


def duree_a_l_ecran(morceau: dict) -> float:
    """Duree du morceau dans la video finale (un passage accelere dure moins longtemps)."""
    return (morceau["fin"] - morceau["debut"]) / morceau.get("vitesse", 1.0)


def geometrie(morceau: dict, largeur: int, hauteur: int) -> tuple:
    """(echelle, decalage x, decalage y) : ou se trouve l'image source dans l'image finale (pour placer les annotations au bon endroit)."""
    l_src, h_src = morceau.get("largeur") or largeur, morceau.get("hauteur") or hauteur
    echelle = (max if morceau.get("cadrage", "remplir") == "remplir" else min)(largeur / l_src, hauteur / h_src)
    return echelle, (largeur - l_src * echelle) / 2, (hauteur - h_src * echelle) / 2


def filtre_video(morceau: dict, largeur: int, hauteur: int, fps: int) -> str:
    """Filtre ffmpeg : vitesse, cadence de la video finale, puis plein cadre recadre ou video entiere sur fond floute."""
    vitesse = morceau.get("vitesse", 1.0)
    debut = f"setpts=PTS/{vitesse}," if vitesse != 1.0 else ""
    if morceau.get("cadrage") == "entier":
        return (f"{debut}fps={fps},split=2[a][b];[a]scale={largeur}:{hauteur}:force_original_aspect_ratio=increase,crop={largeur}:{hauteur},boxblur=28:2,"
                f"eq=brightness=-0.08[fond];[b]scale={largeur}:{hauteur}:force_original_aspect_ratio=decrease[av];[fond][av]overlay=(W-w)/2:(H-h)/2,setsar=1")
    return f"{debut}fps={fps},scale={largeur}:{hauteur}:force_original_aspect_ratio=increase,crop={largeur}:{hauteur},setsar=1"


class Lecteur:
    """
    Lit les images d'un morceau a la taille de la video finale, en flux (ffmpeg -> images brutes), sans rien ecrire sur le disque : un enregistrement
    d'ecran de plusieurs minutes ne remplit pas le serveur. On avance image par image ; un retour en arriere ou un grand saut relance la lecture.
    """

    def __init__(self, morceau: dict, largeur: int, hauteur: int, fps: int):
        self.morceau, self.largeur, self.hauteur, self.fps = morceau, largeur, hauteur, fps
        self.processus, self.indice, self.image = None, -1, None
        self.total = max(1, int(duree_a_l_ecran(morceau) * fps))

    def _ouvrir(self, k: int) -> None:
        self.fermer()
        depart = self.morceau["debut"] + k * self.morceau.get("vitesse", 1.0) / self.fps
        commande = [FFMPEG, "-v", "error", "-ss", f"{depart:.3f}", "-t", f"{max(0.05, self.morceau['fin'] - depart):.3f}", "-i", self.morceau["chemin"],
                    "-filter_complex", filtre_video(self.morceau, self.largeur, self.hauteur, self.fps), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        self.processus = subprocess.Popen(commande, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        self.indice = k - 1

    def image_numero(self, k: int):
        """Image k du morceau (la derniere reste affichee au-dela de la fin), ou None si la video ne se lit pas."""
        from PIL import Image
        k = max(0, min(k, self.total - 1))
        if self.image is not None and k == self.indice:
            return self.image
        if self.processus is None or k < self.indice or k > self.indice + 2 * self.fps:
            self._ouvrir(k)
        taille = self.largeur * self.hauteur * 3
        while self.indice < k:
            donnees = self.processus.stdout.read(taille) if self.processus else b""
            if len(donnees) < taille:
                self.total = max(1, self.indice + 1)            # fin du flux : la derniere image lue reste a l'ecran
                break
            self.image = Image.frombytes("RGB", (self.largeur, self.hauteur), donnees)
            self.indice += 1
        return self.image

    def fermer(self) -> None:
        if self.processus:
            try:
                self.processus.stdout.close()
                self.processus.kill()
                self.processus.wait(timeout=5)
            except Exception:
                pass
        self.processus = None


# --------------------------------------------------------------------------- voix enregistree par l'utilisateur

URL_TRANSCRIPTION = "https://api.openai.com/v1/audio/transcriptions"


def transcrire(chemin_mp3: str) -> str:
    """Texte dit dans l'enregistrement (pour les sous-titres), via OpenAI ; '' sans cle ou en cas d'echec (jamais bloquant)."""
    cle = os.getenv("OPENAI_API_KEY")
    if not cle:
        return ""
    try:
        with open(chemin_mp3, "rb") as fichier:
            reponse = requests.post(URL_TRANSCRIPTION, headers={"Authorization": f"Bearer {cle}"}, files={"file": ("voix.mp3", fichier, "audio/mpeg")},
                                    data={"model": "gpt-4o-mini-transcribe", "language": "fr"}, timeout=120)
        return " ".join(str(reponse.json().get("text") or "").split())[:480] if reponse.status_code == 200 else ""
    except (requests.RequestException, OSError, ValueError):
        return ""


def enregistrer_voix(chemin_source: str, transcription: bool = True) -> dict:
    """
    Voix enregistree (micro de la page ou fichier audio) pour une scene : convertie en MP3 au volume normalise. Renvoie {"id", "duree", "texte"} ;
    ErreurExtrait si ce n'est pas un son lisible ou s'il depasse 2 minutes.
    """
    purger()
    infos = sonde_ffmpeg(chemin_source)
    if not infos["audio"] or not infos["duree"]:
        raise ErreurExtrait("Ce fichier ne contient pas de son lisible.")
    if infos["duree"] > 120:
        raise ErreurExtrait("Enregistrement trop long (2 minutes au plus par scène).")
    os.makedirs(DOSSIER, exist_ok=True)
    identifiant = uuid.uuid4().hex[:16]
    chemin_mp3 = os.path.join(DOSSIER, f"voix_{identifiant}.mp3")
    resultat = subprocess.run([FFMPEG, "-v", "error", "-y", "-i", chemin_source, "-vn", "-ac", "1", "-ar", "44100", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
                               "-c:a", "libmp3lame", "-b:a", "128k", chemin_mp3], capture_output=True, timeout=180)
    if resultat.returncode != 0 or not os.path.exists(chemin_mp3):
        raise ErreurExtrait("Conversion de l'enregistrement impossible.")
    duree = round(sonde_ffmpeg(chemin_mp3)["duree"] or infos["duree"], 2)
    with _VERROU:
        VOIX[identifiant] = {"chemin": chemin_mp3, "duree": duree, "instant": time.time()}
    return {"id": identifiant, "duree": duree, "texte": transcrire(chemin_mp3) if transcription else ""}


def voix(identifiant: str) -> tuple:
    """(fichier MP3, duree) d'une voix enregistree, ou None si elle n'existe plus."""
    with _VERROU:
        info = VOIX.get(str(identifiant or ""))
        if not info or not os.path.exists(info["chemin"]):
            return None
        info["instant"] = time.time()
        return info["chemin"], info["duree"]


def decouper_images(morceau: dict, largeur: int, hauteur: int, dossier: str, fps: int, prefixe: str) -> list:      # (outil de diagnostic : le rendu lit en flux, voir Lecteur)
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
