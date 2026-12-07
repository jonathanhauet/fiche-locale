"""
Copie d'une video aux normes strictes d'Instagram (Reels), utilisee seulement quand Instagram a refuse l'originale pendant son
traitement (voir instagram_publish.publier_reel) : H.264 sans images B, 30 images/s, 1080 px de large au plus, debit plafonne, son AAC
128 kb/s, index en tete de fichier et sans liste de montage. La copie est hebergee a cote de l'originale, qui n'est pas modifiee.
"""

import os
import shutil
import subprocess
import tempfile
import uuid

import requests

from . import montage_video, ovh_upload

TAILLE_MAX = 350 * 1024 * 1024


def encoder(source: str, sortie: str) -> None:
    commande = [
        montage_video.FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", source, "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", "scale='trunc(min(1080,iw)/2)*2':-2,fps=30,format=yuv420p", "-c:v", "libx264", "-profile:v", "high", "-preset", "veryfast",
        "-crf", "21", "-maxrate", "8M", "-bufsize", "16M", "-g", "60", "-bf", "0", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", "-use_editlist", "0", "-map_metadata", "-1", "-sn", "-dn", sortie,
    ]
    resultat = subprocess.run(commande, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    if resultat.returncode != 0 or not os.path.exists(sortie):
        raise RuntimeError("Reencodage de la video impossible : " + (resultat.stderr or "")[-200:].strip())


def copie_conforme(video_url: str) -> str:
    """Telecharge la video hebergee, la reencode et renvoie l'adresse publique de la copie."""
    dossier = tempfile.mkdtemp(prefix="reel_instagram_")
    try:
        source, sortie = os.path.join(dossier, "source.mp4"), os.path.join(dossier, "conforme.mp4")
        taille = 0
        with requests.get(video_url, stream=True, timeout=60) as reponse:
            reponse.raise_for_status()
            with open(source, "wb") as fichier:
                for morceau in reponse.iter_content(1024 * 1024):
                    taille += len(morceau)
                    if taille > TAILLE_MAX:
                        raise RuntimeError("Video trop lourde pour etre reencodee.")
                    fichier.write(morceau)
        encoder(source, sortie)
        with open(sortie, "rb") as fichier:
            return ovh_upload.envoyer_octets(fichier.read(), f"instagram-{uuid.uuid4().hex[:12]}.mp4")
    finally:
        shutil.rmtree(dossier, ignore_errors=True)
