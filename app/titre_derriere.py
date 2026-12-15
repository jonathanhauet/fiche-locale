"""
Titre d'accroche « derrière la personne » (demande de Jonathan, 14/12/2026) : le gros titre s'écrit au milieu de l'image et passe DERRIÈRE le haut du corps,
comme dans les vidéos de créateurs. La personne est détourée image par image par MODNet (modèle de détourage de portraits, licence Apache 2.0,
`app/modeles/modnet.onnx`, 25,9 Mo, pris sur huggingface.co/Xenova/modnet), exécuté sur le serveur avec onnxruntime : aucune image ne part chez un tiers.

Ce traitement vient APRÈS le rendu normal : on lit les premières secondes de la vidéo rendue (zoom, cadrage et sous-titres compris), on calcule le masque de
la personne, puis FFmpeg pose le titre sur la vidéo et remet par-dessus la personne découpée. Si quoi que ce soit échoue (modèle absent, personne non
repérée, vidéo trop courte), l'appelant garde le titre d'accroche classique : voir montage_parole._rendre_sortie.
"""

import hashlib
import math
import os
import shutil
import subprocess
import textwrap
import threading
import uuid

from PIL import Image, ImageDraw, ImageFilter, ImageFont

DOSSIER_APP = os.path.dirname(os.path.abspath(__file__))
MODELE = os.path.join(DOSSIER_APP, "modeles", "modnet.onnx")
EMPREINTE_MODELE = "07c308cf0fc7e6e8b2065a12ed7fc07e1de8febb7dc7839d7b7f15dd66584df9"
POLICE = os.path.join(DOSSIER_APP, "static", "polices", "BebasNeue-Regular.ttf")
FPS = 25
DEBUT = 0.2                     # le titre arrive comme l'accroche classique (0,2 s a 3,6 s)
FIN = 3.6
DUREE_MINI = 1.0
TAILLE_TRAITEMENT = {True: (288, 512), False: (512, 288)}        # (largeur, hauteur) du detourage selon vertical ; multiples de 32 (MODNet)
PART_PERSONNE_MINI = 0.03       # sous 3 % de l'image, aucune personne n'est reperee
_verrou = threading.Lock()
_verifie = {}


class ErreurTitreDerriere(RuntimeError):
    pass


def indisponible() -> str:
    """"" si l'effet est possible sur ce serveur, sinon la raison."""
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
    except ImportError:
        return "onnxruntime ou numpy n'est pas installé."
    if not os.path.exists(MODELE):
        return "Le modèle de détourage est absent."
    with _verrou:
        if MODELE not in _verifie:
            with open(MODELE, "rb") as fichier:
                _verifie[MODELE] = hashlib.sha256(fichier.read()).hexdigest() == EMPREINTE_MODELE
    return "" if _verifie[MODELE] else "Le modèle de détourage est altéré (empreinte différente)."


def _session():
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2            # le serveur sert aussi le site : on ne l'accapare pas
    return ort.InferenceSession(MODELE, sess_options=options, providers=["CPUExecutionProvider"])


def masque(session, rgb) -> "numpy.ndarray":
    """Masque (0 a 1) de la personne pour une image RGB uint8 de hauteur x largeur multiples de 32."""
    import numpy as np
    entree = (rgb.astype("float32") - 127.5) / 127.5
    sortie = session.run(None, {session.get_inputs()[0].name: entree.transpose(2, 0, 1)[None]})[0]
    return np.clip(sortie[0, 0], 0.0, 1.0)


# --------------------------------------------------------------------------- le titre

def _police(taille: int):
    return ImageFont.truetype(POLICE, taille)


def _mise_en_page(texte: str, largeur: int, hauteur: int) -> tuple:
    """(lignes, taille) : le plus gros corps qui tient en 1 a 3 lignes sur 92 % de la largeur et un tiers de la hauteur."""
    texte = " ".join(str(texte or "").upper().split())
    meilleur = (None, 0)
    for nb in (1, 2, 3):
        lignes = []
        for largeur_ligne in range(max(4, math.ceil(len(texte) / nb)), len(texte) + 1):          # le plus etroit qui tient en nb lignes : aucun mot n'est perdu
            lignes = textwrap.wrap(texte, width=largeur_ligne, break_long_words=False)
            if len(lignes) <= nb:
                break
        if not lignes or len(lignes) > nb:
            continue
        taille = min(360, int(hauteur * 0.30))
        while taille > 40:
            police = _police(taille)
            if max(police.getlength(l) for l in lignes) <= largeur * 0.92 and len(lignes) * taille * 0.98 <= hauteur * 0.30:
                break
            taille -= 6
        if taille > meilleur[1]:
            meilleur = (lignes, taille)
    return meilleur


