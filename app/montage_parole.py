"""
Montage automatique d'une video face camera (« talking head ») : transcription (Gemini), coupe des silences et des
hesitations, retouches demandees en langage naturel et choix d'extraits pour des Shorts (Claude, voir
claude_generation.py), sous-titres incrustes a la volee (ASS), musique de fond avec baisse automatique sous la voix,
rendu via ffmpeg (binaire externe, voir montage_video.py et nixpacks.toml).

Les montages tournent en tache de fond (un thread par montage, etat garde en memoire et fichiers dans un dossier
temporaire du serveur) : la page interroge l'etat toutes les quelques secondes. Rien n'est conserve durablement :
un redemarrage du serveur ou plus de DUREE_CONSERVATION_HEURES supprime les montages.
"""

import array
import copy
import difflib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import threading
import time
import unicodedata
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor

import requests
from dotenv import load_dotenv

from . import charte_montage, montage_habillage, montage_video, motion_design, relecture_montage, sons, titre_derriere, traits_main
from .montage_video import FFMPEG, FFPROBE

DOSSIER_APP = os.path.dirname(os.path.abspath(__file__))
DOSSIER_PLATEFORME = os.path.dirname(DOSSIER_APP)
load_dotenv(os.path.join(DOSSIER_PLATEFORME, ".env"))
DOSSIER_POLICES = os.path.join(DOSSIER_APP, "static", "polices")

DOSSIER_MONTAGES = os.path.join(tempfile.gettempdir(), "fiche_locale_montages")
DUREE_CONSERVATION_HEURES = 6
DUREE_MAX_SOURCE = 75 * 60
TAILLE_MAX_SOURCE = 900 * 1024 * 1024

MODELE_TRANSCRIPTION = os.getenv("GEMINI_MODELE_TRANSCRIPTION", "gemini-flash-latest")
DUREE_MORCEAU_TRANSCRIPTION = 240.0  # secondes : plus court = horodatages plus fiables, et traite en parallele

SILENCE_MINI_COUPE = 0.7   # un silence plus court est une respiration naturelle : on le garde
MARGE_AUTOUR_PAROLE = 0.18  # on garde cette marge de silence avant et apres chaque coupe, pour ne pas hacher la voix
DUREE_MINI_SEGMENT = 0.15
FPS = 25
NB_PRISES_MAX = 12         # plusieurs prises assemblees en une seule video avant le montage
# Place des sous-titres : marge sous le texte, en pixels de la video rendue (vertical 1080x1920, horizontal 1920x1080).
POSITIONS_SOUS_TITRES = {"tres_bas": (260, 40), "bas": (430, 80), "haut": (640, 220), "milieu": (860, 470)}
TAILLES_SOUS_TITRES = {"petit": 0.82, "normal": 1.0, "grand": 1.18}


class ErreurMontage(RuntimeError):
    pass


# --------------------------------------------------------------------------- ffmpeg / ffprobe

def _lancer(commande: list, delai: int = 600) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(commande, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=delai)
    except FileNotFoundError as erreur:
        raise ErreurMontage("ffmpeg n'est pas installé sur ce serveur.") from erreur
    except subprocess.TimeoutExpired as erreur:
        raise ErreurMontage("Le traitement de la vidéo a pris trop de temps.") from erreur