def titre_png(texte: str, largeur: int, hauteur: int, accent: tuple, chemin: str, bas: float = 0.40) -> None:
    """
    Le titre en grandes capitales, blanc avec contour sombre (lisible sur n'importe quel fond), la derniere ligne à la couleur d'accent. `bas` : place du bas
    du bloc, en part de la hauteur : un peu sous le haut de la tete, pour que le visage ne cache que le bas des lettres (le titre reste lisible).
    """
    lignes, taille = _mise_en_page(texte, largeur, hauteur)
    if not lignes:
        raise ErreurTitreDerriere("Titre vide.")
    police = _police(taille)
    pas = int(taille * 0.98)
    toile = Image.new("RGBA", (largeur, hauteur), (0, 0, 0, 0))
    d = ImageDraw.Draw(toile)
    haut = max(int(hauteur * 0.04), int(hauteur * bas - len(lignes) * pas))
    contour = max(4, taille // 28)
    for rang, ligne in enumerate(lignes):
        couleur = tuple(accent[:3]) + (255,) if rang == len(lignes) - 1 and len(lignes) > 1 else (255, 255, 255, 255)
        d.text((largeur / 2, haut + rang * pas), ligne, font=police, anchor="mt", fill=couleur, stroke_width=contour, stroke_fill=(18, 18, 22, 255))
    ombre = toile.filter(ImageFilter.GaussianBlur(contour * 1.6)).split()[3].point(lambda v: int(v * 0.45))
    fond = Image.new("RGBA", (largeur, hauteur), (0, 0, 0, 0))
    fond.putalpha(ombre)
    fond.alpha_composite(toile)
    fond.save(chemin)


# --------------------------------------------------------------------------- le detourage

def _images(chemin: str, debut: float, duree: float, largeur: int, hauteur: int, ffmpeg: str):
    """Les images de la vidéo (FPS) entre debut et debut + duree, reduites a largeur x hauteur : tableaux numpy RGB."""
    import numpy as np
    octets = largeur * hauteur * 3
    processus = subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{debut:.3f}", "-t", f"{duree:.3f}", "-i", chemin,
                                  "-vf", f"fps={FPS},scale={largeur}:{hauteur}", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        while True:
            bloc = processus.stdout.read(octets)
            if len(bloc) < octets:
                break
            yield np.frombuffer(bloc, dtype="uint8").reshape(hauteur, largeur, 3)
    finally:
        processus.stdout.close()
        processus.wait(timeout=60)


def _masques(chemin: str, debut: float, duree: float, vertical: bool, ffmpeg: str) -> list:
    """Un masque par image ; calcule une image sur deux (la personne bouge peu en 40 ms) et lisse d'une image a l'autre contre le scintillement."""
    import numpy as np
    largeur, hauteur = TAILLE_TRAITEMENT[vertical]
    session = _session()
    try:
        calcules = []
        for rang, image in enumerate(_images(chemin, debut, duree, largeur, hauteur, ffmpeg)):
            calcules.append(masque(session, image) if rang % 2 == 0 else None)
    finally:
        del session
    if not calcules:
        raise ErreurTitreDerriere("Aucune image lue dans la vidéo.")
    pleins = []
    for rang, m in enumerate(calcules):
        if m is None:           # image impaire : moyenne des deux voisines calculees
            avant, apres = calcules[rang - 1], calcules[rang + 1] if rang + 1 < len(calcules) else None
            m = avant if apres is None else (avant + apres) / 2
        pleins.append(m)
    lisses, precedent = [], None
    for m in pleins:
        precedent = m if precedent is None else 0.65 * m + 0.35 * precedent
        lisses.append(precedent)
    return lisses


def _vers_image(m, largeur: int, hauteur: int) -> Image.Image:
    """Masque reduit -> image grise a la taille de la video : agrandi, adouci sur 1 pixel et resserre (le bord de MODNet est flou)."""
    import numpy as np
    image = Image.fromarray((m * 255).astype("uint8"), "L").resize((largeur, hauteur), Image.BICUBIC).filter(ImageFilter.GaussianBlur(1.2))
    serre = np.clip((np.asarray(image, dtype="float32") / 255 - 0.28) / 0.44, 0.0, 1.0)
    serre = serre * serre * (3 - 2 * serre)
    return Image.fromarray((serre * 255).astype("uint8"), "L")


def haut_de_tete(masques: list) -> float:
    """Place (0 = haut de l'image, 1 = bas) du haut de la personne : première ligne où le masque moyen couvre plus de 6 % de la largeur."""
    import numpy as np
    moyen = sum(masques) / len(masques)
    couverture = (moyen > 0.5).mean(axis=1)
    lignes = np.where(couverture > 0.06)[0]
    return float(lignes[0]) / moyen.shape[0] if len(lignes) else 0.30


def _grille(secondes: float) -> float:
    return round(secondes * FPS) / FPS


def appliquer(chemin: str, texte: str, accent: tuple, largeur: int, hauteur: int, ffmpeg: str, duree_video: float) -> str:
    """
    Renvoie le chemin d'une NOUVELLE vidéo (même nom suivi de -derriere) où le titre passe derrière la personne ; leve ErreurTitreDerriere ou une autre
    erreur si c'est impossible (l'appelant garde alors son rendu et le titre classique).
    """
    raison = indisponible()
    if raison:
        raise ErreurTitreDerriere(raison)
    debut, fin = _grille(DEBUT), _grille(min(FIN, duree_video - 0.08))
    if fin - debut < DUREE_MINI:
        raise ErreurTitreDerriere("Vidéo trop courte pour le titre derrière vous.")
    duree = fin - debut
    vertical = hauteur > largeur
    dossier = os.path.join(os.path.dirname(chemin), f"derriere-{uuid.uuid4().hex[:8]}")
    os.makedirs(dossier)
    sortie = os.path.splitext(chemin)[0] + "-derriere.mp4"
    try:
        masques = _masques(chemin, debut, duree, vertical, ffmpeg)
        if sum(float(m.mean()) for m in masques) / len(masques) < PART_PERSONNE_MINI:
            raise ErreurTitreDerriere("Aucune personne repérée dans les premières secondes.")
        for rang, m in enumerate(masques):
            _vers_image(m, largeur, hauteur).save(os.path.join(dossier, f"m{rang:04d}.png"), compress_level=1)
        titre = os.path.join(dossier, "titre.png")
        titre_png(texte, largeur, hauteur, accent, titre, bas=min(0.62, haut_de_tete(masques) + 0.07))
        n = len(masques)
        fondu = 0.3
        graphe = (
            f"[0:v]split=2[base][pers];"
            f"[pers]trim=start={debut:.3f}:end={debut + n / FPS:.3f},setpts=PTS-STARTPTS,format=rgba[pw];"
            f"[1:v]format=gray,setpts=PTS-STARTPTS[mw];"
            f"[pw][mw]alphamerge,setpts=PTS+{debut:.3f}/TB[pa];"
            f"[2:v]format=rgba,fade=t=in:st=0:d={fondu}:alpha=1,fade=t=out:st={max(0.0, n / FPS - fondu):.3f}:d={fondu}:alpha=1,setpts=PTS+{debut:.3f}/TB[tt];"
            f"[base][tt]overlay=x=0:y='(1-min(1,(t-{debut:.3f})/0.35))*{int(hauteur * 0.03)}':enable='between(t,{debut:.3f},{debut + n / FPS:.3f})'[b1];"
            f"[b1][pa]overlay=x=0:y=0:enable='between(t,{debut:.3f},{debut + n / FPS:.3f})'[v]"
        )
        resultat = subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", chemin, "-framerate", str(FPS), "-i", os.path.join(dossier, "m%04d.png"),
             "-loop", "1", "-framerate", str(FPS), "-t", f"{n / FPS:.3f}", "-i", titre,
             "-filter_complex", graphe, "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
             "-r", str(FPS), "-c:a", "copy", "-movflags", "+faststart", sortie],
            capture_output=True, text=True, timeout=1800)
        if resultat.returncode != 0 or not os.path.exists(sortie):
            raise ErreurTitreDerriere("Le montage du titre derrière vous a échoué. " + (resultat.stderr or "")[-300:])
        return sortie
    except Exception:
        if os.path.exists(sortie):
            os.remove(sortie)
        raise
    finally:
        shutil.rmtree(dossier, ignore_errors=True)