def sonde(chemin: str) -> dict:
    """Duree, dimensions (apres rotation eventuelle d'un smartphone) et presence d'une piste audio."""
    if not montage_video.FFPROBE_DISPONIBLE:
        infos = montage_video.sonde_ffmpeg(chemin)
        if not infos["largeur"]:
            raise ErreurMontage("Fichier vidéo illisible.")
        return infos
    resultat = _lancer([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", chemin], 60)
    if resultat.returncode != 0:
        raise ErreurMontage("Fichier vidéo illisible.")
    donnees = json.loads(resultat.stdout or "{}")
    flux = donnees.get("streams", [])
    video = next((s for s in flux if s.get("codec_type") == "video"), None)
    if not video:
        raise ErreurMontage("Aucune image vidéo dans ce fichier.")
    largeur, hauteur = int(video.get("width") or 0), int(video.get("height") or 0)
    rotation = 0
    for donnees_laterales in video.get("side_data_list", []) or []:
        if "rotation" in donnees_laterales:
            rotation = int(round(float(donnees_laterales["rotation"])))
    rotation = rotation or int(float((video.get("tags") or {}).get("rotate", 0) or 0))
    if abs(rotation) % 180 == 90:
        largeur, hauteur = hauteur, largeur
    duree = float(donnees.get("format", {}).get("duration") or video.get("duration") or 0)
    return {"duree": duree, "largeur": largeur, "hauteur": hauteur, "audio": any(s.get("codec_type") == "audio" for s in flux)}


def normaliser_enregistrement(source: str) -> str:
    """
    Enregistrement fait dans le navigateur (webm de MediaRecorder : ni duree ni index, images a cadence variable) -> mp4 classique a
    30 images/s, que le reste du montage sait decouper precisement. Renvoie le chemin du nouveau fichier.
    """
    sortie = os.path.splitext(source)[0] + "-norm.mp4"
    resultat = _lancer([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", source, "-vf", "fps=30:start_time=0", "-af", "aresample=async=1:first_pts=0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", sortie], 1800)
    if resultat.returncode != 0 or not os.path.exists(sortie):
        raise ErreurMontage("L'enregistrement n'a pas pu être converti : " + (resultat.stderr or "")[-200:].strip())
    return sortie


def canal_de_la_voix(source: str):
    """Quand un seul des deux canaux porte le son (micro branche sur un cote) : son numero (0 gauche, 1 droite) ; None quand le son est normal."""
    resultat = _lancer([FFMPEG, "-hide_banner", "-nostats", "-t", "180", "-i", source, "-map", "0:a:0", "-af", "astats=measure_perchannel=RMS_level:measure_overall=none",
                        "-f", "null", "-"], 600)
    niveaux = [float(v) for v in re.findall(r"RMS level dB:\s*(-?inf|-?\d+(?:\.\d+)?)", resultat.stderr or "")]
    if len(niveaux) != 2 or max(niveaux) < -70 or max(niveaux) - min(niveaux) < 25:
        return None
    return niveaux.index(max(niveaux))


def equilibrer_son(source: str) -> str:
    """Voix sur une seule oreille (constate sur la prise de Jonathan du 29/12/2026) : la recopie sur les deux. Image non reencodee ; renvoie le fichier a utiliser."""
    canal = canal_de_la_voix(source)
    if canal is None:
        return source
    racine, extension = os.path.splitext(source)
    sortie = f"{racine}-son{extension}"
    resultat = _lancer([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", source, "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
                        "-af", f"pan=stereo|c0=c{canal}|c1=c{canal}", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", sortie], 1800)
    return sortie if resultat.returncode == 0 and os.path.exists(sortie) else source


def extraire_audio(video: str, sortie_wav: str) -> None:
    """WAV mono 16 kHz : sans dependance a un codec particulier, et lisible directement par Gemini."""
    resultat = _lancer([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", video, "-vn", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "16000",
                        "-c:a", "pcm_s16le", sortie_wav], 900)
    if resultat.returncode != 0:
        raise ErreurMontage("Impossible d'extraire le son de la vidéo.")


# --------------------------------------------------------------------------- bruit de fond

def niveau_bruit(audio_wav: str, pas: float = 0.05) -> float:
    """Niveau (dB) du bruit de fond : le dixieme le plus calme de l'enregistrement, par fenetres de 50 ms (les respirations entre les phrases)."""
    niveaux = []
    with wave.open(audio_wav, "rb") as fichier:
        taille = max(1, int(fichier.getframerate() * pas))
        while True:
            echantillons = array.array("h")
            echantillons.frombytes(fichier.readframes(taille))
            if len(echantillons) < taille:
                break
            niveaux.append(math.sqrt(sum(x * x for x in echantillons) / len(echantillons)))
    if not niveaux:
        return -60.0
    niveaux.sort()
    return 20 * math.log10(max(niveaux[len(niveaux) // 10], 1.0) / 32768)


def filtre_nettoyage(audio_wav: str) -> str:
    """
    Filtre ffmpeg contre les bruits constants (ventilation, souffle, ronflement) : coupe les graves sous 80 Hz puis retire le bruit,
    regle sur le niveau mesure dans CET enregistrement. N'enleve ni l'echo d'une piece ni les bruits ponctuels.
    """
    try:
        bruit = niveau_bruit(audio_wav)
    except (OSError, EOFError, wave.Error):
        bruit = -50.0
    return f"highpass=f=80,afftdn=nr=18:nf={max(-80.0, min(-20.0, bruit + 10.0)):.0f}"


# --------------------------------------------------------------------------- plusieurs prises

def assembler_prises(chemins: list, sortie: str, suivi=None) -> None:
    """
    Met bout a bout plusieurs prises, dans l'ordre donne, en une seule video que le montage traite ensuite comme une prise unique.
    Chaque prise est d'abord remise au meme format (celui de la premiere, 30 images/s) avec un son non compresse exactement de la
    duree de l'image, pour qu'aucun decalage ne s'accumule aux raccords.
    """
    infos = [sonde(c) for c in chemins]
    for numero, i in enumerate(infos, start=1):
        if not i["audio"]:
            raise ErreurMontage(f"La prise n° {numero} n'a pas de son. Pour montrer une image pendant que vous parlez, ajoutez-la ensuite dans l'éditeur (Illustrations).")
    largeur, hauteur = infos[0]["largeur"], infos[0]["hauteur"]
    echelle = min(1.0, 1920 / max(largeur, hauteur, 1))
    largeur, hauteur = max(2, int(largeur * echelle) // 2 * 2), max(2, int(hauteur * echelle) // 2 * 2)
    dossier = os.path.dirname(sortie)
    morceaux = []
    for numero, chemin in enumerate(chemins):
        if suivi:
            suivi(numero / len(chemins))
        morceau, image = os.path.join(dossier, f"prise-{numero:02d}.mov"), os.path.join(dossier, f"image-{numero:02d}.mov")
        # En deux temps : l'image d'abord, puis le son coupe (ou complete par du silence) exactement a sa duree.
        resultat = _lancer([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", chemin, "-map", "0:v:0", "-an",
                            "-vf", f"fps=30:start_time=0,scale={largeur}:{hauteur}:force_original_aspect_ratio=decrease,pad={largeur}:{hauteur}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", image], 1800)
        if resultat.returncode == 0 and os.path.exists(image):
            resultat = _lancer([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", image, "-i", chemin, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                                "-af", "aresample=48000:async=1:first_pts=0,apad", "-ac", "2", "-c:a", "pcm_s16le", "-t", f"{sonde(image)['duree']:.3f}", morceau], 900)
            os.remove(image)
        if resultat.returncode != 0 or not os.path.exists(morceau):
            raise ErreurMontage(f"La prise n° {numero + 1} n'a pas pu être lue : " + (resultat.stderr or "")[-200:].strip())
        morceaux.append(morceau)
        os.remove(chemin)           # la place disque est comptee : l'original ne sert plus
    liste = os.path.join(dossier, "prises.txt")
    with open(liste, "w", encoding="utf-8") as fichier:
        fichier.write("".join(f"file '{os.path.basename(m)}'\n" for m in morceaux))
    resultat = _lancer([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", liste, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                        "-movflags", "+faststart", sortie], 1800)
    for chemin in morceaux + [liste]:
        try:
            os.remove(chemin)
        except OSError:
            pass
    if resultat.returncode != 0 or not os.path.exists(sortie):
        raise ErreurMontage("L'assemblage des prises a échoué : " + (resultat.stderr or "")[-200:].strip())


FENETRE_AFFINAGE = 0.14     # une coupe peut glisser de 0,14 s au plus vers le moment le plus calme


def _energies(audio_wav: str, debut: float, fin: float, pas: float = 0.01) -> list:
    """[(instant du milieu, energie moyenne)] par fenetre de `pas` secondes entre debut et fin (WAV 16 bits)."""
    with wave.open(audio_wav, "rb") as fichier:
        cadence, total = fichier.getframerate(), fichier.getnframes()
        d, f = max(0, int(debut * cadence)), min(total, int(fin * cadence))
        if f <= d:
            return []
        fichier.setpos(d)
        echantillons = array.array("h")
        echantillons.frombytes(fichier.readframes(f - d))
    n = max(1, int(pas * cadence))
    return [(d / cadence + i * pas + pas / 2, sum(abs(x) for x in echantillons[i * n:(i + 1) * n]) / n) for i in range(len(echantillons) // n)]


def affiner_coupes(audio_wav, coupes: list, fenetre: float = FENETRE_AFFINAGE) -> list:
    """
    Les horodatages des mots (Whisper) sont a +/- 0,1 s : une coupe posee dessus mange le debut ou la fin d'un mot, ou laisse un bout du « euh ».
    Chaque bord de coupe glisse donc vers le moment le plus calme du son (le silence entre deux mots) dans une petite fenetre.
    """
    if not audio_wav or not coupes:
        return list(coupes or [])

    def caler(t: float) -> float:
        points = _energies(audio_wav, t - fenetre, t + fenetre)
        if not points:
            return t
        mini = min(e for _, e in points)
        calmes = [(abs(p - t), p) for p, e in points if e <= mini * 1.15 + 3]      # aussi calmes que le plus calme (a 15 % pres) : le plus proche
        return min(calmes)[1]

    try:
        resultat = []
        for a, b in coupes:
            a2, b2 = (a if a < 0.05 else caler(a)), caler(b)
            resultat.append((a2, b2) if b2 - a2 >= 0.05 else (a, b))
        return resultat
    except (OSError, EOFError, wave.Error):
        return list(coupes)


def detecter_silences(audio_wav: str) -> list:
    """[(debut, fin), ...] des silences. Seuil adapte au niveau de la voix (une piece bruyante ne doit pas tout garder)."""
    niveau = _lancer([FFMPEG, "-hide_banner", "-i", audio_wav, "-af", "volumedetect", "-f", "null", "-"], 600).stderr
    correspondance = re.search(r"mean_volume:\s*(-?[\d.]+) dB", niveau)
    moyen = float(correspondance.group(1)) if correspondance else -25.0
    if moyen < -70.0:
        raise ErreurMontage("Le son de la vidéo est vide (micro muet ou non autorisé ?) : vérifiez le micro puis refaites une prise.")
    # Niveau normal : seuil entre -45 et -26 dB ; enregistrement tres faible (micro peu sensible) : seuil relatif, jusqu'a -70 dB.
    seuil = max(-70.0, min(-26.0, moyen - 14.0)) if moyen < -31.0 else max(-45.0, min(-26.0, moyen - 14.0))
    sortie = _lancer([FFMPEG, "-hide_banner", "-i", audio_wav, "-af", f"silencedetect=noise={seuil}dB:d=0.4", "-f", "null", "-"], 600).stderr
    silences, debut = [], None
    for ligne in sortie.splitlines():
        m = re.search(r"silence_start:\s*(-?[\d.]+)", ligne)
        if m:
            debut = max(0.0, float(m.group(1)))
            continue
        m = re.search(r"silence_end:\s*(-?[\d.]+)", ligne)
        if m and debut is not None:
            silences.append((debut, float(m.group(1))))
            debut = None
    return silences


# --------------------------------------------------------------------------- transcription

PROMPT_TRANSCRIPTION = (
    "Transcris fidèlement cet extrait audio en français, découpé en courtes phrases de sous-titres (3 à 8 mots chacune, "
    "sans pause longue à l'intérieur d'une phrase). Pour chaque phrase donne : debut et fin en secondes depuis le début de "
    "CET extrait (une décimale, précis à une demi-seconde près), texte (avec la ponctuation, sans rien inventer ni "
    "reformuler), et hesitation = true uniquement si la phrase n'est qu'une hésitation (« euh », « hum », « ben ») ou un "
    "faux départ aussitôt répété, sinon false. Réponds uniquement par un tableau JSON, sans commentaire : "
    '[{"debut": 0.0, "fin": 1.8, "texte": "…", "hesitation": false}]. Si l\'extrait ne contient aucune parole, réponds [].'
)


def _json_depuis_texte(texte: str):
    texte = (texte or "").strip()
    texte = re.sub(r"^```(?:json)?\s*|\s*```$", "", texte, flags=re.IGNORECASE)
    return json.loads(texte)


def _transcrire_morceau(octets_wav: bytes, decalage: float, duree: float) -> list:
    from google import genai
    from google.genai import types

    cle = os.getenv("GEMINI_API_KEY")
    if not cle:
        raise ErreurMontage("GEMINI_API_KEY manquant dans plateforme_web/.env.")
    client = genai.Client(api_key=cle)
    derniere_erreur = None
    for _ in range(3):
        try:
            reponse = client.models.generate_content(
                model=MODELE_TRANSCRIPTION,
                contents=[types.Part.from_bytes(data=octets_wav, mime_type="audio/wav"), PROMPT_TRANSCRIPTION],
                config=types.GenerateContentConfig(temperature=0, response_mime_type="application/json"),
            )
            brut = _json_depuis_texte(reponse.text)
            break
        except Exception as erreur:  # reponse non JSON, quota, coupure reseau... on retente
            derniere_erreur = erreur
            time.sleep(2)
    else:
        raise ErreurMontage(f"Transcription impossible : {derniere_erreur}")
    phrases = []
    for element in brut if isinstance(brut, list) else []:
        try:
            debut, fin = float(element["debut"]), float(element["fin"])
            texte = " ".join(str(element["texte"]).split())
        except (KeyError, TypeError, ValueError):
            continue
        if not texte or fin <= debut:
            continue
        debut, fin = max(0.0, min(debut, duree)), max(0.0, min(fin, duree))
        phrases.append({"debut": debut + decalage, "fin": fin + decalage, "texte": texte, "hesitation": bool(element.get("hesitation"))})
    return phrases


MOTS_HESITATION = {"euh", "euhh", "euhhh", "heu", "hum", "hmm", "mmh", "mm", "ben", "bah"}
PROMPT_WHISPER = "Euh... alors, hum, ben, voilà. Euh, je vais, euh, vous expliquer comment ça marche, hum, bah, enfin, euh."
PAUSE_NOUVELLE_PHRASE = 0.45        # silence (s) entre deux mots qui ouvre une nouvelle ligne de sous-titre
MOTS_MAX_PHRASE = 9


def _mots_des_segments(mots: list, segments: list):
    """
    Whisper coupe « qu'ils », « aujourd'hui » ou « exemple.com » en deux mots et perd apostrophes et points (constate le 29/12/2026) : on reprend les
    mots tels que le texte des segments les ecrit, chacun du debut de son premier morceau a la fin du dernier. None quand les deux ne concordent pas.
    """
    if "".join(_normaliser(m["texte"]) for m in mots) != "".join(_normaliser(str(s.get("text", ""))) for s in segments):
        return None
    i, groupes = 0, []
    for segment in segments:
        groupe = []
        for jeton in str(segment.get("text", "")).split():
            cible = _normaliser(jeton)
            if not cible:                       # « ? » ou « : » isole : colle au mot precedent
                if groupe:
                    groupe[-1]["texte"] += jeton
                continue
            lu, debut = "", i
            while len(lu) < len(cible):
                lu += _normaliser(mots[i]["texte"])
                i += 1
            if lu != cible:
                return None
            groupe.append({"texte": jeton, "debut": mots[debut]["debut"], "fin": mots[i - 1]["fin"]})
        if groupe:
            groupes.append(groupe)
    return groupes


def _phrases_depuis_whisper(donnees: dict, decalage: float, duree: float) -> list:
    """
    Reponse « verbose_json » de Whisper (mots et segments horodates) -> phrases de sous-titres avec leurs mots chronometres :
    [{"debut", "fin", "texte", "hesitation", "mots": [{"texte", "debut", "fin"}]}]. Une nouvelle phrase commence apres une ponctuation
    forte, une pause de PAUSE_NOUVELLE_PHRASE secondes ou MOTS_MAX_PHRASE mots. La ponctuation du segment est reprise quand les mots concordent.
    """
    mots = []
    for w in donnees.get("words") or []:
        try:
            texte = str(w.get("word", "")).strip()
            debut, fin = max(0.0, min(float(w["start"]), duree)), max(0.0, min(float(w["end"]), duree))
        except (KeyError, TypeError, ValueError):
            continue
        if texte and fin >= debut:
            mots.append({"texte": texte, "debut": debut, "fin": max(fin, debut + 0.02)})
    if not mots:
        return []
    segments = [s for s in (donnees.get("segments") or []) if isinstance(s, dict)]
    recolles = _mots_des_segments(mots, segments) if segments else None
    groupes, i = [], 0
    if recolles is not None:
        groupes, i, segments = recolles, len(mots), []
    for segment in segments:
        try:
            fin_segment = float(segment["end"])
        except (KeyError, TypeError, ValueError):
            continue
        groupe = []
        while i < len(mots) and mots[i]["debut"] < fin_segment - 0.001:
            groupe.append(mots[i])
            i += 1
        jetons = str(segment.get("text", "")).split()
        if groupe and len(jetons) == len(groupe):                      # la ponctuation et les majuscules du segment
            groupe = [{**m, "texte": j} for m, j in zip(groupe, jetons)]
        if groupe:
            groupes.append(groupe)
    if i < len(mots):
        groupes.append(mots[i:])
    phrases = []
    for groupe in groupes:
        courante = []
        for m in groupe:
            if courante and (m["debut"] - courante[-1]["fin"] > PAUSE_NOUVELLE_PHRASE or len(courante) >= MOTS_MAX_PHRASE
                             or re.search(r"[.!?;…]$", courante[-1]["texte"]) or (len(courante) >= 4 and courante[-1]["texte"].endswith(","))):
                phrases.append(courante)
                courante = []
            courante.append(m)
        if courante:
            phrases.append(courante)
    sorties = []
    for p in phrases:
        utiles = [m for m in p if _normaliser(m["texte"]) not in MOTS_HESITATION]
        if not utiles:                      # la phrase n'est qu'une hesitation : elle est retiree en entier
            utiles, hesitations = p, []
            phrase_hesitation = True
        else:                               # des « euh » au milieu d'une vraie phrase : ils sont retires un a un, a leur instant exact
            hesitations = [(round(m["debut"] + decalage, 3), round(m["fin"] + decalage, 3)) for m in p if m not in utiles]
            phrase_hesitation = False
        sortie = {
            "debut": utiles[0]["debut"] + decalage, "fin": utiles[-1]["fin"] + decalage, "texte": " ".join(m["texte"] for m in utiles),
            "hesitation": phrase_hesitation,
            "mots": [{"texte": m["texte"], "debut": round(m["debut"] + decalage, 3), "fin": round(m["fin"] + decalage, 3)} for m in utiles],
        }
        if hesitations:
            sortie["fillers"] = hesitations
        sorties.append(sortie)
    return sorties


def _transcrire_morceau_whisper(octets_wav: bytes, decalage: float, duree: float) -> list:
    """Transcription d'un morceau par Whisper (OpenAI) : horodatage mot a mot, bien plus precis que l'estimation sur les phrases."""
    cle = os.getenv("OPENAI_API_KEY")
    if not cle:
        raise ErreurMontage("OPENAI_API_KEY manquant dans plateforme_web/.env.")
    donnees_requete = [("model", "whisper-1"), ("language", "fr"), ("response_format", "verbose_json"), ("temperature", "0"),
                       ("prompt", PROMPT_WHISPER), ("timestamp_granularities[]", "word"), ("timestamp_granularities[]", "segment")]
    derniere_erreur = None
    for _ in range(3):
        try:
            reponse = requests.post("https://api.openai.com/v1/audio/transcriptions", headers={"Authorization": f"Bearer {cle}"},
                                    files={"file": ("audio.wav", octets_wav, "audio/wav")}, data=donnees_requete, timeout=300)
            if reponse.status_code != 200:
                raise RuntimeError(f"code {reponse.status_code} : {reponse.text[:200]}")
            return _phrases_depuis_whisper(reponse.json(), decalage, duree)
        except Exception as erreur:      # quota, coupure reseau, reponse invalide... on retente
            derniere_erreur = erreur
            time.sleep(2)
    raise ErreurMontage(f"Transcription impossible : {derniere_erreur}")


def _morceaux(duree: float, silences: list) -> list:
    """Bornes des morceaux de transcription, calees sur un silence proche quand c'est possible."""
    bornes, debut = [], 0.0
    while duree - debut > DUREE_MORCEAU_TRANSCRIPTION * 1.25:
        cible = debut + DUREE_MORCEAU_TRANSCRIPTION
        proches = [(abs((d + f) / 2 - cible), (d + f) / 2) for d, f in silences if abs((d + f) / 2 - cible) < 25]
        fin = min(proches)[1] if proches else cible
        bornes.append((debut, fin))
        debut = fin
    bornes.append((debut, duree))
    return bornes


def transcrire(audio_wav: str, duree: float, silences: list, progression=None) -> list:
    """[{debut, fin, texte, hesitation}, ...] sur toute la video (morceaux transcrits en parallele)."""
    bornes = _morceaux(duree, silences)
    with wave.open(audio_wav, "rb") as fichier:
        cadence = fichier.getframerate()
        morceaux = []
        for debut, fin in bornes:
            fichier.setpos(int(debut * cadence))
            donnees = fichier.readframes(int((fin - debut) * cadence))
            tampon = tempfile.SpooledTemporaryFile()
            with wave.open(tampon, "wb") as sortie:
                sortie.setnchannels(1)
                sortie.setsampwidth(2)
                sortie.setframerate(cadence)
                sortie.writeframes(donnees)
            tampon.seek(0)
            morceaux.append((tampon.read(), debut, fin - debut))
    termines = 0
    verrou = threading.Lock()

    # Whisper (mots horodates) quand la cle OpenAI est configuree, sinon Gemini (horodatage a la phrase, puis estimation des mots).
    utiliser_whisper = bool(os.getenv("OPENAI_API_KEY"))

    def travail(element):
        nonlocal termines
        try:
            resultat = _transcrire_morceau_whisper(*element) if utiliser_whisper else _transcrire_morceau(*element)
        except ErreurMontage:
            if not utiliser_whisper or not os.getenv("GEMINI_API_KEY"):
                raise
            resultat = _transcrire_morceau(*element)
        with verrou:
            termines += 1
            if progression:
                progression(termines / len(morceaux))
        return resultat

    with ThreadPoolExecutor(max_workers=4) as pool:
        resultats = list(pool.map(travail, morceaux))
    phrases = [p for lot in resultats for p in lot]
    phrases.sort(key=lambda p: p["debut"])
    return phrases if all("mots" in p for p in phrases) else caler_sur_voix(phrases, silences)


def caler_sur_voix(phrases: list, silences: list) -> list:
    """
    Les horodatages de la transcription sont approximatifs (une fin peut deborder de plus d'une seconde dans un silence) :
    un debut tombant dans un silence est ramene a la fin de ce silence (debut reel de la voix), une fin tombant dans un
    silence au debut de ce silence. Si le recalage donnerait une phrase trop courte, l'horodatage d'origine est conserve.
    """
    sorties = []
    for p in phrases:
        debut, fin = p["debut"], p["fin"]
        for s_debut, s_fin in silences:
            if s_debut < debut < s_fin:
                debut = s_fin
            if s_debut < fin < s_fin:
                fin = s_debut
        sorties.append({**p, "debut": debut, "fin": fin} if fin - debut >= 0.3 else p)
    return sorties


# --------------------------------------------------------------------------- decoupage

def _fusionner(intervalles: list) -> list:
    fusion = []
    for debut, fin in sorted(i for i in intervalles if i[1] > i[0]):
        if fusion and debut <= fusion[-1][1]:
            fusion[-1] = (fusion[-1][0], max(fusion[-1][1], fin))
        else:
            fusion.append((debut, fin))
    return fusion


def segments_a_garder(duree: float, silences: list, couper_silences: bool = True, retirer: list = None,
                      debut: float = 0.0, fin: float = None) -> list:
    """
    Parties de la video a conserver dans [debut, fin] : on retire les silences longs (en gardant MARGE_AUTOUR_PAROLE de
    chaque cote) et les intervalles demandes (hesitations, consignes). Au moins DUREE_MINI_SEGMENT par morceau.
    """
    fin = duree if fin is None else min(fin, duree)
    coupes = list(retirer or [])
    if couper_silences:
        for s_debut, s_fin in silences:
            if s_fin - s_debut < SILENCE_MINI_COUPE:
                continue
            a = -1.0 if s_debut < 0.05 else s_debut + MARGE_AUTOUR_PAROLE
            b = duree + 1.0 if s_fin > duree - 0.05 else s_fin - MARGE_AUTOUR_PAROLE
            coupes.append((a, b))
    gardes, position = [], debut
    for c_debut, c_fin in _fusionner(coupes):
        if c_fin <= position:
            continue
        if c_debut > position:
            gardes.append((position, min(c_debut, fin)))
        position = max(position, c_fin)
        if position >= fin:
            break
    if position < fin:
        gardes.append((position, fin))
    return [(a, b) for a, b in gardes if b - a >= DUREE_MINI_SEGMENT]


def duree_montee(segments: list) -> float:
    return sum(b - a for a, b in segments)


def _remapper(instant: float, segments: list, vers_debut: bool) -> float:
    """Instant de la video d'origine -> instant du montage (None si tout autour est coupe)."""
    cumul = 0.0
    for debut, fin in segments:
        if instant < debut:
            return cumul if vers_debut else None
        if instant <= fin:
            return cumul + (instant - debut)
        cumul += fin - debut
    return None if vers_debut else cumul


def _estimer_mots(phrase: dict, jetons: list) -> list:
    """Instants estimes des mots d'une phrase (duree repartie selon la longueur des mots) : repli quand la transcription n'est pas mot a mot."""
    poids = [len(m) + 1 for m in jetons]
    total, duree = sum(poids), max(0.05, phrase["fin"] - phrase["debut"])
    resultat, cumul = [], 0.0
    for jeton, poids_mot in zip(jetons, poids):
        debut = phrase["debut"] + duree * cumul / total
        cumul += poids_mot
        resultat.append({"texte": jeton, "debut": round(debut, 3), "fin": round(phrase["debut"] + duree * cumul / total, 3)})
    return resultat


def mots_chronometres(phrase: dict) -> list:
    """Mots de la phrase avec leur instant : les vrais (transcription mot a mot) s'ils sont connus, sinon estimes d'apres la longueur."""
    jetons = (phrase.get("texte") or "").split()
    if not jetons:
        return []
    mots = phrase.get("mots")
    if mots and len(mots) == len(jetons):
        return [{"texte": j, "debut": m["debut"], "fin": m["fin"]} for j, m in zip(jetons, mots)]
    return _estimer_mots(phrase, jetons)


def caler_mots_sur_texte(phrase: dict, nouveau_texte: str):
    """
    Mots chronometres d'une phrase dont le texte change (correction, calage sur le script) : les mots conserves gardent leur instant reel,
    les mots nouveaux se partagent le temps entre leurs voisins. None si la phrase n'a pas de mots chronometres.
    """
    anciens, nouveaux = phrase.get("mots") or [], nouveau_texte.split()
    if not anciens or not nouveaux:
        return None
    if len(anciens) == len(nouveaux):
        return [{"texte": n, "debut": a["debut"], "fin": a["fin"]} for n, a in zip(nouveaux, anciens)]
    correspondance = difflib.SequenceMatcher(None, [_normaliser(a["texte"]) for a in anciens], [_normaliser(n) for n in nouveaux], autojunk=False)
    attribues = [None] * len(nouveaux)
    for balise, i1, i2, j1, j2 in correspondance.get_opcodes():
        if balise == "equal" or (balise == "replace" and i2 - i1 == j2 - j1):
            for k in range(j2 - j1):
                attribues[j1 + k] = (anciens[i1 + k]["debut"], anciens[i1 + k]["fin"])
    i = 0
    while i < len(nouveaux):
        if attribues[i] is not None:
            i += 1
            continue
        j = i
        while j < len(nouveaux) and attribues[j] is None:
            j += 1
        debut = attribues[i - 1][1] if i > 0 else phrase["debut"]
        fin = max(attribues[j][0] if j < len(nouveaux) else phrase["fin"], debut + 0.04 * (j - i))
        pas = (fin - debut) / (j - i)
        for k in range(i, j):
            attribues[k] = (debut + pas * (k - i), debut + pas * (k - i + 1))
        i = j
    return [{"texte": n, "debut": round(d, 3), "fin": round(f, 3)} for n, (d, f) in zip(nouveaux, attribues)]


def appliquer_texte(phrase: dict, nouveau_texte: str) -> None:
    """Change le texte d'une phrase en gardant, autant que possible, l'instant reel de chaque mot."""
    mots = caler_mots_sur_texte(phrase, nouveau_texte)
    phrase["texte"] = nouveau_texte
    if mots:
        phrase["mots"] = mots
    else:
        phrase.pop("mots", None)


def phrases_sur_montage(phrases: list, segments: list) -> list:
    """Phrases (et leurs mots chronometres) recalees sur la chronologie du montage ; une phrase entierement coupee disparait."""
    sorties = []
    for p in phrases:
        debut = _remapper(p["debut"], segments, True)
        fin = _remapper(p["fin"], segments, False)
        if debut is None or fin is None or fin - debut < 0.25:
            continue
        nouvelle = {**p, "debut": debut, "fin": fin}
        if p.get("mots"):
            precedent, mots = debut, []
            for m in p["mots"]:
                a, b = _remapper(m["debut"], segments, True), _remapper(m["fin"], segments, False)
                a = min(max(precedent, debut if a is None else a), fin)
                b = min(max(a, a if b is None else b), fin)
                mots.append({"texte": m["texte"], "debut": round(a, 3), "fin": round(b, 3)})
                precedent = a
            nouvelle["mots"] = mots
        sorties.append(nouvelle)
    return sorties


# --------------------------------------------------------------------------- sous-titres (ASS)

def _horodatage_ass(secondes: float) -> str:
    centiemes = int(round(secondes * 100))
    return f"{centiemes // 360000}:{centiemes // 6000 % 60:02d}:{centiemes // 100 % 60:02d}.{centiemes % 100:02d}"


def _couleur_ass(rgb: tuple) -> str:
    return "&H00{:02X}{:02X}{:02X}".format(rgb[2], rgb[1], rgb[0])


def _echapper_ass(texte: str) -> str:
    return texte.replace("\\", "").replace("{", "(").replace("}", ")")


def _lignes_sous_titre(mots: list, max_car: int) -> list:
    """Coupe en 1 ou 2 lignes equilibrees (indices de mots ou passer a la ligne)."""
    total = sum(len(m) for m in mots) + len(mots) - 1
    if total <= max_car or len(mots) < 3:
        return []
    cumul, meilleur, ecart = 0, len(mots) // 2, 10 ** 6
    for i in range(1, len(mots)):
        cumul += len(mots[i - 1]) + 1
        if abs(cumul - total / 2) < ecart:
            meilleur, ecart = i, abs(cumul - total / 2)
    return [meilleur]


def _normaliser(mot: str) -> str:
    """Mot en minuscules, sans accents ni ponctuation (comparaison des mots-cles)."""
    sans_accents = "".join(c for c in unicodedata.normalize("NFKD", mot or "") if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", sans_accents.lower())


REPRISE_MOTS_MINI = 3             # une reprise se reconnait a au moins 3 mots identiques au debut
REPRISE_SIMILARITE = 0.85         # 0.85 : « je vais vous montrer X » puis « je vais vous montrer Y » n'est PAS une reprise
REPRISE_PHRASES_MAX = 4           # la nouvelle prise recommence dans les 4 phrases suivantes
REPRISE_ECART_MAX = 15.0          # et moins de 15 s apres la fin de la prise abandonnee
REPRISE_DUREE_MAX = 25.0          # on ne coupe jamais plus de 25 s d'un seul tenant


def detecter_reprises(phrases: list) -> list:
    """
    Reprises sans script : quand une phrase est recommencee juste apres (« Je vais vous montrer comment... » puis
    « Je vais vous montrer comment j'automatise mon montage »), la prise abandonnee est retiree et la derniere est gardee.
    Renvoie les intervalles (debut, fin) a couper, du debut de la prise abandonnee juste avant le debut de la nouvelle.
    """
    mots = [[m for m in (_normaliser(x) for x in (p.get("texte") or "").split()) if m] for p in phrases]
    coupes, i = [], 0
    while i < len(phrases):
        a = mots[i]
        if phrases[i].get("hesitation") or len(a) < REPRISE_MOTS_MINI:
            i += 1
            continue
        trouve = None
        for j in range(i + 1, min(len(phrases), i + 1 + REPRISE_PHRASES_MAX)):
            if phrases[j]["debut"] - phrases[i]["fin"] > REPRISE_ECART_MAX:
                break
            suite = []
            for k in range(j, len(phrases)):                       # la nouvelle prise peut s'etendre sur plusieurs phrases
                suite += mots[k]
                if len(suite) >= len(a):
                    break
            m = min(len(a), len(suite))
            if m < REPRISE_MOTS_MINI or a[:2] != suite[:2]:
                continue
            if difflib.SequenceMatcher(None, a[:m], suite[:m], autojunk=False).ratio() >= REPRISE_SIMILARITE:
                trouve = j
                break
        if trouve is not None and phrases[trouve]["debut"] - phrases[i]["debut"] <= REPRISE_DUREE_MAX:
            coupes.append((phrases[i]["debut"], max(phrases[i]["debut"] + 0.05, phrases[trouve]["debut"] - 0.05)))
            i = trouve
        else:
            i += 1
    return coupes


def _mots_pop(texte: str, majuscules: bool = True) -> list:
    mots = [re.sub(r"[,;:.]+$", "", m) for m in _echapper_ass(texte).split()]
    return [(m.upper() if majuscules else m.lower()) for m in mots if m]


def _groupes_pop(mots: list, max_car: int) -> list:
    """Groupes de 1 a 3 mots affiches ensemble (indices de mots), sur au plus deux lignes."""
    groupes, courant = [], []
    for indice, mot in enumerate(mots):
        essai = courant + [indice]
        total = sum(len(mots[i]) for i in essai) + len(essai) - 1
        if courant and (len(essai) > 3 or total > max_car * 2 - 2):
            groupes.append(courant)
            courant = [indice]
        else:
            courant = essai
    if courant:
        groupes.append(courant)
    return groupes


def _coupure_pop(mots_groupe: list, max_car: int):
    """Position (dans le groupe) du mot qui commence la 2e ligne, ou None si tout tient sur une ligne."""
    total = sum(len(m) for m in mots_groupe) + len(mots_groupe) - 1
    if total <= max_car or len(mots_groupe) < 2:
        return None
    if len(mots_groupe) == 2:
        return 1
    cumul, meilleur, ecart = 0, 1, 10 ** 6
    for i in range(1, len(mots_groupe)):
        cumul += len(mots_groupe[i - 1]) + 1
        if abs(cumul - total / 2) < ecart:
            meilleur, ecart = i, abs(cumul - total / 2)
    return meilleur


def _lignes_titre(debut: float, fin: float, texte: str, vertical: bool, classique: bool = False) -> str:
    # Pas de retour a la ligne automatique (WrapStyle 2) : le titre est coupe ici, sur 3 lignes au plus.
    texte = _echapper_ass(texte)
    lignes = textwrap.wrap(texte.upper() if classique else texte, width=18 if vertical else 34)[:3]
    return f"Dialogue: 1,{_horodatage_ass(debut)},{_horodatage_ass(fin)},Titre,,0,0,0,,{{\\fad(250,350)}}" + "\\N".join(lignes)


def _lignes_titre_ass(debut: float, fin: float, texte: str, vertical: bool, classique: bool, largeur: int, hauteur: int, accent: tuple) -> list:
    """Titre d'accroche : motion design (motion_design.titre_cinetique), ou l'ancien titre fixe en majuscules avec le rendu classique."""
    if classique:
        return [_lignes_titre(debut, fin, texte, vertical, True)]
    return motion_design.titre_cinetique(debut, fin, texte, largeur, hauteur, accent)


POLICE_SERIF = "DM Serif Display"
ANTICIPATION_BLOC = 0.08        # le bloc de sous-titres apparait un peu avant son premier mot
MAINTIEN_BLOC = 0.25            # et reste un instant apres son dernier mot (sans chevaucher le bloc suivant)


def _blocs_de_mots(mots: list, max_car: int) -> list:
    """Decoupe une phrase en blocs de mots qui tiennent sur deux lignes de max_car caracteres."""
    blocs, courant, total = [], [], 0
    for m in mots:
        longueur = len(m["affiche"]) + (1 if courant else 0)
        if courant and total + longueur > 2 * max_car:
            blocs.append(courant)
            courant, total, longueur = [], 0, len(m["affiche"])
        courant.append(m)
        total += longueur
    if courant:
        blocs.append(courant)
    return blocs


def _dialogues_fluides(phrases: list, accent: tuple, largeur: int, hauteur: int, max_car: int, marge_v: int, gros: set,
                       pastille: tuple = None, editorial: bool = False) -> list:
    """
    Sous-titres « fluides » (rendu par defaut) : la phrase s'affiche d'un bloc (une ou deux lignes, en minuscules), les mots pas encore
    prononces sont attenues, le mot prononce passe en couleur d'accent puis redevient blanc ; les mots importants gardent la couleur
    d'accent (serif italique en mode editorial, pastille si elle est activee). Aucun contour epais : une ombre douce, et un leger degrade
    sombre ajoute en bas de la video par le rendu. Calage sur les instants reels des mots (voir mots_chronometres).
    """
    couleur_accent = _couleur_ass(accent) + "&"
    couleur_pastille = (_couleur_ass(pastille) + "&") if pastille else None
    epaisseur_pastille = max(12, int(largeur * 0.016))
    blocs = []
    for p in phrases:
        mots = []
        for m in mots_chronometres(p):
            affiche = re.sub(r"[,;:.]+$", "", _echapper_ass(m["texte"]))
            if affiche:
                mots.append({**m, "affiche": affiche.lower()})
        blocs += _blocs_de_mots(mots, max_car)
    sorties, fin_precedente = [], 0.0
    x, y_final = largeur // 2, hauteur - marge_v
    for k, bloc in enumerate(blocs):
        debut_bloc, fin_bloc = bloc[0]["debut"], max(bloc[-1]["fin"], bloc[0]["debut"] + 0.2)
        debut = max(debut_bloc - ANTICIPATION_BLOC, fin_precedente)
        fin = fin_bloc + MAINTIEN_BLOC
        if k + 1 < len(blocs):
            fin = min(fin, max(fin_bloc, blocs[k + 1][0]["debut"] - ANTICIPATION_BLOC - 0.02))
        fin_precedente = fin
        coupures = set(_lignes_sous_titre([m["affiche"] for m in bloc], max_car))
        morceaux = []
        for i, m in enumerate(bloc):
            debut_mot = max(0, int((m["debut"] - debut) * 1000))
            fin_mot = int(((bloc[i + 1]["debut"] if i + 1 < len(bloc) else m["fin"]) - debut) * 1000)
            fin_mot = max(fin_mot, debut_mot + 80)
            cle = _normaliser(m["affiche"]) in gros
            entree = f"\\t({max(0, debut_mot - 40)},{debut_mot + 70},\\1a&H00&"
            if editorial and cle:
                balise = f"\\fn{POLICE_SERIF}\\i1\\fscx116\\fscy116\\1c&HFFFFFF&\\1a&H4D&{entree})"
            elif cle and couleur_pastille:
                balise = (f"\\fnPoppins\\i0\\fscx100\\fscy100\\1c&HFFFFFF&\\1a&H4D&\\3c{couleur_pastille}\\3a&HFF&\\bord{epaisseur_pastille}\\blur0\\shad0"
                          f"\\t({max(0, debut_mot - 40)},{debut_mot + 70},\\1a&H00&\\3a&H00&)")
            elif cle:
                balise = f"\\fnPoppins\\i0\\fscx100\\fscy100\\1c{couleur_accent}\\1a&H4D&{entree})"
            else:
                balise = f"\\fnPoppins\\i0\\fscx100\\fscy100\\1c&HFFFFFF&\\1a&H4D&{entree}\\1c{couleur_accent})\\t({fin_mot},{fin_mot + 140},\\1c&HFFFFFF&)"
            if not (cle and couleur_pastille):
                balise += "\\bord0\\blur3\\shad3\\4c&H000000&\\4a&H50&"
            if i in coupures:
                morceaux.append("\\N")
            elif i:
                morceaux.append(" ")
            morceaux.append(f"{{{balise}}}{m['affiche']}")
        entete = f"{{\\an2\\fad(110,170)\\move({x},{y_final + 18},{x},{y_final},0,150)}}"
        sorties.append(f"Dialogue: 0,{_horodatage_ass(debut)},{_horodatage_ass(fin)},Fluide,,0,0,0,,{entete}{''.join(morceaux)}")
    return sorties


def _dialogues_spotlight(phrases: list, accent: tuple, largeur: int, hauteur: int, max_car: int, marge_v: int, gros: set, pastille: tuple = None,
                         facteur: float = 1.0) -> list:
    """
    Sous-titres par defaut (voir motion_design.sous_titres_bloc) : la phrase apparait en cascade, une pastille arrondie saute de mot en mot
    pour suivre la voix, les mots importants gardent la couleur d'accent. Memes blocs et memes instants que l'apercu de l'editeur.
    """
    blocs = []
    for p in phrases:
        mots = []
        for m in mots_chronometres(p):
            affiche = re.sub(r"[,;:.]+$", "", _echapper_ass(m["texte"]))
            if affiche:
                mots.append({**m, "affiche": affiche.lower()})
        blocs += _blocs_de_mots(mots, max_car)
    taille = int(round((104 if hauteur > largeur else 84) * facteur))
    sorties, fin_precedente = [], 0.0
    for k, bloc in enumerate(blocs):
        debut_bloc, fin_bloc = bloc[0]["debut"], max(bloc[-1]["fin"], bloc[0]["debut"] + 0.2)
        debut = max(debut_bloc - ANTICIPATION_BLOC, fin_precedente)
        fin = fin_bloc + MAINTIEN_BLOC
        if k + 1 < len(blocs):
            fin = min(fin, max(fin_bloc, blocs[k + 1][0]["debut"] - ANTICIPATION_BLOC - 0.02))
        fin = max(fin, debut + 0.25)
        fin_precedente = fin
        coupures = set(_lignes_sous_titre([m["affiche"] for m in bloc], max_car))
        mots_bloc = [{"affiche": m["affiche"], "debut": m["debut"], "fin": m["fin"], "cle": _normaliser(m["affiche"]) in gros} for m in bloc]
        sorties += motion_design.sous_titres_bloc(mots_bloc, coupures, debut, fin, largeur, hauteur, taille, hauteur - marge_v, accent, pastille or accent)
    return sorties


def _dialogues_pop(phrases: list, accent: tuple, max_car: int, gros: set, pastille: tuple = None, contour: int = 8, editorial: bool = False, classique: bool = False) -> list:
    """
    Sous-titres « pop » : 1 a 3 mots a la fois, en majuscules, le mot prononce grossit et prend la couleur d'accent ; les mots
    importants restent en couleur et plus gros. Un evenement par mot, calé sur la voix (duree repartie selon la longueur des mots).
    editorial=True : style « magazine » (minuscules, mots importants en serif italique, sans pastille ni couleur d'accent).
    Par defaut, rendu moderne : minuscules, contour fin et doux, petite ombre. classique=True : l'ancien rendu (majuscules, gros contour noir).
    """
    couleur_accent = _couleur_ass(accent)
    couleur_pastille = _couleur_ass(pastille) if pastille else None
    # Une « pastille » est le contour epais, arrondi, de la couleur de la charte : le mot reste en blanc par-dessus.
    contour_pastille = int(contour * 2.4)
    normal = f"\\3c&H00000000&\\bord{contour}" if classique else "\\3c&H00000000&\\3a&H70&\\bord3\\blur1.5\\shad2\\4c&H00000000&\\4a&H80&"
    gros_scale = "\\fscx122\\fscy122" if classique else "\\fscx110\\fscy110"
    sorties = []
    for p in phrases:
        mots, debuts = [], []
        for m in mots_chronometres(p):
            nettoye = re.sub(r"[,;:.]+$", "", _echapper_ass(m["texte"]))
            if nettoye:
                mots.append(nettoye.upper() if (classique and not editorial) else nettoye.lower())
                debuts.append(m["debut"])
        if not mots:
            continue
        fins = debuts[1:] + [p["fin"]]
        for groupe in _groupes_pop(mots, max_car):
            mots_groupe = [mots[i] for i in groupe]
            coupure = _coupure_pop(mots_groupe, max_car)
            for rang, indice in enumerate(groupe):
                morceaux = []
                for j, mot in enumerate(mots_groupe):
                    cle = _normaliser(mot) in gros
                    if editorial:
                        if cle:
                            taille = "\\fscx90\\fscy90\\t(0,90,\\fscx132\\fscy132)\\t(90,190,\\fscx120\\fscy120)" if j == rang else "\\fscx118\\fscy118"
                            balise = f"{{\\fn{POLICE_SERIF}\\i1\\c&H00FFFFFF&{normal}{taille}}}"
                        else:
                            taille = "\\fscx86\\fscy86\\t(0,90,\\fscx112\\fscy112)\\t(90,190,\\fscx102\\fscy102)" if j == rang else "\\fscx100\\fscy100"
                            balise = f"{{\\fnPoppins\\i0\\c&H00FFFFFF&{normal}{taille}}}"
                    elif cle and couleur_pastille:
                        taille = "\\fscx82\\fscy82\\t(0,90,\\fscx118\\fscy118)\\t(90,190,\\fscx108\\fscy108)" if j == rang else "\\fscx108\\fscy108"
                        reglage_pastille = "" if classique else "\\3a&H00&\\blur0\\shad0"       # la pastille est pleine et nette, sans le flou du contour
                        balise = f"{{\\c&H00FFFFFF&\\3c{couleur_pastille}{reglage_pastille}\\bord{contour_pastille}{taille}}}"
                    elif j == rang:
                        balise = f"{{\\c{couleur_accent}{normal}\\fscx82\\fscy82\\t(0,90,\\fscx118\\fscy118)\\t(90,190,\\fscx108\\fscy108)}}"
                    elif cle:
                        balise = f"{{\\c{couleur_accent}{normal}{gros_scale}}}"
                    else:
                        balise = f"{{\\c&H00FFFFFF&{normal}\\fscx100\\fscy100}}"
                    if j:
                        morceaux.append("\\N" if j == coupure else " ")
                    morceaux.append(balise + mot)
                fin = max(fins[indice], debuts[indice] + 0.05)
                sorties.append(f"Dialogue: 0,{_horodatage_ass(debuts[indice])},{_horodatage_ass(fin)},Pop,,0,0,0,,{''.join(morceaux)}")
    return sorties


def ecrire_ass(phrases: list, chemin: str, largeur: int, hauteur: int, accent: tuple = (255, 214, 10), titre: str = "",
               pop: bool = False, titres: list = None, mots_gros: set = None, barre: float = 0.0, pastille: tuple = None, editorial: bool = False, classique: bool = False,
               balayages: list = None, position: str = "bas", corps: str = "normal") -> None:
    """
    Sous-titres, titre d'accroche, titres ajoutes a la main (titres : [(debut, fin, texte)]) et barre de progression (barre : duree
    totale en secondes, 0 = pas de barre). Par defaut sous-titres « karaoke » : les mots se colorent au rythme de la voix ;
    pop=True : style tendance, quelques mots a la fois qui « popent » (voir _dialogues_pop).
    """
    vertical = hauteur > largeur
    facteur = TAILLES_SOUS_TITRES.get(corps, 1.0)        # taille des sous-titres seulement : les titres gardent la leur
    taille_titre = 84 if vertical else 60
    taille = int(round(taille_titre * facteur))
    taille_pop = int(round(((94 if vertical else 66) if classique else (84 if vertical else 60)) * facteur))
    contour = 7 if vertical else 5
    marge_v = POSITIONS_SOUS_TITRES.get(position, POSITIONS_SOUS_TITRES["bas"])[0 if vertical else 1]
    max_car = int(round((20 if vertical else 38) / facteur))          # des lettres plus grosses : moins par ligne
    max_car_pop = int(round((14 if vertical else 30) / facteur))
    max_car_bloc = int(round((18 if vertical else 36) / facteur))
    hauteur_barre = 18 if vertical else 12
    lignes = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {largeur}", f"PlayResY: {hauteur}", "WrapStyle: 2", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
        "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Sous,Poppins,{taille},{_couleur_ass(accent)},&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{contour},2,2,60,60,{marge_v},1",
        f"Style: Fluide,Poppins,{int(round((88 if vertical else 60) * facteur))},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,2,60,60,{marge_v},1",
        f"Style: Pop,Poppins,{taille_pop},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{contour + 1 if classique else 3},{3 if classique else 2},2,50,50,{marge_v},1",
        f"Style: Titre,Poppins,{int(taille_titre * 0.9)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{contour if classique else 3},2,8,70,70,{int(hauteur * 0.09)},1",
        f"Style: Barre,Poppins,20,{_couleur_ass(accent)},&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
        "Style: Mot,Poppins,90,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if titre:
        lignes += _lignes_titre_ass(0.2, 3.6, titre, vertical, classique, largeur, hauteur, accent)
    for debut, fin, texte in (titres or []):
        lignes += _lignes_titre_ass(debut, fin, texte, vertical, classique, largeur, hauteur, accent)
    if pop and not classique and not editorial:
        lignes += _dialogues_spotlight(phrases, accent, largeur, hauteur, max_car_bloc, marge_v, mots_gros or set(), pastille, facteur)
    elif pop and not classique:
        lignes += _dialogues_fluides(phrases, accent, largeur, hauteur, max_car_bloc, marge_v, mots_gros or set(), pastille, editorial)
    elif pop:
        lignes += _dialogues_pop(phrases, accent, max_car_pop, mots_gros or set(), pastille, contour + 1, editorial, classique)
    else:
        for p in phrases:
            chronometres = mots_chronometres(p)
            mots = [_echapper_ass(m["texte"]) for m in chronometres]
            if not mots:
                continue
            coupures = set(_lignes_sous_titre(mots, max_car))
            texte, curseur = "", p["debut"]
            for i, (mot, m) in enumerate(zip(mots, chronometres)):
                suivant = chronometres[i + 1]["debut"] if i + 1 < len(chronometres) else p["fin"]
                attente = max(0, int(round((m["debut"] - curseur) * 100)))
                cs = max(1, int(round((max(suivant, m["debut"] + 0.05) - m["debut"]) * 100)))
                curseur = m["debut"] + cs / 100
                if i in coupures:
                    texte += "\\N"
                texte += (f"{{\\k{attente}}}" if attente else "") + f"{{\\k{cs}}}{mot}" + (" " if i < len(mots) - 1 and (i + 1) not in coupures else "")
            lignes.append(f"Dialogue: 0,{_horodatage_ass(p['debut'])},{_horodatage_ass(p['fin'])},Sous,,0,0,0,,{texte}")
    for debut_balayage, fin_balayage in (balayages or []):
        lignes += motion_design.balayage(debut_balayage, fin_balayage, largeur, hauteur, accent, pastille or (20, 20, 20))
    if barre > 0:
        # Rectangle (dessin ASS) ancre a gauche, dont la largeur grandit de 1 % a 100 % pendant toute la video.
        lignes.append(
            f"Dialogue: 3,{_horodatage_ass(0)},{_horodatage_ass(barre)},Barre,,0,0,0,,"
            f"{{\\an7\\pos(0,{hauteur - hauteur_barre})\\fscx1\\t(0,{int(barre * 1000)},\\fscx100)\\p1}}"
            f"m 0 0 l {largeur} 0 {largeur} {hauteur_barre} 0 {hauteur_barre}"
        )
    with open(chemin, "w", encoding="utf-8") as fichier:
        fichier.write("\n".join(lignes) + "\n")


# --------------------------------------------------------------------------- rendu

def ecrire_degrade(chemin: str, largeur: int, hauteur: int) -> None:
    """Degrade sombre (transparent en haut, noir a 50 % en bas) qui occupe le bas de la video : les sous-titres restent lisibles sans gros contour."""
    from PIL import Image
    h = max(2, int(hauteur * (0.40 if hauteur > largeur else 0.34)))
    colonne = Image.new("L", (1, h))
    for y in range(h):
        x = y / (h - 1)
        colonne.putpixel((0, y), int(255 * 0.50 * (x * x * (3 - 2 * x)) ** 1.15))
    alpha = colonne.resize((largeur, h))
    image = Image.new("RGBA", (largeur, h), (0, 0, 0, 0))
    image.putalpha(alpha)
    image.save(chemin, format="PNG")


def _chemin_filtre(chemin: str) -> str:
    return chemin.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def sur_grille(segments: list) -> list:
    """
    Segments recales sur la grille des images de la video montee (une image tous les 1/FPS s) : image et son sont alors coupes
    exactement aux memes instants (un nombre entier d'images, un nombre entier d'echantillons), donc ne se decalent jamais l'un
    de l'autre, meme apres des dizaines de coupes.
    """
    recales = []
    for debut, fin in segments:
        a, b = round(debut * FPS) / FPS, round(fin * FPS) / FPS
        if b > a:
            recales.append((a, b))
    return recales


def calques_zoom(zooms: list, secousses: list) -> list:
    """
    Zooms en SAUT NET (aucune transition : on passe d'un coup de 100 % a 100 % + amplitude, puis on revient d'un coup), toujours centres.
    Renvoie [(amplitude, [(debut, fin)...], secousse)] : un calque par amplitude (du plus faible au plus fort : le plus fort l'emporte
    quand deux fenetres se chevauchent), puis le calque des secousses (cadre un peu agrandi qui tremble sur les coupes concernees).
    """
    par_amplitude = {}
    for fenetre in zooms or []:
        debut, fin, amplitude = fenetre[:3]
        if fin - debut > 0.05 and amplitude > 0.005:
            par_amplitude.setdefault(round(amplitude, 3), []).append((debut, fin))
    calques = [(amplitude, sorted(par_amplitude[amplitude]), False) for amplitude in sorted(par_amplitude)]
    if secousses:
        calques.append((0.06, sorted(secousses), True))      # une secousse a besoin d'un peu de marge d'image
    return calques


def expression_zoom(zooms: list) -> str:
    """
    Facteur de zoom (expression ffmpeg en fonction du temps t) : 1, plus une bosse douce par fenetre (debut, fin, amplitude), ou un
    saut franc sans transition si la fenetre porte un quatrieme element « sec » (cadrage alterne a chaque coupe).
    """
    termes = []
    for fenetre in zooms:
        a, b, amp = fenetre[:3]
        if len(fenetre) > 3 and fenetre[3] == "sec":
            termes.append(f"{amp:.3f}*between(t,{a:.2f},{b:.2f})")
        elif len(fenetre) > 3 and fenetre[3] == "punch":
            termes.append(f"{amp:.3f}*between(t,{a:.2f},{b:.2f})*max(0,1-(t-{a:.2f})/{max(0.05, b - a):.2f})")
        else:
            termes.append(f"{amp:.3f}*between(t,{a:.2f},{b:.2f})*min(1,(t-{a:.2f})/0.20)*min(1,({b:.2f}-t)/0.35)")
    return "1+" + "+".join(termes)


def rendre(source: str, infos: dict, segments: list, sortie: str, format_sortie: str, fichier_ass: str = None,
           musique: str = None, progression=None, zooms: list = None, visage_x: float = None, illustrations: list = None,
           transitions: dict = None, bruitages: list = None, panneau: tuple = None, degrade: bool = False, rapide: bool = False, nettoyage: str = "") -> None:
    """
    Assemble les segments de `source`, recadre (en vertical, centre sur le visage si visage_x est connu : 0 = bord gauche, 1 = bord
    droit), applique les zooms (debut, fin, amplitude) sur la chronologie du montage, incruste les illustrations
    (illustrations : [{"debut", "fin", "chemin", "mode"}], temps du montage, mode « plein » ecran ou « incrust » en cadre), puis les
    sous-titres, mixe la musique (baisse sous la voix) et encode. Une illustration marquee « partage » passe en ecran coupe (vertical) :
    panneau uni de couleur `panneau` en haut (la ou s'affiche l'illustration), vous en bas, recadre sur le haut du corps. transitions : {"flash": [(debut, fin)], "glitch": [...], "secousse": [...]}
    (temps du montage) appliquees sur les coupes ; bruitages : [{"t", "fichier", "volume"}] mixes par-dessus la voix ; nettoyage :
    filtre contre le bruit de fond applique a la voix seule, avant la musique (voir filtre_nettoyage).
    """
    segments = sur_grille(segments)
    if not segments:
        raise ErreurMontage("Il ne reste rien à monter (tout a été coupé).")
    dossier = os.path.dirname(sortie)
    # Coupes faites par filtres (image ET son sur la meme source, aux memes instants, a l'image et a l'echantillon pres) : l'ancienne
    # lecture par morceaux demarrait l'image a l'image-cle precedente et le son a l'instant exact, ce qui les decalait.
    n = len(segments)
    decoupe = []
    if n == 1:
        decoupe.append(f"[0:v]fps={FPS}:start_time=0,trim=start={segments[0][0]:.2f}:end={segments[0][1]:.2f},setpts=PTS-STARTPTS[vc]")
    else:
        decoupe.append(f"[0:v]fps={FPS}:start_time=0,split={n}" + "".join(f"[c{i}]" for i in range(n)))
        decoupe += [f"[c{i}]trim=start={a:.2f}:end={b:.2f},setpts=PTS-STARTPTS[d{i}]" for i, (a, b) in enumerate(segments)]
        decoupe.append("".join(f"[d{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vc]")
    if infos["audio"]:
        if n == 1:
            decoupe.append(f"[0:a]aresample=48000:async=1:first_pts=0,atrim=start={segments[0][0]:.2f}:end={segments[0][1]:.2f},asetpts=PTS-STARTPTS[ac]")
        else:
            decoupe.append("[0:a]aresample=48000:async=1:first_pts=0,asplit=" + str(n) + "".join(f"[e{i}]" for i in range(n)))
            decoupe += [f"[e{i}]atrim=start={a:.2f}:end={b:.2f},asetpts=PTS-STARTPTS[f{i}]" for i, (a, b) in enumerate(segments)]
            decoupe.append("".join(f"[f{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[ac]")

    vertical = format_sortie == "vertical"
    largeur, hauteur = (1080, 1920) if vertical else (1920, 1080)
    portrait_source = infos["hauteur"] > infos["largeur"]
    if vertical:
        if portrait_source:
            recadrage = f"scale={largeur}:{hauteur}:force_original_aspect_ratio=increase,crop={largeur}:{hauteur}"
        elif visage_x is not None:
            recadrage = f"crop=w=ih*9/16:h=ih:x='max(0,min(iw-ow,{visage_x:.4f}*iw-ow/2))':y=0,scale={largeur}:{hauteur}"
        else:
            recadrage = f"crop=ih*9/16:ih,scale={largeur}:{hauteur}"
    else:
        recadrage = f"scale={largeur}:{hauteur}:force_original_aspect_ratio=decrease,pad={largeur}:{hauteur}:(ow-iw)/2:(oh-ih)/2:black"
    filtre_video = f"[vc]{recadrage},setsar=1"
    transitions = transitions or {}
    secousses = transitions.get("secousse") or []
    calques = calques_zoom(zooms, secousses)
    if calques:
        # Le cadre est copie une fois par niveau de zoom ; chaque copie agrandie et recadree au centre prend la place du cadre normal dans ses fenetres.
        filtre_video += f",split={len(calques) + 1}[zb]" + "".join(f"[zs{k}]" for k in range(len(calques)))
        parties_zoom, courant = [], "zb"
        for k, (amplitude, fenetres, secousse) in enumerate(calques):
            activation = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in fenetres)
            parties_zoom.append(f"[zs{k}]scale=w=trunc({largeur}*{1 + amplitude:.3f}/2)*2:h=trunc({hauteur}*{1 + amplitude:.3f}/2)*2,crop={largeur}:{hauteur}[zc{k}]")
            if secousse:
                decalage_x = "+".join(f"between(t,{a:.2f},{b:.2f})*{24 if vertical else 30}*sin(70*(t-{a:.2f}))*(1-(t-{a:.2f})/{max(0.05, b - a):.2f})" for a, b in fenetres)
                decalage_y = "+".join(f"between(t,{a:.2f},{b:.2f})*{18 if vertical else 20}*cos(85*(t-{a:.2f}))*(1-(t-{a:.2f})/{max(0.05, b - a):.2f})" for a, b in fenetres)
                parties_zoom[-1] = (f"[zs{k}]scale=w=trunc({largeur}*{1 + amplitude:.3f}/2)*2:h=trunc({hauteur}*{1 + amplitude:.3f}/2)*2[zc{k}]")
                parties_zoom.append(f"[{courant}][zc{k}]overlay=x='(W-w)/2+{decalage_x}':y='(H-h)/2+{decalage_y}':enable='{activation}'[zo{k}]")
            else:
                parties_zoom.append(f"[{courant}][zc{k}]overlay=x=0:y=0:enable='{activation}'[zo{k}]")
            courant = f"zo{k}"
        filtre_video += ";" + ";".join(parties_zoom) + f";[{courant}]null"
    if transitions.get("flash"):
        filtre_video += ",drawbox=x=0:y=0:w=iw:h=ih:color=white@0.55:t=fill:enable='" + "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in transitions["flash"]) + "'"
    if transitions.get("glitch"):
        filtre_video += ",rgbashift=rh=-12:bh=12:rv=5:bv=-5:enable='" + "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in transitions["glitch"]) + "'"
    etiquette, parties = "v0", [filtre_video + "[v0]"]
    partages = [(i["debut"], i["fin"]) for i in (illustrations or []) if i.get("partage")] if vertical else []
    demi = hauteur // 2
    if partages:
        activation = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in partages)
        couleur_panneau = "0x%02X%02X%02X" % tuple(panneau or (243, 241, 236))
        parties += [
            "[v0]split=2[vp][vq]",
            f"[vq]crop={largeur}:{demi}:0:{int(hauteur * PART_HAUT_PARTAGE)}[vb]",
            f"color=c={couleur_panneau}:s={largeur}x{demi}:r={FPS}:d={duree_montee(segments):.3f}[pn]",
            f"[vp][pn]overlay=x=0:y=0:enable='{activation}'[vs1]",
            f"[vs1][vb]overlay=x=0:y={demi}:enable='{activation}'[vs]",
        ]
        etiquette = "vs"
    premiere_image = 2 if musique else 1
    images = []
    for k, illustration in enumerate(illustrations or []):
        debut_i, fin_i = illustration["debut"], illustration["fin"]
        duree_i = max(0.5, fin_i - debut_i)
        genre_entree = "video" if illustration.get("video") else "sequence" if illustration.get("sequence") else "image"
        images.append((illustration["sequence"] if genre_entree == "sequence" else illustration["chemin"], duree_i, genre_entree))
        carte = illustration.get("mode") == "carte"
        partage = bool(illustration.get("partage")) and vertical
        if carte:
            # Carte graphique (PNG transparent a sa taille) : elle « pope » a l'arrivee (de 82 a 100 % en 0,28 s) avant le fondu.
            mise = "scale=w='trunc(iw*(0.82+0.18*min(1,t/0.28))/2)*2':h=-2:eval=frame:flags=bilinear"
            x = "(W-w)/2"
            fraction_bas = 0.65 if vertical else 0.82
            y = {"haut": "H*0.07", "centre": "(H-h)/2", "bas": f"H*{fraction_bas}-h"}.get(illustration.get("place"), "H*0.07")
            if partage:      # centree dans la moitie haute, reduite si elle est plus haute que le panneau
                mise = f"scale='min(iw,{int(largeur * 0.926)})':'min(ih,{int(hauteur * 0.458)})':force_original_aspect_ratio=decrease," + mise
                y = f"({demi}-h)/2"
            elif not vertical:
                # En horizontal, la personne est au centre : la carte va sur le cote (a droite ; en bas, a gauche, au-dessus des sous-titres),
                # reduite si elle est trop haute.
                place = illustration.get("place")
                mise = f"scale='min(iw,{int(largeur * 0.36)})':'min(ih,{int(hauteur * 0.50)})':force_original_aspect_ratio=decrease," + mise
                x = "W*0.185-w/2" if place == "bas" else "W*0.815-w/2"
                y = {"haut": "H*0.07", "centre": "(H-h)/2", "bas": "H*0.77-h"}.get(place, "H*0.07")
        elif partage:
            mise = f"scale={int(largeur * 0.86)}:{int(hauteur * 0.42)}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=iw+16:ih+16:8:8:white"
            x, y = "(W-w)/2", f"({demi}-h)/2"
        elif illustration.get("mode") == "plein":
            mise = f"scale={largeur}:{hauteur}:force_original_aspect_ratio=increase,crop={largeur}:{hauteur}"
            x, y = "0", "0"
        else:
            # Largeur ET hauteur bornees : un enregistrement d'ecran de telephone (tres haut) reste entier dans le cadre.
            mise = f"scale={int(largeur * 0.78)}:{int(hauteur * 0.62)}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=iw+16:ih+16:8:8:white"
            x, y = "(W-w)/2", ("H*0.10" if vertical else "H*0.08")
        # Un plan video est coupe a la duree voulue, remis a zero puis decale a son instant ; une image fixe l'est par son -t d'entree.
        depart = f"fps={FPS},trim=duration={duree_i:.3f},setpts=PTS-STARTPTS," if illustration.get("video") else ""
        if genre_entree == "sequence":      # carte animee : ses images s'enchainent puis la derniere reste affichee jusqu'a la fin
            depart = f"fps={FPS},tpad=stop_mode=clone:stop_duration={duree_i:.3f},trim=duration={duree_i:.3f},setpts=PTS-STARTPTS,"
        parties.append(
            f"[{premiere_image + k}:v]{depart}format=rgba,{mise},fade=t=in:st=0:d=0.25:alpha=1,fade=t=out:st={max(0.0, duree_i - 0.25):.2f}:d=0.25:alpha=1,"
            f"setpts=PTS+{debut_i:.3f}/TB[i{k}]"
        )
        parties.append(f"[{etiquette}][i{k}]overlay=x={x}:y={y}:enable='between(t,{debut_i:.3f},{fin_i:.3f})'[v{k + 1}]")
        etiquette = f"v{k + 1}"
    if degrade:
        chemin_degrade = os.path.join(dossier, f"degrade-{uuid.uuid4().hex[:6]}.png")
        ecrire_degrade(chemin_degrade, largeur, hauteur)
        images.append((chemin_degrade, duree_montee(segments) + 1.0, "image"))
        parties.append(f"[{premiere_image + len(images) - 1}:v]format=rgba[dg]")
        parties.append(f"[{etiquette}][dg]overlay=x=0:y=H-h[vdg]")
        etiquette = "vdg"
    if fichier_ass:
        parties.append(f"[{etiquette}]ass='{_chemin_filtre(fichier_ass)}':fontsdir='{_chemin_filtre(DOSSIER_POLICES)}'[v]")
    else:
        parties.append(f"[{etiquette}]null[v]")
    filtre_video = ";".join(parties)

    commande = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-progress", "pipe:1", "-nostats",
                "-i", source]
    if musique:
        commande += ["-stream_loop", "-1", "-i", musique]
    for chemin_image, duree_image, genre_entree in images:
        if genre_entree == "sequence":
            commande += ["-f", "concat", "-safe", "0", "-i", chemin_image]
        elif genre_entree == "video":
            commande += ["-i", chemin_image]
        else:
            commande += ["-loop", "1", "-framerate", str(FPS), "-t", f"{duree_image:.3f}", "-i", chemin_image]
    bruitages = bruitages or []
    sons_distincts = sorted({b["fichier"] for b in bruitages})
    premier_son = premiere_image + len(images)
    for fichier_son in sons_distincts:
        commande += ["-i", fichier_son]
    etiquette_audio = "ab" if bruitages else "a"
    # Avec des bruitages (stereo), la voix passe aussi en stereo AVANT la normalisation : sinon un son source mono perdrait 3 dB au mixage.
    stereo = ",aformat=channel_layouts=stereo" if bruitages else ""
    propre = f",{nettoyage}" if nettoyage else ""
    if infos["audio"] and musique:
        filtre_audio = (f"[ac]aresample=48000{stereo}{propre},asplit=2[v1][v2];[1:a]aresample=48000,volume=0.30[m];"
                        "[m][v1]sidechaincompress=threshold=0.04:ratio=9:attack=30:release=600[md];"
                        f"[v2][md]amix=inputs=2:duration=first:dropout_transition=0,loudnorm=I=-16:TP=-1.5:LRA=11[{etiquette_audio}]")
    elif infos["audio"]:
        filtre_audio = f"[ac]aresample=48000{stereo}{propre},loudnorm=I=-16:TP=-1.5:LRA=11[{etiquette_audio}]"
    elif musique:
        filtre_audio = f"[1:a]aresample=48000,volume=0.5[{etiquette_audio}]"
    else:
        filtre_audio = ""
    if bruitages:
        # Chaque bruitage est retarde a son instant puis mixe, sans changer le volume de la voix (normalisee avant).
        parties_audio = [filtre_audio] if filtre_audio else []
        emplois = {}
        for i, b in enumerate(bruitages):
            emplois.setdefault(b["fichier"], []).append(i)
        etiquettes = []
        for k, fichier_son in enumerate(sons_distincts):
            n = len(emplois[fichier_son])
            sources = [f"fx{k}_{j}" for j in range(n)]
            entree = f"[{premier_son + k}:a]aresample=48000,aformat=channel_layouts=stereo"
            parties_audio.append(entree + (f",asplit={n}" + "".join(f"[{x}]" for x in sources) if n > 1 else f"[{sources[0]}]"))
            for j, i in enumerate(emplois[fichier_son]):
                ms = int(max(0.0, bruitages[i]["t"]) * 1000)
                parties_audio.append(f"[{sources[j]}]volume={bruitages[i]['volume']:.2f},adelay={ms}|{ms}[sx{i}]")
                etiquettes.append(f"[sx{i}]")
        base = "[ab]" if filtre_audio else ""
        parties_audio.append(f"{base}{''.join(etiquettes)}amix=inputs={len(etiquettes) + (1 if filtre_audio else 0)}:duration={'first' if filtre_audio else 'longest'}:"
                             "dropout_transition=0:normalize=0[a]")
        filtre_audio = ";".join(parties_audio)
    graphe = ";".join(decoupe) + ";" + filtre_video + (";" + filtre_audio if filtre_audio else "")
    fichier_graphe = None
    if len(graphe) > 24000:      # beaucoup de coupes : le graphe est trop long pour la ligne de commande (Windows : 32 000 caracteres)
        fichier_graphe = os.path.join(dossier, f"graphe-{uuid.uuid4().hex[:6]}.txt")
        with open(fichier_graphe, "w", encoding="utf-8") as f:
            f.write(graphe)
        commande += ["-filter_complex_script", fichier_graphe, "-map", "[v]"]
    else:
        commande += ["-filter_complex", graphe, "-map", "[v]"]
    if filtre_audio:
        commande += ["-map", "[a]", "-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    commande += ["-c:v", "libx264", "-preset", "ultrafast" if rapide else "veryfast", "-crf", "30" if rapide else "23", "-pix_fmt", "yuv420p", "-r", str(FPS),
                 "-t", f"{duree_montee(segments):.3f}", "-movflags", "+faststart", sortie]

    total = duree_montee(segments)
    processus = subprocess.Popen(commande, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    erreurs = []
    lecteur = threading.Thread(target=lambda: erreurs.append(processus.stderr.read()), daemon=True)
    lecteur.start()
    for ligne in processus.stdout:
        if ligne.startswith("out_time_us=") and progression and total:
            try:
                progression(min(1.0, int(ligne.split("=")[1]) / 1_000_000 / total))
            except ValueError:
                pass
    processus.wait()
    lecteur.join(timeout=5)
    if fichier_graphe:
        try:
            os.remove(fichier_graphe)
        except OSError:
            pass
    if processus.returncode != 0 or not os.path.exists(sortie):
        detail = (erreurs[0] if erreurs else "")[-400:]
        raise ErreurMontage(f"Le rendu de la vidéo a échoué. {detail}".strip())


# --------------------------------------------------------------------------- style tendance : zooms, cadrage sur le visage

MAX_ZOOMS = 40
ECART_MINI_ZOOM = 3.2           # secondes entre deux zooms automatiques
DUREE_ZOOM = 2.4
AMPLITUDES_ZOOM = (0.10, 0.10)  # saut net de 100 % a 110 %
FORCE_ZOOM = {"leger": 0.10, "fort": 0.20}
EFFETS_DEFAUT = {"zooms": True, "mots": True, "accroche": True, "barre": True, "visage": True}
PART_HAUT_PARTAGE = 0.13        # en ecran coupe, la moitie basse montre le cadre vertical a partir de 13 % de sa hauteur (visage et epaules)


def calculer_zooms(phrases: list, duree: float, mots_cles=()) -> list:
    """
    Fenetres de zoom automatiques (debut, fin, amplitude) sur la chronologie du montage : au debut de certaines phrases, jamais
    pendant l'accroche (1,5 premiere seconde), espacees d'au moins ECART_MINI_ZOOM (davantage sur une longue video), en privilegiant
    les phrases qui contiennent un mot-cle. Alternance de zooms legers et plus marques.
    """
    if duree < 6:
        return []
    cles = {_normaliser(m) for m in mots_cles}
    espacement = max(ECART_MINI_ZOOM, duree / MAX_ZOOMS)
    candidats = []
    for p in phrases:
        if p["fin"] - p["debut"] < 1.0 or p["debut"] < 1.5 or p["debut"] > duree - 1.0:
            continue
        a_cle = any(_normaliser(m) in cles for m in p["texte"].split()) if cles else False
        candidats.append((0 if a_cle else 1, p))
    choisis = []
    for _, p in sorted(candidats, key=lambda c: (c[0], c[1]["debut"])):
        if len(choisis) >= MAX_ZOOMS:
            break
        if all(abs(p["debut"] - c["debut"]) >= espacement for c in choisis):
            choisis.append(p)
    choisis.sort(key=lambda p: p["debut"])
    return [(p["debut"], min(p["debut"] + DUREE_ZOOM, p["fin"] + 0.4, duree), AMPLITUDES_ZOOM[i % 2]) for i, p in enumerate(choisis)]


PROMPT_VISAGE = (
    "Pour chacune de ces {n} images (extraites d'une meme video), donne la position horizontale du centre du visage de la personne "
    "qui parle, entre 0 (bord gauche de l'image) et 1 (bord droit). Mets null si aucun visage n'est visible. Reponds uniquement "
    "par un tableau JSON de {n} valeurs, par exemple [0.42, 0.45, null]."
)


def position_visage(source: str, infos: dict, dossier: str):
    """Position horizontale moyenne du visage (0 a 1, mediane de 3 images) pour cadrer le format vertical ; None si introuvable."""
    try:
        from google import genai
        from google.genai import types

        cle = os.getenv("GEMINI_API_KEY")
        if not cle or infos["duree"] < 3:
            return None
        parties = []
        for rang, fraction in enumerate((0.2, 0.5, 0.8)):
            image = os.path.join(dossier, f"visage-{rang}.jpg")
            resultat = _lancer([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{infos['duree'] * fraction:.2f}", "-i", source,
                                "-frames:v", "1", "-vf", "scale=512:-2", "-q:v", "5", image], 120)
            if resultat.returncode == 0 and os.path.exists(image):
                with open(image, "rb") as fichier:
                    parties.append(types.Part.from_bytes(data=fichier.read(), mime_type="image/jpeg"))
        if not parties:
            return None
        client = genai.Client(api_key=cle)
        reponse = client.models.generate_content(
            model=MODELE_TRANSCRIPTION, contents=parties + [PROMPT_VISAGE.format(n=len(parties))],
            config=types.GenerateContentConfig(temperature=0, response_mime_type="application/json"),
        )
        valeurs = sorted(float(v) for v in _json_depuis_texte(reponse.text) if isinstance(v, (int, float)) and 0 <= v <= 1)
        return max(0.15, min(0.85, valeurs[len(valeurs) // 2])) if valeurs else None
    except Exception:
        return None


# --------------------------------------------------------------------------- revision : conversions de temps et actions

def montage_vers_source(instant: float, segments: list, fin_de_plage: bool = False) -> float:
    """Instant du montage -> instant de la video d'origine (borne au debut/fin du montage)."""
    cumul = 0.0
    for debut, fin in segments:
        longueur = fin - debut
        if instant < cumul + longueur or (fin_de_plage and instant <= cumul + longueur):
            return debut + max(0.0, instant - cumul)
        cumul += longueur
    return segments[-1][1] if segments else 0.0


def soustraire_intervalles(segments: list, retirer: list) -> list:
    """Segments sans les intervalles retires (en temps de la video d'origine)."""
    restants = []
    for debut, fin in segments:
        morceaux = [(debut, fin)]
        for r_debut, r_fin in retirer:
            suivants = []
            for m_debut, m_fin in morceaux:
                if r_fin <= m_debut or r_debut >= m_fin:
                    suivants.append((m_debut, m_fin))
                    continue
                if r_debut > m_debut:
                    suivants.append((m_debut, r_debut))
                if r_fin < m_fin:
                    suivants.append((r_fin, m_fin))
            morceaux = suivants
        restants += morceaux
    return [(a, b) for a, b in restants if b - a >= DUREE_MINI_SEGMENT]


def _mmss(secondes: float) -> str:
    secondes = int(round(max(0.0, secondes)))
    return f"{secondes // 60}:{secondes % 60:02d}"


def appliquer_actions(sortie: dict, actions: list) -> tuple:
    """
    Applique les actions issues des notes de revision (temps en secondes sur le montage actuel) a une COPIE de l'etat d'une sortie.
    Renvoie (nouvel etat, resume des modifications, motifs des actions refusees). Les temps sont tous convertis avec le montage
    de depart avant la premiere modification, pour que les notes restent coherentes entre elles.
    """
    segments_depart = list(sortie["segments"])
    segments = list(segments_depart)
    effets = copy.deepcopy(sortie["effets"])
    phrases = copy.deepcopy(sortie["phrases"])
    duree = duree_montee(segments_depart)
    resume, refus = [], []
    for action in actions:
        genre = action.get("type")
        debut_m = max(0.0, min(float(action.get("debut") or 0), duree))
        fin_m = max(0.0, min(float(action.get("fin") or 0), duree))
        debut_s = montage_vers_source(debut_m, segments_depart)
        fin_s = montage_vers_source(fin_m, segments_depart, True)
        texte = " ".join(str(action.get("texte") or "").split())
        if genre == "couper":
            if fin_m - debut_m < 0.2:
                refus.append(f"Coupe trop courte à {_mmss(debut_m)}.")
                continue
            restants = soustraire_intervalles(segments, [(debut_s, fin_s)])
            if not restants:
                refus.append("Cette coupe retirerait toute la vidéo.")
                continue
            segments = restants
            resume.append(f"Coupé de {_mmss(debut_m)} à {_mmss(fin_m)}")
        elif genre == "zoom":
            if fin_m - debut_m < 0.5:
                fin_s = min(debut_s + 2.5, segments_depart[-1][1])
            effets["zoom_manuel"].append((debut_s, min(fin_s, debut_s + 8.0), FORCE_ZOOM.get(action.get("force"), FORCE_ZOOM["leger"])))
            resume.append(f"Zoom ajouté à {_mmss(debut_m)}")
        elif genre == "sans_zoom":
            effets["sans_zoom"].append((debut_s, max(fin_s, debut_s + 0.5)))
            effets["zoom_manuel"] = [z for z in effets["zoom_manuel"] if z[1] <= debut_s or z[0] >= max(fin_s, debut_s + 0.5)]
            resume.append(f"Zoom retiré vers {_mmss(debut_m)}")
        elif genre == "titre":
            if not texte:
                refus.append("Titre sans texte.")
                continue
            effets["titres"].append((debut_s, debut_s + (max(fin_s - debut_s, 0) if fin_m - debut_m >= 1.0 else 3.0), texte[:80]))
            resume.append(f"Titre ajouté à {_mmss(debut_m)} : « {texte[:50]} »")
        elif genre == "mot_en_gros":
            mots = [_normaliser(m) for m in texte.split() if _normaliser(m)]
            if not mots:
                refus.append("Mot à mettre en valeur introuvable dans la note.")
                continue
            effets["mots_gros"] = sorted(set(effets["mots_gros"]) | set(mots))
            resume.append("Mis en valeur : " + ", ".join(texte.split()))
        elif genre in ("trait_entoure", "trait_souligne", "trait_fleche"):
            mot = traits_main.nettoyer_mot(texte)
            if not mot:
                refus.append(f"Trait sans mot à écrire à {_mmss(debut_m)}.")
                continue
            effets.setdefault("traits_manuels", []).append((debut_s, mot, genre[len("trait_"):]))
            effets["sans_trait"] = [(a, b) for a, b in effets.get("sans_trait", []) if not a - traits_main.DUREE_TRAIT < debut_s < b]
            resume.append(f"{traits_main.NOMS_GENRES[genre[len('trait_'):]]} : « {mot} » à {_mmss(debut_m)}")
        elif genre == "sans_trait":
            fin_s = max(fin_s, debut_s + 1.0)
            effets.setdefault("sans_trait", []).append((debut_s, fin_s))
            effets["traits_manuels"] = [(d, t, g) for d, t, g in effets.get("traits_manuels", []) if not (d < fin_s and d + traits_main.DUREE_TRAIT > debut_s)]
            resume.append(f"Trait retiré à {_mmss(debut_m)}")
        elif genre == "corriger_texte":
            ancien = " ".join(str(action.get("ancien") or "").split())
            if not ancien or not texte:
                refus.append("Correction de sous-titre incomplète.")
                continue
            motif = re.compile(re.escape(ancien), re.IGNORECASE)
            proches = sorted((p for p in phrases if motif.search(p["texte"])), key=lambda p: abs((p["debut"] + p["fin"]) / 2 - debut_s))
            if not proches or abs((proches[0]["debut"] + proches[0]["fin"]) / 2 - debut_s) > 15:
                refus.append(f"Texte « {ancien} » introuvable près de {_mmss(debut_m)}.")
                continue
            appliquer_texte(proches[0], motif.sub(lambda _: texte, proches[0]["texte"], count=1))
            resume.append(f"Sous-titre corrigé : « {ancien} » devient « {texte} »")
        else:
            refus.append("Action non reconnue.")
    nouvel = {**sortie, "segments": segments, "effets": effets, "phrases": phrases}
    return nouvel, resume, refus


TRANSITIONS = {"aucune": "Aucune", "melange": "Variées (flash, zoom, balayage, glitch, secousse)", "flash": "Flash blanc", "zoom": "Zoom-punch", "balayage": "Balayage de couleur",
               "glitch": "Glitch", "secousse": "Secousse"}
_DUREE_TRANSITION = {"flash": 0.12, "zoom": 0.35, "balayage": motion_design.DUREE_BALAYAGE, "glitch": 0.20, "secousse": 0.30}
_ORDRE_MELANGE = ("flash", "zoom", "balayage", "glitch", "secousse")
ECART_MINI_TRANSITION = 1.5
MAX_TRANSITIONS = 60
VOLUMES_SONS = {"whoosh": 0.50, "swoosh": 0.42, "pop": 0.70, "impact": 0.65, "clic": 0.60}
SONS_ZOOM = {"aucun": "Aucun", "discret": "Discret (zooms marqués seulement)", "marque": "Sur tous les zooms"}
AMPLITUDE_ZOOM_MARQUE = 0.15       # un zoom de cette amplitude ou plus est « marque » (les zooms automatiques sont tous a 0,10 : seuls les zooms « fort » demandes a la main sont marques)


def fenetres_transitions(segments: list, mode: str, duree: float) -> dict:
    """
    Fenetres (debut, fin) du montage ou placer un effet de transition sur une coupe : {"flash": [...], "zoom": [...], "glitch": [...],
    "secousse": [...]}. Pas plus d'une transition toutes les ECART_MINI_TRANSITION secondes, pour ne pas surcharger.
    """
    resultat = {cle: [] for cle in _ORDRE_MELANGE}
    if mode not in TRANSITIONS or mode == "aucune":
        return resultat
    cumul, derniere, total = 0.0, -10.0, 0
    for rang, (debut, fin) in enumerate(segments):
        if rang > 0 and cumul - derniere >= ECART_MINI_TRANSITION and total < MAX_TRANSITIONS and cumul < duree - 0.3:
            genre = _ORDRE_MELANGE[total % len(_ORDRE_MELANGE)] if mode == "melange" else mode
            if genre == "balayage":      # la coupe est au milieu du balayage : l'image change pendant que la bande recouvre l'ecran
                resultat[genre].append((max(0.0, cumul - 0.22), min(cumul + _DUREE_TRANSITION[genre] - 0.22, duree)))
            else:
                resultat[genre].append((cumul, min(cumul + _DUREE_TRANSITION[genre], duree)))
            derniere, total = cumul, total + 1
        cumul += fin - debut
    return resultat


def evenements_sons(zooms: list, titres: list, illustrations: list, accroche: bool, fenetres: dict, sons_zoom: str = "discret") -> list:
    """
    Bruitages a poser sur le montage : [{"t", "fichier", "volume", "son"}] (temps du montage). Un « swoosh » sur les zooms (sons_zoom : « discret »
    = seulement les zooms marques, « marque » = tous, « aucun » = jamais), qui demarre un peu avant le zoom pour culminer avec lui, un « pop »
    sur chaque titre et illustration, un impact sur l'accroche, un son adapte a chaque transition. Au plus un son tous les 0,25 s.
    """
    brut = []
    for fenetre in zooms:
        if (len(fenetre) == 3 or fenetre[3] == "doux") and (sons_zoom == "marque" or (sons_zoom == "discret" and fenetre[2] >= AMPLITUDE_ZOOM_MARQUE)):
            brut.append((max(0.0, fenetre[0] - 0.10), "swoosh"))
    brut += [(t[0], "pop") for t in titres]
    brut += [(i["debut"], "pop") for i in illustrations]
    if accroche:
        brut.append((0.25, "impact"))
    for genre, son in (("flash", "clic"), ("zoom", "whoosh"), ("balayage", "whoosh"), ("glitch", "clic"), ("secousse", "impact")):
        brut += [(a, son) for a, _ in fenetres.get(genre, [])]
    evenements, dernier = [], -1.0
    for t, nom in sorted(brut):
        if t - dernier < 0.25:
            continue
        evenements.append({"t": round(t, 3), "son": nom, "fichier": sons.chemin_son(nom), "volume": VOLUMES_SONS[nom]})
        dernier = t
    return evenements[:80]


def _instant_montage(instant: float, segments: list, duree: float) -> float:
    """Instant de la video d'origine -> instant du montage ; un instant dans une partie coupee tombe sur la jonction, apres la fin sur la duree."""
    resultat = _remapper(instant, segments, True)
    return duree if resultat is None else resultat


def zooms_du_rendu(sortie: dict, phrases_montage: list, duree: float) -> list:
    """Fenetres de zoom (chronologie du montage) : automatiques sauf zones « sans zoom », plus les zooms demandes a la main."""
    effets, segments = sortie["effets"], sortie["segments"]
    if effets.get("alterne"):
        # Cadrage alterne a chaque coupe : un morceau sur deux est legerement zoome, sans transition (rythme « jump cut »).
        zooms, cumul = [], 0.0
        for rang, (debut, fin) in enumerate(segments):
            if rang % 2 == 1:
                zooms.append((cumul, cumul + fin - debut, 0.10, "sec"))
            cumul += fin - debut
        for debut, fin, amplitude in effets["zoom_manuel"]:
            a, b = _remapper(debut, segments, True), _remapper(fin, segments, False)
            if a is not None and b is not None and b - a >= 0.4:
                zooms.append((a, min(b, duree), amplitude))
        return sorted(zooms)
    interdits = []
    for debut, fin in effets["sans_zoom"]:
        a, b = _remapper(debut, segments, True), _remapper(fin, segments, False)
        if a is not None and b is not None:
            interdits.append((a, b))
    zooms = []
    if effets["actif"]["zooms"]:
        zooms = [z for z in calculer_zooms(phrases_montage, duree, list(effets["mots_cles"]) + list(effets["mots_gros"]))
                 if not any(z[0] < b and z[1] > a for a, b in interdits)]
    for debut, fin, amplitude in effets["zoom_manuel"]:
        a, b = _remapper(debut, segments, True), _remapper(fin, segments, False)
        if a is not None and b is not None and b - a >= 0.4:
            zooms = [z for z in zooms if not (z[0] < b and z[1] > a)] + [(a, min(b, duree), amplitude)]
    return sorted(zooms)[:MAX_ZOOMS + 10]


def plan_effets(sortie: dict) -> dict:
    """
    Tout ce qui est applique a une sortie, sur la chronologie du MONTAGE (apres coupes) : zooms (y compris les « punch » des transitions),
    titres, illustrations, fenetres de transition, bruitages, et les reglages de sous-titres. Sert au rendu comme a l'apercu de l'editeur.
    """
    segments, effets = sortie["segments"], sortie["effets"]
    duree = duree_montee(segments)
    phrases_montage = phrases_sur_montage(sortie["phrases"], segments)
    zooms = zooms_du_rendu(sortie, phrases_montage, duree)
    titres = []
    for debut, fin, texte in effets["titres"]:
        a, b = _remapper(debut, segments, True), _remapper(fin, segments, False)
        if a is not None and b is not None and b - a >= 0.5:
            titres.append((a, b, texte))
    pop = effets["style"] == "tendance" and effets["actif"]["mots"]
    gros = {_normaliser(m) for m in list(effets["mots_cles"]) + list(effets["mots_gros"])} if pop else {_normaliser(m) for m in effets["mots_gros"]}
    barre = duree if effets["style"] == "tendance" and effets["actif"]["barre"] else 0.0
    titre = effets["titre"] if (effets["actif"]["accroche"] or sortie["mode"] == "shorts") else ""
    fenetres = fenetres_transitions(segments, effets.get("transition", "aucune"), duree)
    zooms = sorted(list(zooms) + [(a, b, 0.10, "punch") for a, b in fenetres["zoom"]])
    illustrations = []
    vertical = sortie["format"] == "vertical"
    for illustration in effets.get("illustrations", []):
        a, b = _instant_montage(illustration["debut"], segments, duree), _instant_montage(illustration["fin"], segments, duree)
        fichier = illustration.get("fichier_video") if illustration.get("kind") == "video" else illustration["fichier"]
        if b - a >= 0.5 and fichier and os.path.exists(fichier):
            mode, place = illustration.get("mode", "incrust"), illustration.get("place", "haut")
            partage = vertical and mode != "plein" and (bool(effets.get("partage")) or mode == "partage" or place == "partage")
            if mode == "partage":
                mode = "incrust"
            if place == "partage":
                place = "haut"
            sequence = illustration.get("sequence")
            illustrations.append({"id": illustration.get("id"), "debut": a, "fin": b, "chemin": fichier, "mode": mode, "video": illustration.get("kind") == "video",
                                  "place": place, "partage": partage, "sequence": sequence if sequence and os.path.exists(sequence) else None})
    bruitages = evenements_sons(zooms, titres, illustrations, effets["actif"]["accroche"] and bool(effets["titre"]), fenetres,
                                 effets.get("sons_zoom", "discret") if effets.get("sons_zoom") in SONS_ZOOM else "discret") if effets.get("bruitages") else []
    charte = charte_montage.nettoyer(effets.get("charte"))
    pastille = charte_montage.rgb(charte["principale"]) if pop and effets.get("pastille") else None
    traits = []
    if effets.get("traits") or effets.get("traits_manuels"):
        manuels = [(a, t, g) for a, t, g in ((_remapper(d, segments, True), t, g) for d, t, g in effets.get("traits_manuels", [])) if a is not None]
        retires = [(a, b) for a, b in ((_remapper(d, segments, True), _remapper(f, segments, False)) for d, f in effets.get("sans_trait", [])) if a is not None and b is not None]
        occupes = [(a, b) for a, b, _ in titres] + [(i["debut"], i["fin"]) for i in illustrations]
        traits = traits_main.planifier([m for p in phrases_montage for m in mots_chronometres(p)],
                                       {_normaliser(m) for m in list(effets["mots_cles"]) + list(effets["mots_gros"])}, manuels, retires, occupes, duree, bool(effets.get("traits")))
    fond, texte = charte_montage.rgb(charte["fond"]), charte_montage.rgb(charte["texte"])
    panneau = tuple(int(round(f + (t - f) * 0.06)) for f, t in zip(fond, texte))      # fond de la charte, tres legerement teinte : les cartes blanches ressortent
    return {"duree": duree, "phrases": phrases_montage, "zooms": zooms, "titres": titres, "pop": pop, "gros": gros, "barre": barre, "titre": titre, "pastille": pastille,
            "fenetres": fenetres, "illustrations": illustrations, "traits": traits, "titre_derriere": bool(effets.get("titre_derriere")), "bruitages": bruitages, "panneau": panneau, "editorial": bool(pop and effets.get("editorial")), "classique": bool(effets.get("classique")),
            "degrade": bool(pop and not effets.get("classique") and effets.get("st_position") != "milieu"),
            "st_position": effets.get("st_position") if effets.get("st_position") in POSITIONS_SOUS_TITRES else "bas",
            "st_taille": effets.get("st_taille") if effets.get("st_taille") in TAILLES_SOUS_TITRES else "normal",
            "nettoyage": bool(effets.get("nettoyage"))}


DUREE_APERCU_RAPIDE = 45.0


def segments_jusqua(segments: list, limite: float) -> list:
    """Les `limite` premieres secondes du MONTAGE (apres coupes) : les segments entiers, le dernier raccourci."""
    gardes, cumul = [], 0.0
    for debut, fin in segments:
        if cumul + (fin - debut) <= limite:
            gardes.append((debut, fin))
            cumul += fin - debut
            continue
        if limite - cumul > 0.2:
            gardes.append((debut, debut + (limite - cumul)))
        break
    return gardes


def _rendre_sortie(montage: dict, sortie: dict, suivi, limite: float = None) -> tuple:
    """
    Rend (ou re-rend) une sortie depuis la video d'origine et son etat (segments, effets, phrases) : (chemin du fichier, duree).
    Avec `limite` (secondes), apercu rapide : seul le debut du montage est rendu, avec le meme style mais un encodage plus leger.
    """
    sortie = dict(sortie, segments=sur_grille(sortie["segments"]))
    if limite:
        sortie = dict(sortie, segments=segments_jusqua(sortie["segments"], limite))
    infos, segments = montage["infos"], sortie["segments"]
    largeur, hauteur = (1080, 1920) if sortie["format"] == "vertical" else (1920, 1080)
    plan = plan_effets(sortie)
    duree, phrases_montage, barre, titre = plan["duree"], plan["phrases"], plan["barre"], plan["titre"]
    illustrations = list(plan["illustrations"])
    for trait in plan["traits"]:
        try:
            image, liste = traits_main.sequence(montage["dossier"], trait, largeur, hauteur, sortie["accent"])
        except Exception:
            montage["avertissement"] = "Les traits dessinés n'ont pas pu être ajoutés à cette vidéo."
            break
        illustrations.append({"id": None, "debut": trait["debut"], "fin": trait["fin"], "chemin": image, "sequence": liste, "mode": "plein", "video": False, "partage": False})
    chemin = os.path.join(montage["dossier"], f"{'apercu-rendu' if limite else 'montage'}-{uuid.uuid4().hex[:6]}-{sortie['numero']}.mp4")

    if sortie["effets"].get("habillage"):
        try:
            _habiller(montage, sortie, plan, chemin, suivi, limite)
            return chemin, duree
        except montage_habillage.ErreurHabillage as erreur:
            montage["avertissement"] = ((montage.get("avertissement") or "") + f" {erreur} Montage habituel à la place.").strip()
        except Exception as erreur:
            montage["avertissement"] = ((montage.get("avertissement") or "") + f" Le style choisi n'a pas pu être fait ({str(erreur)[:120]}) : montage habituel à la place.").strip()

    def fabriquer(titre_ass: str) -> None:
        """Rend la video ; titre_ass : accroche dessinee avec les sous-titres ("" quand le titre passe derriere la personne, voir titre_derriere.py)."""
        dessiner = bool(phrases_montage and sortie["sous_titres"]) or bool(plan["titres"]) or barre > 0 or bool(titre_ass) or bool(plan["fenetres"].get("balayage"))
        fichier_ass = None
        if dessiner:
            fichier_ass = os.path.join(montage["dossier"], f"sous-titres-{uuid.uuid4().hex[:6]}.ass")
            ecrire_ass(phrases_montage if sortie["sous_titres"] else [], fichier_ass, largeur, hauteur, sortie["accent"], titre_ass,
                       pop=plan["pop"], titres=plan["titres"], mots_gros=plan["gros"], barre=barre, pastille=plan["pastille"], editorial=plan["editorial"], classique=plan["classique"],
                       balayages=plan["fenetres"].get("balayage"), position=plan["st_position"], corps=plan["st_taille"])
        options = dict(rapide=bool(limite), zooms=plan["zooms"], visage_x=sortie.get("visage_x"), illustrations=illustrations, transitions=plan["fenetres"], bruitages=plan["bruitages"],
                       panneau=plan["panneau"], degrade=plan["degrade"] and bool(fichier_ass) and bool(phrases_montage) and bool(sortie["sous_titres"]),
                       nettoyage=filtre_nettoyage(montage["audio"]) if plan["nettoyage"] and montage.get("audio") else "")
        try:
            rendre(montage["source"], infos, segments, chemin, sortie["format"], fichier_ass, sortie["musique"], suivi, **options)
        except ErreurMontage:
            if not fichier_ass:
                raise
            # Incrustation des sous-titres impossible sur ce serveur (ffmpeg sans libass...) : montage sans eux.
            rendre(montage["source"], infos, segments, chemin, sortie["format"], None, sortie["musique"], suivi, **options)
            montage["avertissement"] = "Les sous-titres n'ont pas pu être incrustés sur ce serveur : montage livré sans sous-titres."

    titre_ass = titre if sortie["sous_titres"] else ""
    derriere = bool(plan["titre_derriere"] and titre_ass) and not titre_derriere.indisponible()
    fabriquer("" if derriere else titre_ass)
    if derriere:
        try:
            nouveau_chemin = titre_derriere.appliquer(chemin, titre_ass, sortie["accent"], largeur, hauteur, FFMPEG, duree)
            os.replace(nouveau_chemin, chemin)
        except Exception as erreur:
            # Personne repérée nulle part, vidéo trop courte, modèle en panne... : on garde le titre d'accroche habituel.
            montage["avertissement"] = ((montage.get("avertissement") or "") + f" Le titre derrière vous n'a pas pu être fait ({str(erreur)[:120]}) : titre habituel à la place.").strip()
            fabriquer(titre_ass)
    return chemin, duree


def _habiller(montage: dict, sortie: dict, plan: dict, chemin: str, suivi, limite) -> None:
    """Styles « Vitrine » et « Preuve » : un rendu nu (coupes, cadrage, son, musique), puis toute l'image est recomposee (voir montage_habillage.py)."""
    effets = sortie["effets"]
    style = effets["habillage"]
    mots = montage_habillage.mots_de(plan["phrases"], mots_chronometres)
    raison = montage_habillage.refus(style, sortie["format"], plan["duree"], mots)
    if raison:
        raise montage_habillage.ErreurHabillage(raison)
    titre = effets["titre"] if (effets["actif"]["accroche"] or sortie["mode"] == "shorts") else ""
    bruitages = [{"t": t, "son": nom, "fichier": sons.chemin_son(nom), "volume": VOLUMES_SONS[nom]}
                 for t, nom in montage_habillage.sons_des_plans(style, mots, plan["duree"], titre)] if effets.get("bruitages") else []
    part = 0.15 if style == "vitrine" else 0.5          # part de la barre de progression prise par le rendu nu
    rendre(montage["source"], montage["infos"], sortie["segments"], chemin, sortie["format"], None, sortie["musique"], (lambda p: suivi(p * part)) if suivi else None,
           rapide=bool(limite), visage_x=sortie.get("visage_x"), bruitages=bruitages,
           nettoyage=filtre_nettoyage(montage["audio"]) if plan["nettoyage"] and montage.get("audio") else "")
    habille = montage_habillage.appliquer(chemin, style, mots, titre, list(effets["mots_cles"]) + list(effets["mots_gros"]), sortie["accent"], FFMPEG, plan["duree"],
                                          effets.get("fiche"), sortie["sous_titres"], (lambda p: suivi(part + (1 - part) * p)) if suivi else None)
    os.replace(habille, chemin)
    if effets.get("illustrations") or effets.get("titres"):
        note = f"Avec le style « {montage_habillage.STYLES[style]} », les cartes, titres et images ajoutés dans l'éditeur ne s'affichent pas."
        if note not in (montage.get("avertissement") or ""):
            montage["avertissement"] = ((montage.get("avertissement") or "") + " " + note).strip()


def relire_sortie(montage: dict, sortie: dict) -> None:
    """Fait regarder le rendu par l'IA (montage["relire"], fourni par main.py) ; ne modifie rien et n'interrompt jamais un montage."""
    if not montage.get("relire"):
        return
    try:
        resultat = relecture_montage.relire(montage["relire"], sortie["chemin"], sortie["duree"], plan_effets(sortie), montage["dossier"], FFMPEG)
    except Exception as erreur:
        resultat = {"erreur": str(erreur)[:200]}
    sortie["relecture"] = {**resultat, "version": sortie["version"]}


def _figer_etat_rendu(sortie: dict) -> None:
    """Memorise l'etat (coupes, effets, textes) qui correspond au fichier video actuel : l'editeur modifie l'etat avant le rendu."""
    sortie["etat_rendu"] = {"segments": list(sortie["segments"]), "effets": copy.deepcopy(sortie["effets"]), "phrases": copy.deepcopy(sortie["phrases"]),
                            "sous_titres": sortie["sous_titres"]}


def _version_rendue(sortie: dict) -> dict:
    """Instantane de la version video actuelle (fichier + l'etat qui l'a produite), pour pouvoir y revenir."""
    rendu = sortie.get("etat_rendu") or {"segments": list(sortie["segments"]), "effets": copy.deepcopy(sortie["effets"]), "phrases": copy.deepcopy(sortie["phrases"]),
                                         "sous_titres": sortie["sous_titres"]}
    return {"chemin": sortie["chemin"], "duree": sortie["duree"], "version": sortie["version"], "resume": sortie["resume"], **copy.deepcopy(rendu)}


def annuler_revision(identifiant: str, numero: int) -> bool:
    """Revient a la version precedente d'une sortie (annule la derniere revision) ; False s'il n'y en a pas."""
    montage = MONTAGES.get(identifiant)
    if not montage or montage["etat"] == "en_cours" or not (0 <= numero < len(montage["sorties"])):
        return False
    sortie = montage["sorties"][numero]
    if not sortie["historique"]:
        return False
    precedente = sortie["historique"].pop()
    sortie.update(precedente)
    sortie["annulations"] = []
    _figer_etat_rendu(sortie)
    return True


def lancer_revision(identifiant: str, numero: int, notes: list, interpreter) -> None:
    """
    Applique les notes de relecture (« à 0:12, zoom ici », « enlève cette phrase »...) a une sortie et la re-rend depuis la video
    d'origine, sans rien retranscrire. interpreter(notes, phrases_montage, duree) -> (actions, ignorees) est fourni par main.py (Claude).
    notes : [{"t": secondes sur le montage, "texte": ...}]. La version precedente reste disponible (annuler_revision).
    """
    montage = MONTAGES[identifiant]
    montage.update(etat="en_cours", etape="Lecture de vos notes", progression=0.05, erreur="", avertissement="")

    def travail():
        try:
            sortie = montage["sorties"][numero]
            phrases_montage = phrases_sur_montage(sortie["phrases"], sortie["segments"])
            actions, ignorees = interpreter(notes, phrases_montage, duree_montee(sortie["segments"]))
            nouvel, resume, refus = appliquer_actions(sortie, actions)
            motifs = [f"Non appliqué : {m}" for m in list(ignorees) + refus]
            if not resume:
                raise ErreurMontage("Aucune de vos notes n'a pu être appliquée. " + " ".join(motifs)[:500])
            montage.update(etape="Nouveau rendu de la vidéo", progression=0.2)
            suivi = lambda p: montage.__setitem__("progression", 0.2 + 0.8 * p)
            chemin, duree = _rendre_sortie(montage, nouvel, suivi)
            sortie["historique"] = (sortie["historique"] + [_version_rendue(sortie)])[-5:]
            sortie.update(segments=nouvel["segments"], effets=nouvel["effets"], phrases=nouvel["phrases"], chemin=chemin, duree=round(duree, 1),
                          version=sortie["version"] + 1, resume=resume + motifs, annulations=[])
            _figer_etat_rendu(sortie)
            montage.update(etape="Relecture par l'IA", progression=0.99)
            relire_sortie(montage, sortie)
            montage.update(etat="termine", etape="Terminé", progression=1.0)
        except Exception as erreur:  # la version precedente reste intacte et affichee
            montage.update(etat="erreur", erreur=str(erreur) or erreur.__class__.__name__)

    threading.Thread(target=travail, daemon=True).start()


# --------------------------------------------------------------------------- montages en tache de fond

MONTAGES: dict = {}
_VERROU = threading.Lock()


def _nettoyer_anciens() -> None:
    limite = time.time() - DUREE_CONSERVATION_HEURES * 3600
    with _VERROU:
        for identifiant in [i for i, m in MONTAGES.items() if m["cree"] < limite]:
            shutil.rmtree(os.path.join(DOSSIER_MONTAGES, identifiant), ignore_errors=True)
            MONTAGES.pop(identifiant, None)
    if os.path.isdir(DOSSIER_MONTAGES):
        for nom in os.listdir(DOSSIER_MONTAGES):
            chemin = os.path.join(DOSSIER_MONTAGES, nom)
            if nom not in MONTAGES and os.path.isdir(chemin) and os.path.getmtime(chemin) < limite:
                shutil.rmtree(chemin, ignore_errors=True)


def nouveau_dossier_montage() -> tuple:
    _nettoyer_anciens()
    identifiant = uuid.uuid4().hex[:12]
    dossier = os.path.join(DOSSIER_MONTAGES, identifiant)
    os.makedirs(dossier, exist_ok=True)
    return identifiant, dossier


def etat_montage(identifiant: str):
    montage = MONTAGES.get(identifiant)
    if not montage:
        return None
    etat = {k: montage[k] for k in ("etat", "etape", "progression", "erreur", "avertissement")}
    etat["sorties"] = [{"titre": o["titre"], "duree": o["duree"], "version": o["version"], "resume": o["resume"], "peut_annuler": bool(o["historique"]),
                        "relecture": o["relecture"] if (o.get("relecture") or {}).get("version") == o["version"] else None}
                       for o in montage["sorties"]]
    return etat


def fichier_sortie(identifiant: str, numero: int):
    montage = MONTAGES.get(identifiant)
    if not montage or not (0 <= numero < len(montage["sorties"])):
        return None
    chemin = montage["sorties"][numero]["chemin"]
    return chemin if os.path.exists(chemin) else None


def lancer_montage(identifiant: str, dossier: str, source: str, options: dict, choisir_retouches, choisir_extraits, choisir_tendance=None,
                   aligner_script=None, preparer_sortie=None, prises: list = None, relire=None) -> None:
    """
    Demarre (ou relance) un montage en tache de fond. options : silences, hesitations, sous_titres, format ("vertical" /
    "horizontal"), musique (chemin ou None), mode ("montage" / "shorts"), nb_shorts, duree_max_short, consignes, accent, style
    ("tendance" / "sobre"), effets (zooms, mots, accroche, barre, visage : booleens, tous actifs par defaut).
    choisir_retouches(phrases, consignes) -> [(debut, fin)] a retirer ; choisir_extraits(phrases, nb, duree_min, duree_max)
    -> [{"debut", "fin", "titre"}] ; choisir_tendance(phrases) -> {"accroche", "mots_cles"} (style tendance) : fournis par main.py
    (Claude), pour garder ce module independant de l'IA. Script lie (options["script"]) : aligner_script(phrases, script) ->
    {"textes", "retirer", "avertissement"} corrige les sous-titres d'apres le script et retire les prises ratees ; preparer_sortie(montage, sortie)
    est appele sur chaque sortie avant son rendu (options["cartes_auto"] : cartes proposees par l'IA).
    prises : plusieurs fichiers a assembler dans l'ordre vers `source` (qui n'existe pas encore) avant de commencer.
    """
    montage = MONTAGES.setdefault(identifiant, {"cree": time.time(), "source": source, "dossier": dossier, "transcription": None,
                                                "silences": None, "infos": None, "audio": None, "visage_x": "inconnu", "verrou": threading.RLock()})
    montage.update(etat="en_cours", etape="Analyse de la vidéo", progression=0.0, erreur="", sorties=[], avertissement="", relire=relire)
    if options.get("libelle"):
        montage["libelle"] = str(options["libelle"])[:120]

    def fixer(etape, progression=None):
        montage["etape"] = etape
        if progression is not None:
            montage["progression"] = progression

    def travail():
        nonlocal source
        try:
            if prises and not os.path.exists(source):
                fixer("Assemblage de vos prises", 0.01)
                assembler_prises(prises, source, lambda p: fixer("Assemblage de vos prises", 0.01 + 0.02 * p))
            if source.lower().endswith(".webm"):
                fixer("Préparation de l'enregistrement", 0.01)
                source = montage["source"] = normaliser_enregistrement(source)
            if montage["infos"] is None:
                montage["infos"] = sonde(source)
            infos = montage["infos"]
            if infos["duree"] > DUREE_MAX_SOURCE:
                raise ErreurMontage(f"Vidéo trop longue ({int(infos['duree'] // 60)} min, {DUREE_MAX_SOURCE // 60} min maximum).")
            if not infos["audio"]:
                raise ErreurMontage("Cette vidéo n'a pas de son : rien à transcrire ni à couper.")
            if montage["audio"] is None:
                fixer("Extraction du son", 0.03)
                source = montage["source"] = equilibrer_son(source)          # voix sur une seule oreille : recopiee sur les deux
                audio = os.path.join(dossier, "audio.wav")
                extraire_audio(source, audio)
                montage["audio"] = audio
            nettoyer = bool(options.get("nettoyage"))
            if montage["silences"] is None or montage.get("silences_nettoyees", False) != nettoyer:
                # Avec un bruit de fond, les silences ne se voient bien que sur le son nettoye.
                fixer("Détection des silences", 0.08)
                ecoute = montage["audio"]
                if nettoyer:
                    ecoute = os.path.join(dossier, "audio-propre.wav")
                    resultat = _lancer([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", montage["audio"], "-af", filtre_nettoyage(montage["audio"]),
                                        "-c:a", "pcm_s16le", ecoute], 900)
                    if resultat.returncode != 0 or not os.path.exists(ecoute):
                        ecoute = montage["audio"]
                montage["silences"] = detecter_silences(ecoute)
                montage["silences_nettoyees"] = nettoyer
            if montage["transcription"] is None:
                fixer("Transcription de votre voix", 0.12)
                montage["transcription"] = transcrire(
                    montage["audio"], infos["duree"], montage["silences"], lambda p: fixer("Transcription de votre voix", 0.12 + 0.28 * p),
                )
            script = (options.get("script") or "").strip()
            if montage.get("transcription_brute") is not None and montage.get("script_cle") != script:
                montage["transcription"] = copy.deepcopy(montage["transcription_brute"])        # un autre script (ou plus de script) : on repart de la transcription brute
                montage["script_cle"], montage["retirer_script"], montage["avert_script"] = None, [], ""
            phrases = montage["transcription"]
            if not phrases:
                montage["avertissement"] = "Aucune parole détectée : montage sans sous-titres."
            coupes_script = []
            if script and phrases and aligner_script:
                if montage.get("script_cle") != script:
                    fixer("Alignement sur votre script", 0.41)
                    brute = montage.get("transcription_brute")
                    if brute is None:
                        brute = montage["transcription_brute"] = copy.deepcopy(phrases)
                    try:
                        alignement = aligner_script(brute, script)
                        corrigees = copy.deepcopy(brute)
                        for p, texte in zip(corrigees, alignement["textes"]):
                            appliquer_texte(p, texte)
                        montage["transcription"] = corrigees
                        montage["retirer_script"] = [(brute[i]["debut"], brute[i]["fin"]) for i in alignement["retirer"] if 0 <= i < len(brute)]
                        montage["avert_script"] = alignement.get("avertissement") or ""
                        parole = sum(p["fin"] - p["debut"] for p in brute)
                        if parole and sum(b - a for a, b in montage["retirer_script"]) > 0.6 * parole:      # garde-fou en duree, en plus de celui par nombre de phrases
                            montage["retirer_script"] = []
                            montage["avert_script"] = "L'IA voulait retirer l'essentiel de votre prise d'après le script : aucune coupe n'a été faite."
                        montage["script_cle"] = script
                    except Exception:
                        montage["avert_script"] = "Le script n'a pas pu être utilisé (l'IA n'a pas répondu) : montage fait sans lui."
                phrases = montage["transcription"]
                coupes_script = list(montage.get("retirer_script") or [])
                if montage.get("avert_script"):
                    montage["avertissement"] = montage["avert_script"]

            coupes_hesitations, coupes_consignes = [], []
            if options.get("hesitations"):
                coupes_hesitations = [(p["debut"], p["fin"]) for p in phrases if p.get("hesitation")]
                coupes_hesitations += [(max(0.0, a - 0.03), b + 0.03) for p in phrases for a, b in p.get("fillers", [])]
                if not coupes_script:                  # sans script, les prises recommencees sont detectees dans la transcription elle-meme
                    montage["reprises"] = detecter_reprises(phrases)
                    coupes_hesitations += montage["reprises"]
            if (options.get("consignes") or "").strip() and phrases:
                fixer("Application de vos consignes", 0.42)
                coupes_consignes = list(choisir_retouches(phrases, options["consignes"].strip()))

            coupes_script = affiner_coupes(montage.get("audio"), coupes_script)
            coupes_hesitations = affiner_coupes(montage.get("audio"), coupes_hesitations)
            coupes_consignes = affiner_coupes(montage.get("audio"), coupes_consignes)

            def calculer_segments(debut=0.0, fin=None):
                """Parties gardees ; si les coupes automatiques retirent toute la prise, on les ecarte une a une (script, silences, « euh ») plutot que d'echouer."""
                essais = [
                    (coupes_script + coupes_hesitations + coupes_consignes, True, ""),
                    (coupes_hesitations + coupes_consignes, True, "Les coupes d'après le script retiraient toute la prise : elles ont été ignorées."),
                    (coupes_hesitations + coupes_consignes, False, "Les silences retiraient toute la prise (son très faible ?) : ils n'ont pas été coupés."),
                    (coupes_consignes, False, "Les coupes des « euh » retiraient toute la prise : elles ont été ignorées."),
                ]
                precedent = None
                for liste, couper, avert in essais:
                    couper = couper and bool(options.get("silences", True))
                    if (liste, couper) == precedent:
                        continue
                    precedent = (liste, couper)
                    gardes = segments_a_garder(infos["duree"], montage["silences"], couper, liste, debut, fin)
                    if gardes:
                        if avert:
                            montage["avertissement"] = (montage.get("avertissement") or "").strip() + (" " if montage.get("avertissement") else "") + avert
                        return gardes
                return []

            sorties = []
            format_sortie = options.get("format", "vertical")
            accent = options.get("accent") or (255, 214, 10)
            style = "sobre" if options.get("style") == "sobre" else "tendance"
            actifs = {cle: bool((options.get("effets") or {}).get(cle, valeur)) for cle, valeur in EFFETS_DEFAUT.items()}

            if options.get("mode") == "shorts":
                fixer("Choix des meilleurs extraits", 0.45)
                extraits = choisir_extraits(phrases, int(options.get("nb_shorts") or 3), 25.0, float(options.get("duree_max_short") or 90))
                if not extraits:
                    raise ErreurMontage("Aucun extrait exploitable n'a été trouvé dans cette vidéo.")
                travaux = [(e, calculer_segments(e["debut"], e["fin"])) for e in extraits]
            else:
                travaux = [({"titre": "Montage complet"}, calculer_segments())]

            visage_x = None
            if style == "tendance" and actifs["visage"] and format_sortie == "vertical" and infos["largeur"] > infos["hauteur"]:
                if montage.get("visage_x") == "inconnu":
                    fixer("Repérage de votre visage pour le cadrage", 0.46)
                    montage["visage_x"] = position_visage(source, infos, dossier)
                visage_x = montage["visage_x"] if isinstance(montage["visage_x"], float) else None

            for numero, (extrait, segments) in enumerate(travaux, start=1):
                base = 0.5 + 0.5 * (numero - 1) / len(travaux)
                fixer(f"Montage {numero}/{len(travaux)}" if len(travaux) > 1 else "Montage de la vidéo", base)
                accroche, mots_cles = "", []
                phrases_extrait = phrases_sur_montage(phrases, segments)
                if style == "tendance" and choisir_tendance and phrases_extrait and (actifs["accroche"] or actifs["mots"] or actifs["zooms"]):
                    try:
                        analyse = choisir_tendance(phrases_extrait)
                        accroche, mots_cles = str(analyse.get("accroche") or "")[:90], [str(m) for m in (analyse.get("mots_cles") or [])][:14]
                    except Exception:
                        montage["avertissement"] = "L'accroche et les mots-clés automatiques n'ont pas pu être générés : montage livré sans eux."
                sortie = {
                    "numero": numero, "titre": extrait["titre"], "mode": options.get("mode") or "montage", "format": format_sortie, "accent": accent,
                    "musique": options.get("musique"), "sous_titres": bool(options.get("sous_titres", True)), "visage_x": visage_x,
                    "segments": segments, "phrases": copy.deepcopy(phrases), "version": 1, "resume": [], "historique": [],
                    "effets": {"style": style, "actif": actifs, "titre": extrait["titre"] if options.get("mode") == "shorts" else accroche,
                               "mots_cles": mots_cles, "mots_gros": [], "zoom_manuel": [], "sans_zoom": [], "titres": [], "illustrations": [],
                               "alterne": bool(options.get("alterne", False)), "bruitages": bool(options.get("bruitages", style == "tendance")),
                               "pastille": bool(options.get("pastille", style == "tendance")), "charte": charte_montage.nettoyer(options.get("charte")),
                               "editorial": bool(options.get("editorial", False)), "partage": bool(options.get("partage", False)),
                               "traits": bool(options.get("traits")), "titre_derriere": bool(options.get("titre_derriere")),
                               "habillage": options.get("habillage") or "", "fiche": options.get("fiche"),
                               "nettoyage": nettoyer, "st_position": options.get("st_position") or "bas", "st_taille": options.get("st_taille") or "normal",
                               "transition": options.get("transition") if options.get("transition") in TRANSITIONS else ("melange" if style == "tendance" else "aucune")},
                }
                if options.get("cartes_auto") and preparer_sortie and not options.get("habillage"):
                    fixer("Création des cartes", base)
                    try:
                        preparer_sortie(montage, sortie)
                    except Exception:
                        montage["avertissement"] = (montage.get("avertissement") or "") + " Les cartes automatiques n'ont pas pu être créées : ajoutez-les depuis l'éditeur."
                suivi = lambda p, b=base, n=len(travaux): montage.__setitem__("progression", b + 0.5 * p / n)
                chemin, duree = _rendre_sortie(montage, sortie, suivi)
                sortie.update(chemin=chemin, duree=round(duree, 1), annulations=[])
                _figer_etat_rendu(sortie)
                if relire:
                    fixer("Relecture par l'IA")
                    relire_sortie(montage, sortie)
                sorties.append(sortie)
                montage["sorties"] = list(sorties)
            montage.update(etat="termine", etape="Terminé", progression=1.0)
        except Exception as erreur:  # rien ne doit rester bloque sur « en cours »
            montage.update(etat="erreur", erreur=str(erreur) or erreur.__class__.__name__)

    threading.Thread(target=travail, daemon=True).start()
