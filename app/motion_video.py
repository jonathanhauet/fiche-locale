"""
Videos de motion design creees entierement par code, sans aucun tournage : un scenario (liste de scenes) devient une video MP4 de 15 a 25 s,
aux couleurs et aux polices du client, avec transitions, bruitages et barre de progression.

Chaque scene est dessinee image par image (Pillow) puis envoyee a ffmpeg : accroche en typographie animee, chiffre qui defile, liste qui
glisse, etapes, citation, marque, appel a l'action. Aucun logiciel de montage, aucune dependance en plus.

Scenario : {"scenes": [{"type": "hook", "texte": "Votre *fiche* est _invisible_", "sous_texte": "..."}, ...]} ; dans un texte,
*mot* est surligne sur une pastille de couleur et _mot_ passe en serif italique.
"""

import base64
import functools
import io
import math
import os
import re
import subprocess
import threading
import time
import uuid
from urllib.parse import urlparse

import requests
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import illustrations, motion_extraits, personnage, personnage_bd, polices_client, sons, synthese_vocale
from .montage_video import FFMPEG

DOSSIER_POLICES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "polices")
FPS = 30
FORMATS = {"vertical": (1080, 1920), "carre": (1080, 1080), "horizontal": (1920, 1080)}
DUREE_TRANSITION = 0.45
TYPES_SCENES = ("hook", "chiffre", "liste", "etape", "citation", "marque", "cta", "photo", "mosaique", "avant_apres", "realisation", "personnage", "recherche", "avis", "carte", "fiche", "video", "chapitre", "intro", "fin_youtube", "mots", "fenetre", "graphique")
DUREE_FIN_YOUTUBE = 20.0                 # ecran de fin YouTube : 5 a 20 s (on prend le maximum pour placer « video suivante » et « s'abonner »)
MAX_SCENES = 40                          # videos longues (YouTube) : jusqu'a 40 scenes, une dizaine de minutes avec la voix off
HOTES_IMAGES = (".googleusercontent.com", ".ggpht.com", ".google.com")
TAILLE_MAX_IMAGE = 8 * 1024 * 1024
GRAS, NORMAL, SERIF = "Poppins-Bold.ttf", "Poppins-Regular.ttf", "DMSerifDisplay-Regular.ttf"
CREME = (250, 244, 235)
GOOGLE_BORD_CLAIR = (218, 220, 224)
GOOGLE_BLEU, GOOGLE_ROUGE, GOOGLE_JAUNE, GOOGLE_VERT = personnage.GOOGLE_BLEU, personnage.GOOGLE_ROUGE, personnage.GOOGLE_JAUNE, personnage.GOOGLE_VERT
STYLES = ("", "clair", "google")         # "" : couleurs du client sur fond sombre ; "clair" : fond creme aux couleurs du client ; "google" : fond blanc et palette Google
_REMPLACE_SERIF = False                  # vrai pendant un rendu « google » (voir Contexte)

# Rythme de toute la video (comme le « Smooth » de Jitter ou la courbe de vitesse d'After Effects) : duree d'une animation d'entree, ecart entre
# les elements, et forme de la courbe. « net » est le reglage historique.
RYTHMES = {
    "pose": {"duree": 0.85, "pas": 1.4, "courbe": "douce"},
    "net": {"duree": 0.6, "pas": 1.0, "courbe": "expo"},
    "energique": {"duree": 0.42, "pas": 0.7, "courbe": "vive"},
}
LIBELLES_RYTHMES = {"": "Selon la direction artistique", "pose": "Posé : gestes lents qui se posent en douceur", "net": "Net : rapide puis précis (par défaut)",
                    "energique": "Énergique : arrivées vives, enchaînements serrés"}
# Animation des titres (comme les animations de texte par ligne, mot ou lettre de Jitter et After Effects)
ANIMS_TEXTE = ("lignes", "cascade", "glissement", "flou", "echelle")
LIBELLES_ANIMS_TEXTE = {"": "Selon la direction artistique", "lignes": "Ligne par ligne : chaque ligne monte derrière un masque",
                        "cascade": "Cascade : les lettres montent l'une après l'autre", "glissement": "Glissement : la ligne se dévoile de gauche à droite",
                        "flou": "Mise au point : chaque mot sort du flou", "echelle": "Impact : chaque mot arrive un peu plus grand et se pose"}
# Directions artistiques : un ensemble coherent (rythme, animation du texte, decor du fond, titres), toujours aux couleurs du client
DIRECTIONS = {
    "": {"rythme": "net", "anim": "lignes", "decor": "forme"},
    "minimal": {"rythme": "net", "anim": "lignes", "decor": "aucun"},
    "editorial": {"rythme": "pose", "anim": "glissement", "decor": "filets", "titres_serif": True},
    "energique": {"rythme": "energique", "anim": "echelle", "decor": "bandes"},
    "premium": {"rythme": "pose", "anim": "flou", "decor": "cadre"},
    "keynote": {"rythme": "energique", "anim": "echelle", "decor": "aucun"},        # son dessin est dans motion_keynote.py
}
LIBELLES_DIRECTIONS = {"": "Studio : aplat, grande forme ton sur ton, grain (par défaut)",
                       "keynote": "Keynote : mots en très grand, personnes détourées, coupes rythmées (nouveau)", "minimal": "Minimal : fond uni, beaucoup d'air, rien qui distrait",
                       "editorial": "Éditorial : titres en serif, filets fins, gestes posés", "energique": "Énergique : bandes de couleur, mots qui claquent, rythme serré",
                       "premium": "Premium : cadre fin, mise au point lente, très sobre"}


class ErreurMotion(Exception):
    pass


# --------------------------------------------------------------------------- images du client (photos de la fiche, logo, imports)

def ouvrir_image(octets: bytes, transparente: bool = False) -> Image.Image:
    """Image lue depuis des octets (JPEG, PNG, WebP...), reduite a 1800 px au plus ; transparente=True garde la transparence (logo)."""
    try:
        image = Image.open(io.BytesIO(octets))
        image = image.convert("RGBA" if transparente else "RGB")
    except Exception as erreur:
        raise ErreurMotion("Image illisible.") from erreur
    image.thumbnail((1800, 1800))
    return image


def telecharger_image(url: str, transparente: bool = False, confiance: bool = False) -> Image.Image:
    """
    Photo d'une fiche Google : seules les adresses Google sont acceptees (pas de requete vers un site quelconque), sauf `confiance`
    (adresse lue en base par le serveur lui-meme, comme le logo enregistre d'un client).
    """
    analyse = urlparse(url or "")
    hote = (analyse.hostname or "").lower()
    if analyse.scheme != "https" or not (confiance or any(hote.endswith(suffixe) for suffixe in HOTES_IMAGES)):
        raise ErreurMotion("Adresse d'image non autorisee.")
    adresse = (re.sub(r"=[swh][0-9a-z-]*$", "", url) + "=s1600") if any(hote.endswith(suffixe) for suffixe in HOTES_IMAGES) else url
    try:
        reponse = requests.get(adresse, timeout=25, stream=True)
        reponse.raise_for_status()
        octets = b""
        for morceau in reponse.iter_content(65536):
            octets += morceau
            if len(octets) > TAILLE_MAX_IMAGE:
                break
    except requests.RequestException as erreur:
        raise ErreurMotion("Photo introuvable.") from erreur
    if len(octets) > TAILLE_MAX_IMAGE:
        raise ErreurMotion("Photo trop lourde.")
    return ouvrir_image(octets, transparente)


FOCALE_DEFAUT = (0.5, 0.30)             # sans indication : un peu au-dessus du centre (les visages sont plus souvent dans la moitie haute d'une photo)


def recadrer(image: Image.Image, l: int, h: int, zoom: float = 1.0, cx: float = None, cy: float = None, focale: tuple = None) -> Image.Image:
    """
    Remplit un cadre l x h avec l'image (recadrage « cover »), avec un zoom. focale = (x, y) en fractions de 0 a 1 : le point du sujet (visage, objet principal) autour
    duquel on recadre, pour ne jamais lui couper la tete. cx, cy (fractions du deplacement possible) l'emportent s'ils sont donnes ; sans rien : le centre.
    """
    iw, ih = image.size
    echelle = max(l / iw, h / ih) * max(1.0, zoom)
    fw, fh = l / echelle, h / echelle
    fw, fh = min(fw, iw), min(fh, ih)                       # jamais plus grand que l'image (arrondis de calcul)
    if cx is None:
        cx = borne((focale[0] * iw - fw / 2) / (iw - fw)) if focale and iw - fw > 1 else 0.5
    if cy is None:
        cy = borne((focale[1] * ih - fh / 2) / (ih - fh)) if focale and ih - fh > 1 else 0.5
    x0, y0 = max(0.0, (iw - fw) * borne(cx)), max(0.0, (ih - fh) * borne(cy))
    return image.resize((l, h), Image.BILINEAR, box=(x0, y0, min(iw, x0 + fw), min(ih, y0 + fh)))


def carte_photo(image: Image.Image, l: int, h: int, rayon: int, zoom: float = 1.0, focale: tuple = None) -> Image.Image:
    """Photo recadree (autour de son sujet) dans un cadre aux coins arrondis, avec un fin liseré clair (RGBA)."""
    carte = recadrer(image, l, h, zoom, focale=focale).convert("RGBA")
    masque = Image.new("L", (l, h), 0)
    ImageDraw.Draw(masque).rounded_rectangle((0, 0, l - 1, h - 1), radius=rayon, fill=255)
    carte.putalpha(masque)
    ImageDraw.Draw(carte).rounded_rectangle((0, 0, l - 1, h - 1), radius=rayon, outline=(255, 255, 255, 110), width=2)
    return carte


# --------------------------------------------------------------------------- outils : courbes, couleurs, polices

def borne(x: float) -> float:
    return max(0.0, min(1.0, x))


def sortie_cubique(x: float) -> float:
    return 1 - (1 - borne(x)) ** 3


def sortie_expo(x: float) -> float:
    x = borne(x)
    return 1.0 if x >= 1 else 1 - 2 ** (-10 * x)


def sortie_rebond(x: float) -> float:
    """Depasse a peine la cible (environ 4 %) puis se pose : l'arrivee d'un objet pose par un motion designer, pas le rebond elastique des modeles tout faits."""
    x = borne(x)
    c1, c3 = 1.0, 2.0
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def courbe_douce(x: float) -> float:
    """« Smooth » : demarre doucement, accelere, puis se pose sans a-coup (smootherstep)."""
    x = borne(x)
    return x * x * x * (x * (6 * x - 15) + 10)


def entree_sortie(x: float) -> float:
    x = borne(x)
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def melanger(a: tuple, b: tuple, part: float) -> tuple:
    return tuple(int(round(a[i] * (1 - part) + b[i] * part)) for i in range(3))


def luminance(rgb: tuple) -> float:
    return (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255


def contraste(a: tuple, b: tuple) -> float:
    """Rapport de contraste WCAG entre deux couleurs (1 a 21) : 3 suffit pour un bouton ou un gros titre, 4,5 pour du texte courant."""
    def lum(c):
        canaux = [v / 255 for v in c[:3]]
        canaux = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in canaux]
        return 0.2126 * canaux[0] + 0.7152 * canaux[1] + 0.0722 * canaux[2]
    claire, sombre = sorted((lum(a), lum(b)), reverse=True)
    return (claire + 0.05) / (sombre + 0.05)


def lisible_sur(couleur: tuple, fond: tuple, minimum: float = 3.0) -> tuple:
    """La couleur, eclaircie (fond sombre) ou assombrie (fond clair) juste assez pour ressortir sur ce fond."""
    cible = (255, 255, 255) if luminance(fond) < 0.5 else (0, 0, 0)
    part = 0.0
    while contraste(melanger(couleur, cible, part), fond) < minimum and part < 1:
        part = round(part + 0.04, 2)
    return melanger(couleur, cible, part)


def accent_lisible(candidats: list, fond: tuple, minimum: float = 3.0) -> tuple:
    """Premiere couleur de la charte qui ressort sur le fond ; sinon la principale, eclaircie ou assombrie juste assez."""
    for couleur in candidats:
        if contraste(couleur, fond) >= minimum:
            return couleur
    return lisible_sur(candidats[0], fond, minimum)


def encre_sur(couleur: tuple) -> tuple:
    """Texte pose sur un aplat de cette couleur : blanc ou presque noir, celui qui contraste le plus."""
    return (255, 255, 255) if contraste((255, 255, 255), couleur) >= contraste((17, 17, 17), couleur) else (17, 17, 17)


def theme(charte: dict, style: str = "") -> dict:
    """
    Palette de la video a partir de la charte du montage. Par defaut : fond tres sombre teinte de la couleur principale. « clair » : fond creme teinte
    de la couleur principale, texte dans la couleur du client si elle est assez foncee (marques foncees). « google » : fond blanc, bleu, rouge, jaune, vert.
    L'accent (surlignage, boutons, pastilles) est toujours choisi pour ressortir sur le fond : une marque bleu nuit sur fond sombre prend sa couleur
    secondaire, ou une version eclaircie.
    """
    if style == "google":
        return {
            "fond": (255, 255, 255), "fond2": (248, 249, 250), "carte": (241, 243, 244), "texte": (32, 33, 36), "texte2": (95, 99, 104), "texte3": (154, 160, 166),
            "accent": GOOGLE_BLEU, "accent2": GOOGLE_JAUNE, "accent_texte": (26, 115, 232), "sur_accent": (255, 255, 255), "marque_hab": (26, 115, 232),
            "google": True, "points": (GOOGLE_BLEU, GOOGLE_ROUGE, GOOGLE_JAUNE, GOOGLE_VERT),
        }
    principale = tuple(int(charte["principale"][i:i + 2], 16) for i in (1, 3, 5))
    secondaire = tuple(int(charte["secondaire"][i:i + 2], 16) for i in (1, 3, 5))
    if style == "clair":
        papier = (250, 248, 244)
        fond = melanger(principale, papier, 0.96)
        texte = principale if contraste(principale, fond) >= 7 else (24, 24, 30)
        accent = accent_lisible([principale, secondaire], fond)
        return {
            "fond": fond, "fond2": melanger(principale, papier, 0.86), "carte": (255, 255, 255), "texte": texte,
            "texte2": lisible_sur(melanger(texte, fond, 0.28), fond, 5.0), "texte3": lisible_sur(melanger(texte, fond, 0.42), fond, 4.5),
            "accent": accent, "accent2": secondaire if contraste(secondaire, fond) >= 1.6 else accent,
            "accent_texte": lisible_sur(accent, fond, 4.5), "sur_accent": encre_sur(accent), "marque_hab": lisible_sur(melanger(texte, fond, 0.3), fond, 4.5),
            "google": False, "points": None, "clair": True,
        }
    sombre = (9, 8, 9)
    fond = melanger(principale, sombre, 0.92)
    accent = accent_lisible([principale, secondaire], fond)
    return {
        "fond": fond, "fond2": melanger(principale, sombre, 0.80), "carte": melanger(principale, sombre, 0.86),
        "texte": CREME, "accent": accent, "accent2": secondaire if contraste(secondaire, fond) >= 1.6 else accent,
        "accent_texte": lisible_sur(accent, fond, 4.5),
        "sur_accent": encre_sur(accent),
        "texte2": (214, 204, 194), "texte3": (190, 180, 170), "marque_hab": lisible_sur(melanger(principale, (255, 255, 255), 0.35), fond, 4.5), "google": False, "points": None,
    }


@functools.lru_cache(maxsize=96)
def _police(nom: str, taille: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(os.path.join(DOSSIER_POLICES, nom), max(8, int(taille)))


@functools.lru_cache(maxsize=96)
def _police_fichier(chemin: str, taille: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(chemin, max(8, int(taille)))


_CHEMINS_POLICES = {}                    # police de la plateforme -> fichier de la police du client (pendant un rendu : un seul a la fois)


def appliquer_polices(titres: str = "", texte: str = "") -> None:
    """Polices Google Fonts de la charte du client pour tout le rendu : titres (gras et accents serif) et texte courant. Police introuvable : celle de la plateforme."""
    global _CHEMINS_POLICES
    nouveau = {}
    if (titres or "").strip():
        gras, normal = polices_client.chemin(titres, 700), polices_client.chemin(titres, 400)
        if gras:
            nouveau[GRAS] = gras
        if gras or normal:
            nouveau[SERIF] = normal or gras
    if (texte or "").strip():
        corps = polices_client.chemin(texte, 400)
        if corps:
            nouveau[NORMAL] = corps
    if nouveau != _CHEMINS_POLICES:
        _CHEMINS_POLICES = nouveau
        _image_texte.cache_clear()


def police(nom: str, taille: int) -> ImageFont.FreeTypeFont:
    nom = GRAS if (_REMPLACE_SERIF and nom == SERIF) else nom
    chemin = _CHEMINS_POLICES.get(nom)
    if chemin:
        try:
            return _police_fichier(chemin, taille)
        except OSError:
            pass
    return _police(nom, taille)


def image_texte(texte: str, nom: str, taille: int, couleur: tuple, italique: bool = False, espacement: float = 0.0) -> Image.Image:
    if _REMPLACE_SERIF and nom == SERIF:
        nom, italique = GRAS, False
    return _image_texte(texte, nom, taille, couleur, italique, espacement)


@functools.lru_cache(maxsize=1024)
def _image_texte(texte: str, nom: str, taille: int, couleur: tuple, italique: bool = False, espacement: float = 0.0) -> Image.Image:
    """Texte rendu sur fond transparent (marge de 10 px autour). italique : penche (la police serif n'a pas d'italique). espacement : lettres ecartees."""
    f = police(nom, taille)
    marge = 10
    if espacement:
        largeur = sum(f.getlength(c) + espacement * taille for c in texte)
    else:
        largeur = f.getlength(texte)
    ascent, descent = f.getmetrics()
    img = Image.new("RGBA", (int(largeur) + 2 * marge + (int(taille * 0.25) if italique else 0), ascent + descent + 2 * marge), (0, 0, 0, 0))
    dessin = ImageDraw.Draw(img)
    if espacement:
        x = marge
        for c in texte:
            dessin.text((x, marge), c, font=f, fill=couleur + (255,))
            x += f.getlength(c) + espacement * taille
    else:
        dessin.text((marge, marge), texte, font=f, fill=couleur + (255,))
    if italique:
        img = img.transform(img.size, Image.AFFINE, (1, 0.22, -0.22 * img.size[1] * 0.6, 0, 1, 0), resample=Image.BICUBIC)
    return img


def largeur_texte(texte: str, nom: str, taille: int) -> float:
    return police(nom, taille).getlength(texte)


def sans_balises(texte: str) -> str:
    """Texte sans les marques *surlignage* et _serif_ (pour les champs qui ne les gerent pas)."""
    return re.sub(r"[*_]", "", texte or "")


def bloc_texte(texte: str, nom: str, taille: int, largeur_max: float, hauteur_max: float, couleur: tuple, italique: bool = False, centre: bool = False,
               interligne: float = 1.15) -> Image.Image:
    """
    Texte qui tient TOUJOURS dans une boite : passage a la ligne et, au besoin, taille reduite (jusqu'a 55 %). Renvoie un calque RGBA de la largeur de
    la boite (+ marge de 20 px). Les textes ecrits par l'IA ne sont jamais coupes ni ne debordent de l'ecran.
    """
    texte = sans_balises(texte)
    courante_taille = taille
    while True:
        lignes, ligne = [], ""
        mots = []
        for mot in texte.split():
            if mots and mot in ("?", "!", ":", ";", "%", "»"):          # une ponctuation seule reste collee au mot qui precede (jamais seule en debut de ligne)
                mots[-1] += " " + mot
            else:
                mots.append(mot)
        for mot in mots:
            essai = (ligne + " " + mot).strip()
            if ligne and largeur_texte(essai, nom, courante_taille) > largeur_max:
                lignes.append(ligne)
                ligne = mot
            else:
                ligne = essai
        if ligne:
            lignes.append(ligne)
        hauteur_ligne = int(courante_taille * interligne * 1.18)
        tient = len(lignes) * hauteur_ligne <= hauteur_max and all(largeur_texte(l, nom, courante_taille) <= largeur_max for l in lignes)
        if tient or courante_taille <= taille * 0.55:
            break
        courante_taille = int(courante_taille * 0.92)
    calque = Image.new("RGBA", (int(largeur_max) + 20, max(1, len(lignes)) * hauteur_ligne + 20), (0, 0, 0, 0))
    for i, texte_ligne in enumerate(lignes):
        img = image_texte(texte_ligne, nom, courante_taille, couleur, italique)
        x = int((calque.size[0] - img.size[0]) / 2) if centre else 0
        calque.paste(img, (x, i * hauteur_ligne), img)
    return calque


# --------------------------------------------------------------------------- contexte de rendu

class Contexte:
    def __init__(self, format_video: str, charte: dict, marque: str = "", ville: str = "", images: list = None, logo: Image.Image = None, style: str = "", tete_bd: dict = None,
                 polices: tuple = None):
        global _REMPLACE_SERIF
        appliquer_polices(*(polices or ("", "")))
        self.sous_titres = []                          # groupes de sous-titres de la voix off (voir groupes_sous_titres)
        self.tete_bd = tete_bd                         # tete BD de l'utilisateur (voir personnage_bd.preparer_pour_rendu) ou None
        self.l, self.h = FORMATS[format_video]
        self.format = format_video
        self.u = min(self.l, self.h) / 1080            # echelle : les tailles ci-dessous sont donnees pour 1080 px
        self.google = style == "google"
        _REMPLACE_SERIF = self.google                  # un seul rendu a la fois : le reglage vaut pour toute la video
        self.t = theme(charte, style)
        self.clair = bool(self.t.get("clair"))         # style clair aux couleurs du client : memes precautions que le fond blanc du style Google
        self.marque, self.ville = marque, ville
        self.images, self.logo = list(images or []), logo
        self._fonds = {}
        self._cartes = {}
        self._degrade = None
        self._glows = {}
        self.illustrations = "icones"                  # rendu des illustrations : "icones" (dessinees aux couleurs du client) ou "emoji" (emoji animes de Google)
        self.videos = []                               # extraits video (voir motion_extraits.extrait), numerotes a partir de 1 dans les scenes « video »
        self._lecteurs = {}
        self.focales = {}                              # numero de photo -> (x, y) du sujet principal, indique par l'IA qui a regarde les photos (voir claude_generation)
        self.indice_scene = 0                          # scene en cours de dessin (la forme du fond change d'une scene a l'autre)
        self.direction, self.decor, self.rythme = "", "forme", RYTHMES["net"]
        self.anim_defaut = self.anim = "lignes"          # animation des titres : celle de la video, ou celle choisie pour la scene en cours
        self.zone_bas = None                           # pendant une scene illustree : bas de la zone du texte (fraction de la hauteur), l'illustration occupe le dessous

    def px(self, valeur: float) -> int:
        return int(round(valeur * self.u))

    def configurer(self, direction: str = "", rythme: str = "", anim: str = "") -> None:
        """Direction artistique, rythme et animation des titres de la video (un rythme ou une animation choisis l'emportent sur la direction)."""
        self.direction = direction if direction in DIRECTIONS else ""
        regle = DIRECTIONS[self.direction]
        self.rythme = RYTHMES.get(rythme) or RYTHMES[regle["rythme"]]
        self.anim_defaut = self.anim = anim if anim in ANIMS_TEXTE else regle["anim"]
        self.decor = regle["decor"]
        if regle.get("titres_serif") and not self.google and GRAS not in _CHEMINS_POLICES:      # titres en serif (sauf police de titres du client)
            _CHEMINS_POLICES[GRAS] = os.path.join(DOSSIER_POLICES, SERIF)
            _CHEMINS_POLICES[SERIF] = os.path.join(DOSSIER_POLICES, GRAS)                       # les mots mis en valeur passent alors en gras penche
            _image_texte.cache_clear()

    def courbe(self, x: float) -> float:
        """Courbe des animations d'entree selon le rythme de la video."""
        nom = self.rythme["courbe"]
        return courbe_douce(x) if nom == "douce" else sortie_rebond(x) if nom == "vive" else sortie_expo(x)

    def morceau(self, numero) -> dict:
        """Extrait numero n (a partir de 1), ou None."""
        try:
            n = int(numero)
        except (TypeError, ValueError):
            return None
        return self.videos[n - 1] if 1 <= n <= len(self.videos) else None

    def image_extrait(self, numero, t: float) -> Image.Image:
        """Image de l'extrait a l'instant t de sa scene (la derniere image reste a l'ecran si la scene dure plus que l'extrait), ou None."""
        morceau = self.morceau(numero)
        if not morceau:
            return None
        if int(numero) not in self._lecteurs:
            self._lecteurs[int(numero)] = motion_extraits.Lecteur(morceau, self.l, self.h, FPS)
        image = self._lecteurs[int(numero)].image_numero(int(max(0.0, t) * FPS))
        return image.copy() if image is not None else None

    def nettoyer(self) -> None:
        """Arrete la lecture des extraits (fin du rendu ou de l'apercu)."""
        for lecteur in self._lecteurs.values():
            lecteur.fermer()
        self._lecteurs.clear()

    def focale(self, numero) -> tuple:
        """Point du sujet principal de la photo n (les tetes ne sont jamais coupees), ou un point un peu au-dessus du centre."""
        try:
            return self.focales.get(int(numero)) or FOCALE_DEFAUT
        except (TypeError, ValueError):
            return FOCALE_DEFAUT

    def photo(self, numero) -> Image.Image:
        """Photo n (a partir de 1), ou None si elle n'existe pas."""
        try:
            return self.images[int(numero) - 1]
        except (TypeError, ValueError, IndexError):
            return None

    def carte(self, numero, l: int, h: int, rayon: int) -> Image.Image:
        cle = (int(numero), l, h, rayon)
        if cle not in self._cartes:
            self._cartes[cle] = carte_photo(self.photo(numero), l, h, rayon, focale=self.focale(numero))
        return self._cartes[cle]

    def degrade_bas(self) -> Image.Image:
        """Voile sombre qui monte du bas de l'image (pour lire le texte sur une photo)."""
        if self._degrade is None:
            masque = Image.new("L", (1, self.h))
            masque.putdata([int(235 * borne((y / self.h - 0.28) / 0.6) ** 1.4) for y in range(self.h)])
            self._degrade = masque.resize((self.l, self.h))
        return self._degrade

    def haut_centre(self, hauteur_contenu: float, decalage: float = 0.0) -> int:
        """Ordonnee du haut d'un contenu de la hauteur donnee, centre dans la zone utile de l'ecran."""
        zone_haut, zone_bas = self.h * 0.11, self.h * (self.zone_bas or 0.84)
        return int(max(zone_haut, zone_haut + (zone_bas - zone_haut - hauteur_contenu) / 2 + decalage * self.h))

    def fond(self, couleur: tuple, t: float, glow: tuple = None) -> Image.Image:
        """
        Fond de scene. Style Google : degrade doux, lueur bleutee et formes pastel (l'univers de Google). Autres styles, direction « studio » :
        un aplat a peine degrade et UNE grande forme ton sur ton (disque ou bloc, differente d'une scene a l'autre) qui glisse lentement,
        comme le decor d'un motion designer. Ni halo flou ni motifs qui flottent : ce sont les marques des videos generees a la chaine.
        """
        if self.direction == "keynote":
            return Image.new("RGB", (self.l, self.h), couleur)
        clair = luminance(couleur) > 0.85
        if not self.google:
            glow = None
        if clair and glow is not None:
            glow = melanger(glow, (255, 255, 255), 0.84)
        cle = (couleur, glow)
        if cle not in self._fonds:
            if clair:
                haut, bas = couleur, melanger(couleur, (206, 212, 222), 0.30 if self.google else 0.08)
            else:
                haut, bas = couleur, melanger(couleur, (0, 0, 0), 0.45 if self.google else 0.20)
            ligne = Image.new("RGB", (1, self.h))
            ligne.putdata([melanger(haut, bas, y / max(1, self.h - 1)) for y in range(self.h)])
            self._fonds[cle] = ligne.resize((self.l, self.h))
        image = self._fonds[cle].copy()
        if glow is not None:
            if glow not in self._glows:
                taille = int(max(self.l, self.h) * 0.9)
                masque = Image.new("L", (taille, taille), 0)
                ImageDraw.Draw(masque).ellipse((taille * 0.18, taille * 0.18, taille * 0.82, taille * 0.82), fill=85)
                masque = masque.filter(ImageFilter.GaussianBlur(taille * 0.12))
                self._glows[glow] = (Image.new("RGB", (taille, taille), glow), masque)
            lueur, masque = self._glows[glow]
            x = int(self.l * 0.5 - masque.size[0] / 2 + math.sin(t * 0.7) * self.l * 0.06)
            y = int(self.h * 0.78 - masque.size[1] / 2 + math.cos(t * 0.5) * self.h * 0.03)
            image.paste(lueur, (x, y), masque)
        self._decor(image, couleur, t)
        return image

    def _decor(self, image: Image.Image, couleur: tuple, t: float) -> None:
        """Decor du fond : formes Google (style Google), sinon une grande forme ton sur ton qui change a chaque scene et derive tres lentement (parallaxe)."""
        d = ImageDraw.Draw(image)
        if self.google:
            trait = melanger(couleur, CREME if luminance(couleur) < 0.5 else (0, 0, 0), 0.10)
            if luminance(couleur) > 0.85:                  # formes pastel qui dérivent, et quatre points aux couleurs de Google sur le bord droit
                for k, (cx, cy, r, pastel) in enumerate(((0.96, 0.10, 0.26, (244, 248, 254)), (0.0, 0.55, 0.30, (253, 244, 243)), (0.92, 0.88, 0.24, (255, 250, 232)))):
                    x, y, rr = self.l * cx + math.sin(t * 0.5 + k) * self.l * 0.02, self.h * cy + math.cos(t * 0.4 + k) * self.h * 0.015, min(self.l, self.h) * r
                    d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=pastel)
                for k, couleur_point in enumerate(self.t["points"]):
                    x, y = self.l * 0.965 + math.sin(t * 0.9 + k * 1.3) * self.px(8), self.h * (0.22 + 0.13 * k) + math.cos(t * 0.7 + k) * self.px(10)
                    d.ellipse((x - self.px(8), y - self.px(8), x + self.px(8), y + self.px(8)), fill=couleur_point)
            for k, (cx, cy, r, vitesse) in enumerate(((0.88, 0.16, 0.34, 0.35), (0.04, 0.80, 0.42, -0.25))):
                x = self.l * cx + math.sin(t * vitesse + k) * self.l * 0.03
                y = self.h * cy + math.cos(t * vitesse * 0.8 + k) * self.h * 0.02
                rayon = min(self.l, self.h) * r
                d.ellipse((x - rayon, y - rayon, x + rayon, y + rayon), outline=trait, width=max(2, self.px(2)))
            return
        if self.decor == "aucun":
            return
        if self.decor in ("filets", "cadre"):            # editorial : deux filets fins ; premium : un cadre fin a quelques pixels du bord
            trait = melanger(couleur, CREME if luminance(couleur) < 0.5 else (0, 0, 0), 0.22)
            m, epaisseur = self.px(40), max(1, self.px(2))
            if self.decor == "filets":
                for y in (self.px(118), self.h - self.px(80)):
                    d.rectangle((self.px(76), y, self.l - self.px(76), y + epaisseur - 1), fill=trait)
            else:
                d.rectangle((m, m, self.l - m, self.h - m), outline=trait, width=epaisseur)
            return
        if self.decor == "bandes":                       # energique : deux bandes obliques franches, teintees de la marque, qui filent
            ton = melanger(couleur, self.t["accent"] if contraste(couleur, self.t["accent"]) > 1.4 else (CREME if luminance(couleur) < 0.5 else (0, 0, 0)), 0.16)
            l, h = self.l, self.h
            avance = (t * 0.06) % 1.0
            for k, (debut, largeur) in enumerate(((0.55, 0.16), (0.78, 0.07))):
                x = l * (debut - 0.25 * avance) + (self.indice_scene % 2) * l * 0.1
                d.polygon([(x, h), (x + l * largeur, h), (x + l * largeur + h * 0.6, 0), (x + h * 0.6, 0)], fill=ton)
            return
        sombre = luminance(couleur) < 0.5                    # forme teintee de la couleur de la marque (ou plus claire / plus foncee sur un fond deja de cette couleur)
        teinte = self.t["accent"] if contraste(couleur, self.t["accent"]) > 1.4 else (CREME if sombre else (0, 0, 0))
        ton = melanger(couleur, teinte, 0.10 if sombre else 0.06)
        m, l, h = min(self.l, self.h), self.l, self.h
        derive = t * m * 0.014                               # glisse lineaire et lente : une camera qui passe, pas une forme qui flotte
        forme = self.indice_scene % 4
        if forme == 0:                                      # grand disque coupe par le bord droit
            r, cx, cy = m * 0.62, l * 1.02 - derive, h * 0.26
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ton)
        elif forme == 1:                                    # grand triangle ancre dans le coin bas gauche
            d.polygon([(0, h * 0.40 + derive * 0.4), (0, h), (l * 0.64 + derive, h)], fill=ton)
        elif forme == 2:                                    # disque qui deborde en bas a gauche
            r, cx, cy = m * 0.72, -l * 0.04 + derive, h * 1.02
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ton)
        else:                                               # bloc vertical sur la droite
            d.rectangle((l * 0.76 - derive, 0, l, h), fill=ton)

def coller(image: Image.Image, calque: Image.Image, x: int, y: int, opacite: float = 1.0) -> None:
    """Colle un calque RGBA sur l'image RGB (opacite 0 a 1)."""
    if opacite <= 0:
        return
    alpha = calque.getchannel("A")
    if opacite < 1:
        alpha = alpha.point(lambda v: int(v * opacite))
    image.paste(calque.convert("RGB"), (int(x), int(y)), alpha)


def calque_revele(image: Image.Image, calque: Image.Image, x: int, y: int, hauteur: int, avance: float, marge: int = 10) -> None:
    """Revele un calque en le faisant monter derriere le bord inferieur d'un masque de la hauteur d'une ligne (mouvement de titre type motion design)."""
    if avance <= 0:
        return
    boite = Image.new("RGBA", (calque.size[0], hauteur), (0, 0, 0, 0))
    decalage = int((1 - avance) * hauteur * 1.1)
    boite.paste(calque, (0, decalage - marge // 2), calque)
    coller(image, boite, x, y)


# --------------------------------------------------------------------------- composition typographique

def decouper_segments(texte: str) -> list:
    """
    « Votre *fiche Google* est d'_Agen_, la ville » -> [(mot, style, colle)] ; style : "n", "pastille" (*...*) ou "serif" (_..._) ; colle=True quand
    le segment suit le precedent SANS espace (d'*Ath*, *Ath*,) : il reste attache a lui, sur la meme ligne. Un marqueur isole est ignore.
    """
    segments, precedent_fini_par_espace = [], True
    for morceau in re.split(r"(\*[^*\n]+\*|_[^_\n]+_)", texte or ""):
        if not morceau:
            continue
        if len(morceau) > 2 and morceau[0] == "*" and morceau[-1] == "*":
            style, mots = "pastille", [morceau[1:-1].strip()]
        elif len(morceau) > 2 and morceau[0] == "_" and morceau[-1] == "_":
            style, mots = "serif", morceau[1:-1].split()
        else:
            style, mots = "n", sans_balises(morceau).split()
        for i, mot in enumerate(mots):
            if mot and segments and re.fullmatch(r"[?!:;»%]+", mot):           # « claquée ? » : la ponctuation reste sur la ligne de son mot
                segments.append((" " + mot, style if style != "pastille" else "n", True))
            elif mot:
                segments.append((mot, style, i == 0 and bool(segments) and not morceau[0].isspace() and not precedent_fini_par_espace))
        precedent_fini_par_espace = morceau[-1].isspace() if mots else True
    return segments


def decouper_texte(texte: str) -> list:
    """« Votre *fiche Google* est _invisible_ » -> [("Votre", "n"), ("fiche Google", "pastille"), ("est", "n"), ("invisible", "serif")]."""
    return [(mot, style) for mot, style, _ in decouper_segments(texte)]


def composer(ctx: Contexte, texte: str, taille: int, largeur_max: float, nom: str = GRAS, interligne: float = 1.12) -> dict:
    """Place les mots sur des lignes : {"lignes": [[(mot, style, x, largeur)]], "hauteur_ligne", "hauteur"}. Les mots surlignes forment un seul bloc."""
    groupes = []
    for mot, style, colle in decouper_segments(texte):
        if colle and groupes:
            groupes[-1].append((mot, style))
        else:
            groupes.append([(mot, style)])
    espace = largeur_texte(" ", nom, taille) * 1.05
    lignes, courante, x = [], [], 0.0
    for groupe in groupes:
        largeurs = []
        for mot, style in groupe:
            police_mot = SERIF if style == "serif" else nom
            taille_mot = int(taille * 1.12) if style == "serif" else taille
            largeurs.append(largeur_texte(mot, police_mot, taille_mot) + (0.5 * taille if style == "pastille" else 0))
        if courante and x + sum(largeurs) > largeur_max:
            lignes.append(courante)
            courante, x = [], 0.0
        for (mot, style), w in zip(groupe, largeurs):
            courante.append((mot, style, x, w))
            x += w
        x += espace
    if courante:
        lignes.append(courante)
    hauteur_ligne = int(taille * interligne * 1.18)
    return {"lignes": lignes, "hauteur_ligne": hauteur_ligne, "hauteur": hauteur_ligne * len(lignes), "taille": taille, "nom": nom}


def dessiner_bloc(ctx: Contexte, image: Image.Image, bloc: dict, x0: int, y0: int, t: float, debut: float = 0.0, pas: float = 0.09, alignement: str = "gauche",
                  largeur_zone: float = 0.0, couleur: tuple = None, couleur_accent: tuple = None, couleur_serif: tuple = None) -> int:
    """
    Dessine un bloc compose LIGNE par ligne : chaque ligne monte derriere un masque, ses mots a quelques centiemes d'ecart (le mot par mot regulier
    est la signature des sous-titres automatiques). Le mot surligne se trace comme au surligneur. Renvoie le nombre de mots.
    """
    taille, nom, hauteur_ligne = bloc["taille"], bloc["nom"], bloc["hauteur_ligne"]
    couleur = couleur or ctx.t["texte"]
    couleur_accent = couleur_accent or ctx.t["accent"]
    couleur_serif = couleur_serif or ctx.t["accent_texte"]
    rang = 0
    duree, anim = ctx.rythme["duree"], ctx.anim
    pas_ligne = (pas * 1.5 + 0.04) * ctx.rythme["pas"]
    for numero, ligne in enumerate(bloc["lignes"]):
        total = ligne[-1][2] + ligne[-1][3] - ligne[0][2]
        decalage = 0 if alignement == "gauche" else (largeur_zone - total) / 2
        y = y0 + numero * hauteur_ligne
        x_ligne = x0 + decalage + ligne[0][2]
        for k, (mot, style, x, w) in enumerate(ligne):
            ecart_mot = {"flou": 0.08, "echelle": 0.07}.get(anim, 0.03) * ctx.rythme["pas"]
            avance = (t - debut - pas_ligne * numero - (0 if anim == "glissement" else ecart_mot * k)) / duree
            rang += 1
            if avance <= 0:
                continue
            xm = int(x0 + decalage + x)
            if style == "pastille":
                # Coup de surligneur : la pastille se trace de gauche a droite (le mot apparait avec elle), puis se pose avec un leger rebond.
                largeur, hauteur = int(w), int(hauteur_ligne * 0.86)
                trace = sortie_cubique(borne(avance * 1.3))
                visible = max(int(hauteur * 0.3), int(largeur * trace))
                calque = Image.new("RGBA", (largeur + 40, hauteur + 40), (0, 0, 0, 0))
                d = ImageDraw.Draw(calque)
                d.rounded_rectangle((20, 20, 20 + visible, 20 + hauteur), radius=int(hauteur * 0.26), fill=couleur_accent + (255,))
                texte_img = image_texte(mot, nom, taille, ctx.t["sur_accent"])
                tx = 20 + int(0.25 * taille) - 10
                montee = int((1 - sortie_expo(borne((avance - 0.12) * 1.8))) * hauteur * 0.35)
                coupe = max(0, min(texte_img.size[0], 20 + visible - tx))
                ty = 20 + int((hauteur - texte_img.size[1]) / 2) + 2 + montee
                hauteur_visible = min(texte_img.size[1], 20 + hauteur - ty)            # le mot monte DANS la pastille : rien ne depasse en dessous
                if coupe > 0 and hauteur_visible > 0:
                    calque.alpha_composite(texte_img.crop((0, 0, coupe, hauteur_visible)), (tx, ty))
                cx = xm - 20 + (largeur + 40) / 2
                cy = y + hauteur_ligne * 0.5
                coller(image, calque, cx - calque.size[0] / 2, cy - calque.size[1] / 2, borne(avance * 8))
            else:
                police_mot, taille_mot, encre, penche = (SERIF, int(taille * 1.12), couleur_serif, True) if style == "serif" else (nom, taille, couleur, False)
                calque = image_texte(mot, police_mot, taille_mot, encre, penche)
                _animer_mot(ctx, image, calque, anim, mot, police_mot, taille_mot, encre, penche, xm, y, hauteur_ligne, avance, x_ligne, total,
                            t - debut - pas_ligne * numero, duree)
    return rang


def _animer_mot(ctx, image, calque, anim, mot, police_mot, taille_mot, encre, penche, xm, y, hauteur_ligne, avance, x_ligne, total, t_ligne, duree) -> None:
    """Un mot d'un titre selon l'animation choisie (voir ANIMS_TEXTE). avance : progression du mot (0 -> 1) ; t_ligne : temps depuis le depart de sa ligne."""
    c = ctx.courbe(avance)
    if anim == "cascade" and not penche and len(mot) > 1:
        f = police(police_mot, taille_mot)
        for j, lettre in enumerate(mot):
            avance_lettre = (t_ligne - (xm - x_ligne) / max(1.0, total) * 0.35 - 0.028 * j) / (duree * 0.8)
            if avance_lettre > 0 and lettre.strip():
                lettre_img = image_texte(lettre, police_mot, taille_mot, encre)
                calque_revele(image, lettre_img, int(xm + f.getlength(mot[:j])) - 10, y, max(hauteur_ligne, lettre_img.size[1]), ctx.courbe(avance_lettre))
        return
    if anim == "glissement":                         # la ligne entiere se devoile de gauche a droite, en glissant un peu
        visible = (x_ligne + total * ctx.courbe(t_ligne / (duree * 1.25))) - (xm - 10)
        if visible <= 0:
            return
        morceau = calque.crop((0, 0, int(min(calque.size[0], visible + 10)), calque.size[1]))
        coller(image, morceau, xm - 10 - (1 - c) * ctx.px(24), y - 5)
        return
    if anim == "flou":                               # mise au point : le mot sort du flou en apparaissant
        rayon = (1 - c) * taille_mot * 0.11
        flou = calque.filter(ImageFilter.GaussianBlur(rayon)) if rayon > 0.4 else calque
        coller(image, flou, xm - 10, y - 5, borne(c * 1.4))
        return
    if anim == "echelle":                            # impact : un peu plus grand, il se pose a sa place
        s = 1.22 - 0.22 * c
        if abs(s - 1) > 0.004:
            grand = calque.resize((max(1, int(calque.size[0] * s)), max(1, int(calque.size[1] * s))), Image.BILINEAR)
            coller(image, grand, xm - 10 - (grand.size[0] - calque.size[0]) / 2, y - 5 - (grand.size[1] - calque.size[1]) / 2, borne(c * 2.5))
        else:
            coller(image, calque, xm - 10, y - 5)
        return
    calque_revele(image, calque, xm - 10, y, max(hauteur_ligne, calque.size[1]), c)          # le masque couvre TOUTE la lettre : les queues (g, p, q, y) ne sont jamais rognees


def echelle_pour(ctx: Contexte, mesure, zone: float = None, minimum: float = 0.5) -> float:
    """Plus grande echelle (<= 1) pour laquelle le contenu (hauteur donnee par mesure(e)) tient dans la zone utile de l'ecran."""
    zone = zone or (ctx.h * (ctx.zone_bas - 0.11) if ctx.zone_bas else ctx.h * 0.73)
    e = 1.0
    while e > minimum:
        if mesure(e) <= zone:
            return e
        e *= 0.92
    return minimum


def etiquette(ctx: Contexte, image: Image.Image, texte: str, x: int, y: int, couleur: tuple, taille: int = 26, opacite: float = 1.0) -> None:
    """Petite etiquette en majuscules espacees (style « kicker »), reduite si elle depasserait de l'ecran."""
    texte = sans_balises(texte).upper()
    taille_px = ctx.px(taille)
    largeur_dispo = ctx.l - x - ctx.px(76)
    while taille_px > 12 and sum(police(NORMAL, taille_px).getlength(c) + 0.16 * taille_px for c in texte) > largeur_dispo:
        taille_px -= 1
    coller(image, image_texte(texte, NORMAL, taille_px, couleur, False, 0.16), x - 10, y - 10, opacite)


# --------------------------------------------------------------------------- scenes

def _objet_decor(ctx: Contexte, image: Image.Image, objet: str, t: float, bas: bool = False, haut: float = None) -> None:
    """
    Objet illustre (repere, etoiles, fiche...) pose sur un grand disque pale, qui arrive puis se pose. A droite (horizontal) ; sinon sous le texte :
    haut = bas du texte, l'objet et son disque tiennent ENTIEREMENT dans la place qui reste (jamais par-dessus un texte).
    """
    horizontal = ctx.format == "horizontal"
    taille = int(min(ctx.l, ctx.h) * (0.34 if bas else (0.5 if horizontal else 0.46)))
    cx, cy = (ctx.l * 0.5, ctx.h * 0.79) if bas else ((ctx.l * 0.76, ctx.h * 0.5) if horizontal else (ctx.l * 0.5, ctx.h * (0.70 if ctx.format == "vertical" else 0.72)))
    if haut is not None and not horizontal and not bas:
        dispo = max(ctx.px(150), ctx.h * 0.88 - haut)
        taille = int(min(taille, dispo / 1.62))                     # disque de 1,56 fois l'objet : il tient dans la place libre
        cy = haut + dispo / 2
    pousse = sortie_expo((t - 0.2) / 0.7)
    rayon = taille * (0.64 if bas else 0.78) * pousse
    d = ImageDraw.Draw(image)
    d.ellipse((cx - rayon, cy - rayon, cx + rayon, cy + rayon), fill=(232, 240, 254) if ctx.google else melanger(ctx.t["fond"], ctx.t["accent"], 0.30))
    if ctx.google:
        for i, couleur in enumerate(ctx.t["points"]):
            angle = t * 0.6 + i * math.pi / 2
            x, y = cx + rayon * 1.12 * math.cos(angle), cy + rayon * 0.96 * math.sin(angle)
            d.ellipse((x - ctx.px(14), y - ctx.px(14), x + ctx.px(14), y + ctx.px(14)), fill=couleur)
    p = sortie_rebond((t - 0.5) / 0.6)
    if p > 0:
        sprite = personnage.accessoire(objet, taille, ctx.t["accent"], ctx.t["accent2"], (255, 255, 255) if ctx.google else CREME, t)
        s = max(0.05, p)
        sprite = sprite.resize((max(1, int(taille * s)), max(1, int(taille * s))), Image.BILINEAR)
        coller(image, sprite, cx - sprite.size[0] / 2, cy - sprite.size[1] / 2, borne(p * 2.5))


def scene_hook(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    marge = ctx.px(76)
    base = 122 if ctx.format != "horizontal" else 96
    objet = sc.get("accessoire") if sc.get("accessoire") in personnage.ACCESSOIRES and sc.get("accessoire") != "aucun" else ""
    haut_horizontal = ctx.format == "horizontal"
    largeur_zone = ctx.l * 0.52 if (objet and haut_horizontal) else ctx.l - 2 * marge

    def blocs(e):
        titre = composer(ctx, sc.get("texte", ""), ctx.px(base * e), largeur_zone)
        petit = composer(ctx, sc["sous_texte"], ctx.px(44 * e), largeur_zone, NORMAL, 1.15) if sc.get("sous_texte") else None
        return titre, petit

    def mesure(e):
        titre, petit = blocs(e)
        return titre["hauteur"] + (ctx.px(36 * e) + petit["hauteur"] if petit else 0)

    e = echelle_pour(ctx, mesure, ctx.h * 0.40 if (objet and not haut_horizontal) else None)
    bloc, petit = blocs(e)
    y0 = int(ctx.h * 0.13) if (objet and not haut_horizontal) else ctx.haut_centre(mesure(e), -0.01)
    if objet:                                       # l'objet se place sous le texte mesure (vertical, carre) : il ne le cache jamais
        _objet_decor(ctx, image, objet, t, haut=None if haut_horizontal else y0 + mesure(e) + ctx.px(36))
    dessiner_bloc(ctx, image, bloc, marge, y0, t, 0.10)
    if petit:
        suite = 0.1 + 0.09 * sum(len(l) for l in bloc["lignes"]) + 0.5
        for i, ligne in enumerate(petit["lignes"]):
            texte = " ".join(m for m, _, _, _ in ligne)
            coller(image, image_texte(texte, NORMAL, ctx.px(44 * e), ctx.t["texte2"]), marge - 10, y0 + bloc["hauteur"] + ctx.px(36 * e) + i * petit["hauteur_ligne"], borne((t - suite) / 0.5))
    return image


def _phrase_mots(sc: dict, t: float) -> tuple:
    """(phrases, numero de la phrase a l'ecran, temps depuis son arrivee, sur un aplat de couleur ?) pour une scene « mots »."""
    phrases = [str(p) for p in (sc.get("items") or []) if str(p).strip()][:5] or [str(sc.get("texte") or "")]
    part = max(0.5, float(sc.get("duree") or 3.0) / len(phrases))
    k = min(len(phrases) - 1, int(max(0.0, t) / part))
    return phrases, k, t - k * part, k % 2 == 1


def scene_mots(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """
    Typographie cinetique : 2 a 5 phrases tres courtes en tres gros, plein cadre, qui se coupent l'une l'autre (une sur deux sur un aplat de la couleur
    de la marque, alignement qui change) : le texte est le sujet, comme dans les Reels regardes sans le son.
    """
    phrases, k, local, inverse = _phrase_mots(sc, t)
    inverse = inverse and not ctx.google
    fond = ctx.t["accent"] if inverse else ctx.t["fond"]
    encre = ctx.t["sur_accent"] if inverse else ctx.t["texte"]
    image = ctx.fond(fond, t)
    phrase = sans_balises(phrases[k]) if inverse else phrases[k]
    marge = ctx.px(76)
    largeur = ctx.l - 2 * marge
    base = 220 if ctx.format != "horizontal" else 170
    def mesure(e):                                     # hauteur du bloc ; un mot plus large que l'ecran compte comme « trop grand »
        essai = composer(ctx, phrase, ctx.px(base * e), largeur, GRAS, 0.98)
        trop_large = any(ligne[-1][2] + ligne[-1][3] > largeur for ligne in essai["lignes"])
        return ctx.h * 10 if trop_large else essai["hauteur"]

    e = echelle_pour(ctx, mesure, ctx.h * 0.6, 0.3)
    bloc = composer(ctx, phrase, ctx.px(base * e), largeur, GRAS, 0.98)
    y0 = int((ctx.h - bloc["hauteur"]) / 2)
    dessiner_bloc(ctx, image, bloc, marge, y0, local, 0.0, 0.05, "centre" if k % 3 == 2 else "gauche", largeur, encre, ctx.t["accent"],
                  encre if inverse else ctx.t["accent_texte"])
    return image


_MASQUES_FENETRE = {}


def scene_fenetre(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """
    Texte fenetre : un ou deux mots en lettres geantes a travers lesquelles on voit une photo du client, qui derive lentement ; a la fin, les lettres
    s'ouvrent jusqu'a remplir l'ecran (la photo prend tout le cadre, comme une transition).
    """
    image = ctx.fond(ctx.t["fond"], t)
    mot = " ".join(sans_balises(sc.get("texte") or ctx.marque or "").split()).upper()[:24] or "·"
    duree = float(sc.get("duree") or 3.5)
    taille = ctx.px(420)
    while taille > 40 and (largeur_texte(mot, GRAS, taille) > ctx.l * 0.88 or taille > ctx.h * 0.4):
        taille = int(taille * 0.92)
    cy = ctx.h * 0.44
    cle = (mot, taille, ctx.l, ctx.h, _CHEMINS_POLICES.get(GRAS, ""))
    if cle not in _MASQUES_FENETRE:
        if len(_MASQUES_FENETRE) > 24:
            _MASQUES_FENETRE.clear()
        masque = Image.new("L", (ctx.l, ctx.h), 0)
        f = police(GRAS, taille)
        boite = ImageDraw.Draw(masque).textbbox((0, 0), mot, font=f)
        ImageDraw.Draw(masque).text(((ctx.l - (boite[2] - boite[0])) / 2 - boite[0], cy - (boite[3] - boite[1]) / 2 - boite[1]), mot, font=f, fill=255)
        traits, debut_trait = [], None                                                     # traits pleins sur la ligne du milieu : on zoomera au coeur du plus epais
        for x in range(ctx.l + 1):
            plein = x < ctx.l and masque.getpixel((x, int(cy))) > 200
            if plein and debut_trait is None:
                debut_trait = x
            elif not plein and debut_trait is not None:
                traits.append((x - debut_trait, -abs((x + debut_trait) / 2 - ctx.l / 2), (x + debut_trait) / 2))
                debut_trait = None
        x_trait = int(max(traits)[2]) if traits else ctx.l // 2
        haut_trait = bas_trait = int(cy)                                                   # puis le milieu du trait a la verticale
        while haut_trait > 0 and masque.getpixel((x_trait, haut_trait - 1)) > 200:
            haut_trait -= 1
        while bas_trait < ctx.h - 1 and masque.getpixel((x_trait, bas_trait + 1)) > 200:
            bas_trait += 1
        _MASQUES_FENETRE[cle] = (masque, x_trait, (haut_trait + bas_trait) / 2)
    masque, cx, cy_trait = _MASQUES_FENETRE[cle]
    arrivee = ctx.courbe(t / (ctx.rythme["duree"] * 1.6))
    ouverture = borne((t - (duree - 0.8)) / 0.7) ** 3                    # la photo a pris tout l'ecran 0,1 s avant la fin
    s = (1.16 - 0.16 * arrivee) * (1 + 120 * ouverture)                  # a la fin, la lettre grossit jusqu'a remplir tout l'ecran
    if abs(s - 1) > 0.002:
        vise = min(1.0, ouverture * 4)
        centre_x, centre_y = ctx.l / 2 + (cx - ctx.l / 2) * vise, cy + (cy_trait - cy) * vise
        masque = masque.transform(masque.size, Image.AFFINE, (1 / s, 0, centre_x * (1 - 1 / s), 0, 1 / s, centre_y * (1 - 1 / s)), resample=Image.BILINEAR)
    if t < 0.35:
        opacite = borne(t / 0.35)
        masque = masque.point(lambda v: int(v * opacite))
    photo = ctx.photo(sc.get("photo") or 1)
    contenu = recadrer(photo, ctx.l, ctx.h, 1.12 - 0.08 * borne(t / duree), focale=ctx.focale(sc.get("photo") or 1)) if photo is not None else Image.new("RGB", (ctx.l, ctx.h), ctx.t["accent"])
    image.paste(contenu.convert("RGB"), (0, 0), masque)
    if sc.get("sous_texte") and ouverture < 0.05:
        img = bloc_texte(sc["sous_texte"], NORMAL, ctx.px(46), ctx.l - 2 * ctx.px(76), ctx.px(150), ctx.t["texte2"], False, True)
        calque_revele(image, img, int((ctx.l - img.size[0]) / 2), int(cy + taille * 0.62), img.size[1], ctx.courbe((t - 0.6) / ctx.rythme["duree"]), 0)
    return image


def _barres(sc: dict) -> list:
    """Barres d'une scene « graphique » : lignes « Libelle : valeur » -> [(libelle, valeur, texte de la valeur)], 5 au plus."""
    barres = []
    for ligne in sc.get("items") or []:
        m = re.match(r"^(.*?)[\s:=]+(-?\d+(?:[.,]\d+)?)\s*\S*\s*$", sans_balises(str(ligne)).strip())
        if m and m.group(1).strip(" :-"):
            barres.append((m.group(1).strip(" :-"), float(m.group(2).replace(",", ".")), m.group(2)))
    return barres[:5]


def scene_graphique(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """
    Graphique en barres construit uniquement avec des chiffres fournis : les barres poussent l'une apres l'autre et leur valeur defile. La premiere
    barre (le client) prend la couleur de la marque, les autres restent neutres.
    """
    image = ctx.fond(ctx.t["fond"], t)
    barres = _barres(sc)
    marge = ctx.px(76)
    largeur = ctx.l - 2 * marge
    titre = composer(ctx, sc.get("titre") or "", ctx.px(80 if ctx.format != "horizontal" else 66), largeur)
    h_barre = ctx.px(62 if ctx.format != "horizontal" else 48)
    taille_lib = ctx.px(36 if ctx.format != "horizontal" else 30)
    pas_barre = int(h_barre + taille_lib * 1.35 + ctx.px(34))
    y0 = ctx.haut_centre(titre["hauteur"] + ctx.px(50) + max(1, len(barres)) * pas_barre)
    dessiner_bloc(ctx, image, titre, marge, y0, t, 0.1)
    maxi = max([b[1] for b in barres] + [1e-9])
    suffixe = sans_balises(sc.get("suffixe") or "")
    d = ImageDraw.Draw(image)
    neutre = melanger(ctx.t["texte"], ctx.t["fond"], 0.6)
    for k, (libelle, valeur, brut) in enumerate(barres):
        p = ctx.courbe((t - 0.45 - 0.16 * k) / (ctx.rythme["duree"] * 2.2))
        if p <= 0:
            continue
        y = y0 + titre["hauteur"] + ctx.px(50) + k * pas_barre
        coller(image, image_texte(libelle, NORMAL, taille_lib, ctx.t["texte2"]), marge - 10, y - 10, borne(p * 3))
        yb = y + int(taille_lib * 1.35)
        longueur = max(h_barre * 0.3, largeur * 0.74 * max(0.0, valeur) / maxi * min(1.0, p))
        d.rounded_rectangle((marge, yb, marge + longueur, yb + h_barre), radius=int(h_barre * 0.22), fill=ctx.t["accent"] if k == 0 else neutre)
        decimales = len(brut.replace(",", ".").split(".")[1]) if ("," in brut or "." in brut) else 0
        valeur_img = image_texte(_formater_nombre(valeur * min(1.0, p), decimales) + (" " + suffixe if suffixe else ""), GRAS, int(h_barre * 0.6), ctx.t["texte"])
        coller(image, valeur_img, marge + longueur + ctx.px(16) - 10, yb + (h_barre - valeur_img.size[1]) / 2, borne(p * 2))
    if sc.get("legende"):
        etiquette(ctx, image, sc["legende"], marge, int(ctx.h * 0.9), ctx.t["texte3"], 24, borne((t - 1.6) / 0.5))
    return image


def _formater_nombre(valeur: float, decimales: int) -> str:
    return f"{valeur:.{decimales}f}".replace(".", ",") if decimales else f"{int(round(valeur))}"


def scene_chiffre(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    accent = ctx.t["accent"]
    image = ctx.fond(accent, t, melanger(accent, (255, 255, 255), 0.25))
    encre = ctx.t["sur_accent"]
    brut = str(sc.get("valeur", "0")).replace(",", ".").replace(" ", "")
    try:
        cible = float(brut)
    except ValueError:
        cible = None                                   # « 24/7 », « 7j/7 » : la valeur s'affiche telle qu'elle est ecrite
    decimales = len(brut.split(".")[1]) if cible is not None and "." in brut else 0
    marge = ctx.px(76)
    cible_texte = str(sc.get("valeur", "0")).strip() if cible is None else _formater_nombre(cible, decimales)
    mots_libelle = re.sub(r"[*_]", "", sc.get("libelle", "")).split()

    def mesures(e):
        taille = min(ctx.px((430 if ctx.format != "horizontal" else 360) * e), int(ctx.h * 0.26))
        while taille > 60 and largeur_texte(cible_texte, GRAS, taille) + largeur_texte(sc.get("suffixe", ""), GRAS, int(taille * 0.38)) > ctx.l * 0.88:
            taille = int(taille * 0.9)
        libelle = composer(ctx, " ".join(f"_{m}_" for m in mots_libelle), ctx.px(78 * e), ctx.l - 2 * marge, NORMAL)
        return taille, libelle

    e = echelle_pour(ctx, lambda e: mesures(e)[0] * 1.3 + mesures(e)[1]["hauteur"])
    taille, bloc = mesures(e)
    haut = ctx.haut_centre(taille * 1.3 + bloc["hauteur"])
    nombre = cible_texte if cible is None else _formater_nombre(cible * sortie_cubique(t / 1.5), decimales)
    img_nombre = image_texte(nombre, GRAS, taille, encre)
    suffixe = sc.get("suffixe", "")
    img_suffixe = image_texte(suffixe, GRAS, int(taille * 0.38), encre) if suffixe else None
    if suffixe.strip() in ("★", "⭐"):                  # la police n'a pas ce signe : on dessine l'etoile
        cote = int(taille * 0.42)
        img_suffixe = Image.new("RGBA", (cote, cote), (0, 0, 0, 0))
        ImageDraw.Draw(img_suffixe).polygon(_etoile((cote / 2, cote / 2), cote * 0.48), fill=encre + (255,))
    largeur_totale = image_texte(cible_texte, GRAS, taille, encre).size[0] + (img_suffixe.size[0] if img_suffixe else 0)
    x = int((ctx.l - largeur_totale) / 2)
    coller(image, img_nombre, x, haut, borne(t / 0.2))
    if img_suffixe:
        coller(image, img_suffixe, x + image_texte(cible_texte, GRAS, taille, encre).size[0] - 6, haut + int(taille * 0.12), borne((t - 0.3) / 0.3))
    dessiner_bloc(ctx, image, bloc, 0, int(haut + taille * 1.3), t, 0.9, 0.07, "centre", ctx.l, encre, encre, encre)
    if sc.get("legende"):
        etiquette(ctx, image, sc["legende"], marge, int(min(ctx.h * 0.88, ctx.h - ctx.px(96) - ctx.px(64))), encre, 26, borne((t - 1.4) / 0.4))      # toujours au-dessus de la barre de progression
    return image


def scene_liste(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    marge = ctx.px(76)
    elements = (sc.get("items") or [])[:5]
    base_carte = 150 if ctx.format != "horizontal" else 120

    def titre_pour(e):
        return composer(ctx, sc.get("titre", ""), ctx.px((92 if ctx.format != "horizontal" else 72) * e), ctx.l - 2 * marge)

    def mesure(e):
        return titre_pour(e)["hauteur"] + ctx.px(60 * e) + len(elements) * (ctx.px(base_carte * e) + ctx.px(28 * e))

    e = echelle_pour(ctx, mesure)
    titre = titre_pour(e)
    hauteur_carte, ecart = ctx.px(base_carte * e), ctx.px(28 * e)
    haut = ctx.haut_centre(mesure(e))
    dessiner_bloc(ctx, image, titre, marge, haut, t, 0.05)
    y0 = haut + titre["hauteur"] + ctx.px(60 * e)
    for i, texte in enumerate(elements):
        debut = 0.7 + 0.45 * i
        avance = (t - debut) / 0.6
        if avance <= 0:
            continue
        glisse = 1 - sortie_rebond(avance)
        x = marge + int(glisse * ctx.l * 0.9)
        y = y0 + i * (hauteur_carte + ecart)
        largeur = ctx.l - 2 * marge
        calque = Image.new("RGBA", (largeur + 8, hauteur_carte + 8), (0, 0, 0, 0))
        d = ImageDraw.Draw(calque)
        d.rounded_rectangle((4, 4, largeur + 4, hauteur_carte + 4), radius=ctx.px(28 * e), fill=ctx.t["carte"] + (255,), outline=melanger(ctx.t["accent"], ctx.t["carte"], 0.45) + (255,), width=2)
        rond = ctx.px(78 * e)
        cx, cy = ctx.px(48 * e) + rond // 2, 4 + hauteur_carte // 2
        d.ellipse((cx - rond // 2, cy - rond // 2, cx + rond // 2, cy + rond // 2), fill=ctx.t["accent"] + (255,))
        trace = borne((t - debut - 0.25) / 0.3)
        points = [(cx - rond * 0.22, cy + rond * 0.02), (cx - rond * 0.06, cy + rond * 0.18), (cx + rond * 0.24, cy - rond * 0.16)]
        if trace > 0:
            if trace < 0.5:
                fin = (points[0][0] + (points[1][0] - points[0][0]) * trace * 2, points[0][1] + (points[1][1] - points[0][1]) * trace * 2)
                d.line([points[0], fin], fill=ctx.t["sur_accent"] + (255,), width=max(2, ctx.px(9 * e)), joint="curve")
            else:
                reste = (trace - 0.5) * 2
                fin = (points[1][0] + (points[2][0] - points[1][0]) * reste, points[1][1] + (points[2][1] - points[1][1]) * reste)
                d.line([points[0], points[1], fin], fill=ctx.t["sur_accent"] + (255,), width=max(2, ctx.px(9 * e)), joint="curve")
        x_texte = ctx.px(48 * e) + rond + ctx.px(34 * e)
        texte_img = bloc_texte(texte, GRAS, ctx.px(50 * e), largeur - x_texte - ctx.px(40), hauteur_carte - ctx.px(30 * e), ctx.t["texte"])
        calque.paste(texte_img, (x_texte, 4 + int((hauteur_carte - texte_img.size[1]) / 2)), texte_img)
        coller(image, calque, x - 4, y - 4, borne(avance * 4))
    return image


def scene_etape(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    marge = ctx.px(76)
    numero = str(sc.get("numero", "01"))

    def elements(e):
        img_numero = image_texte(numero, SERIF, ctx.px(330 * e), ctx.t["accent_texte"], True)
        titre = composer(ctx, sc.get("titre", ""), ctx.px((96 if ctx.format != "horizontal" else 76) * e), ctx.l - 2 * marge)
        petit = composer(ctx, sc.get("texte", ""), ctx.px(46 * e), ctx.l - 2 * marge, NORMAL, 1.2)
        return img_numero, titre, petit

    def mesure(e):
        img_numero, titre, petit = elements(e)
        return img_numero.size[1] + titre["hauteur"] + ctx.px(44 * e) + petit["hauteur"]

    e = echelle_pour(ctx, mesure)
    img_numero, titre, petit = elements(e)
    y = ctx.haut_centre(mesure(e))
    calque_revele(image, img_numero, marge - 10, y, img_numero.size[1] - ctx.px(40 * e), sortie_expo(t / 0.7), 0)
    if sc.get("kicker"):
        etiquette(ctx, image, sc["kicker"], marge + img_numero.size[0] - ctx.px(10), y + int(img_numero.size[1] * 0.72), ctx.t["texte"], 28, borne((t - 0.4) / 0.4))
    y_titre = y + img_numero.size[1] + ctx.px(10 * e)
    dessiner_bloc(ctx, image, titre, marge, y_titre, t, 0.35)
    debut = 0.35 + 0.09 * sum(len(l) for l in titre["lignes"]) + 0.4
    for i, ligne in enumerate(petit["lignes"]):
        texte = " ".join(m for m, _, _, _ in ligne)
        coller(image, image_texte(texte, NORMAL, ctx.px(46 * e), ctx.t["texte2"]), marge - 10, y_titre + titre["hauteur"] + ctx.px(34 * e) + i * petit["hauteur_ligne"], borne((t - debut - 0.12 * i) / 0.5))
    return image


def scene_chapitre(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """
    Carton de chapitre (videos longues) : « CHAPITRE » en petites capitales, grand numero en serif, un trait qui se trace, puis le titre et un sous-titre.
    Sert aussi a construire les chapitres horodates de la description YouTube.
    """
    image = ctx.fond(ctx.t["fond2"], t, ctx.t["accent2"])
    marge = ctx.px(96)
    horizontal = ctx.format == "horizontal"
    numero = str(sc.get("numero", "01"))

    def elements(e):
        img_numero = image_texte(numero, SERIF, ctx.px((260 if horizontal else 300) * e), ctx.t["accent_texte"], True)
        titre = composer(ctx, sc.get("titre", "") or sc.get("texte", ""), ctx.px((92 if horizontal else 100) * e), ctx.l - 2 * marge)
        petit = composer(ctx, sc.get("sous_texte", ""), ctx.px(44 * e), ctx.l - 2 * marge, NORMAL, 1.2) if sc.get("sous_texte") else None
        return img_numero, titre, petit

    def mesure(e):
        img_numero, titre, petit = elements(e)
        return ctx.px(60 * e) + img_numero.size[1] + ctx.px(40 * e) + titre["hauteur"] + (ctx.px(30 * e) + petit["hauteur"] if petit else 0)

    e = echelle_pour(ctx, mesure)
    img_numero, titre, petit = elements(e)
    y = ctx.haut_centre(mesure(e))
    etiquette(ctx, image, "CHAPITRE", marge, y, ctx.t["accent_texte"], 30, borne(t / 0.4))
    y += ctx.px(60 * e)
    calque_revele(image, img_numero, marge - 10, y, img_numero.size[1], sortie_expo(borne((t - 0.1) / 0.7)), 0)
    y += img_numero.size[1] + ctx.px(10 * e)
    trait = int((ctx.l - 2 * marge) * entree_sortie(borne((t - 0.35) / 0.8)))
    if trait > 0:
        ImageDraw.Draw(image).rectangle((marge, y, marge + trait, y + max(3, ctx.px(6))), fill=ctx.t["accent"])
    y += ctx.px(30 * e)
    dessiner_bloc(ctx, image, titre, marge, y, t, 0.55)
    if petit:
        debut = 0.55 + 0.09 * sum(len(l) for l in titre["lignes"]) + 0.3
        for i, ligne in enumerate(petit["lignes"]):
            texte = " ".join(m for m, _, _, _ in ligne)
            coller(image, image_texte(texte, NORMAL, ctx.px(44 * e), ctx.t["texte2"]), marge - 10, y + titre["hauteur"] + ctx.px(30 * e) + i * petit["hauteur_ligne"],
                   borne((t - debut - 0.12 * i) / 0.5))
    return image


def _logo_ou_initiale(ctx: Contexte, cote: int, nom: str) -> Image.Image:
    """Logo du client dans une pastille blanche, ou son initiale sur la couleur d'accent (sans logo)."""
    calque = _aa(cote, cote, lambda d, f: d.rounded_rectangle((0, 0, cote * f - 1, cote * f - 1), radius=int(cote * 0.28) * f,
                                                             fill=((255, 255, 255) if ctx.logo is not None else ctx.t["accent"]) + (255,)))
    if ctx.logo is not None:
        logo = ctx.logo.copy().convert("RGBA")
        logo.thumbnail((int(cote * 0.72), int(cote * 0.72)))
        calque.alpha_composite(logo, ((cote - logo.size[0]) // 2, (cote - logo.size[1]) // 2))
    else:
        lettre = image_texte((nom or "?").strip()[:1].upper() or "?", GRAS, int(cote * 0.52), ctx.t["sur_accent"])
        calque.alpha_composite(lettre, ((cote - lettre.size[0]) // 2, (cote - lettre.size[1]) // 2 - int(cote * 0.04)))
    return calque


def scene_intro(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """Intro de marque (2 a 3 s) : deux ondes de couleur, le logo qui surgit avec un rebond, puis le nom et l'accroche qui montent."""
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    d = ImageDraw.Draw(image)
    nom = sc.get("nom") or ctx.marque
    cx, cy = ctx.l / 2, ctx.h * (0.42 if ctx.format != "horizontal" else 0.40)
    cote = int(min(ctx.l, ctx.h) * 0.24)
    for k, couleur in enumerate((ctx.t["accent"], ctx.t["accent2"])):
        p = borne((t - 0.05 - 0.18 * k) / 0.9)
        if 0 < p < 1:
            r = cote * 0.5 + p * min(ctx.l, ctx.h) * 0.55
            d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=melanger(ctx.t["fond"], couleur, 1 - p), width=max(2, int(ctx.px(14) * (1 - p))))
    apparition = sortie_rebond(borne((t - 0.12) / 0.6))
    if apparition > 0.02:
        logo = _logo_ou_initiale(ctx, cote, nom)
        cote_vu = max(2, int(cote * apparition))
        logo = logo.resize((cote_vu, cote_vu), Image.LANCZOS)
        coller(image, logo, cx - cote_vu / 2, cy - cote_vu / 2)
    titre = composer(ctx, nom or "", ctx.px(96 if ctx.format != "horizontal" else 84), ctx.l * 0.84)
    y = int(cy + cote / 2 + ctx.px(50))
    dessiner_bloc(ctx, image, titre, int((ctx.l - ctx.l * 0.84) / 2), y, t, 0.55, alignement="centre", largeur_zone=ctx.l * 0.84)
    if sc.get("accroche"):
        texte = image_texte(sc["accroche"], NORMAL, ctx.px(44), ctx.t["texte2"])
        coller(image, texte, (ctx.l - texte.size[0]) / 2, y + titre["hauteur"] + ctx.px(20), borne((t - 1.0) / 0.5))
    return image


def scene_fin_youtube(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """
    Ecran de fin YouTube (20 s) : remerciement, et les emplacements que YouTube remplit lui-meme (« video suivante » a gauche, « s'abonner » a droite),
    a regler dans YouTube Studio > Ecran de fin. En vertical ou carre (Shorts : pas d'ecran de fin), un simple ecran de cloture.
    """
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent2"])
    d = ImageDraw.Draw(image)
    nom = sc.get("nom") or ctx.marque
    texte = sc.get("texte") or "Merci d'avoir regardé"
    sous_texte = sc.get("sous_texte") or "Abonnez-vous pour ne rien manquer"
    if ctx.format == "horizontal":
        titre = composer(ctx, texte, ctx.px(78), ctx.l * 0.8)
        y_titre = int(ctx.h * 0.12)
        dessiner_bloc(ctx, image, titre, ctx.px(110), y_titre, t, 0.2)
        coller(image, image_texte(sous_texte, NORMAL, ctx.px(40), ctx.t["texte2"]), ctx.px(100), y_titre + titre["hauteur"] + ctx.px(16), borne((t - 0.8) / 0.5))
        apparition = sortie_cubique(borne((t - 0.5) / 0.7))
        # emplacement « video suivante » (element video de l'ecran de fin : 16:9, environ 40 % de la largeur)
        lv, hv = int(ctx.l * 0.40), int(ctx.l * 0.40 * 9 / 16)
        xv, yv = int(ctx.l * 0.08), int(ctx.h * 0.42 + (1 - apparition) * ctx.px(60))
        if apparition > 0.01:
            cadre = _aa(lv, hv, lambda dd, f: dd.rounded_rectangle((0, 0, lv * f - 1, hv * f - 1), radius=ctx.px(22) * f, fill=melanger(ctx.t["fond"], ctx.t["texte"], 0.08) + (255,),
                                                                outline=melanger(ctx.t["fond"], ctx.t["accent"], 0.7) + (255,), width=max(2, ctx.px(4)) * f))
            coller(image, cadre, xv, yv, apparition)
            etiquette_v = image_texte("Vidéo suivante", GRAS, ctx.px(38), ctx.t["texte3"])
            cote_t = ctx.px(30)                                      # triangle « lecture » dessine (le symbole n'existe pas dans la police)
            xe, ye = xv + (lv - etiquette_v.size[0] + cote_t + ctx.px(16)) / 2, yv + (hv - etiquette_v.size[1]) / 2
            if apparition > 0.6:
                ImageDraw.Draw(image).polygon([(xe - cote_t - ctx.px(16), ye + ctx.px(10)), (xe - cote_t - ctx.px(16), ye + ctx.px(10) + cote_t), (xe - ctx.px(16), ye + ctx.px(10) + cote_t / 2)], fill=ctx.t["texte3"])
            coller(image, etiquette_v, xe, ye, apparition)
        # emplacement « s'abonner » (element abonnement : un rond) avec le logo, qui respire doucement
        r = int(ctx.h * 0.17)
        xa, ya = int(ctx.l * 0.72), int(ctx.h * 0.42 + hv / 2)
        souffle = 1.0
        if apparition > 0.01:
            cote = max(2, int(2 * r * souffle * apparition))
            rond = _logo_ou_initiale(ctx, cote, nom)
            masque = Image.new("L", (cote, cote), 0)
            ImageDraw.Draw(masque).ellipse((0, 0, cote - 1, cote - 1), fill=255)
            rond.putalpha(Image.composite(rond.getchannel("A"), masque, masque))
            d.ellipse((xa - cote / 2 - ctx.px(8), ya - cote / 2 - ctx.px(8), xa + cote / 2 + ctx.px(8), ya + cote / 2 + ctx.px(8)), outline=ctx.t["accent"], width=max(2, ctx.px(6)))
            coller(image, rond, xa - cote / 2, ya - cote / 2)
            bouton = image_texte("S'abonner", GRAS, ctx.px(34), ctx.t["sur_accent"])
            lb, hb = bouton.size[0] + ctx.px(56), ctx.px(64)
            fond_bouton = _aa(lb, hb, lambda dd, f: dd.rounded_rectangle((0, 0, lb * f - 1, hb * f - 1), radius=hb * f // 2, fill=ctx.t["accent"] + (255,)))
            fond_bouton.alpha_composite(bouton, (ctx.px(28), (hb - bouton.size[1]) // 2))
            coller(image, fond_bouton, xa - lb / 2, ya + r + ctx.px(36), apparition)
        return image
    cote = int(min(ctx.l, ctx.h) * 0.26)
    apparition = sortie_rebond(borne((t - 0.2) / 0.6))
    if apparition > 0.02:
        logo = _logo_ou_initiale(ctx, cote, nom).resize((max(2, int(cote * apparition)),) * 2, Image.LANCZOS)
        coller(image, logo, (ctx.l - logo.size[0]) / 2, ctx.h * 0.30 - logo.size[1] / 2)
    titre = composer(ctx, texte, ctx.px(88), ctx.l * 0.84)
    y = int(ctx.h * 0.30 + cote / 2 + ctx.px(60))
    dessiner_bloc(ctx, image, titre, int(ctx.l * 0.08), y, t, 0.5, alignement="centre", largeur_zone=ctx.l * 0.84)
    petit = image_texte(sous_texte, NORMAL, ctx.px(42), ctx.t["texte2"])
    coller(image, petit, (ctx.l - petit.size[0]) / 2, y + titre["hauteur"] + ctx.px(24), borne((t - 1.0) / 0.5))
    return image


def dessiner_bandeau(ctx: Contexte, image: Image.Image, sc: dict, t: float) -> None:
    """Bandeau de presentation en bas a gauche (nom et metier d'une personne, nom d'un lieu) : glisse depuis la gauche, puis repart avant la fin."""
    titre = sc.get("bandeau_titre")
    if not titre:
        return
    entree = sortie_expo(borne((t - 0.5) / 0.6))
    sortie = entree_sortie(borne((t - (sc.get("duree", 3.0) - 0.9)) / 0.5))
    p = entree * (1 - sortie)
    if p <= 0.01:
        return
    img_titre = image_texte(titre, GRAS, ctx.px(42), ctx.t["texte"])
    img_sous = image_texte(sc["bandeau_sous_titre"], NORMAL, ctx.px(30), ctx.t["texte2"]) if sc.get("bandeau_sous_titre") else None
    largeur = max(img_titre.size[0], img_sous.size[0] if img_sous else 0) + ctx.px(70)
    hauteur = img_titre.size[1] + (img_sous.size[1] + ctx.px(4) if img_sous else 0) + ctx.px(36)
    carte = _aa(largeur, hauteur, lambda d, f: d.rounded_rectangle((0, 0, largeur * f - 1, hauteur * f - 1), radius=ctx.px(14) * f, fill=ctx.t["fond"] + (235,)))
    ImageDraw.Draw(carte).rectangle((0, ctx.px(10), ctx.px(10), hauteur - ctx.px(10)), fill=ctx.t["accent"] + (255,))
    carte.alpha_composite(img_titre, (ctx.px(32), ctx.px(14)))
    if img_sous:
        carte.alpha_composite(img_sous, (ctx.px(34), ctx.px(14) + img_titre.size[1] + ctx.px(4)))
    x = int(ctx.px(70) - (1 - p) * (largeur + ctx.px(90)))
    y = int(ctx.h * (0.74 if ctx.format != "vertical" else 0.70) - hauteur / 2) - (ctx.px(150) if ctx.sous_titres else 0)
    coller(image, carte, x, y, borne(p * 1.4))


def chapitres(scenes: list, positions: list) -> list:
    """
    Chapitres de la video pour la description YouTube : [{"debut": secondes, "titre"}], d'apres les scenes « chapitre ». YouTube demande un premier
    chapitre a 0:00 : sans chapitre au tout debut, on ajoute « Introduction ».
    """
    liste = [{"debut": round(positions[i][0] + (DUREE_TRANSITION if i else 0), 1), "titre": sans_balises(sc.get("titre") or sc.get("texte") or "Chapitre")}
             for i, sc in enumerate(scenes) if sc["type"] == "chapitre"]
    if liste and liste[0]["debut"] > 1:
        liste.insert(0, {"debut": 0.0, "titre": "Introduction"})
    elif liste:
        liste[0]["debut"] = 0.0
    return liste


def horodatage(secondes: float) -> str:
    """0:00, 1:05, 12:40 : le format des chapitres YouTube."""
    s = int(secondes)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _etoile(centre: tuple, rayon: float, rotation: float = -math.pi / 2) -> list:
    points = []
    for i in range(10):
        r = rayon if i % 2 == 0 else rayon * 0.42
        a = rotation + i * math.pi / 5
        points.append((centre[0] + r * math.cos(a), centre[1] + r * math.sin(a)))
    return points


def scene_citation(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    marge = ctx.px(76)
    base = 76 if ctx.format != "horizontal" else 60

    def mesure(e):
        bloc = composer(ctx, sc.get("texte", ""), ctx.px(base * e), ctx.l - 2 * marge, SERIF, 1.15)
        return ctx.px(300 * e) + bloc["hauteur"] + ctx.px(210 * e)

    e = echelle_pour(ctx, mesure)
    guillemet = image_texte(chr(0x201C), SERIF, ctx.px(420 * e), ctx.t["accent_texte"])
    bloc = composer(ctx, sc.get("texte", ""), ctx.px(base * e), ctx.l - 2 * marge, SERIF, 1.15)
    haut = ctx.haut_centre(mesure(e))
    calque_revele(image, guillemet, marge - 10, haut, guillemet.size[1] - ctx.px(120 * e), sortie_expo(t / 0.6), 0)
    y0 = haut + ctx.px(300 * e)
    lignes_texte = [" ".join(m for m, _, _, _ in l) for l in bloc["lignes"]]
    for i, texte in enumerate(lignes_texte):
        calque = image_texte(texte, SERIF, ctx.px(base * e), ctx.t["texte"])
        calque_revele(image, calque, marge - 10, y0 + i * bloc["hauteur_ligne"], bloc["hauteur_ligne"], sortie_expo((t - 0.35 - 0.16 * i) / 0.6))
    y_bas = y0 + bloc["hauteur"] + ctx.px(50 * e)
    for i in range(5):
        p = sortie_rebond((t - 1.0 - 0.12 * i) / 0.4)
        if p > 0:
            rayon = ctx.px(34 * e) * max(0.01, p)
            calque = Image.new("RGBA", (ctx.px(90 * e), ctx.px(90 * e)), (0, 0, 0, 0))
            ImageDraw.Draw(calque).polygon(_etoile((ctx.px(45 * e), ctx.px(45 * e)), rayon), fill=ctx.t["accent2"] + (255,))
            coller(image, calque, marge - 10 + i * ctx.px(78 * e), y_bas, borne(p * 3))
    if sc.get("auteur"):
        coller(image, bloc_texte(sc["auteur"], NORMAL, ctx.px(40 * e), ctx.l - 2 * marge, ctx.px(110 * e), ctx.t["texte2"]), marge - 10, y_bas + ctx.px(100 * e), borne((t - 1.7) / 0.5))
    return image


def scene_marque(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    accent = ctx.t["accent"]
    image = ctx.fond(ctx.t["fond"], t, accent)
    d = ImageDraw.Draw(image)
    horizontal = ctx.format != "vertical"          # carre et horizontal : mise en page compacte
    cx, cy = ctx.l // 2, int(ctx.h * (0.30 if horizontal else 0.34))
    # le logo sur une tuile nette qui s'ouvre (pas de forme qui se transforme ni de points en orbite) ; sans logo, un aplat de la couleur de la marque
    cote = ctx.px(120 if horizontal else 190)
    ouverture = sortie_expo(t / 0.8)
    rayon = cote * (0.94 + 0.06 * ouverture)
    if ouverture > 0.01:
        tuile = Image.new("RGBA", (int(2 * rayon) + 2, int(2 * rayon) + 2), (0, 0, 0, 0))
        ImageDraw.Draw(tuile).rounded_rectangle((0, 0, 2 * rayon, 2 * rayon), radius=int(rayon * 0.28), fill=((255, 255, 255) if ctx.logo is not None else accent) + (255,))
        if ctx.logo is not None:
            logo = ctx.logo.copy()
            logo.thumbnail((int(rayon * 1.5), int(rayon * 1.5)))
            tuile.alpha_composite(logo.convert("RGBA"), (int(rayon - logo.size[0] / 2), int(rayon - logo.size[1] / 2)))
        masque = Image.new("L", tuile.size, 0)                       # ouverture verticale depuis le centre, comme un volet
        demi = tuile.size[1] / 2 * ouverture
        ImageDraw.Draw(masque).rectangle((0, tuile.size[1] / 2 - demi, tuile.size[0], tuile.size[1] / 2 + demi), fill=255)
        tuile.putalpha(ImageChops.multiply(tuile.getchannel("A"), masque))
        coller(image, tuile, cx - tuile.size[0] / 2, cy - tuile.size[1] / 2)
    marge = ctx.px(60)
    nom = sans_balises(sc.get("nom") or ctx.marque)
    y_nom = int(ctx.h * (0.55 if horizontal else 0.60))
    image_nom = bloc_texte(nom, GRAS, ctx.px(110 if horizontal else 150), ctx.l - 2 * marge, ctx.px(250 if horizontal else 340), ctx.t["texte"], False, True, 1.0)
    calque_revele(image, image_nom, int((ctx.l - image_nom.size[0]) / 2), y_nom, image_nom.size[1], sortie_expo((t - 0.55) / 0.7), 0)
    # un filet de la couleur d'accent se trace sous le nom, du centre vers les bords
    y_filet = y_nom + image_nom.size[1] + ctx.px(16)
    demi_filet = min(image_nom.size[0], ctx.l * 0.5) * 0.22 * sortie_expo((t - 0.95) / 0.6)
    if demi_filet > 1:
        d.rectangle((ctx.l / 2 - demi_filet, y_filet, ctx.l / 2 + demi_filet, y_filet + max(3, ctx.px(5))), fill=ctx.t["accent_texte"])
    if sc.get("accroche"):
        img = bloc_texte(sc["accroche"], SERIF, ctx.px(64), ctx.l - 2 * marge, ctx.px(230), ctx.t["accent_texte"], True, True)
        calque_revele(image, img, int((ctx.l - img.size[0]) / 2), y_filet + ctx.px(28), img.size[1], sortie_expo((t - 1.1) / 0.7), 0)
    return image


def scene_cta(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    accent = ctx.t["accent"]
    image = ctx.fond(ctx.t["fond"], t, accent)
    marge = ctx.px(76)
    contacts = [l for l in (sc.get("contact") or "").split(chr(10)) if l.strip()][:3]
    base = 118 if ctx.format != "horizontal" else 92
    avec_logo = ctx.logo is not None and ctx.format != "horizontal"      # logo du client en tete du dernier ecran (format horizontal : pas la place)

    def haut_logo(e):
        return ctx.px(200 * e) if avec_logo else 0

    def mesure(e):
        bloc = composer(ctx, sc.get("texte", ""), ctx.px(base * e), ctx.l - 2 * marge)
        return bloc["hauteur"] + ctx.px(70 * e) + ctx.px(220 * e) + len(contacts) * ctx.px(74 * e) + haut_logo(e)

    e = echelle_pour(ctx, mesure)
    bloc = composer(ctx, sc.get("texte", ""), ctx.px(base * e), ctx.l - 2 * marge)
    objet = sc.get("accessoire") if sc.get("accessoire") in personnage.ACCESSOIRES and sc.get("accessoire") != "aucun" and ctx.format == "vertical" else ""
    y0 = ctx.haut_centre(mesure(e), -0.07 if objet else 0.0)
    if objet:                                                          # objet illustre sous le texte (format vertical seulement : ailleurs il generait le texte)
        _objet_decor(ctx, image, objet, t, True)
    if avec_logo:
        cote = ctx.px(150 * e) * max(0.05, sortie_rebond((t - 0.1) / 0.6))
        if cote > 8:
            cx_logo, cy_logo = ctx.l / 2, y0 + ctx.px(75 * e)
            ImageDraw.Draw(image).rounded_rectangle((cx_logo - cote / 2, cy_logo - cote / 2, cx_logo + cote / 2, cy_logo + cote / 2), radius=max(2, cote * 0.3), fill=(255, 255, 255))
            petit = ctx.logo.copy()
            petit.thumbnail((int(cote * 0.78), int(cote * 0.78)))
            image.paste(petit.convert("RGB"), (int(cx_logo - petit.size[0] / 2), int(cy_logo - petit.size[1] / 2)), petit.getchannel("A") if petit.mode == "RGBA" else None)
    y0 += haut_logo(e)
    dessiner_bloc(ctx, image, bloc, marge, y0, t, 0.05)
    y_bouton = y0 + bloc["hauteur"] + ctx.px(70 * e)
    p = sortie_rebond((t - 0.9) / 0.5)
    if p > 0:
        texte = sc.get("bouton", "Contactez-nous")
        img_texte = bloc_texte(texte, GRAS, ctx.px(58 * e), ctx.l - 2 * marge - ctx.px(130), ctx.px(130 * e), ctx.t["sur_accent"], False, True)
        largeur, hauteur = img_texte.size[0] + ctx.px(90 * e), max(ctx.px(150 * e), img_texte.size[1] + ctx.px(50 * e))
        pulse = 1.0                                       # ni halo lumineux ni bouton qui palpite : un aplat net
        calque = Image.new("RGBA", (largeur + 80, hauteur + 80), (0, 0, 0, 0))
        ImageDraw.Draw(calque).rounded_rectangle((40, 40, largeur + 40, hauteur + 40), radius=hauteur // 2, fill=accent + (255,))
        calque.paste(img_texte, (40 + int((largeur - img_texte.size[0]) / 2), 40 + int((hauteur - img_texte.size[1]) / 2)), img_texte)
        s_ = max(0.05, p) * pulse
        calque = calque.resize((max(1, int(calque.size[0] * s_)), max(1, int(calque.size[1] * s_))), Image.BILINEAR)
        coller(image, calque, marge - 40 + (largeur + 80 - calque.size[0]) / 2, y_bouton - 40 + (hauteur + 80 - calque.size[1]) / 2, borne(p * 2))
    for i, ligne in enumerate(contacts):
        coller(image, bloc_texte(ligne.strip(), NORMAL, ctx.px(48 * e), ctx.l - 2 * marge, ctx.px(72 * e), ctx.t["texte2"]), marge - 10, y_bouton + ctx.px(220 * e) + i * ctx.px(74 * e), borne((t - 1.3 - 0.15 * i) / 0.5))
    return image


def scene_photo(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """Photo reelle du client en plein cadre, avec un lent mouvement de camera et un texte qui monte par-dessus."""
    photo = ctx.photo(sc.get("photo"))
    if photo is None:
        return scene_hook(ctx, {**sc, "texte": sc.get("texte") or sc.get("sous_texte", "")}, t)
    avance = borne(t / max(0.1, sc.get("duree", 3.0)))
    image = recadrer(photo, ctx.l, ctx.h, 1.0 + 0.14 * sortie_cubique(avance), 0.42 + 0.16 * avance, focale=ctx.focale(sc.get("photo")))
    return texte_sur_image(ctx, image, sc, t)


def texte_sur_image(ctx: Contexte, image: Image.Image, sc: dict, t: float, voile: bool = True) -> Image.Image:
    """Texte (et sous-texte) qui monte en bas d'une photo ou d'une video plein cadre, sur un voile sombre qui le rend lisible."""
    if voile:
        image.paste(Image.new("RGB", (ctx.l, ctx.h), (6, 5, 6)), (0, 0), ctx.degrade_bas())
    if not (sc.get("texte") or sc.get("sous_texte")):
        return image
    marge = ctx.px(76)
    base = 112 if ctx.format != "horizontal" else 88

    def blocs(e):
        titre = composer(ctx, sc.get("texte", ""), ctx.px(base * e), ctx.l - 2 * marge)
        petit = bloc_texte(sc["sous_texte"], NORMAL, ctx.px(44 * e), ctx.l - 2 * marge, ctx.px(150 * e), (235, 228, 220)) if sc.get("sous_texte") else None
        return titre, petit

    def mesure(e):
        titre, petit = blocs(e)
        return titre["hauteur"] + (ctx.px(20 * e) + petit.size[1] if petit else 0)

    e = echelle_pour(ctx, mesure, ctx.h * 0.5)
    bloc, petit = blocs(e)
    y0 = int(ctx.h * 0.80 - mesure(e))
    dessiner_bloc(ctx, image, bloc, marge, y0, t, 0.25, couleur=CREME, couleur_serif=(138, 180, 248) if ctx.google else None)
    if petit is not None:
        suite = 0.25 + 0.09 * sum(len(l) for l in bloc["lignes"]) + 0.4
        coller(image, petit, marge - 10, y0 + bloc["hauteur"] + ctx.px(20 * e), borne((t - suite) / 0.5))
    return image


def _zoom_actif(morceau: dict, t: float, l: int, h: int, geo: tuple) -> tuple:
    """(facteur, centre x, centre y) de la camera a l'instant t de la scene : zoom doux sur la zone d'une annotation « zoom », sinon (1, centre)."""
    echelle, ox, oy = geo
    for a in morceau.get("annotations") or []:
        if a["type"] != "zoom":
            continue
        debut = (a["t"] - morceau["debut"]) / morceau.get("vitesse", 1.0)
        local = t - debut
        if not 0 <= local <= a["duree"]:
            continue
        p = entree_sortie(borne(local / 0.6)) * entree_sortie(borne((a["duree"] - local) / 0.6))
        x0, y0 = ox + a["x"] * morceau.get("largeur", l) * echelle, oy + a["y"] * morceau.get("hauteur", h) * echelle
        lz, hz = max(20, a["l"] * morceau.get("largeur", l) * echelle), max(20, a["h"] * morceau.get("hauteur", h) * echelle)
        cible = max(1.0, min(3.0, 0.85 * min(l / lz, h / hz)))
        facteur = 1 + (cible - 1) * p
        cx, cy = l / 2 + (x0 + lz / 2 - l / 2) * p, h / 2 + (y0 + hz / 2 - h / 2) * p
        demi_l, demi_h = l / (2 * facteur), h / (2 * facteur)                       # la zone reste dans l'image
        return facteur, min(max(cx, demi_l), l - demi_l), min(max(cy, demi_h), h - demi_h)
    return 1.0, l / 2, h / 2


def dessiner_annotations(ctx: Contexte, image: Image.Image, morceau: dict, t: float) -> Image.Image:
    """
    Annotations d'un tutoriel posees sur l'extrait : encadre qui se trace, fleche qui pousse vers sa cible, numero d'etape qui rebondit, clic avec ondes,
    bulle de texte, et zoom de camera sur une zone. Coordonnees dans l'image source, ramenees a l'image finale (recadrage, cadre entier, zoom).
    """
    annotations = morceau.get("annotations") or []
    if not annotations:
        return image
    geo = motion_extraits.geometrie(morceau, ctx.l, ctx.h)
    facteur, zx, zy = _zoom_actif(morceau, t, ctx.l, ctx.h, geo)
    if facteur > 1.001:
        image = image.resize((ctx.l, ctx.h), Image.BICUBIC, box=(zx - ctx.l / (2 * facteur), zy - ctx.h / (2 * facteur), zx + ctx.l / (2 * facteur), zy + ctx.h / (2 * facteur)))
    echelle, ox, oy = geo
    l_src, h_src = morceau.get("largeur") or ctx.l, morceau.get("hauteur") or ctx.h

    def point(x, y):
        px, py = ox + x * l_src * echelle, oy + y * h_src * echelle
        return (px - zx) * facteur + ctx.l / 2, (py - zy) * facteur + ctx.h / 2

    calque = Image.new("RGBA", (ctx.l, ctx.h), (0, 0, 0, 0))
    d = ImageDraw.Draw(calque)
    accent, blanc = ctx.t["accent"], (255, 255, 255)
    epaisseur = max(4, ctx.px(9))
    numero = 0
    for a in annotations:
        if a["type"] == "numero":
            numero += 1
        if a["type"] == "zoom":
            continue
        local = t - (a["t"] - morceau["debut"]) / morceau.get("vitesse", 1.0)
        if not 0 <= local <= a["duree"]:
            continue
        opacite = borne(local / 0.2) * borne((a["duree"] - local) / 0.3)
        alpha = int(255 * opacite)
        x, y = point(a["x"], a["y"])
        if a["type"] == "cadre":
            x2, y2 = point(a["x"] + a["l"], a["y"] + a["h"])
            perimetre = [(x, y), (x2, y), (x2, y2), (x, y2), (x, y)]
            avance = entree_sortie(borne(local / 0.5)) * 4
            trace = [perimetre[0]]
            for k in range(4):
                if avance <= k:
                    break
                part = min(1.0, avance - k)
                (ax, ay), (bx, by) = perimetre[k], perimetre[k + 1]
                trace.append((ax + (bx - ax) * part, ay + (by - ay) * part))
            d.line(trace, fill=blanc + (alpha,), width=epaisseur + ctx.px(6), joint="curve")
            d.line(trace, fill=accent + (alpha,), width=epaisseur, joint="curve")
            libelle_x, libelle_y = x, y - ctx.px(64)
        elif a["type"] == "fleche":
            dx, dy = ctx.l / 2 - x, ctx.h / 2 - y
            norme = math.hypot(dx, dy) or 1.0
            longueur = min(ctx.l, ctx.h) * 0.17
            queue = (x + dx / norme * longueur, y + dy / norme * longueur)
            pousse = sortie_cubique(borne(local / 0.45))
            pointe = (queue[0] + (x - queue[0]) * pousse, queue[1] + (y - queue[1]) * pousse)
            for couleur, largeur in ((blanc, epaisseur + ctx.px(6)), (accent, epaisseur)):
                d.line([queue, pointe], fill=couleur + (alpha,), width=largeur)
                angle = math.atan2(pointe[1] - queue[1], pointe[0] - queue[0])
                taille = ctx.px(34) + (largeur - epaisseur) * 0.6
                d.polygon([pointe, (pointe[0] - taille * math.cos(angle - 0.45), pointe[1] - taille * math.sin(angle - 0.45)),
                           (pointe[0] - taille * math.cos(angle + 0.45), pointe[1] - taille * math.sin(angle + 0.45))], fill=couleur + (alpha,))
            libelle_x, libelle_y = queue[0] - ctx.px(40), queue[1] + (ctx.px(20) if dy > 0 else -ctx.px(70))
        elif a["type"] == "numero":
            r = ctx.px(40) * max(0.05, sortie_rebond(borne(local / 0.45)))
            d.ellipse((x - r - ctx.px(5), y - r - ctx.px(5), x + r + ctx.px(5), y + r + ctx.px(5)), fill=blanc + (alpha,))
            d.ellipse((x - r, y - r, x + r, y + r), fill=accent + (alpha,))
            chiffre = police(GRAS, max(8, int(r * 1.15)))
            d.text((x, y + 1), str(numero), font=chiffre, fill=ctx.t["sur_accent"] + (alpha,), anchor="mm")
            libelle_x, libelle_y = x + ctx.px(56), y - ctx.px(26)
        elif a["type"] == "clic":
            for k in range(2):
                phase = ((local + k * 0.4) % 0.8) / 0.8
                r = ctx.px(18) + phase * ctx.px(70)
                d.ellipse((x - r, y - r, x + r, y + r), outline=accent + (int(alpha * (1 - phase)),), width=max(3, ctx.px(6)))
            d.ellipse((x - ctx.px(14), y - ctx.px(14), x + ctx.px(14), y + ctx.px(14)), fill=accent + (alpha,), outline=blanc + (alpha,), width=max(2, ctx.px(4)))
            libelle_x, libelle_y = x + ctx.px(40), y + ctx.px(30)
        else:                                                                       # bulle de texte
            libelle_x, libelle_y = x, y
        if a.get("texte") and local > (0.3 if a["type"] != "texte" else 0.0):
            taille_texte = ctx.px(40 if a["type"] == "texte" else 34)
            police_texte = police(GRAS, taille_texte)
            largeur_texte = d.textlength(a["texte"], font=police_texte)
            marge_bulle = ctx.px(22)
            bx = min(max(ctx.px(20), libelle_x), ctx.l - largeur_texte - 2 * marge_bulle - ctx.px(20))
            by = min(max(ctx.px(20), libelle_y), ctx.h - taille_texte - 2 * marge_bulle - ctx.px(20))
            pop = sortie_rebond(borne((local - (0.3 if a["type"] != "texte" else 0.0)) / 0.4))
            d.rounded_rectangle((bx, by, bx + (largeur_texte + 2 * marge_bulle) * max(0.2, pop), by + taille_texte + 2 * marge_bulle), radius=ctx.px(18), fill=accent + (alpha,))
            if pop > 0.85:
                d.text((bx + marge_bulle, by + marge_bulle), a["texte"], font=police_texte, fill=ctx.t["sur_accent"] + (alpha,))
    image = image.convert("RGBA")
    image.alpha_composite(calque)
    return image.convert("RGB")


def scene_video(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """
    Extrait video du client (fiche Google ou ordinateur) joue en plein cadre, a sa vitesse reelle ; texte facultatif pose dessus. Sans texte, aucun
    voile : la video reste telle quelle. Extrait introuvable : la scene devient une accroche avec son texte.
    """
    image = ctx.image_extrait(sc.get("video"), t)
    if image is None:
        return scene_hook(ctx, {**sc, "texte": sc.get("texte") or sc.get("sous_texte") or "Vidéo"}, t)
    image = dessiner_annotations(ctx, image, ctx.morceau(sc.get("video")), t)
    return texte_sur_image(ctx, image, sc, t, voile=bool(sc.get("texte") or sc.get("sous_texte")))


def scene_mosaique(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """Trois photos du client en cartes aux coins arrondis qui rebondissent a l'arrivee."""
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    numeros = [n for n in (sc.get("photos") or []) if ctx.photo(n) is not None][:3]
    marge = ctx.px(76)
    titre = composer(ctx, sc.get("titre", ""), ctx.px(88 if ctx.format != "horizontal" else 70), ctx.l - 2 * marge)
    haut = ctx.haut_centre(titre["hauteur"] + ctx.px(50) + int(ctx.h * 0.46), -0.02)
    dessiner_bloc(ctx, image, titre, marge, haut, t, 0.05)
    y_cartes = haut + titre["hauteur"] + ctx.px(50)
    ecart = ctx.px(24)
    rayon = ctx.px(34)
    if ctx.format == "horizontal":
        zone_h = int(ctx.h * 0.52)
        largeur = (ctx.l - 2 * marge - 2 * ecart) // 3
        cases = [(marge + i * (largeur + ecart), y_cartes, largeur, zone_h) for i in range(3)]
    else:
        grand_h, petit_h = int(ctx.h * 0.26), int(ctx.h * 0.20)
        petit_l = (ctx.l - 2 * marge - ecart) // 2
        cases = [(marge, y_cartes, ctx.l - 2 * marge, grand_h), (marge, y_cartes + grand_h + ecart, petit_l, petit_h),
                 (marge + petit_l + ecart, y_cartes + grand_h + ecart, petit_l, petit_h)]
    for i, numero in enumerate(numeros):
        x, y, l, h = cases[i]
        p = sortie_rebond((t - 0.35 - 0.28 * i) / 0.55)
        if p <= 0:
            continue
        carte = ctx.carte(numero, l, h, rayon)
        s = max(0.05, p)
        reduite = carte.resize((max(1, int(l * s)), max(1, int(h * s))), Image.BILINEAR) if abs(s - 1) > 0.002 else carte
        coller(image, reduite, x + (l - reduite.size[0]) / 2, y + (h - reduite.size[1]) / 2, borne(p * 3))
    return image


def _pastille_texte(ctx: Contexte, d: ImageDraw.ImageDraw, image: Image.Image, texte: str, x: int, y: int, fond: tuple, encre: tuple, opacite: float = 1.0) -> None:
    """Petite etiquette arrondie (« AVANT », « APRES ») posee sur une photo."""
    if opacite <= 0:
        return
    img = image_texte(texte.upper(), GRAS, ctx.px(34), encre, False, 0.1)
    l, h = img.size[0] + ctx.px(20), img.size[1] + ctx.px(6)
    calque = Image.new("RGBA", (l, h), (0, 0, 0, 0))
    ImageDraw.Draw(calque).rounded_rectangle((0, 0, l - 1, h - 1), radius=h // 2, fill=fond + (int(235 * opacite),))
    calque.paste(img, (ctx.px(10) - 10, (h - img.size[1]) // 2), img)
    image.paste(calque.convert("RGB"), (x, y), calque.getchannel("A"))


def _epingle(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, couleur: tuple, trou: tuple) -> None:
    """Icone de localisation (goutte avec un point au centre)."""
    d.polygon([(cx - r * 0.82, cy + r * 0.45), (cx + r * 0.82, cy + r * 0.45), (cx, cy + r * 2.0)], fill=couleur)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=couleur)
    d.ellipse((cx - r * 0.4, cy - r * 0.4, cx + r * 0.4, cy + r * 0.4), fill=trou)


def scene_avant_apres(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """Avant / apres : la photo « avant » puis un curseur la balaie pour reveler la photo « apres »."""
    numeros = [n for n in (sc.get("photos") or []) if ctx.photo(n) is not None][:2]
    if len(numeros) < 2:                                   # une seule photo disponible : repli sur une scene photo
        return scene_photo(ctx, {**sc, "photo": numeros[0] if numeros else None, "texte": sc.get("titre", "")}, t)
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    marge = ctx.px(76)
    boite_h = int(ctx.h * (0.46 if ctx.format == "vertical" else 0.50))
    boite_l = ctx.l - 2 * marge if ctx.format != "horizontal" else min(ctx.l - 2 * marge, int(boite_h * 1.6))

    def blocs(e):
        titre = composer(ctx, sc.get("titre", ""), ctx.px((80 if ctx.format != "horizontal" else 64) * e), ctx.l - 2 * marge)
        legende = bloc_texte(sc["legende"], NORMAL, ctx.px(40 * e), ctx.l - 2 * marge, ctx.px(110 * e), ctx.t["texte2"]) if sc.get("legende") else None
        return titre, legende

    def mesure(e):
        titre, legende = blocs(e)
        return titre["hauteur"] + ctx.px(36 * e) + boite_h + (ctx.px(28 * e) + legende.size[1] if legende else 0)

    e = echelle_pour(ctx, mesure)
    titre, legende = blocs(e)
    haut = ctx.haut_centre(mesure(e))
    dessiner_bloc(ctx, image, titre, marge, haut, t, 0.0)
    boite_x, boite_y = (ctx.l - boite_l) // 2, haut + titre["hauteur"] + ctx.px(36 * e)
    duree = max(2.0, sc.get("duree", 4.5))
    zoom = 1.0 + 0.05 * borne(t / duree)
    avant = recadrer(ctx.photo(numeros[0]), boite_l, boite_h, zoom, focale=ctx.focale(numeros[0]))
    apres = recadrer(ctx.photo(numeros[1]), boite_l, boite_h, zoom, focale=ctx.focale(numeros[1]))
    balayage = entree_sortie((t - 1.1) / 1.4)
    x_curseur = int(boite_l * balayage)
    composition = avant.copy()
    if x_curseur > 0:
        composition.paste(apres.crop((0, 0, x_curseur, boite_h)), (0, 0))
    d = ImageDraw.Draw(composition)
    if 0.9 < t and 0 < x_curseur < boite_l:                # poignee du curseur : trait blanc et rond d'accent avec deux fleches
        d.line((x_curseur, 0, x_curseur, boite_h), fill=(255, 255, 255), width=ctx.px(6))
        rayon = ctx.px(36)
        d.ellipse((x_curseur - rayon, boite_h // 2 - rayon, x_curseur + rayon, boite_h // 2 + rayon), fill=ctx.t["accent"], outline=(255, 255, 255), width=ctx.px(5))
        f = rayon * 0.42
        d.polygon([(x_curseur - f * 1.5, boite_h // 2), (x_curseur - f * 0.4, boite_h // 2 - f), (x_curseur - f * 0.4, boite_h // 2 + f)], fill=ctx.t["sur_accent"])
        d.polygon([(x_curseur + f * 1.5, boite_h // 2), (x_curseur + f * 0.4, boite_h // 2 - f), (x_curseur + f * 0.4, boite_h // 2 + f)], fill=ctx.t["sur_accent"])
    sombre, clair = (15, 15, 15), (255, 255, 255)
    _pastille_texte(ctx, d, composition, "Avant", boite_l - ctx.px(190), ctx.px(24), sombre, clair, borne((0.82 - balayage) / 0.15) * borne(t / 0.4))
    _pastille_texte(ctx, d, composition, "Après", ctx.px(24), ctx.px(24), ctx.t["accent"], ctx.t["sur_accent"], borne((balayage - 0.18) / 0.15))
    carte = composition.convert("RGBA")
    masque = Image.new("L", (boite_l, boite_h), 0)
    ImageDraw.Draw(masque).rounded_rectangle((0, 0, boite_l - 1, boite_h - 1), radius=ctx.px(36), fill=255)
    carte.putalpha(masque)
    coller(image, carte, boite_x, boite_y + (1 - sortie_cubique(t / 0.5)) * ctx.px(40), borne(t / 0.35))
    if legende is not None:
        coller(image, legende, marge - 10, boite_y + boite_h + ctx.px(28 * e), borne((t - 2.4) / 0.5))
    return image


def scene_realisation(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """Realisation de la semaine : titre, 1 a 3 photos du chantier, commune et description."""
    numeros = [n for n in (sc.get("photos") or []) if ctx.photo(n) is not None][:3]
    if not numeros:
        return scene_hook(ctx, {**sc, "texte": sc.get("titre") or sc.get("texte", ""), "sous_texte": sc.get("sous_texte", "")}, t)
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    marge = ctx.px(76)
    zone_h = int(ctx.h * {"vertical": 0.33, "carre": 0.28, "horizontal": 0.36}[ctx.format])
    largeur_zone = ctx.l - 2 * marge if ctx.format != "horizontal" else min(ctx.l - 2 * marge, int(zone_h * 1.9))
    lieu = sans_balises(sc.get("sous_texte", "")).strip()

    def elements(e):
        titre = composer(ctx, sc.get("titre", ""), ctx.px((76 if ctx.format != "horizontal" else 60) * e), ctx.l - 2 * marge)
        description = bloc_texte(sc["texte"], NORMAL, ctx.px(40 * e), ctx.l - 2 * marge, ctx.px(190 * e), ctx.t["texte2"]) if sc.get("texte") else None
        return titre, description

    def mesure(e):
        titre, description = elements(e)
        return ctx.px(50 * e) + titre["hauteur"] + ctx.px(28 * e) + zone_h + (ctx.px(76 * e) if lieu else 0) + (ctx.px(14 * e) + description.size[1] if description else 0)

    e = echelle_pour(ctx, mesure)
    titre, description = elements(e)
    haut = ctx.haut_centre(mesure(e))
    etiquette(ctx, image, sc.get("kicker") or "Réalisation de la semaine", marge, haut + ctx.px(20), ctx.t["accent_texte"], 28, borne(t / 0.4))
    y_titre = haut + ctx.px(50 * e)
    dessiner_bloc(ctx, image, titre, marge, y_titre, t, 0.1)
    y_photos = y_titre + titre["hauteur"] + ctx.px(28 * e)
    x0, ecart, rayon = (ctx.l - largeur_zone) // 2, ctx.px(18), ctx.px(30)
    if len(numeros) == 1:
        cases = [(x0, y_photos, largeur_zone, zone_h)]
    elif len(numeros) == 2:
        grand = int(largeur_zone * 0.6)
        cases = [(x0, y_photos, grand, zone_h), (x0 + grand + ecart, y_photos, largeur_zone - grand - ecart, zone_h)]
    else:
        grand = int(largeur_zone * 0.56)
        moitie = (zone_h - ecart) // 2
        cases = [(x0, y_photos, grand, zone_h), (x0 + grand + ecart, y_photos, largeur_zone - grand - ecart, moitie),
                 (x0 + grand + ecart, y_photos + moitie + ecart, largeur_zone - grand - ecart, zone_h - moitie - ecart)]
    for i, numero in enumerate(numeros):
        x, y, l, h = cases[i]
        p = sortie_rebond((t - 0.45 - 0.25 * i) / 0.55)
        if p <= 0:
            continue
        carte = ctx.carte(numero, l, h, rayon)
        facteur = max(0.05, p)
        reduite = carte.resize((max(1, int(l * facteur)), max(1, int(h * facteur))), Image.BILINEAR) if abs(facteur - 1) > 0.002 else carte
        coller(image, reduite, x + (l - reduite.size[0]) / 2, y + (h - reduite.size[1]) / 2, borne(p * 3))
    y_bas = y_photos + zone_h
    if lieu:
        avance = borne((t - 1.2) / 0.5)
        if avance > 0:
            rayon_pin = ctx.px(17 * e)
            calque = Image.new("RGBA", (ctx.l - 2 * marge, ctx.px(76 * e)), (0, 0, 0, 0))
            dessin = ImageDraw.Draw(calque)
            _epingle(dessin, rayon_pin + 4, ctx.px(26 * e), rayon_pin, ctx.t["accent_texte"], ctx.t["fond"])
            texte_lieu = bloc_texte(lieu, GRAS, ctx.px(46 * e), ctx.l - 2 * marge - ctx.px(80 * e), ctx.px(60 * e), ctx.t["texte"])
            calque.paste(texte_lieu, (ctx.px(52 * e), 0), texte_lieu)
            coller(image, calque, marge - 4, y_bas + ctx.px(20 * e), avance)
    if description is not None:
        coller(image, description, marge - 10, y_bas + (ctx.px(76 * e) if lieu else 0) + ctx.px(14 * e), borne((t - 1.6) / 0.5))
    return image


def _bulle(ctx: Contexte, image: Image.Image, texte_img: Image.Image, x: int, y: int, pointe: tuple, p: float, t_texte: float) -> None:
    """Bulle de dialogue (fond creme, texte fonce) qui apparait en rebondissant, avec sa pointe tournee vers le personnage."""
    pad = ctx.px(42)
    l, h = texte_img.size[0] + 2 * pad, texte_img.size[1] + 2 * pad
    marge = ctx.px(60)
    calque = Image.new("RGBA", (l + 2 * marge, h + 2 * marge), (0, 0, 0, 0))
    d = ImageDraw.Draw(calque)
    ombre = Image.new("RGBA", calque.size, (0, 0, 0, 0))
    ImageDraw.Draw(ombre).rounded_rectangle((marge, marge + ctx.px(10), marge + l, marge + h + ctx.px(10)), radius=ctx.px(48), fill=(0, 0, 0, 90))
    calque = Image.alpha_composite(calque, ombre.filter(ImageFilter.GaussianBlur(ctx.px(14))))
    d = ImageDraw.Draw(calque)
    papier = (255, 255, 255) if (ctx.google or ctx.clair) else CREME
    d.rounded_rectangle((marge, marge, marge + l, marge + h), radius=ctx.px(48), fill=papier + (255,), outline=GOOGLE_BORD_CLAIR + (255,) if (ctx.google or ctx.clair) else None, width=max(2, ctx.px(4)))
    px_, py_ = pointe[0] - x + marge, pointe[1] - y + marge
    cx = max(marge + ctx.px(70), min(px_, marge + l - ctx.px(70)))
    if px_ < marge or px_ > marge + l:                                 # personnage a cote de la bulle : pointe sur le cote
        cy = max(marge + h * 0.3, min(py_, marge + h * 0.7))
        bord = marge + 4 if px_ < marge else marge + l - 4
        d.polygon([(bord, cy - ctx.px(30)), (bord, cy + ctx.px(30)), (px_, py_)], fill=papier + (255,))
    elif py_ > marge + h / 2:                                            # pointe vers le bas
        d.polygon([(cx - ctx.px(34), marge + h - 4), (cx + ctx.px(34), marge + h - 4), (px_, py_)], fill=papier + (255,))
    else:                                                              # pointe vers le haut
        d.polygon([(cx - ctx.px(34), marge + 4), (cx + ctx.px(34), marge + 4), (px_, py_)], fill=papier + (255,))
    calque.paste(texte_img, (marge + pad - 10, marge + pad - 10), texte_img)
    if p <= 0:
        return
    echelle = max(0.05, p)
    cible = (pointe[0] - x + marge, pointe[1] - y + marge)
    reduit = calque.resize((max(1, int(calque.size[0] * echelle)), max(1, int(calque.size[1] * echelle))), Image.BILINEAR)
    coller(image, reduit, x - marge + cible[0] * (1 - echelle), y - marge + cible[1] * (1 - echelle), borne(p * 2.5))


def _badge_personnage(ctx: Contexte) -> Image.Image:
    """Pastille posee sur la poitrine du personnage : le logo du client, ou l'initiale de son nom."""
    if getattr(ctx, "_badge", None) is None:
        n = 160
        img = Image.new("RGBA", (n * 2, n * 2), (0, 0, 0, 0))
        ImageDraw.Draw(img).ellipse((0, 0, n * 2 - 1, n * 2 - 1), fill=((255, 255, 255) if ctx.google else CREME) + (255,))
        if ctx.google:
            quatre = ImageDraw.Draw(img)
            for i, couleur in enumerate(ctx.t["points"]):
                cx, cy = n * (0.62 if i % 2 == 0 else 1.38), n * (0.62 if i < 2 else 1.38)
                quatre.ellipse((cx - n * 0.3, cy - n * 0.3, cx + n * 0.3, cy + n * 0.3), fill=couleur + (255,))
        elif ctx.logo is not None:
            logo = ctx.logo.copy()
            logo.thumbnail((int(n * 1.5), int(n * 1.5)))
            img.paste(logo, (int(n - logo.size[0] / 2), int(n - logo.size[1] / 2)), logo if logo.mode == "RGBA" else None)
        else:
            initiale = (sans_balises(ctx.marque).strip()[:1] or "*").upper()
            lettre = image_texte(initiale, GRAS, int(n * 1.15), ctx.t["accent"])
            img.paste(lettre, (int(n - lettre.size[0] / 2), int(n - lettre.size[1] / 2)), lettre)
        ctx._badge = img.resize((n, n), Image.LANCZOS)
    return ctx._badge


def _plante(d: ImageDraw.ImageDraw, ctx: Contexte, x: int, sol_y: int, unite: float, t: float) -> None:
    """Plante en pot posee sur le sol : les feuilles se balancent doucement."""
    vert, vert_clair = melanger((46, 120, 84), ctx.t["accent"], 0.12), melanger((84, 160, 108), ctx.t["accent"], 0.12)
    for i, angle in enumerate((-58, -30, -8, 16, 40, 62)):
        a = math.radians(angle + math.sin(t * 1.4 + i) * 3.5)
        longueur, largeur = unite * (190 + 40 * (i % 3)), unite * 62
        base = (x, sol_y - unite * 80)
        points = []
        for (u, v) in ((0, 0), (0.55, 0.28), (0.38, 0.72), (0, 1.0), (-0.38, 0.72), (-0.55, 0.28)):
            lx, ly = u * largeur, -v * longueur
            points.append((base[0] + lx * math.cos(a) - ly * math.sin(a), base[1] + lx * math.sin(a) + ly * math.cos(a)))
        d.polygon(points, fill=vert if i % 2 else vert_clair)
    d.polygon([(x - unite * 54, sol_y - unite * 84), (x + unite * 54, sol_y - unite * 84), (x + unite * 40, sol_y), (x - unite * 40, sol_y)], fill=melanger(ctx.t["accent2"], (30, 20, 20), 0.35))
    d.rectangle((x - unite * 60, sol_y - unite * 96, x + unite * 60, sol_y - unite * 78), fill=melanger(ctx.t["accent2"], (30, 20, 20), 0.2))


def _decor_personnage(ctx: Contexte, image: Image.Image, t: float, pieds: tuple, unite: float, cote: int, horizontal: bool) -> None:
    """Petite piece derriere le personnage : fenetre en arche (qui s'ouvre a son arrivee), sol, plante en pot."""
    d = ImageDraw.Draw(image)
    accent, fond = ctx.t["accent"], ctx.t["fond"]
    sol_y = pieds[1] - int(unite * 34)
    cx = pieds[0]
    pousse = sortie_expo(t / 0.8)
    largeur = int(unite * 760)
    haut = int(sol_y - unite * 1040 * pousse)
    d.rectangle((cx - largeur // 2, min(haut + largeur // 2, sol_y), cx + largeur // 2, sol_y), fill=melanger(fond, accent, 0.30))               # (au debut, l'arche est encore plus basse que sa courbe)
    d.ellipse((cx - largeur // 2, haut, cx + largeur // 2, haut + largeur), fill=melanger(fond, accent, 0.30))
    interieur = int(largeur * 0.84)
    haut_i = haut + int(largeur * 0.08)
    bas_i = sol_y - int(unite * 40)
    d.rectangle((cx - interieur // 2, min(haut_i + interieur // 2, bas_i), cx + interieur // 2, bas_i), fill=melanger(fond, accent, 0.48))
    d.ellipse((cx - interieur // 2, haut_i, cx + interieur // 2, haut_i + interieur), fill=melanger(fond, accent, 0.48))
    trait = melanger(fond, accent, 0.30)
    d.line((cx, haut_i, cx, sol_y - int(unite * 40)), fill=trait, width=max(3, int(unite * 12)))
    d.line((cx - interieur // 2, haut_i + interieur // 2 + int(unite * 120), cx + interieur // 2, haut_i + interieur // 2 + int(unite * 120)), fill=trait, width=max(3, int(unite * 12)))
    # sol
    d.rectangle((0, sol_y, ctx.l, ctx.h), fill=melanger(fond, (0, 0, 0), 0.34))
    d.rectangle((0, sol_y, ctx.l, sol_y + max(3, int(unite * 9))), fill=melanger(fond, accent, 0.40))
    plante_x = int(ctx.l * (0.5 + cote * 0.46)) if horizontal else int(ctx.l * (0.5 - cote * 0.42))
    _plante(d, ctx, plante_x, sol_y, unite, t)


def _decor_google(ctx: Contexte, image: Image.Image, t: float, pieds: tuple, unite: float, cote: int, horizontal: bool) -> None:
    """Fond « illustration Google » : grand disque bleu pale, formes pastel qui flottent, et quatre points (bleu, rouge, jaune, vert) qui tournent autour du personnage."""
    d = ImageDraw.Draw(image)
    cx, cy = pieds[0], pieds[1] - int(unite * 460)
    pousse = sortie_expo(t / 0.8)
    rayon = unite * 470
    d.ellipse((cx - rayon * pousse, cy - rayon * pousse, cx + rayon * pousse, cy + rayon * pousse), fill=(232, 240, 254))
    for i, (fx, fy, fr, couleur) in enumerate(((-0.95, -0.55, 0.20, (252, 232, 230)), (0.9, -0.7, 0.16, (254, 247, 224)), (-0.85, 0.5, 0.14, (230, 244, 234)), (0.95, 0.45, 0.22, (252, 232, 230)))):
        rr = rayon * fr * pousse
        x, y = cx + fx * rayon + math.sin(t * 0.8 + i) * ctx.px(10), cy + fy * rayon + math.cos(t * 0.7 + i) * ctx.px(10)
        d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=couleur)
    for i, couleur in enumerate(ctx.t["points"]):
        angle = t * 0.6 + i * math.pi / 2
        x, y = cx + rayon * 1.1 * pousse * math.cos(angle), cy + rayon * 0.95 * pousse * math.sin(angle)
        pr = ctx.px(16)
        d.ellipse((x - pr, y - pr, x + pr, y + pr), fill=couleur)
    sol = pieds[1] - int(unite * 34)
    d.line((cx - unite * 380, sol + 8, cx + unite * 380, sol + 8), fill=GOOGLE_BORD_CLAIR, width=max(3, ctx.px(5)))


# --------------------------------------------------------------------------- elements d'interface Google : puces flottantes, scene de recherche

TEXTE_UI, BLANC = (32, 33, 36), (255, 255, 255)
GRIS_UI, GRIS_CLAIR_UI = (95, 99, 104), (241, 243, 244)


def _aa(largeur: int, hauteur: int, dessin, facteur: int = 3) -> Image.Image:
    """Forme aux bords lisses : dessin(draw, f) trace a l'echelle f (toutes les coordonnees multipliees par f), puis l'image est reduite."""
    img = Image.new("RGBA", (max(1, largeur) * facteur, max(1, hauteur) * facteur), (0, 0, 0, 0))
    dessin(ImageDraw.Draw(img), facteur)
    return img.resize((max(1, largeur), max(1, hauteur)), Image.LANCZOS)


def _etoile_aa(d: ImageDraw.ImageDraw, f: int, cx: float, cy: float, rayon: float, couleur: tuple) -> None:
    d.polygon([(f * p[0], f * p[1]) for p in _etoile((cx, cy), rayon)], fill=couleur + (255,))


def _carte_ui(ctx: Contexte, l: int, h: int, rayon: int, contour: tuple = GOOGLE_BORD_CLAIR, fond: tuple = BLANC, marge: int = None) -> tuple:
    """Carte blanche aux coins ronds, bord gris et ombre douce. Renvoie (calque RGBA avec marge, marge)."""
    m = marge if marge is not None else ctx.px(26)
    ombre = Image.new("RGBA", (l + 2 * m, h + 2 * m), (0, 0, 0, 0))
    ImageDraw.Draw(ombre).rounded_rectangle((m, m + ctx.px(8), m + l, m + h + ctx.px(8)), radius=rayon, fill=(32, 33, 36, 60))
    ombre = ombre.filter(ImageFilter.GaussianBlur(ctx.px(11)))
    forme = _aa(l, h, lambda d, f: d.rounded_rectangle((0, 0, l * f - 1, h * f - 1), radius=rayon * f, fill=fond + (255,), outline=contour + (255,), width=max(f, int(ctx.px(2) * f))))
    ombre.alpha_composite(forme, (m, m))
    return ombre, m


def _type_icone(texte: str) -> str:
    t = (texte or "").lower()
    if "ouvert" in t:
        return "ouvert"
    if "appel" in t or "tél" in t or "tel" in t.split():
        return "appel"
    if "itin" in t or "route" in t or "y aller" in t:
        return "route"
    return "point"


def _icone_ui(d: ImageDraw.ImageDraw, f: int, type_icone: str, cx: float, cy: float, r: float, couleur: tuple = None) -> None:
    """Icone ronde de couleur Google avec un pictogramme blanc (points, appel, itineraire)."""
    couleur = couleur or {"ouvert": GOOGLE_VERT, "appel": GOOGLE_BLEU, "route": GOOGLE_BLEU, "point": GOOGLE_BLEU}[type_icone]
    d.ellipse((f * (cx - r), f * (cy - r), f * (cx + r), f * (cy + r)), fill=couleur + (255,))
    blanc = BLANC + (255,)
    if type_icone == "ouvert":
        d.line([(f * (cx - r * 0.42), f * (cy + r * 0.02)), (f * (cx - r * 0.1), f * (cy + r * 0.34)), (f * (cx + r * 0.46), f * (cy - r * 0.32))], fill=blanc, width=int(f * r * 0.24), joint="curve")
    elif type_icone == "appel":
        d.arc((f * (cx - r * 0.52), f * (cy - r * 0.52), f * (cx + r * 0.52), f * (cy + r * 0.52)), 20, 100, fill=blanc, width=int(f * r * 0.34))        # combine : arc epais, bouts arrondis
        for angle in (20, 100):
            a = math.radians(angle)
            d.ellipse((f * (cx + r * 0.52 * math.cos(a) - r * 0.26), f * (cy + r * 0.52 * math.sin(a) - r * 0.26), f * (cx + r * 0.52 * math.cos(a) + r * 0.26), f * (cy + r * 0.52 * math.sin(a) + r * 0.26)), fill=blanc)
    elif type_icone == "route":
        d.polygon([(f * (cx - r * 0.4), f * (cy + r * 0.38)), (f * (cx + r * 0.44), f * cy), (f * (cx - r * 0.4), f * (cy - r * 0.38)), (f * (cx - r * 0.18), f * cy)], fill=blanc)
    else:
        d.ellipse((f * (cx - r * 0.36), f * (cy - r * 0.36), f * (cx + r * 0.36), f * (cy + r * 0.36)), fill=blanc)


def _puce_ui(ctx: Contexte, texte: str, hauteur: int) -> Image.Image:
    """Petite carte d'interface flottante (« Ouvert maintenant », « 4,9 ★ (128 avis) », « Appeler ») : icone ronde, texte, etoile dessinee a la place de ★."""
    cle = (texte, hauteur)
    cache = ctx.__dict__.setdefault("_puces", {})
    if cle in cache:
        return cache[cle]
    taille_texte = int(hauteur * 0.42)
    elements = []                                                       # [("texte", image) ou ("etoile", largeur)]
    for morceau in re.split("(\u2605)", sans_balises(texte)):
        if morceau == "\u2605":
            elements.append(("etoile", int(taille_texte * 0.95)))
        elif morceau.strip():
            img = image_texte(morceau.strip(), GRAS, taille_texte, TEXTE_UI)
            elements.append(("texte", img))
    icone = None if "\u2605" in texte else _type_icone(texte)
    ecart = int(hauteur * 0.14)
    largeur_contenu = sum((e[1].size[0] - 20 if e[0] == "texte" else e[1]) + ecart for e in elements) - ecart
    pad = int(hauteur * 0.34)
    largeur = pad * 2 + largeur_contenu + (int(hauteur * 0.5) + ecart if icone else 0)
    carte, m = _carte_ui(ctx, largeur, hauteur, hauteur // 2, marge=ctx.px(22))
    x = m + pad
    if icone:
        r = hauteur * 0.25
        pastille = _aa(int(r * 2) + 2, int(r * 2) + 2, lambda d, f: _icone_ui(d, f, icone, r + 1, r + 1, r))
        carte.alpha_composite(pastille, (int(x), int(m + hauteur / 2 - r - 1)))
        x += int(hauteur * 0.5) + ecart
    for genre, valeur in elements:
        if genre == "etoile":
            rayon = valeur * 0.55
            etoile = _aa(valeur + 2, valeur + 2, lambda d, f: _etoile_aa(d, f, valeur / 2 + 1, valeur / 2 + 1.5, rayon, GOOGLE_JAUNE))
            carte.alpha_composite(etoile, (int(x), int(m + hauteur / 2 - valeur / 2 - 1)))
            x += valeur + ecart
        else:
            carte.alpha_composite(valeur, (int(x - 10), int(m + (hauteur - valeur.size[1]) / 2)))
            x += valeur.size[0] - 20 + ecart
    cache[cle] = carte
    return carte


def _placer_puces(ctx: Contexte, image: Image.Image, puces: list, t: float, pieds: tuple, unite: float, cote: int, horizontal: bool) -> None:
    """Les puces flottent a l'ecart du personnage et de son objet, apparaissent l'une apres l'autre en rebondissant."""
    hauteur = ctx.px(96 if not horizontal else 76)
    for i, texte in enumerate(puces[:2 if horizontal else 3]):
        p = sortie_rebond((t - 1.3 - 0.28 * i) / 0.5)
        if p <= 0:
            continue
        carte = _puce_ui(ctx, texte, hauteur)
        if horizontal:
            cx = ctx.l * (0.5 - cote * 0.24)
            cy = ctx.h * (0.80 + 0.09 * i)
        else:
            cx = ctx.l * (0.5 - cote * 0.27) + (-1) ** i * ctx.px(34)
            cy = pieds[1] - unite * (340 - 134 * i)
        cx = max(carte.size[0] / 2 + ctx.px(24), min(cx, ctx.l - carte.size[0] / 2 - ctx.px(24)))
        s = max(0.05, p)
        reduite = carte.resize((max(1, int(carte.size[0] * s)), max(1, int(carte.size[1] * s))), Image.BILINEAR) if abs(s - 1) > 0.002 else carte
        coller(image, reduite, cx - reduite.size[0] / 2, cy - reduite.size[1] / 2, borne(p * 2.5))


def _temps_recherche(sc: dict) -> dict:
    """Chronologie de la scene de recherche (secondes) : frappe, carte, resultats, badge, legende."""
    n = len(sans_balises(sc.get("texte", ""))[:40])
    frappe = min(2.0, max(0.8, n / 13))
    carte = 0.5 + frappe + 0.35
    badge = carte + 2.0
    return {"frappe": frappe, "carte": carte, "cartes": [carte + 0.55 + 0.28 * i for i in range(3)], "badge": badge, "curseur": badge + 0.2, "clic": badge + 1.1, "legende": badge + 1.8}


def _mise_en_page_recherche(ctx: Contexte) -> dict:
    m = ctx.px(60)
    if ctx.format == "horizontal":
        gauche, largeur_g = m, int(ctx.l * 0.46)
        droite = int(ctx.l * 0.54)
        h_carte = int(ctx.h * 0.215)
        return {"barre": (gauche, int(ctx.h * 0.14), largeur_g, int(ctx.h * 0.13)), "plan": (gauche, int(ctx.h * 0.31), largeur_g, int(ctx.h * 0.50)),
                "cartes": [(droite, int(ctx.h * 0.14) + i * (h_carte + int(ctx.h * 0.03)), ctx.l - droite - m, h_carte) for i in range(3)], "legende": None}
    if ctx.format == "carre":
        h_carte = int(ctx.h * 0.12)
        return {"barre": (m, int(ctx.h * 0.13), ctx.l - 2 * m, int(ctx.h * 0.095)), "plan": (m, int(ctx.h * 0.245), ctx.l - 2 * m, int(ctx.h * 0.20)),
                "cartes": [(m, int(ctx.h * 0.47) + i * (h_carte + int(ctx.h * 0.012)), ctx.l - 2 * m, h_carte) for i in range(3)], "legende": None}
    h_carte = int(ctx.h * 0.108)
    return {"barre": (m, int(ctx.h * 0.155), ctx.l - 2 * m, int(ctx.h * 0.08)), "plan": (m, int(ctx.h * 0.255), ctx.l - 2 * m, int(ctx.h * 0.225)),
            "cartes": [(m, int(ctx.h * 0.50) + i * (h_carte + int(ctx.h * 0.014)), ctx.l - 2 * m, h_carte) for i in range(3)], "legende": (m, int(ctx.h * 0.872), ctx.l - 2 * m)}


def _barre_recherche(ctx: Contexte, l: int, h: int, texte: str, curseur: bool) -> Image.Image:
    cle = ("barre", l, h)
    cache = ctx.__dict__.setdefault("_ui", {})
    if cle not in cache:
        carte, m = _carte_ui(ctx, l, h, h // 2)
        r = h * 0.19
        loupe = _aa(int(h * 0.6), int(h * 0.6), lambda d, f: (d.ellipse((f * h * 0.08, f * h * 0.08, f * (h * 0.08 + r * 2), f * (h * 0.08 + r * 2)), outline=GOOGLE_BLEU + (255,), width=int(f * h * 0.065)),
                                                                d.line([(f * (h * 0.08 + r * 1.75), f * (h * 0.08 + r * 1.75)), (f * h * 0.54, f * h * 0.54)], fill=GOOGLE_BLEU + (255,), width=int(f * h * 0.075))))
        carte.alpha_composite(loupe, (m + int(h * 0.42), m + int(h * 0.2)))
        cache[cle] = (carte, m)
    base, m = cache[cle]
    image = base.copy()
    taille = int(h * 0.4)
    x_texte = m + int(h * 1.2)
    maxi = l - int(h * 1.6)
    while taille > 12 and largeur_texte(texte or "M", NORMAL, taille) > maxi:
        taille = int(taille * 0.93)
    img = image_texte(texte, NORMAL, taille, TEXTE_UI) if texte else None
    x_fin = x_texte
    if img is not None:
        image.alpha_composite(img, (x_texte - 10, m + int((h - img.size[1]) / 2)))
        x_fin = x_texte - 10 + img.size[0] - 10
    if curseur:
        d = ImageDraw.Draw(image)
        d.rectangle((x_fin + 4, m + int(h * 0.24), x_fin + 4 + max(2, int(h * 0.04)), m + int(h * 0.76)), fill=GOOGLE_BLEU)
    return image


def _plan_google(ctx: Contexte, l: int, h: int) -> Image.Image:
    """Fond de plan (routes, parc, riviere) aux coins arrondis, sans les reperes."""
    cle = ("plan", l, h)
    cache = ctx.__dict__.setdefault("_ui", {})
    if cle not in cache:
        f = 2
        L, H = l * f, h * f
        contenu = Image.new("RGB", (L, H), (232, 234, 237))
        d = ImageDraw.Draw(contenu)
        d.polygon([(L * 0.04, H * 0.62), (L * 0.30, H * 0.56), (L * 0.36, H * 0.92), (L * 0.08, H * 0.96)], fill=(200, 230, 201))
        d.polygon([(L * 0.66, H * 0.08), (L * 0.92, H * 0.04), (L * 0.96, H * 0.36), (L * 0.70, H * 0.4)], fill=(200, 230, 201))
        d.line([(0, H * 0.18), (L * 0.28, H * 0.34), (L * 0.6, H * 0.22), (L, H * 0.3)], fill=(168, 218, 220), width=int(H * 0.09), joint="curve")
        for pts, largeur in (([(0, H * 0.5), (L * 0.4, H * 0.58), (L * 0.7, H * 0.46), (L, H * 0.52)], 0.07), ([(L * 0.46, 0), (L * 0.52, H * 0.5), (L * 0.6, H)], 0.07),
                             ([(L * 0.12, 0), (L * 0.2, H * 0.4), (L * 0.14, H)], 0.045), ([(L * 0.8, 0), (L * 0.84, H * 0.55), (L * 0.78, H)], 0.045)):
            d.line([(x, y) for x, y in pts], fill=(255, 255, 255), width=int(H * largeur), joint="curve")
        d.line([(0, H * 0.78), (L, H * 0.7)], fill=(255, 230, 160), width=int(H * 0.05))
        masque = Image.new("L", (L, H), 0)
        ImageDraw.Draw(masque).rounded_rectangle((0, 0, L - 1, H - 1), radius=ctx.px(30) * f, fill=255)
        rgba = contenu.convert("RGBA")
        rgba.putalpha(masque)
        reduite = rgba.resize((l, h), Image.LANCZOS)
        trait = _aa(l, h, lambda dd, ff: dd.rounded_rectangle((0, 0, l * ff - 1, h * ff - 1), radius=ctx.px(30) * ff, outline=GOOGLE_BORD_CLAIR + (255,), width=max(ff, ctx.px(2) * ff)))
        reduite.alpha_composite(trait)
        cache[cle] = reduite
    return cache[cle]


def _etoiles_note(d: ImageDraw.ImageDraw, f: int, x: float, y: float, rayon: float, note: float) -> None:
    for i in range(5):
        _etoile_aa(d, f, x + rayon + i * rayon * 2.15, y, rayon, GOOGLE_JAUNE if note >= i + 0.5 else (218, 220, 224))


def _carte_resultat(ctx: Contexte, l: int, h: int, vedette: bool, nom: str, note: str, avis: str, categorie: str) -> Image.Image:
    """Resultat de recherche locale : miniature, nom, note, categorie, boutons appel et itineraire. Les autres resultats sont de simples gabarits gris (jamais de faux noms)."""
    cle = ("resultat", l, h, vedette, nom, note, avis, categorie)
    cache = ctx.__dict__.setdefault("_ui", {})
    if cle in cache:
        return cache[cle]
    carte, m = _carte_ui(ctx, l, h, int(h * 0.2), contour=GOOGLE_BLEU if vedette else GOOGLE_BORD_CLAIR)
    pad = int(h * 0.14)
    cote_img = h - 2 * pad
    x_img, y_img = m + pad, m + pad
    if vedette and ctx.photo(1) is not None:
        miniature = ctx.carte(1, cote_img, cote_img, int(cote_img * 0.16))
    else:
        miniature = _aa(cote_img, cote_img, lambda d, f: d.rounded_rectangle((0, 0, cote_img * f - 1, cote_img * f - 1), radius=int(cote_img * 0.16 * f), fill=((232, 240, 254) if vedette else GRIS_CLAIR_UI) + (255,)))
        if vedette:
            maison = personnage.accessoire("maison", int(cote_img * 0.62), ctx.t["accent"], GOOGLE_JAUNE, BLANC)
            miniature.alpha_composite(maison, (int(cote_img * 0.19), int(cote_img * 0.2)))
    carte.alpha_composite(miniature, (x_img, y_img))
    x_texte = x_img + cote_img + pad
    x_boutons = m + l - pad - int(h * 0.4) * 2 - int(h * 0.1)
    largeur_texte_dispo = x_boutons - x_texte - pad
    if vedette:
        img_nom = bloc_texte(nom, GRAS, int(h * 0.22), largeur_texte_dispo, h * 0.3, TEXTE_UI)
        carte.alpha_composite(img_nom, (x_texte - 10, y_img - 6))
        y = y_img + int(h * 0.3)
        if note:
            try:
                valeur = float(note.replace(",", "."))
            except ValueError:
                valeur = 0.0
            e = min(1.0, largeur_texte_dispo / max(1.0, largeur_texte(note, NORMAL, int(h * 0.15)) + h * 0.06 + h * 0.062 * 2.15 * 5 + (largeur_texte(f"({avis})", NORMAL, int(h * 0.15)) + h * 0.04 if avis else 0)))
            img_note = image_texte(note, NORMAL, int(h * 0.15 * e), GRIS_UI)
            carte.alpha_composite(img_note, (x_texte - 10, y - 4))
            x_etoiles = x_texte + img_note.size[0] - 20 + int(h * 0.04 * e)
            rayon = h * 0.062 * e
            largeur_etoiles = int(rayon * 2.15 * 5 + 4)
            bande = _aa(largeur_etoiles, int(rayon * 2.4), lambda d, f: _etoiles_note(d, f, 1, rayon * 1.2, rayon, valeur))
            carte.alpha_composite(bande, (int(x_etoiles), int(y + h * 0.015)))
            if avis:
                img_avis = image_texte(f"({avis})", NORMAL, int(h * 0.15 * e), GRIS_UI)
                carte.alpha_composite(img_avis, (int(x_etoiles + largeur_etoiles + h * 0.02) - 10, y - 4))
            y += int(h * 0.23)
        if categorie:
            img_cat = image_texte(categorie + "  \u00b7", NORMAL, int(h * 0.15), GRIS_UI)
            carte.alpha_composite(img_cat, (x_texte - 10, y - 4))
            img_ouvert = image_texte("Ouvert", GRAS, int(h * 0.15), (24, 128, 56))
            carte.alpha_composite(img_ouvert, (x_texte - 10 + img_cat.size[0] - 14, y - 4))
    else:
        for i, (largeur_rel, hauteur_rel, dy) in enumerate(((0.62, 0.15, 0.04), (0.42, 0.1, 0.34), (0.5, 0.1, 0.56))):
            barre = _aa(int(largeur_texte_dispo * largeur_rel), int(h * hauteur_rel), lambda d, f, w=int(largeur_texte_dispo * largeur_rel), hh=int(h * hauteur_rel):
                        d.rounded_rectangle((0, 0, w * f - 1, hh * f - 1), radius=hh * f // 2, fill=(218, 220, 224, 255)))
            carte.alpha_composite(barre, (x_texte, y_img + int(h * dy)))
    for i, genre in enumerate(("appel", "route")):
        diametre = int(h * 0.4)
        bouton = _aa(diametre + 2, diametre + 2, lambda d, f, i=i, genre=genre: (
            d.ellipse((f, f, f * (diametre + 1), f * (diametre + 1)), outline=(GOOGLE_BLEU if vedette else (218, 220, 224)) + (255,), width=max(f, int(f * h * 0.025))),
            _icone_ui(d, f, genre, diametre / 2 + 1, diametre / 2 + 1, diametre * 0.28) if vedette else None))
        carte.alpha_composite(bouton, (x_boutons + i * (diametre + int(h * 0.1)), m + int((h - diametre) / 2)))
    cache[cle] = carte
    return carte


def _curseur_souris(taille: int) -> Image.Image:
    """Pointeur de souris (fleche sombre a liseré blanc) ; la pointe est en haut a gauche du calque."""
    points = ((0.02, 0.02), (0.02, 0.86), (0.24, 0.66), (0.38, 0.98), (0.52, 0.92), (0.38, 0.6), (0.66, 0.6))
    return _aa(taille + 4, taille + 4, lambda d, f: (d.polygon([(f * (2 + x * taille), f * (2 + y * taille)) for x, y in points], fill=(32, 33, 36, 255)),
                                                    d.line([(f * (2 + x * taille), f * (2 + y * taille)) for x, y in points + (points[0],)], fill=(255, 255, 255, 255), width=max(f, int(f * taille * 0.07)), joint="curve")))


def _position_clic(ctx: Contexte, mp: dict) -> tuple:
    """Centre du bouton « appeler » du premier resultat (voir _carte_resultat) : la ou le pointeur va cliquer."""
    xc, yc, lc, hc = mp["cartes"][0]
    pad, diametre = int(hc * 0.14), int(hc * 0.4)
    return xc + lc - pad - 2 * diametre - int(hc * 0.1) + diametre / 2, yc + hc / 2


def scene_recherche(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """Recherche Google locale : la requete se tape, le plan apparait avec ses reperes, puis les resultats ; le premier (le client) est mis en avant."""
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    mp = _mise_en_page_recherche(ctx)
    tt = _temps_recherche(sc)
    requete = sans_balises(sc.get("texte", ""))[:40] or "entreprise près de moi"
    nom = sans_balises(sc.get("nom") or ctx.marque or "Votre entreprise")
    # barre de recherche : glisse depuis le haut puis la requete se tape lettre par lettre
    x, y, l, h = mp["barre"]
    entree = sortie_expo(t / 0.5)
    frappe = borne((t - 0.5) / tt["frappe"])
    tape = requete[:int(round(len(requete) * frappe))]
    barre = _barre_recherche(ctx, l, h, tape, curseur=(frappe < 1.0) or int(t * 2.2) % 2 == 0)
    coller(image, barre, x - ctx.px(26), y - ctx.px(26) - int((1 - entree) * ctx.px(60)), borne(entree * 2))
    # plan et reperes qui tombent
    xp, yp, lp, hp = mp["plan"]
    pc = sortie_rebond((t - tt["carte"]) / 0.55)
    if pc > 0:
        plan = _plan_google(ctx, lp, hp)
        s = max(0.05, pc)
        reduit = plan.resize((max(1, int(lp * s)), max(1, int(hp * s))), Image.BILINEAR) if abs(s - 1) > 0.002 else plan
        coller(image, reduit, xp + (lp - reduit.size[0]) / 2, yp + (hp - reduit.size[1]) / 2, borne(pc * 2.5))
        for i, (fx, fy, grand) in enumerate(((0.62, 0.46, True), (0.27, 0.62, False), (0.82, 0.7, False))):
            depart = tt["carte"] + 0.25 + 0.22 * i
            chute = sortie_rebond((t - depart) / 0.45)
            if chute <= 0:
                continue
            taille = int(hp * (0.42 if grand else 0.3))
            repere = personnage.accessoire("epingle", taille, GOOGLE_ROUGE, GOOGLE_JAUNE, BLANC)
            px_, py_ = xp + lp * fx - taille / 2, yp + hp * fy - taille * 0.92 - (1 - min(chute, 1.0)) * hp * 0.5
            if grand and t > depart + 0.45:                             # onde autour du repere du client
                onde = ((t - depart - 0.45) * 0.9) % 1.0
                rayon = hp * (0.1 + 0.28 * onde)
                halo = Image.new("RGBA", (int(rayon * 2) + 4, int(rayon * 2) + 4), (0, 0, 0, 0))
                ImageDraw.Draw(halo).ellipse((2, 2, rayon * 2 + 2, rayon * 2 + 2), outline=GOOGLE_BLEU + (int(200 * (1 - onde)),), width=max(2, ctx.px(4)))
                coller(image, halo, xp + lp * fx - rayon - 2, yp + hp * fy - rayon - 2)
            coller(image, repere, px_, py_, borne(chute * 3))
    # resultats qui montent l'un apres l'autre ; le premier est celui du client
    for i, (xc, yc, lc, hc) in enumerate(mp["cartes"]):
        pr = sortie_cubique((t - tt["cartes"][i]) / 0.5)
        if pr <= 0:
            continue
        carte = _carte_resultat(ctx, lc, hc, i == 0, nom, sc.get("valeur", ""), sc.get("suffixe", ""), sc.get("libelle", ""))
        coller(image, carte, xc - ctx.px(26), yc - ctx.px(26) + int((1 - pr) * ctx.px(90)), pr)
    # pastille « Votre fiche » sur le premier resultat
    pb = sortie_rebond((t - tt["badge"]) / 0.45)
    if pb > 0:
        xc, yc, lc, hc = mp["cartes"][0]
        texte_badge = "Votre fiche"
        img = image_texte(texte_badge, GRAS, int(hc * 0.17), BLANC)
        lb, hb = img.size[0] - 20 + int(hc * 0.36), int(hc * 0.3)
        pastille = _aa(lb, hb, lambda d, f: d.rounded_rectangle((0, 0, lb * f - 1, hb * f - 1), radius=hb * f // 2, fill=GOOGLE_BLEU + (255,)))
        pastille.alpha_composite(img, (int(hc * 0.18) - 10, int((hb - img.size[1]) / 2)))
        s = max(0.05, pb)
        pastille = pastille.resize((max(1, int(lb * s)), max(1, int(hb * s))), Image.BILINEAR)
        coller(image, pastille, xc + lc - lb - ctx.px(22) + (lb - pastille.size[0]) / 2, yc - hb * 0.45 + (hb - pastille.size[1]) / 2, borne(pb * 2.5))
    pointeur_t = t - tt["curseur"]
    if pointeur_t > -0.15:                                              # le pointeur va sur « appeler » et clique : le bouton passe au vert
        cx_, cy_ = _position_clic(ctx, mp)
        depart = (min(ctx.l - ctx.px(80), cx_ + ctx.l * 0.22), min(ctx.h * 0.9, cy_ + ctx.h * 0.2))
        avance = entree_sortie(pointeur_t / 0.9)
        px_, py_ = depart[0] + (cx_ - depart[0]) * avance, depart[1] + (cy_ - depart[1]) * avance - math.sin(avance * math.pi) * ctx.px(40)
        diametre = int(mp["cartes"][0][3] * 0.4)
        if t >= tt["clic"]:
            vert = _aa(diametre + 2, diametre + 2, lambda d, f: _icone_ui(d, f, "appel", diametre / 2 + 1, diametre / 2 + 1, diametre * 0.5, GOOGLE_VERT))
            coller(image, vert, cx_ - diametre / 2 - 1, cy_ - diametre / 2 - 1)
            onde = borne((t - tt["clic"]) / 0.6)
            if onde < 1:
                rayon = diametre * (0.5 + 0.9 * onde)
                halo = Image.new("RGBA", (int(rayon * 2) + 6, int(rayon * 2) + 6), (0, 0, 0, 0))
                ImageDraw.Draw(halo).ellipse((3, 3, rayon * 2 + 3, rayon * 2 + 3), outline=GOOGLE_VERT + (int(220 * (1 - onde)),), width=max(2, ctx.px(5)))
                coller(image, halo, cx_ - rayon - 3, cy_ - rayon - 3)
        coller(image, _curseur_souris(ctx.px(54)), px_ - 2, py_ - 2, borne((pointeur_t + 0.15) / 0.15))
    if mp["legende"] and sc.get("legende"):
        xl, yl, ll = mp["legende"]
        img = bloc_texte(sc["legende"], NORMAL, ctx.px(40), ll, ctx.px(120), ctx.t["texte2"], False, True)
        coller(image, img, xl + (ll - img.size[0]) / 2, yl, borne((t - tt["legende"]) / 0.5))
    return image


def scene_personnage(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """Un personnage anime (voir personnage.py) arrive, dit la phrase dans une bulle et joue l'action choisie, avec un objet a ses cotes."""
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    d = ImageDraw.Draw(image)
    action = sc.get("action") if sc.get("action") in personnage.ACTIONS else "explique"
    objet = sc.get("accessoire") if sc.get("accessoire") in personnage.ACCESSOIRES else "aucun"
    if objet == "aucun" and action == "idee":
        objet = "ampoule"
    cote = -1 if sc.get("cote") == -1 else 1                          # cote de l'ecran ou se tient le personnage
    look = personnage.LOOKS[(int(sc.get("perso", 1)) - 1) % personnage.NOMBRE_LOOKS]
    horizontal = ctx.format == "horizontal"
    marge = ctx.px(76)
    duree = sc.get("duree", 3.0)
    if horizontal:
        hauteur_canevas = int(ctx.h * 0.70 * personnage.HAUTEUR_REF / personnage.HAUTEUR_VISIBLE)
        pieds = (int(ctx.l * (0.5 + cote * 0.24)), int(ctx.h * 0.89))
    else:
        visible = 0.50 if ctx.format == "vertical" else 0.56
        hauteur_canevas = int(ctx.h * visible * personnage.HAUTEUR_REF / personnage.HAUTEUR_VISIBLE)
        pieds = (int(ctx.l * (0.5 + cote * 0.15)), int(ctx.h * (0.905 if ctx.format == "vertical" else 0.93)))
    unite = hauteur_canevas / personnage.HAUTEUR_REF
    (_decor_google if ctx.google else _decor_personnage)(ctx, image, t, pieds, unite, cote, horizontal)
    # arrivee : le personnage saute depuis le bord de l'ecran, puis joue son action
    arrivee = sortie_rebond(t / 0.7)
    sortie_x = pieds[0] + cote * int(ctx.l * 0.55) * (1 - sortie_cubique(t / 0.6))
    parole = sc.get("parole")                                          # voix du personnage (voir rendre) : il parle pendant qu'elle est audible
    parle = (parole["debut"] <= t < parole["fin"]) if parole else 0.7 < t < duree - 0.35
    t_action = max(0.0, t - 0.5)
    p = personnage.pose(action, t_action, parle, -cote)
    if parole and parole.get("enveloppe"):                              # ouverture de la bouche = niveau du son (lisse sur trois images)
        niveaux, rang = parole["enveloppe"], int((t - parole["debut"]) * FPS)
        p["bouche"] = max(niveaux[max(0, rang - 1):rang + 2] or [0.0]) if parle else 0.0
    if sc.get("forme") == "moi" and ctx.tete_bd and t > personnage_bd.DELAI_EMOTION:                      # il arrive neutre, puis reagit
        p["emotion"] = sc.get("emotion") or personnage_bd.EMOTION_PAR_ACTION.get(action, "")
    p["saut"] += max(0.0, math.sin(min(1.0, t / 0.7) * math.pi)) * 60 * (1 - borne((t - 0.7) / 0.1)) if t < 0.8 else 0
    if ctx.google:                                                     # t-shirt de l'une des quatre couleurs Google selon le personnage, pantalon gris
        haut, bas = personnage.GOOGLE_COULEURS[(int(sc.get("perso", 1)) - 1) % 4], (60, 64, 67)
    else:
        haut, bas = ctx.t["accent"], melanger(ctx.t["accent"], (14, 18, 36), 0.80)
    if sc.get("forme") in ("geo", "moi"):                               # « moi » sans tete BD enregistree : repli sur le personnage geometrique
        perso = personnage.dessiner_geo(hauteur_canevas, p, look, haut, bas if ctx.google else melanger(ctx.t["accent"], (14, 18, 36), 0.80), haut, _badge_personnage(ctx),
                                        ctx.tete_bd if sc.get("forme") == "moi" else None)
    else:
        perso = personnage.dessiner(hauteur_canevas, p, look, haut, bas, (26, 26, 32), haut, _badge_personnage(ctx), ctx.google)
    reception = t - 0.66                                               # ecrasement a la reception du saut d'arrivee, puis retour souple
    ecrase = max(0.0, math.exp(-reception * 7) * math.sin(reception * 16)) if 0 <= reception < 0.7 else 0.0
    sx, sy = 1 + 0.07 * ecrase, 1 - 0.09 * ecrase
    if ecrase > 0.01:
        perso_info = dict(perso.info)
        perso = perso.resize((max(1, int(perso.size[0] * sx)), max(1, int(perso.size[1] * sy))), Image.BILINEAR)
        perso.info["tete"], perso.info["main"] = (perso_info["tete"][0] * sx, perso_info["tete"][1] * sy), (perso_info["main"][0] * sx, perso_info["main"][1] * sy)
    ombre_rayon = int(unite * 190 * (1 - 0.35 * borne(p["saut"] / 80)))
    ombre = Image.new("RGBA", (ombre_rayon * 2, ombre_rayon // 2), (0, 0, 0, 0))
    ImageDraw.Draw(ombre).ellipse((0, 0, ombre_rayon * 2 - 1, ombre_rayon // 2 - 1), fill=(0, 0, 0, 34 if (ctx.google or ctx.clair) else 110))
    coller(image, ombre, int(sortie_x - ombre_rayon), pieds[1] - ombre_rayon // 5, borne(t / 0.3))
    origine = (sortie_x - personnage.PIEDS[0] * unite * sx, pieds[1] - personnage.PIEDS[1] * unite * sy)
    coller(image, perso, int(origine[0]), int(origine[1]), borne(t / 0.15))
    tete = (origine[0] + perso.info["tete"][0], origine[1] + perso.info["tete"][1])
    main = (origine[0] + perso.info["main"][0], origine[1] + perso.info["main"][1])
    tient = objet in personnage.TENUS_EN_MAIN and action != "celebre"
    if tient:                                                          # l'objet est dans la main du personnage
        pm = sortie_rebond((t - 0.9) / 0.4)
        if pm > 0:
            cote_main = int(unite * 300)
            sprite = personnage.accessoire(objet, cote_main, ctx.t["accent"], ctx.t["accent2"], (255, 255, 255) if ctx.google else CREME, t)
            sprite = sprite.rotate(-22 + 7 * math.sin(t * 3), resample=Image.BICUBIC, expand=True)
            s_ = max(0.05, pm)
            sprite = sprite.resize((max(1, int(sprite.size[0] * s_)), max(1, int(sprite.size[1] * s_))), Image.BILINEAR)
            coller(image, sprite, int(main[0] - sprite.size[0] / 2 + unite * 20 * s_), int(main[1] - sprite.size[1] * 0.62), borne(pm * 2))
    # objet pose a l'autre bout de l'ecran, qui rebondit a son apparition puis flotte
    if objet != "aucun" and not tient:
        taille = int(min(ctx.l, ctx.h) * (0.25 if not horizontal else 0.28))
        po = sortie_rebond((t - 1.0) / 0.55)
        if po > 0:
            sprite = personnage.accessoire(objet, taille, ctx.t["accent"], ctx.t["accent2"], (255, 255, 255) if ctx.google else CREME, t)
            if action == "idee":                                       # l'ampoule s'allume au-dessus de la tete
                ox, oy = int(tete[0] + cote * unite * 150), int(tete[1] - unite * 330)
            elif horizontal:
                ox, oy = int(ctx.l * (0.5 - cote * 0.12)) - taille // 2, int(ctx.h * 0.14)
            else:
                ox, oy = int(ctx.l * (0.5 - cote * 0.24)) - taille // 2, int(pieds[1] - unite * 700)
            oy += int(math.sin(t * 2.2) * ctx.px(10))
            s_ = max(0.05, po)
            sprite = sprite.resize((max(1, int(taille * s_)), max(1, int(taille * s_))), Image.BILINEAR)
            coller(image, sprite, ox + (taille - sprite.size[0]) // 2, oy + (taille - sprite.size[1]) // 2, borne(po * 2))
    if sc.get("puces"):
        _placer_puces(ctx, image, sc["puces"], t, pieds, unite, cote, horizontal)
    if action == "celebre":                                            # confettis
        for i in range(26):
            depart = 0.6 + (i % 9) * 0.05
            age = t - depart
            if age <= 0:
                continue
            x = tete[0] + math.sin(i * 12.9898) * unite * 240 + math.sin(age * 3 + i) * ctx.px(24)
            y = tete[1] - unite * 120 + age * ctx.px(380 + (i % 5) * 60) - ctx.px(420) * (1 - borne(age / 0.5)) ** 2
            if y > ctx.h * 0.86:
                continue
            couleur = ctx.t["points"][i % 4] if ctx.google else (ctx.t["accent"], ctx.t["accent2"], ctx.t["texte"] if ctx.clair else CREME)[i % 3]
            r = ctx.px(9 + (i % 3) * 3)
            d.rectangle((x - r, y - r / 2, x + r, y + r / 2), fill=couleur)
    if action == "reflechit":                                          # points d'interrogation
        for i in range(2):
            pq = sortie_rebond((t - 1.0 - 0.4 * i) / 0.5)
            if pq > 0:
                img = image_texte("?", SERIF, int(ctx.px(150 - 40 * i) * max(0.05, pq)), ctx.t["accent_texte"], True)
                coller(image, img, int(tete[0] + cote * -1 * unite * (130 + 120 * i)) - img.size[0] // 2, int(tete[1] - unite * (170 + 60 * i)), borne(pq * 2))
    # bulle de dialogue : au-dessus du personnage (vertical, carre) ou de l'autre cote (horizontal)
    texte = sc.get("texte", "")
    if texte:
        if horizontal:
            largeur_max = ctx.l * 0.40
            hauteur_max = ctx.h * 0.46
            img_texte = bloc_texte(texte, GRAS, ctx.px(64), largeur_max, hauteur_max, (28, 24, 30), False, True, 1.05)
            bx = int(ctx.l * (0.5 - cote * 0.24) - img_texte.size[0] / 2 - ctx.px(42))
            by = int(ctx.h * 0.52 - img_texte.size[1] / 2)
            pointe = (int(tete[0] - cote * unite * 120), int(tete[1] - unite * 30))
            bx = max(ctx.px(40), min(bx, ctx.l - ctx.px(40) - img_texte.size[0] - 2 * ctx.px(42)))
        else:
            largeur_max = ctx.l - 2 * marge - 2 * ctx.px(42)
            ecart = 290 if action in ("salut", "idee", "celebre") else 150              # bras leves : la bulle monte pour ne pas cacher les mains
            hauteur_max = tete[1] - unite * ecart - ctx.h * 0.13 - 2 * ctx.px(42)
            img_texte = bloc_texte(texte, GRAS, ctx.px(74), largeur_max, max(ctx.px(180), hauteur_max), (28, 24, 30), False, True, 1.05)
            bx = int((ctx.l - img_texte.size[0]) / 2 - ctx.px(42))
            by = int(max(ctx.h * 0.12, tete[1] - unite * ecart - img_texte.size[1] - 2 * ctx.px(42)))
            pointe = (int(tete[0]), int(tete[1] - unite * 138))
        _bulle(ctx, image, img_texte, bx, by, pointe, sortie_rebond((t - 0.45) / 0.5), 0.9)
    return image


def _note_en_nombre(valeur) -> float:
    try:
        return max(0.0, min(5.0, float(str(valeur or "").replace(",", ".").strip())))
    except ValueError:
        return 0.0


def _couleurs_carte(ctx: Contexte) -> tuple:
    """(fond de carte, texte, texte discret) : carte blanche en style Google, carte sombre teintee sinon."""
    if ctx.google:
        return BLANC, (32, 33, 36), (95, 99, 104)
    return ctx.t["carte"], ctx.t["texte"], ctx.t["texte2"]


def scene_avis(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """Avis Google : la note defile, les etoiles s'allument une a une, puis la carte de l'avis monte (auteur, etoiles, texte)."""
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    horizontal = ctx.format == "horizontal"
    marge = ctx.px(70)
    note = _note_en_nombre(sc.get("valeur"))
    couleur_etoile = GOOGLE_JAUNE if ctx.google else ctx.t["accent2"]
    eteinte = melanger(ctx.t["fond"], ctx.t["texte"], 0.22)
    if note > 0:
        zone_l = int(ctx.l * 0.44) if horizontal else ctx.l
        x_centre = zone_l // 2 if horizontal else ctx.l // 2
        y0 = int(ctx.h * (0.20 if horizontal else 0.13))
        nombre = image_texte(_formater_nombre(note * entree_sortie(borne((t - 0.2) / 1.0)), 1), GRAS, ctx.px(170 if horizontal else 260), ctx.t["texte"])
        coller(image, nombre, x_centre - nombre.size[0] // 2, y0, borne(t / 0.3))
        rayon = ctx.px(40 if horizontal else 52)
        y_etoiles = y0 + nombre.size[1] + ctx.px(6)
        largeur_rangee = 5 * 2 * rayon + 4 * ctx.px(14)
        for k in range(5):
            p = sortie_rebond((t - 0.55 - 0.17 * k) / 0.4)
            calque = Image.new("RGBA", (rayon * 3, rayon * 3), (0, 0, 0, 0))
            allumee = k + 0.5 <= note and p > 0
            ImageDraw.Draw(calque).polygon(_etoile((rayon * 1.5, rayon * 1.5), rayon * (max(0.01, p) if allumee else 1.0)), fill=(couleur_etoile if allumee else eteinte) + (255,))
            coller(image, calque, x_centre - largeur_rangee // 2 + k * (2 * rayon + ctx.px(14)) - rayon // 2, y_etoiles - rayon // 2, 1.0)
        if sc.get("suffixe"):
            libelle = image_texte(sanitiser_suffixe_avis(sc["suffixe"]), NORMAL, ctx.px(40 if horizontal else 46), ctx.t["texte2"])
            coller(image, libelle, x_centre - libelle.size[0] // 2, y_etoiles + 2 * rayon + ctx.px(18), borne((t - 1.5) / 0.5))
    texte = sc.get("texte") or ""
    if texte:
        fond_carte, encre, encre2 = _couleurs_carte(ctx)
        l_carte = int(ctx.l * 0.50) - marge if horizontal else ctx.l - 2 * marge
        interieur = l_carte - 2 * ctx.px(46)
        bloc = bloc_texte(texte, NORMAL, ctx.px(42 if horizontal else 48), interieur, ctx.px(460 if horizontal else 520), encre)
        h_carte = ctx.px(170) + bloc.size[1] + ctx.px(36)
        carte, m = _carte_ui(ctx, l_carte, h_carte, ctx.px(34), GOOGLE_BORD_CLAIR if ctx.google else melanger(fond_carte, ctx.t["texte"], 0.18), fond_carte)
        f = 3
        auteur = (sc.get("auteur") or "Client").strip()
        avatar = _aa(ctx.px(96), ctx.px(96), lambda d, ff: d.ellipse((0, 0, ctx.px(96) * ff - 1, ctx.px(96) * ff - 1), fill=(GOOGLE_BLEU if ctx.google else ctx.t["accent"]) + (255,)))
        carte.alpha_composite(avatar, (m + ctx.px(46), m + ctx.px(30)))
        initiale = image_texte(auteur[:1].upper(), GRAS, ctx.px(52), (255, 255, 255))
        carte.alpha_composite(initiale, (m + ctx.px(46) + (ctx.px(96) - initiale.size[0]) // 2, m + ctx.px(30) + (ctx.px(96) - initiale.size[1]) // 2))
        carte.alpha_composite(image_texte(auteur, GRAS, ctx.px(42), encre), (m + ctx.px(46) + ctx.px(96) + ctx.px(14) - 10, m + ctx.px(26)))
        etoiles = _aa(ctx.px(330), ctx.px(46), lambda d, ff: _etoiles_note(d, ff, 0, ctx.px(23), ctx.px(19), note if note > 0 else 5.0))
        carte.alpha_composite(etoiles, (m + ctx.px(46) + ctx.px(96) + ctx.px(14), m + ctx.px(86)))
        carte.alpha_composite(bloc, (m + ctx.px(46) - 10, m + ctx.px(170)))
        p = sortie_rebond((t - 1.55) / 0.65)
        if p > 0:
            x_carte = (ctx.l - l_carte) // 2 if not horizontal else int(ctx.l * 0.50)
            y_carte = (int(ctx.h * 0.50) if not horizontal else (ctx.h - h_carte) // 2) + int((1 - p) * ctx.px(140))
            coller(image, carte, x_carte - m, y_carte - m, borne(p * 2))
    return image


def sanitiser_suffixe_avis(texte: str) -> str:
    """« 127 » devient « 127 avis Google » ; un texte deja complet est garde tel quel."""
    texte = (texte or "").strip()
    return texte if re.search(r"[A-Za-zÀ-ÿ]", texte) else f"{texte} avis Google"


def scene_carte(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """Zone d'intervention : le plan apparait, l'epingle tombe, la zone s'etend en cercles, le nom du secteur s'inscrit."""
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    horizontal = ctx.format == "horizontal"
    marge = ctx.px(60)
    l_plan = int(ctx.l * 0.56) - marge if horizontal else ctx.l - 2 * marge
    h_plan = int(ctx.h * (0.62 if horizontal else 0.52 if ctx.format == "vertical" else 0.50))
    x_plan, y_plan = marge, int(ctx.h * (0.19 if horizontal else 0.15 if ctx.format == "vertical" else 0.14))
    plan = _plan_google(ctx, l_plan, h_plan).copy()
    cx, cy = l_plan * 0.5, h_plan * 0.54
    rayon_max = min(l_plan, h_plan) * 0.36
    couleur_zone = GOOGLE_BLEU if ctx.google else ctx.t["accent"]
    couleur_pin = GOOGLE_ROUGE if ctx.google else ctx.t["accent2"]
    ouverture = sortie_expo((t - 0.7) / 0.9)
    f = 2
    recouvrement = Image.new("RGBA", (l_plan * f, h_plan * f), (0, 0, 0, 0))
    dessin = ImageDraw.Draw(recouvrement)
    r_zone = rayon_max * ouverture
    if r_zone > 2:
        dessin.ellipse((f * (cx - r_zone), f * (cy - r_zone), f * (cx + r_zone), f * (cy + r_zone)), fill=couleur_zone + (46,), outline=couleur_zone + (200,), width=max(2, ctx.px(4) * f))
        for k in range(3):                                                          # cercles qui partent de l'epingle
            phase = ((t - 1.2) * 0.45 + k / 3) % 1.0
            if t > 1.2:
                r = r_zone * phase
                dessin.ellipse((f * (cx - r), f * (cy - r), f * (cx + r), f * (cy + r)), outline=couleur_zone + (int(150 * (1 - phase)),), width=max(2, ctx.px(3) * f))
    plan.alpha_composite(recouvrement.resize((l_plan, h_plan), Image.LANCZOS))
    chute = sortie_rebond((t - 0.35) / 0.7)
    pin = _aa(ctx.px(150), ctx.px(190), lambda d, ff: _epingle(d, ctx.px(75) * ff, ctx.px(70) * ff, ctx.px(52) * ff, couleur_pin + (255,), (255, 255, 255, 255)))
    if chute > 0:
        pin_y = cy - ctx.px(174) - (1 - chute) * ctx.px(260)
        plan.alpha_composite(pin, (int(cx - pin.size[0] / 2), int(pin_y)))
    if sc.get("valeur") and t > 1.7:
        pastille = bloc_texte(sc["valeur"], GRAS, ctx.px(44), l_plan * 0.4, ctx.px(80), (255, 255, 255), False, True, 1.0)
        l_p, h_p = pastille.size[0] + ctx.px(36), pastille.size[1] + ctx.px(8)
        fond_p = _aa(l_p, h_p, lambda d, ff: d.rounded_rectangle((0, 0, l_p * ff - 1, h_p * ff - 1), radius=h_p * ff // 2, fill=couleur_zone + (255,)))
        fond_p.alpha_composite(pastille, ((l_p - pastille.size[0]) // 2, (h_p - pastille.size[1]) // 2 - ctx.px(6)))
        px_, py_ = int(cx + r_zone * 0.72), int(cy - r_zone * 0.72 - h_p // 2)
        plan.alpha_composite(fond_p, (min(px_, l_plan - l_p - ctx.px(10)), max(ctx.px(10), py_)))
    coller(image, plan, x_plan, y_plan, borne(t / 0.4))
    colonne_x = x_plan + l_plan + marge if horizontal else marge
    colonne_l = ctx.l - colonne_x - marge
    y_texte = y_plan if horizontal else y_plan + h_plan + ctx.px(40)
    if sc.get("texte"):
        bloc = bloc_texte(sc["texte"], GRAS, ctx.px(76 if not horizontal else 62), colonne_l, ctx.px(240), ctx.t["texte"], False, not horizontal, 1.05)
        calque_revele(image, bloc, colonne_x - (0 if horizontal else 10), y_texte, bloc.size[1], sortie_expo((t - 1.0) / 0.7), 0)
        y_texte += bloc.size[1] + ctx.px(14)
    if sc.get("sous_texte"):
        sous = bloc_texte(sc["sous_texte"], NORMAL, ctx.px(46 if not horizontal else 38), colonne_l, ctx.px(200), ctx.t["texte2"], False, not horizontal)
        calque_revele(image, sous, colonne_x - (0 if horizontal else 10), y_texte, sous.size[1], sortie_expo((t - 1.4) / 0.7), 0)
    return image


def scene_fiche(ctx: Contexte, sc: dict, t: float) -> Image.Image:
    """Fiche d'etablissement qui se complete : la carte arrive, chaque point de la liste se coche, la jauge se remplit."""
    image = ctx.fond(ctx.t["fond"], t, ctx.t["accent"])
    horizontal = ctx.format == "horizontal"
    marge = ctx.px(60)
    items = [i for i in (sc.get("items") or []) if i][:5] or ["Horaires à jour", "Photos récentes", "Services détaillés"]
    note = _note_en_nombre(sc.get("valeur"))
    l_carte = (ctx.l - 2 * marge) if not horizontal else int(ctx.l * 0.62)
    hauteur_ligne = ctx.px(104 if not horizontal else 78)
    h_entete = ctx.px(230 if not horizontal else 190)
    h_carte = h_entete + len(items) * hauteur_ligne + ctx.px(130 if not horizontal else 100)
    titre = bloc_texte(sc["titre"], GRAS, ctx.px(74 if not horizontal else 56), ctx.l - 2 * marge, ctx.px(190), ctx.t["texte"], False, True, 1.05) if sc.get("titre") else None
    haut_total = h_carte + (titre.size[1] + ctx.px(30) if titre is not None else 0)
    y0 = ctx.haut_centre(haut_total)
    if titre is not None:
        calque_revele(image, titre, int((ctx.l - titre.size[0]) / 2), y0, titre.size[1], sortie_expo(t / 0.6), 0)
        y0 += titre.size[1] + ctx.px(30)
    carte, m = _carte_ui(ctx, l_carte, h_carte, ctx.px(34))
    encre, encre2 = (32, 33, 36), (95, 99, 104)
    nom = (sc.get("nom") or ctx.marque or "Votre entreprise").strip()
    r_logo = ctx.px(52 if not horizontal else 42)
    avatar = _aa(2 * r_logo, 2 * r_logo, lambda d, ff: d.ellipse((0, 0, 2 * r_logo * ff - 1, 2 * r_logo * ff - 1), fill=(GOOGLE_BLEU if ctx.google else ctx.t["accent"]) + (255,)))
    carte.alpha_composite(avatar, (m + ctx.px(40), m + ctx.px(34)))
    if ctx.logo is not None:
        petit = ctx.logo.copy().convert("RGBA")
        petit.thumbnail((int(2 * r_logo * 0.78), int(2 * r_logo * 0.78)))
        carte.alpha_composite(petit, (m + ctx.px(40) + r_logo - petit.size[0] // 2, m + ctx.px(34) + r_logo - petit.size[1] // 2))
    else:
        initiale = image_texte(nom[:1].upper(), GRAS, ctx.px(48 if not horizontal else 38), (255, 255, 255))
        carte.alpha_composite(initiale, (m + ctx.px(40) + r_logo - initiale.size[0] // 2, m + ctx.px(34) + r_logo - initiale.size[1] // 2))
    x_texte = m + ctx.px(40) + 2 * r_logo + ctx.px(22)
    carte.alpha_composite(bloc_texte(nom, GRAS, ctx.px(46 if not horizontal else 36), l_carte - (x_texte - m) - ctx.px(30), ctx.px(110), encre), (x_texte - 10, m + ctx.px(28)))
    if note > 0 or sc.get("libelle"):
        ligne = ""
        if note > 0:
            carte.alpha_composite(_aa(ctx.px(300), ctx.px(40), lambda d, ff: _etoiles_note(d, ff, 0, ctx.px(20), ctx.px(15), note)), (x_texte, m + ctx.px(112 if not horizontal else 96)))
            ligne = f"{_formater_nombre(note, 1)}" + (f" ({sc['suffixe']})" if sc.get("suffixe") else "")
        elif sc.get("libelle"):
            ligne = sc["libelle"]
        if ligne:
            carte.alpha_composite(image_texte(ligne, NORMAL, ctx.px(34 if not horizontal else 28), encre2), (x_texte + (ctx.px(310) if note > 0 else 0) - 10, m + ctx.px(104 if not horizontal else 88)))
    coches = 0
    for k, texte in enumerate(items):
        y = m + h_entete + k * hauteur_ligne
        fait = borne((t - 1.0 - 0.6 * k) / 0.35)
        coches += 1 if fait >= 1 else 0
        r = ctx.px(30 if not horizontal else 24)
        pastille = _aa(2 * r + 6, 2 * r + 6, lambda d, ff: (
            d.ellipse((3 * ff, 3 * ff, (2 * r + 3) * ff, (2 * r + 3) * ff), fill=(GOOGLE_VERT if fait > 0.02 else (255, 255, 255)) + (255,), outline=(GOOGLE_VERT if fait > 0.02 else (189, 193, 198)) + (255,), width=ctx.px(3) * ff),
            d.line([((r * 0.55 + 3) * ff, (r + 3) * ff), ((r * 0.95 + 3) * ff, (r * 1.38 + 3) * ff), ((r * 1.5 + 3) * ff, (r * 0.7 + 3) * ff)], fill=(255, 255, 255, int(255 * fait)), width=int(r * 0.26 * ff), joint="curve"),
        ))
        pop = 1.0 + 0.18 * math.sin(borne(fait) * math.pi) if 0 < fait < 1 else 1.0
        if pop != 1.0:
            pastille = pastille.resize((int(pastille.size[0] * pop), int(pastille.size[1] * pop)), Image.BILINEAR)
        carte.alpha_composite(pastille, (m + ctx.px(40) + (2 * r + 6 - pastille.size[0]) // 2, y + (hauteur_ligne - pastille.size[1]) // 2))
        ligne_texte = bloc_texte(texte, NORMAL, ctx.px(42 if not horizontal else 33), l_carte - ctx.px(40) - 2 * r - ctx.px(80), hauteur_ligne - ctx.px(10), encre)
        carte.alpha_composite(ligne_texte, (m + ctx.px(40) + 2 * r + ctx.px(26) - 10, y + (hauteur_ligne - ligne_texte.size[1]) // 2))
    y_barre = m + h_entete + len(items) * hauteur_ligne + ctx.px(34)
    l_barre = l_carte - ctx.px(80)
    avancement = sum(borne((t - 1.0 - 0.6 * k) / 0.35) for k in range(len(items))) / len(items)
    carte.alpha_composite(_aa(l_barre, ctx.px(16), lambda d, ff: d.rounded_rectangle((0, 0, l_barre * ff - 1, ctx.px(16) * ff - 1), radius=ctx.px(8) * ff, fill=(232, 234, 237, 255))), (m + ctx.px(40), y_barre))
    if avancement > 0.01:
        l_remplie = max(ctx.px(16), int(l_barre * avancement))
        carte.alpha_composite(_aa(l_remplie, ctx.px(16), lambda d, ff: d.rounded_rectangle((0, 0, l_remplie * ff - 1, ctx.px(16) * ff - 1), radius=ctx.px(8) * ff, fill=GOOGLE_VERT + (255,))), (m + ctx.px(40), y_barre))
    carte.alpha_composite(image_texte(f"{coches} / {len(items)}", GRAS, ctx.px(34 if not horizontal else 28), encre2), (m + ctx.px(40) - 10, y_barre + ctx.px(26)))
    p = sortie_rebond(t / 0.7)
    x_carte = (ctx.l - l_carte) // 2 if not horizontal else (ctx.l - l_carte) // 2
    coller(image, carte, x_carte - m, y0 - m + int((1 - p) * ctx.px(120)), borne(p * 2))
    return image


SCENES = {"hook": scene_hook, "chiffre": scene_chiffre, "liste": scene_liste, "etape": scene_etape, "citation": scene_citation, "marque": scene_marque, "cta": scene_cta, "photo": scene_photo, "mosaique": scene_mosaique, "avant_apres": scene_avant_apres, "realisation": scene_realisation, "personnage": scene_personnage, "recherche": scene_recherche, "avis": scene_avis, "carte": scene_carte, "fiche": scene_fiche, "video": scene_video, "chapitre": scene_chapitre, "intro": scene_intro, "fin_youtube": scene_fin_youtube, "mots": scene_mots, "fenetre": scene_fenetre, "graphique": scene_graphique}


# --------------------------------------------------------------------------- habillage, transitions, assemblage

def habillage(ctx: Contexte, image: Image.Image, avancement: float, numero: int, total: int, sur_accent: bool = False) -> None:
    """
    Element constant : le nom de la marque en petit, en haut a gauche (comme le logo d'une chaine de television). Pas de barre de progression
    ni de compteur « 3 / 12 » : ce sont les codes des modeles de stories tout faits, et YouTube a deja sa propre barre.
    """
    etiquette(ctx, image, ctx.marque or "", ctx.px(76), ctx.px(70), ctx.t["sur_accent"] if sur_accent else ctx.t["marque_hab"], 26)


def groupes_sous_titres(ctx: Contexte, texte: str, debut: float, fin: float) -> list:
    """Sous-titres d'une phrase dite entre debut et fin : groupes d'une ou deux lignes, chaque mot repere dans le temps (au prorata de sa longueur)."""
    mots = (texte or "").split()
    if not mots or fin <= debut:
        return []
    taille = ctx.px(40 if ctx.format == "horizontal" else 52)
    largeur_max = ctx.l - 2 * ctx.px(120)
    max_lignes = 1 if ctx.format == "horizontal" else 2
    lignes, courante = [], []
    for mot in mots:
        if courante and largeur_texte(" ".join(courante + [mot]), GRAS, taille) > largeur_max:
            lignes.append(courante)
            courante = [mot]
        else:
            courante.append(mot)
    if courante:
        lignes.append(courante)
    poids = [len(m) + 2 for m in mots]
    temps, t = [], debut
    for p in poids:
        d = (fin - debut) * p / sum(poids)
        temps.append((t, t + d))
        t += d
    groupes, k = [], 0
    for i in range(0, len(lignes), max_lignes):
        morceau = lignes[i:i + max_lignes]
        n = sum(len(l) for l in morceau)
        groupes.append({"lignes": morceau, "temps": temps[k:k + n], "debut": max(debut, temps[k][0] - 0.05), "fin": temps[k + n - 1][1] + 0.25, "taille": taille})
        k += n
    for a, b in zip(groupes, groupes[1:]):                               # un groupe ne recouvre jamais le suivant
        a["fin"] = min(a["fin"], b["debut"])
    return groupes


def dessiner_sous_titres(ctx: Contexte, image: Image.Image, t: float) -> None:
    """Sous-titre en cours : texte blanc sur pastille sombre, le mot prononce en jaune, juste au-dessus de la barre de progression."""
    groupe = next((g for g in ctx.sous_titres if g["debut"] <= t < g["fin"]), None)
    if groupe is None:
        return
    taille = groupe["taille"]
    hauteur_ligne = int(taille * 1.32)
    marge_h, marge_v = ctx.px(34), ctx.px(18)
    espace = largeur_texte(" ", GRAS, taille)
    largeurs = [largeur_texte(" ".join(l), GRAS, taille) for l in groupe["lignes"]]
    l_boite, h_boite = int(max(largeurs) + 2 * marge_h), len(groupe["lignes"]) * hauteur_ligne + 2 * marge_v
    calque = Image.new("RGBA", (l_boite, h_boite), (0, 0, 0, 0))
    ImageDraw.Draw(calque).rounded_rectangle((0, 0, l_boite - 1, h_boite - 1), radius=ctx.px(28), fill=(12, 12, 16, 190))
    k = 0
    for i, ligne in enumerate(groupe["lignes"]):
        x = (l_boite - largeurs[i]) / 2
        for mot in ligne:
            debut_mot, fin_mot = groupe["temps"][k]
            actif = debut_mot - 0.02 <= t < fin_mot
            couleur = (255, 214, 10) if actif else ((255, 255, 255) if t >= debut_mot else (214, 214, 220))
            img = image_texte(mot, GRAS, taille, couleur)
            calque.paste(img, (int(x) - 10, marge_v + i * hauteur_ligne - 10 + int(taille * 0.06)), img)
            x += largeur_texte(mot, GRAS, taille) + espace
            k += 1
    pop = sortie_expo((t - groupe["debut"]) / 0.16)
    x0, y0 = (ctx.l - l_boite) // 2, ctx.h - ctx.px(96) - ctx.px(34) - h_boite + int((1 - pop) * ctx.px(14))
    coller(image, calque, x0, y0, borne(pop * 1.5))


def image_couverture(ctx: Contexte, scenes: list, positions: list, index: int = 0) -> Image.Image:
    """Image de couverture : la scene choisie une fois son texte entierement apparu, avec le nom de la marque, sans barre de progression ni compteur."""
    index = max(0, min(int(index or 0), len(scenes) - 1))
    debut, fin = positions[index]
    t = debut + min(max(fin - debut - 0.2, 0.5), max(1.7, (fin - debut) * 0.6))
    image = scene_a(ctx, scenes, positions, index, t)
    etiquette(ctx, image, f"× {ctx.marque} ×" if ctx.marque else "", ctx.px(76), ctx.px(70), ctx.t["marque_hab"], 30)
    return image


def transition_balayage(ctx: Contexte, a: Image.Image, b: Image.Image, p: float) -> Image.Image:
    """b recouvre a par la gauche, derriere une bande de couleur oblique."""
    biais = int(ctx.l * 0.14)
    avant = -biais + (ctx.l + 2 * biais + int(ctx.l * 0.1)) * sortie_cubique(p) if p < 1 else ctx.l + 2 * biais
    bande = int(ctx.l * 0.09)
    masque = Image.new("L", (ctx.l, ctx.h), 0)
    ImageDraw.Draw(masque).polygon([(0, 0), (avant + biais, 0), (avant, ctx.h), (0, ctx.h)], fill=255)
    sortie = a.copy()
    sortie.paste(b, (0, 0), masque)
    if ctx.google:                                                      # quatre bandes : bleu, rouge, jaune, vert
        largeur = bande // 2
        for i, couleur in enumerate(ctx.t["points"]):
            decal = i * largeur
            ImageDraw.Draw(sortie).polygon([(avant + biais + decal, 0), (avant + biais + decal + largeur, 0), (avant + decal + largeur, ctx.h), (avant + decal, ctx.h)], fill=couleur)
        return sortie
    ImageDraw.Draw(sortie).polygon([(avant + biais, 0), (avant + biais + bande, 0), (avant + bande, ctx.h), (avant, ctx.h)], fill=ctx.t["accent2"])
    ImageDraw.Draw(sortie).polygon([(avant + biais + bande, 0), (avant + biais + 2 * bande, 0), (avant + 2 * bande, ctx.h), (avant + bande, ctx.h)], fill=ctx.t["accent"])
    return sortie


def expo_entree_sortie(x: float) -> float:
    """Acceleration puis freinage tres marques (courbe exponentielle) : le mouvement « claque » au milieu et se pose en douceur."""
    x = borne(x)
    if x in (0.0, 1.0):
        return x
    return 2 ** (20 * x - 10) / 2 if x < 0.5 else (2 - 2 ** (-20 * x + 10)) / 2


def lisse(x: float) -> float:
    x = borne(x)
    return x * x * (3 - 2 * x)


def zoomer(ctx: Contexte, image: Image.Image, facteur: float) -> Image.Image:
    """Agrandissement exact autour du centre (facteur > 1), sans « saut » de pixel d'une image a l'autre."""
    if facteur <= 1.0005:
        return image
    demi_l, demi_h = ctx.l / (2 * facteur), ctx.h / (2 * facteur)
    return image.resize((ctx.l, ctx.h), Image.BICUBIC, box=(ctx.l / 2 - demi_l, ctx.h / 2 - demi_h, ctx.l / 2 + demi_l, ctx.h / 2 + demi_h))


def couleurs_transition(ctx: Contexte) -> list:
    """Couleurs des bandes, traits et anneaux des transitions : celles du client (ou les quatre couleurs de Google)."""
    return list(ctx.t["points"]) if ctx.google else [ctx.t["accent"], ctx.t["accent2"]]


def transition_glissement(ctx: Contexte, a: Image.Image, b: Image.Image, p: float) -> Image.Image:
    """La scene suivante pousse la precedente hors de l'ecran, avec un trait de couleur a la jonction."""
    if p >= 1:
        return b
    decalage = int(round(expo_entree_sortie(p) * ctx.l))
    sortie = Image.new("RGB", (ctx.l, ctx.h))
    sortie.paste(a, (-decalage, 0))
    sortie.paste(b, (ctx.l - decalage, 0))
    if 0 < p < 1:
        epaisseur = max(4, ctx.px(18))
        x = ctx.l - decalage
        ImageDraw.Draw(sortie).rectangle((x - epaisseur, 0, x, ctx.h), fill=couleurs_transition(ctx)[0])
    return sortie


def transition_zoom(ctx: Contexte, a: Image.Image, b: Image.Image, p: float) -> Image.Image:
    """On plonge dans la scene (elle grossit et s'efface) et la suivante arrive en se posant."""
    if p >= 1:
        return b
    melange = lisse((p - 0.28) / 0.44)
    avant = zoomer(ctx, a, 1 + 0.55 * expo_entree_sortie(min(1.0, p * 1.15)))
    apres = zoomer(ctx, b, 1 + 0.3 * (1 - sortie_cubique(p)))
    return Image.blend(avant, apres, melange)


def transition_cercle(ctx: Contexte, a: Image.Image, b: Image.Image, p: float) -> Image.Image:
    """La scene suivante s'ouvre en cercle depuis le centre, bordee d'un anneau de couleur."""
    if p >= 1:
        return b
    rayon = entree_sortie(p) * math.hypot(ctx.l, ctx.h) / 2 * 1.04
    cx, cy = ctx.l / 2, ctx.h / 2
    masque = Image.new("L", (ctx.l, ctx.h), 0)
    ImageDraw.Draw(masque).ellipse((cx - rayon, cy - rayon, cx + rayon, cy + rayon), fill=255)
    sortie = a.copy()
    sortie.paste(b, (0, 0), masque)
    if 0 < p < 1 and rayon > 1:
        epaisseur = max(4, ctx.px(26))
        ImageDraw.Draw(sortie).ellipse((cx - rayon - epaisseur, cy - rayon - epaisseur, cx + rayon + epaisseur, cy + rayon + epaisseur),
                                       outline=couleurs_transition(ctx)[0], width=epaisseur)
    return sortie


def transition_volets(ctx: Contexte, a: Image.Image, b: Image.Image, p: float) -> Image.Image:
    """Des bandes aux couleurs du client balaient l'ecran en cascade : elles couvrent la scene, puis decouvrent la suivante."""
    if p >= 1:
        return b
    nombre, retard = 5, 0.07
    couleurs = couleurs_transition(ctx)
    sortie = a.copy()
    d = ImageDraw.Draw(sortie)
    for k in range(nombre):
        y0, y1 = int(ctx.h * k / nombre), int(ctx.h * (k + 1) / nombre) + 1
        q = borne((p - k * retard) / (1 - (nombre - 1) * retard))
        if q >= 0.5:
            sortie.paste(b.crop((0, y0, ctx.l, y1)), (0, y0))
        if 0 < q < 1:
            if q < 0.5:
                x0, x1 = 0, sortie_cubique(q * 2) * ctx.l
            else:
                x0, x1 = entree_sortie((q - 0.5) * 2) * ctx.l, ctx.l
            d.rectangle((x0, y0, x1, y1), fill=couleurs[k % len(couleurs)])
    return sortie


def transition_coupe(ctx: Contexte, a: Image.Image, b: Image.Image, p: float) -> Image.Image:
    """Coupe franche : la scene suivante est la d'un coup, c'est son animation d'entree qui porte le mouvement (le langage d'un vrai montage)."""
    return b


def transition_fondu(ctx: Contexte, a: Image.Image, b: Image.Image, p: float) -> Image.Image:
    """Fondu enchaine, la scene suivante se posant en douceur : pour un ton pose ou elegant."""
    if p >= 1:
        return b
    return Image.blend(a, zoomer(ctx, b, 1.06 - 0.06 * sortie_cubique(p)), lisse(p))


TRANSITIONS = {"balayage": transition_balayage, "glissement": transition_glissement, "zoom": transition_zoom, "cercle": transition_cercle,
               "volets": transition_volets, "fondu": transition_fondu, "coupe": transition_coupe}
MODES_TRANSITIONS = ("montage", "variees")
LIBELLES_TRANSITIONS = {"montage": "Montage pro : coupes franches, transition aux moments clés (recommandé)", "variees": "Variées : une transition différente selon chaque scène",
                        "coupe": "Coupes franches uniquement", "balayage": "Balayage oblique", "glissement": "Glissement",
                        "zoom": "Zoom traversant", "cercle": "Ouverture en cercle", "volets": "Volets de couleur", "fondu": "Fondu enchaîné (ton posé)"}
TRANSITIONS_CLES = ("marque", "chapitre", "cta", "fin_youtube")             # mode montage : la transition signature ouvre ces scenes, tout le reste est coupe franche
CYCLE_TRANSITIONS = ("balayage", "glissement", "volets", "zoom")
SONS_TRANSITIONS = {"balayage": "whoosh", "glissement": "whoosh", "volets": "whoosh", "zoom": "whoosh", "cercle": "whoosh", "fondu": "", "coupe": ""}
ECHANTILLONS_TRANSITION = {"zoom": 4, "fondu": 1, "coupe": 1}               # flou de mouvement : moins d'images moyennees pour les transitions deja douces (et plus lentes a dessiner)


def choisir_transitions(scenes: list, mode: str = "montage") -> None:
    """
    Transition d'entree de chaque scene (champ « transition », la premiere scene n'en a pas). Un choix fait scene par scene est garde.
    Mode « montage » (par defaut) : coupes franches, et le balayage aux couleurs du client seulement aux moments cles (marque, chapitre, appel a l'action,
    ecran de fin) ; une transition differente a chaque scene est ce qui trahit le plus vite une video generee. Mode « variees » :
    cercle avant l'appel a l'action, zoom sur un chiffre, glissement pour les photos, fondu pour un avis ou une citation, sinon une alternance qui ne
    repete jamais deux fois de suite la meme.
    """
    precedente = ""
    for i, scene in enumerate(scenes):
        if i == 0:
            scene.pop("transition", None)
            continue
        if scene.get("transition") not in TRANSITIONS:
            if mode in TRANSITIONS:
                scene["transition"] = mode
            elif mode == "montage":
                scene["transition"] = "balayage" if scene["type"] in TRANSITIONS_CLES else "coupe"
            else:
                par_type = {"cta": "cercle", "chiffre": "zoom", "photo": "glissement", "mosaique": "glissement", "realisation": "glissement",
                            "avant_apres": "glissement", "citation": "fondu", "avis": "fondu"}.get(scene["type"])
                if not par_type or par_type == precedente:
                    candidats = [n for n in CYCLE_TRANSITIONS if n != precedente]
                    par_type = candidats[i % len(candidats)]
                scene["transition"] = par_type
        precedente = scene["transition"]


def nettoyer_scenario(scenario: dict) -> list:
    """Scenes valides uniquement (type connu, textes courts) : jamais d'erreur sur un scenario ecrit par l'IA."""
    scenes = []
    for brut in (scenario or {}).get("scenes") or []:
        if not isinstance(brut, dict) or brut.get("type") not in TYPES_SCENES:
            continue
        scene = {"type": brut["type"], "duree": max(1.8, min(float(brut.get("duree") or {"fin_youtube": DUREE_FIN_YOUTUBE, "intro": 2.6}.get(brut["type"], 3.0)),
                                                         {"recherche": 10.0, "video": motion_extraits.DUREE_MAX_EXTRAIT, "fin_youtube": DUREE_FIN_YOUTUBE}.get(brut.get("type"), 6.0)))}
        for cle in ("texte", "sous_texte", "valeur", "suffixe", "libelle", "legende", "titre", "numero", "kicker", "auteur", "nom", "accroche", "bouton", "contact", "action", "accessoire", "forme", "voix", "emotion"):
            if brut.get(cle) is not None:
                valeur = str(brut[cle]).replace("—", "-").strip()[:180]
                scene[cle] = valeur if cle in ("texte", "titre", "sous_texte") else sans_balises(valeur)          # *surlignage* et _serif_ : seulement ou ils sont geres
        if brut.get("type") == "video":
            try:
                scene["video"] = max(1, min(int(brut.get("video") or 1), 12))
            except (TypeError, ValueError):
                scene["video"] = 1
        if brut.get("photo") not in (None, "", 0, "0"):
            try:
                scene["photo"] = max(1, min(int(brut["photo"]), 12))
            except (TypeError, ValueError):
                pass
        if isinstance(brut.get("photos"), list):
            scene["photos"] = [n for n in (int(x) if str(x).strip().isdigit() else 0 for x in brut["photos"]) if 1 <= n <= 12][:3]
        if isinstance(brut.get("puces"), list):
            scene["puces"] = [sans_balises(str(x).replace("\u2014", "-")).strip()[:28] for x in brut["puces"] if str(x).strip()][:3]
        if isinstance(brut.get("items"), list):
            scene["items"] = [sans_balises(str(x).replace("—", "-")).strip()[:80] for x in brut["items"] if str(x).strip()][:5]
        if brut.get("transition") in TRANSITIONS:
            scene["transition"] = brut["transition"]
        if brut.get("anim_texte") in ANIMS_TEXTE:
            scene["anim_texte"] = brut["anim_texte"]
        if scene["type"] == "mots":                    # typographie cinetique : 1,1 s par phrase si la duree n'est pas donnee, 10 s au plus
            scene["items"] = scene.get("items") or ([scene["texte"]] if scene.get("texte") else [])
            scene["duree"] = round(max(1.8, min(float(brut.get("duree") or 1.1 * max(2, len(scene["items"]))), 10.0)), 2)
        if scene["type"] == "graphique":
            scene["duree"] = round(max(2.4, min(float(brut.get("duree") or 4.5), 8.0)), 2)
        if scene["type"] == "chapitre" and re.fullmatch(r"\d{1,2}", str(brut.get("numero") or "")):
            scene["numero"] = f"{int(brut['numero']):02d}"
        for cle in ("bandeau_titre", "bandeau_sous_titre"):                   # bandeau de presentation (nom, metier), sur n'importe quelle scene
            if str(brut.get(cle) or "").strip():
                scene[cle] = sans_balises(str(brut[cle]).replace("—", "-")).strip()[:60]
        if re.fullmatch(r"[0-9a-f]{16}", str(brut.get("voix_perso") or "")):
            scene["voix_perso"] = brut["voix_perso"]
        if illustrations.valide(str(brut.get("illustration") or "")) and scene["type"] in TYPES_ILLUSTRES and (scenario or {}).get("illustrations") != "aucune":
            scene["illustration"] = brut["illustration"]
        scenes.append(scene)
    scenes = scenes[:MAX_SCENES]
    perso_commun = next((int(b["perso"]) for b in (scenario or {}).get("scenes", []) if isinstance(b, dict) and b.get("type") == "personnage" and str(b.get("perso", "")).strip() in ("1", "2", "3", "4")), 1)
    rang_perso = 0
    for scene in scenes:
        if scene["type"] == "personnage":
            scene["action"] = scene.get("action", "").lower() if scene.get("action", "").lower() in personnage.ACTIONS else "explique"
            scene["accessoire"] = scene.get("accessoire", "").lower() if scene.get("accessoire", "").lower() in personnage.ACCESSOIRES else "aucun"
            scene["perso"], scene["cote"] = perso_commun, 1 if rang_perso % 2 == 0 else -1          # meme personnage dans toute la video, qui change de cote a chaque scene
            scene["forme"] = scene.get("forme", "").lower() if scene.get("forme", "").lower() in personnage.FORMES else "detaille"
            scene["emotion"] = scene.get("emotion", "").lower() if scene.get("emotion", "").lower() in personnage_bd.EMOTIONS else ""          # emotion du visage « Moi en BD » ("" : automatique)
            scene["puces"] = scene.get("puces", [])
            rang_perso += 1
        else:
            for cle in ("action", "accessoire", "forme", "puces", "emotion"):
                if cle == "accessoire" and scene["type"] in ("hook", "cta") and scene.get("accessoire", "").lower() in personnage.ACCESSOIRES:        # l'accroche peut avoir un objet decoratif
                    scene["accessoire"] = scene["accessoire"].lower()
                    continue
                scene.pop(cle, None)
        if scene["type"] == "recherche":
            scene["texte"] = sans_balises(scene.get("texte", ""))[:40]
    etapes = [sc for sc in scenes if sc["type"] == "etape"]
    if (scenario or {}).get("apercu"):     # apercu anime d'une seule scene : elle reste telle quelle (etape seule, numero de chapitre)
        etapes = []
    if len(etapes) == 1:                  # une etape « 01 » sans « 02 » n'a pas de sens : elle devient une scene d'accroche
        unique = etapes[0]
        unique.update(type="hook", texte=unique.get("titre") or unique.get("texte", ""), sous_texte=unique.get("texte", "") if unique.get("titre") else "")
        for cle in ("titre", "numero", "kicker"):
            unique.pop(cle, None)
    else:
        for rang, etape in enumerate(etapes, 1):
            etape["numero"] = f"{rang:02d}"
    for rang, chapitre in enumerate((sc for sc in scenes if sc["type"] == "chapitre"), 1):
        if not ((scenario or {}).get("apercu") and chapitre.get("numero")):
            chapitre["numero"] = f"{rang:02d}"
    mode = (scenario or {}).get("transition")
    if (scenario or {}).get("direction") == "keynote" and mode not in TRANSITIONS and mode != "variees":
        mode = "coupe"
    choisir_transitions(scenes, mode if mode in TRANSITIONS or mode in MODES_TRANSITIONS else "montage")
    return scenes


def minutage(scenes: list) -> list:
    """[(debut, fin)] de chaque scene sur la chronologie de la video ; deux scenes se chevauchent pendant la transition."""
    positions, debut = [], 0.0
    for scene in scenes:
        positions.append((debut, debut + scene["duree"]))
        debut += scene["duree"] - DUREE_TRANSITION
    return positions


def caler_sur_tempo(scenes: list, bpm: float) -> list:
    """Allonge ou raccourcit chaque scene pour que son debut tombe sur un temps de la musique (par pas de deux temps)."""
    try:
        pas = 2 * 60.0 / float(bpm)
    except (TypeError, ValueError, ZeroDivisionError):
        return scenes
    if not 50 <= float(bpm) <= 200:
        return scenes
    for scene in scenes:
        scene["duree"] = round(max(1, round((scene["duree"] - DUREE_TRANSITION) / pas)) * pas + DUREE_TRANSITION, 3)
    return scenes


LECTURE_BASE = 1.3          # secondes : entree animee du texte, puis un instant de pause avant la scene suivante
LECTURE_PAR_MOT = 0.25      # secondes par mot a lire (environ 4 mots par seconde : une lecture sans effort sur un telephone)
CHAMPS_A_LIRE = ("texte", "sous_texte", "titre", "libelle", "legende", "accroche", "kicker", "bouton")
DUREE_MAX_SCENE = 6.0


def temps_de_lecture(scene: dict) -> float:
    """Duree minimale d'une scene pour que son texte soit lu sans courir : un temps fixe plus un temps par mot affiche."""
    mots = sum(len(sans_balises(str(scene.get(cle) or "")).split()) for cle in CHAMPS_A_LIRE)
    mots += sum(len(str(element).split()) for element in scene.get("items") or [])
    return LECTURE_BASE + LECTURE_PAR_MOT * mots


def laisser_le_temps_de_lire(scenes: list) -> list:
    """Allonge (jamais ne raccourcit) les scenes dont le texte ne tiendrait pas dans leur duree, dans la limite d'une scene. La recherche Google a son propre rythme."""
    for scene in scenes:
        if scene["type"] != "recherche":
            scene["duree"] = round(min(max(scene["duree"], temps_de_lecture(scene)), DUREE_MAX_SCENE), 1)
    return scenes


def duree_totale(scenes: list) -> float:
    return minutage(scenes)[-1][1] if scenes else 0.0


def evenements_sons(scenes: list) -> list:
    """[(instant, nom du son)] : impact a l'accroche, whoosh a chaque transition, pop sur les elements, ding sur les etoiles."""
    positions = minutage(scenes)
    evenements = []
    for i, (scene, (debut, _)) in enumerate(zip(scenes, positions)):
        son = "impact" if i == 0 else SONS_TRANSITIONS.get(scene.get("transition") or "balayage", "whoosh")
        if son:
            evenements.append((max(0.0, debut + (0.05 if i == 0 else DUREE_TRANSITION * 0.4)), son))
        if scene["type"] == "liste":
            evenements += [(debut + 0.7 + 0.45 * k + 0.1, "pop") for k in range(len(scene.get("items", [])))]
        if scene["type"] in ("chiffre", "etape", "cta", "marque"):
            evenements.append((debut + 0.85, "pop"))
        if scene["type"] == "chapitre":
            evenements.append((debut + 0.15, "impact"))
        if scene["type"] == "intro":
            evenements += [(debut + 0.1, "whoosh"), (debut + 0.35, "impact")]
        if scene["type"] == "fin_youtube":
            evenements.append((debut + 0.6, "pop"))
        if scene.get("bandeau_titre"):
            evenements.append((debut + 0.55, "whoosh"))
        if scene["type"] == "citation":
            evenements.append((debut + 1.05, "ding"))
        if scene["type"] == "mots":                    # un petit claquement a chaque phrase qui coupe la precedente
            phrases = len([p for p in scene.get("items") or [] if str(p).strip()]) or 1
            evenements += [(debut + k * scene["duree"] / phrases, "clic") for k in range(1, phrases)]
        if scene["type"] == "graphique":
            evenements += [(debut + 0.45 + 0.16 * k, "pop") for k in range(len(_barres(scene)))]
        if scene["type"] == "fenetre":
            evenements.append((debut + max(0.5, scene["duree"] - 0.6), "whoosh"))
        if scene["type"] == "recherche":
            tt = _temps_recherche(scene)
            evenements += [(debut + 0.35, "pop"), (debut + tt["carte"], "pop")] + [(debut + c, "pop") for c in tt["cartes"]] + [(debut + tt["badge"], "ding")]
            evenements += [(debut + 0.5 + 0.25 * k, "clic") for k in range(int(tt["frappe"] / 0.25))] + [(debut + tt["clic"], "clic")]
        if scene["type"] == "personnage":
            evenements += [(debut + 0.5, "pop"), (debut + 1.05, "pop")]
            evenements += [(debut + 1.3 + 0.28 * k, "pop") for k in range(len(scene.get("puces", [])))]
            if scene.get("action") == "celebre":
                evenements.append((debut + 0.8, "ding"))
        if scene["type"] == "mosaique":
            evenements += [(debut + 0.35 + 0.28 * k + 0.1, "pop") for k in range(len(scene.get("photos", [])))]
        if scene["type"] == "avis":
            evenements += [(debut + 0.55 + 0.17 * k + 0.1, "pop") for k in range(max(0, round(_note_en_nombre(scene.get("valeur")))))] + [(debut + 1.6, "pop"), (debut + 2.0, "ding")]
        if scene["type"] == "carte":
            evenements += [(debut + 0.95, "impact"), (debut + 1.75, "ding")]
        if scene["type"] == "fiche":
            evenements += [(debut + 1.1 + 0.6 * k, "pop") for k in range(len([i for i in (scene.get("items") or []) if i][:5]) or 3)] + [(debut + 1.2 + 0.6 * (len([i for i in (scene.get("items") or []) if i][:5]) or 3), "ding")]
        if scene["type"] == "avant_apres":
            evenements += [(debut + 0.35, "pop"), (debut + 1.05, "whoosh"), (debut + 2.4, "ding")]
        if scene["type"] == "realisation":
            evenements += [(debut + 0.5 + 0.25 * k + 0.1, "pop") for k in range(min(3, len(scene.get("photos", []))))]
    brut = sorted(evenements)
    gardes, dernier = [], -1.0
    for t, nom in brut:
        if t - dernier >= 0.2:
            gardes.append((round(t, 2), nom))
            dernier = t
    return gardes


VOLUMES = {"whoosh": 0.35, "pop": 0.45, "impact": 0.55, "ding": 0.35, "clic": 0.45}         # des bruitages discrets : on les sent plus qu'on ne les entend
DELAI_VOIX = 0.55                       # la voix off commence un peu apres le debut de sa scene (le temps de la transition)
DUREE_MAX_SCENE_VOIX = 30.0             # une scene s'allonge pour laisser finir la phrase, jusqu'a cette duree (explications YouTube)


ECHANTILLONS_FLOU = 10      # positions du balayage dessinees puis moyennees pour une image du film
OBTURATEUR = 0.40           # part de la duree d'une image pendant laquelle « l'obturateur reste ouvert » (le flou, comme au cinema)


def transition_floue(ctx: Contexte, a: Image.Image, b: Image.Image, p: float, nom: str = "balayage") -> Image.Image:
    """
    Le balayage avec flou de mouvement : il parcourt l'ecran en une quinzaine d'images et file a plusieurs centaines de pixels par image au depart,
    ce qui, dessine net, saccade. On le dessine a plusieurs positions toutes proches puis on les moyenne, comme une camera. Seul le balayage est
    redessine (les deux scenes restent celles de l'instant t) : le flou ne ralentit presque pas le rendu.
    """
    fonction = TRANSITIONS.get(nom, transition_balayage)
    echantillons = ECHANTILLONS_TRANSITION.get(nom, ECHANTILLONS_FLOU)
    if echantillons <= 1:
        return fonction(ctx, a, b, p)
    ecart = OBTURATEUR / FPS / DUREE_TRANSITION
    cumul = None
    for k in range(echantillons):
        image = fonction(ctx, a, b, borne(p + (k / (echantillons - 1) - 0.5) * ecart))
        cumul = image if cumul is None else Image.blend(cumul, image, 1.0 / (k + 1))
    return cumul


TYPES_ILLUSTRES = ("hook", "chiffre", "liste", "etape", "citation", "cta")


def illustration_affichee(ctx: Contexte, scene: dict) -> bool:
    """La scene montre-t-elle une illustration ? (theme du catalogue, type de scene prevu, et pas deja un objet illustre « accessoire »)."""
    return (scene["type"] in TYPES_ILLUSTRES and illustrations.valide(scene.get("illustration", "")) and ctx.illustrations in ("icones", "emoji")
            and scene.get("accessoire", "aucun") in ("", "aucun"))


def place_illustration(ctx: Contexte) -> tuple:
    """(centre x, centre y, taille de l'icone, diametre de la pastille) : sous le texte, au-dessus des sous-titres s'il y en a."""
    taille = int(min(ctx.l, ctx.h) * (0.30 if ctx.format == "vertical" else 0.20))
    diametre = int(taille * 1.34)
    cy = ctx.h * 0.85 - diametre / 2 - (ctx.px(150) if ctx.sous_titres else 0)
    return ctx.l / 2, cy, taille, diametre


@functools.lru_cache(maxsize=64)
def _icone_finie(nom: str, taille: int, couleur: tuple) -> Image.Image:
    return illustrations.dessiner_icone(nom, taille, couleur, 1.0)


def dessiner_illustration(ctx: Contexte, image: Image.Image, scene: dict, t: float) -> None:
    """
    Illustration animee de la scene : l'icone se dessine trait par trait dans la couleur d'accent, directement sur le fond (pas de pastille ronde,
    pas de flottement en boucle), ou l'emoji anime de Google surgit et joue. Les couleurs suivent le fond REEL de la scene a cet endroit.
    """
    cx, cy, taille, diametre = place_illustration(ctx)
    apparition = borne((t - 0.35) / 0.55)
    if apparition <= 0:
        return
    flottement = 0.0
    fond_local = image.getpixel((int(cx), int(min(ctx.h - 1, cy + diametre * 0.42))))[:3]
    code = illustrations.emoji_de(scene["illustration"]) if ctx.illustrations == "emoji" else ""
    emoji = illustrations.image_emoji(code, int(taille * 1.15), max(0.0, t - 0.5)) if code else None
    echelle = max(0.05, sortie_rebond(apparition))
    if emoji is not None:
        ombre_l = int(taille * 0.8 * echelle)
        ombre = _aa(ombre_l, max(2, ombre_l // 5), lambda d, f: d.ellipse((0, 0, ombre_l * f - 1, max(2, ombre_l // 5) * f - 1), fill=(0, 0, 0, 60)))
        coller(image, ombre, cx - ombre_l / 2, cy + taille * 0.58 - flottement * 0.5, apparition)
        cote = max(2, int(emoji.size[0] * echelle))
        coller(image, emoji.resize((cote, cote), Image.BILINEAR) if cote != emoji.size[0] else emoji, cx - cote / 2, cy - cote / 2, borne(apparition * 3))
        return
    encre = ctx.t["accent_texte"] if contraste(ctx.t["accent_texte"], fond_local) >= 3 else encre_sur(fond_local)
    trace = entree_sortie(borne((t - 0.45) / 1.1))
    if trace <= 0:
        return
    nom = illustrations.icone_de(scene["illustration"])
    icone = _icone_finie(nom, taille, encre) if trace >= 1 else illustrations.dessiner_icone(nom, taille, encre, trace)
    coller(image, icone, cx - taille / 2, cy - taille / 2)


def _keynote():
    from . import motion_keynote          # import tardif : motion_keynote se sert des outils de ce module
    return motion_keynote


def scene_a(ctx: Contexte, scenes: list, positions: list, i: int, t: float) -> Image.Image:
    """
    Scene i a l'instant t de la video, filmee par une camera vivante : elle arrive un peu rapprochee et se pose (0,7 s), puis avance tres doucement
    jusqu'a la fin de la scene.
    """
    debut, fin = positions[i]
    ctx.indice_scene = i
    ctx.anim = scenes[i].get("anim_texte") if scenes[i].get("anim_texte") in ANIMS_TEXTE else ctx.anim_defaut
    if ctx.direction == "keynote":
        image = _keynote().scene(ctx, scenes[i], t - debut, i == len(scenes) - 1)
        if image is not None:
            if scenes[i].get("bandeau_titre"):
                dessiner_bandeau(ctx, image, scenes[i], t - debut)
            return image
    illustree = illustration_affichee(ctx, scenes[i])
    if illustree:                                   # le texte se range au-dessus, l'illustration prend le bas de l'ecran
        cx, cy, taille, diametre = place_illustration(ctx)
        ctx.zone_bas = (cy - diametre / 2 - ctx.px(30)) / ctx.h
    try:
        image = SCENES[scenes[i]["type"]](ctx, scenes[i], t - debut)
    finally:
        ctx.zone_bas = None
    if illustree:
        dessiner_illustration(ctx, image, scenes[i], t - debut)
    if scenes[i].get("bandeau_titre"):
        dessiner_bandeau(ctx, image, scenes[i], t - debut)
    local = t - debut
    zoom = 1.0 + 0.04 * (1 - sortie_cubique(borne(local / 0.7))) + 0.035 * entree_sortie(borne(local / (fin - debut)))
    if zoom > 1.0005:
        # Zoom exact (a la fraction de pixel) autour du centre : un agrandissement a taille entiere suivi d'un recadrage fait « sauter » le texte
        # d'un pixel d'une image a l'autre, ce qui se voit comme un tremblement sur un zoom lent.
        demi_l, demi_h = ctx.l / (2 * zoom), ctx.h / (2 * zoom)
        image = image.resize((ctx.l, ctx.h), Image.BICUBIC, box=(ctx.l / 2 - demi_l, ctx.h / 2 - demi_h, ctx.l / 2 + demi_l, ctx.h / 2 + demi_h))
    return image


def image_a(ctx: Contexte, scenes: list, positions: list, t: float, flou: bool = False) -> Image.Image:
    """Image de la video a l'instant t. flou : flou de mouvement sur le balayage entre deux scenes (rendu de la video, pas des apercus)."""
    n = len(scenes)
    courante = max(i for i, (debut, _) in enumerate(positions) if debut <= t + 1e-9) if t >= 0 else 0
    debut, fin = positions[courante]
    image = scene_a(ctx, scenes, positions, courante, t)
    if courante > 0:
        precedent_debut, precedent_fin = positions[courante - 1]
        if t < precedent_fin:
            avant = scene_a(ctx, scenes, positions, courante - 1, t)
            p = (t - debut) / DUREE_TRANSITION
            nom = scenes[courante].get("transition") or "balayage"
            image = transition_floue(ctx, avant, image, p, nom) if flou else TRANSITIONS.get(nom, transition_balayage)(ctx, avant, image, p)
    sur_accent = (scenes[courante]["type"] == "chiffre" and (t - debut) > DUREE_TRANSITION) or (scenes[courante]["type"] == "mots" and _phrase_mots(scenes[courante], t - debut)[3])
    keynote = ctx.direction == "keynote" and _keynote().gere(scenes[courante]["type"])       # plans pleins, sans marque en haut ni grain
    if not keynote:
        habillage(ctx, image, t / max(0.1, positions[-1][1]), courante + 1, n, sur_accent)
    if ctx.sous_titres:
        dessiner_sous_titres(ctx, image, t)
    return image if keynote else grain(ctx, image, t, scenes[courante]["type"])


_GRAINS = {}                    # (largeur, hauteur) -> quelques trames de grain, partagees par tous les rendus


TYPES_SANS_GRAIN = ("photo", "mosaique", "avant_apres", "realisation", "video", "fenetre")        # scenes montrant une photo ou un extrait : le grain y fait des points noirs (retour de Jonathan, 02/12/2026)


def grain(ctx: Contexte, image: Image.Image, t: float, type_scene: str = "") -> Image.Image:
    """
    Grain de film presque invisible, qui change toutes les deux images : il casse l'aspect lisse « image de synthese » des aplats et des degrades. Rien sur le
    style Google, qui imite une interface (des pixels propres), ni sur les photos et les extraits video, qui gardent leur image intacte.
    """
    if ctx.google or type_scene in TYPES_SANS_GRAIN:
        return image
    cle = (ctx.l, ctx.h)
    if cle not in _GRAINS:
        _GRAINS[cle] = [Image.effect_noise((ctx.l // 2, ctx.h // 2), 6).resize((ctx.l, ctx.h), Image.NEAREST).convert("RGB") for _ in range(6)]
    return ImageChops.soft_light(image.convert("RGB"), _GRAINS[cle][int(round(t * FPS / 2)) % 6])


def preparer_rendu(scenario: dict, charte: dict, format_video: str, marque: str = "", ville: str = "", images: list = None, logo: Image.Image = None, bpm: float = None,
                   style: str = "", voix: list = None, tete_bd: dict = None, polices: tuple = None, sous_titres: bool = False, videos: list = None) -> tuple:
    """(scenes nettoyees, contexte de rendu, positions, voix) : tout ce qu'il faut pour dessiner la video, ou une seule scene (apercu, couverture)."""
    if format_video not in FORMATS:
        raise ErreurMotion("Format inconnu.")
    scenes = nettoyer_scenario(scenario)
    if not scenes:
        raise ErreurMotion("Le scenario ne contient aucune scene valide.")
    if bpm:
        scenes = caler_sur_tempo(scenes, bpm)
    videos = list(videos or [])
    for scene in scenes:                                                # une scene video dure exactement le morceau choisi
        if scene["type"] == "video" and 1 <= scene.get("video", 0) <= len(videos) and videos[scene["video"] - 1]:
            morceau = videos[scene["video"] - 1]
            scene["duree"] = round(max(1.8, min(motion_extraits.DUREE_MAX_EXTRAIT, motion_extraits.duree_a_l_ecran(morceau))), 3)
    voix = list(voix or [])
    for i, scene in enumerate(scenes):
        if i < len(voix) and voix[i]:
            scene["duree"] = round(min(max(scene["duree"], DELAI_VOIX + voix[i][1] + 0.55), DUREE_MAX_SCENE_VOIX), 3)
            if scene["type"] == "personnage":                           # le personnage parle : sa bouche suit le son de la voix, de son debut a sa fin
                try:
                    niveaux = synthese_vocale.enveloppe(voix[i][0], FPS)
                except Exception:
                    niveaux = []
                scene["parole"] = {"debut": DELAI_VOIX, "fin": DELAI_VOIX + voix[i][1], "enveloppe": niveaux}
    tete = personnage_bd.preparer_pour_rendu(tete_bd) if tete_bd else None
    ctx = Contexte(format_video, charte, marque, ville, images, logo, style if style in STYLES else "", tete, polices)
    ctx.configurer(scenario.get("direction", ""), scenario.get("rythme", ""), scenario.get("anim_texte", ""))
    focales = scenario.get("focales")
    if isinstance(focales, dict):                        # {numero de photo: [x, y]} : le sujet de chaque photo (voir claude_generation.generer_scenario_motion)
        for numero, point in focales.items():
            try:
                ctx.focales[int(numero)] = (max(0.0, min(1.0, float(point[0]))), max(0.0, min(1.0, float(point[1]))))
            except (TypeError, ValueError, IndexError, KeyError):
                continue
    ctx.illustrations = scenario.get("illustrations") if scenario.get("illustrations") in ("icones", "emoji", "aucune") else "icones"
    ctx.videos = videos
    if ctx.illustrations == "emoji":                    # emoji telecharges une fois avant le dessin (repli sur l'icone si l'un manque)
        for scene in scenes:
            if scene.get("illustration") and illustrations.emoji_de(scene["illustration"]):
                illustrations.telecharger_emoji(illustrations.emoji_de(scene["illustration"]))
    positions = minutage(scenes)
    if sous_titres:                                                     # sous-titres : seulement la narration ecrite a part (champ « voix »), jamais un texte deja affiche ni la bulle du personnage
        for i, (scene, v) in enumerate(zip(scenes, voix)):
            if v and scene.get("voix") and scene["type"] != "personnage":
                debut_voix = positions[i][0] + DELAI_VOIX
                ctx.sous_titres += groupes_sous_titres(ctx, synthese_vocale.texte_a_dire(scene), debut_voix, debut_voix + v[1])
    return scenes, ctx, positions, voix


def rendre(scenario: dict, charte: dict, format_video: str, sortie: str, marque: str = "", ville: str = "", progression=None, musique: str = None,
           images: list = None, logo: Image.Image = None, bpm: float = None, style: str = "", voix: list = None, tete_bd: dict = None, polices: tuple = None,
           sous_titres: bool = False, couverture: tuple = None, videos: list = None, infos: dict = None, mixage: dict = None) -> float:
    """
    Rend la video MP4 (image par image vers ffmpeg, bruitages inclus). Renvoie sa duree en secondes. voix : une entree par scene (apres nettoyage),
    (fichier MP3, duree) ou None, voir synthese_vocale.preparer ; une scene s'allonge au besoin pour que la phrase soit dite en entier, et la musique baisse pendant qu'elle parle.
    polices : (police des titres, police du texte) de la charte du client. couverture : (fichier JPEG, numero de la scene) pour l'image de couverture.
    mixage : {"musique": %, "bruitages": %} (100 = niveau normal, 0 = coupe ; voir volumes_mixage).
    """
    scenes, ctx, positions, voix = preparer_rendu(scenario, charte, format_video, marque, ville, images, logo, bpm, style, voix, tete_bd, polices, sous_titres, videos)
    if infos is not None:                                                # chapitres horodates (description YouTube), connus une fois la voix minutee
        infos["chapitres"] = chapitres(scenes, positions)
    try:
        return _rendre(scenes, ctx, positions, voix, sortie, progression, musique, couverture, mixage)
    finally:
        ctx.nettoyer()


VOLUME_MUSIQUE = 0.50                   # niveau de la musique a 100 % (sous les bruitages et la voix)
MIXAGE_MAX = 200                        # pourcentage maximal accepte pour la musique et les bruitages


def volumes_mixage(mixage: dict = None) -> tuple:
    """(facteur musique, facteur bruitages) a partir de pourcentages (100 = normal, 0 = coupe, 200 au plus) ; valeurs illisibles : 100."""
    facteurs = []
    for cle in ("musique", "bruitages"):
        try:
            pourcentage = float((mixage or {}).get(cle, 100))
        except (TypeError, ValueError):
            pourcentage = 100.0
        facteurs.append(max(0.0, min(pourcentage, MIXAGE_MAX)) / 100)
    return tuple(facteurs)


def _rendre(scenes: list, ctx: Contexte, positions: list, voix: list, sortie: str, progression, musique: str, couverture: tuple, mixage: dict = None) -> float:
    duree = positions[-1][1]
    total_images = int(duree * FPS)
    facteur_musique, facteur_bruitages = volumes_mixage(mixage)
    if facteur_musique <= 0:
        musique = None
    evenements = (_keynote().evenements(scenes, positions) if ctx.direction == "keynote" else evenements_sons(scenes)) if facteur_bruitages > 0 else []
    commande = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{ctx.l}x{ctx.h}", "-r", str(FPS), "-i", "-"]
    fichiers = sorted({sons.chemin_son(nom) for _, nom in evenements})
    for fichier in fichiers:
        commande += ["-i", fichier]
    indice_musique = 1 + len(fichiers)
    if musique:
        commande += ["-stream_loop", "-1", "-i", musique]
    entrees_voix = [(i, voix[i]) for i in range(min(len(voix), len(scenes))) if voix[i]]
    indice_voix = indice_musique + (1 if musique else 0)
    for _, (chemin_voix, _duree_voix) in entrees_voix:
        commande += ["-i", chemin_voix]
    sons_extraits = [(i, ctx.videos[s["video"] - 1]) for i, s in enumerate(scenes) if s["type"] == "video" and 1 <= s.get("video", 0) <= len(ctx.videos)
                     and ctx.videos[s["video"] - 1] and ctx.videos[s["video"] - 1].get("son")]
    indice_extraits = indice_voix + len(entrees_voix)
    for i, morceau in sons_extraits:
        commande += ["-ss", f"{morceau['debut']:.3f}", "-t", f"{scenes[i]['duree']:.3f}", "-i", morceau["chemin"]]
    parties, etiquettes = [], []
    attenuation = 0.6 if (entrees_voix or sons_extraits) else 1.0     # bruitages plus discrets sous la voix ou le son d'un extrait
    for k, (t, nom) in enumerate(evenements):
        indice = 1 + fichiers.index(sons.chemin_son(nom))
        ms = int(max(0.0, t) * 1000)
        parties.append(f"[{indice}:a]aformat=channel_layouts=stereo,volume={VOLUMES[nom] * attenuation * facteur_bruitages:.3f},adelay={ms}|{ms}[s{k}]")
        etiquettes.append(f"[s{k}]")
    paroles = bool(entrees_voix or sons_extraits)                      # voix off et son des extraits : la musique baisse pendant qu'on les entend
    if paroles:
        etiquettes_voix = []
        for k, (i, _voix_scene) in enumerate(entrees_voix):
            ms = int((positions[i][0] + DELAI_VOIX) * 1000)
            parties.append(f"[{indice_voix + k}:a]aformat=channel_layouts=stereo,volume=1.0,adelay={ms}|{ms}[v{k}]")
            etiquettes_voix.append(f"[v{k}]")
        for k, (i, morceau) in enumerate(sons_extraits):
            ms, longueur = int(positions[i][0] * 1000), scenes[i]["duree"]
            parties.append(f"[{indice_extraits + k}:a]aformat=channel_layouts=stereo,volume=1.0,afade=t=in:st=0:d=0.12,"
                           f"afade=t=out:st={max(0.0, longueur - 0.4):.2f}:d=0.4,adelay={ms}|{ms}[x{k}]")
            etiquettes_voix.append(f"[x{k}]")
        parties.append("".join(etiquettes_voix) + f"amix=inputs={len(etiquettes_voix)}:duration=longest:dropout_transition=0:normalize=0[voix]")
    if musique:
        chaine_musique = (f"[{indice_musique}:a]aformat=channel_layouts=stereo,volume={VOLUME_MUSIQUE * facteur_musique:.3f},afade=t=in:st=0:d=0.8,"
                          f"afade=t=out:st={max(0.0, duree - 1.8):.2f}:d=1.8")
        if paroles:                                                     # la musique baisse pendant que la voix parle
            parties.append("[voix]asplit=2[voix_a][voix_b]")
            parties.append(chaine_musique + "[mus0]")
            parties.append("[mus0][voix_a]sidechaincompress=threshold=0.015:ratio=12:attack=40:release=500[mus]")
        else:
            parties.append(chaine_musique + "[mus]")
        etiquettes.append("[mus]")
    if paroles:
        etiquettes.append("[voix_b]" if musique else "[voix]")
    if not etiquettes:                                                  # ni bruitage, ni musique, ni voix : une piste son silencieuse
        parties.append(f"anullsrc=r=44100:cl=stereo,atrim=0:{duree:.2f}[silence]")
        etiquettes.append("[silence]")
    limiteur = ",alimiter=limit=0.95" if (paroles or facteur_musique > 1 or facteur_bruitages > 1) else ""
    parties.append("".join(etiquettes) + f"amix=inputs={len(etiquettes)}:duration=longest:dropout_transition=0:normalize=0,atrim=0:{duree:.2f},apad=whole_dur={duree:.2f}{limiteur}[a]")
    # Les images sont en RVB : sans matrice indiquee, ffmpeg convertit en BT.601 alors que les navigateurs et telephones lisent une video HD en
    # BT.709, d'ou des couleurs de marque legerement decalees. On convertit en BT.709 et on l'ecrit dans le fichier.
    parties.append("[0:v]scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[v]")
    commande += ["-filter_complex", ";".join(parties), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                 "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
                 "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709:range=tv",
                 "-c:a", "aac", "-b:a", "160k", "-t", f"{duree:.2f}", "-movflags", "+faststart", sortie]
    processus = subprocess.Popen(commande, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    erreurs = []
    lecteur = threading.Thread(target=lambda: erreurs.append(processus.stderr.read()), daemon=True)
    lecteur.start()
    try:
        for i in range(total_images):
            processus.stdin.write(image_a(ctx, scenes, positions, i / FPS, flou=True).tobytes())
            if progression:
                progression((i + 1) / total_images)
        processus.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    processus.wait()
    lecteur.join(timeout=5)
    if processus.returncode != 0 or not os.path.exists(sortie):
        message = (erreurs[0].decode("utf-8", "replace") if erreurs else "")[-300:]
        raise ErreurMotion(message or "ffmpeg a echoue.")
    if couverture:                                                      # image de couverture : jamais bloquante pour la video
        try:
            image_couverture(ctx, scenes, positions, couverture[1]).convert("RGB").save(couverture[0], format="JPEG", quality=90)
        except Exception:
            pass
    return duree


# --------------------------------------------------------------------------- rendus en tache de fond

ETATS = {}
_VERROU = threading.Lock()
_VERROU_RENDU = threading.Lock()         # un seul dessin a la fois (video ou apercu) : le style et les polices sont des reglages globaux du module
DUREE_CONSERVATION = 3 * 3600


def _purger() -> None:
    maintenant = time.time()
    for identifiant in [i for i, e in ETATS.items() if e["etat"] != "en_cours" and maintenant - e["cree"] > DUREE_CONSERVATION]:
        etat = ETATS.pop(identifiant)
        if etat.get("chemin") and os.path.exists(etat["chemin"]):
            try:
                os.remove(etat["chemin"])
            except OSError:
                pass


TELEVERSEES = {}            # images importees depuis la page : identifiant -> (octets, instant)
MAX_TELEVERSEES = 30


def enregistrer_import(octets: bytes) -> str:
    """Garde en memoire une image importee (verifiee lisible) jusqu'au rendu ; renvoie son identifiant."""
    if len(octets) > TAILLE_MAX_IMAGE:
        raise ErreurMotion("Image trop lourde (8 Mo au plus).")
    ouvrir_image(octets)
    maintenant = time.time()
    for ancien in [i for i, (_, t) in TELEVERSEES.items() if maintenant - t > DUREE_CONSERVATION]:
        TELEVERSEES.pop(ancien, None)
    if len(TELEVERSEES) >= MAX_TELEVERSEES:
        raise ErreurMotion("Trop d'images importees : generez une video pour liberer de la place.")
    identifiant = uuid.uuid4().hex[:12]
    TELEVERSEES[identifiant] = (octets, maintenant)
    return identifiant


def telecharger_musique(url: str, dossier: str) -> str:
    """Piste de la bibliotheque musicale (adresse enregistree par la plateforme) copiee dans le dossier du rendu."""
    extension = (url or "").rsplit(".", 1)[-1].lower()[:4]
    chemin = os.path.join(dossier, f"musique.{extension if extension.isalnum() else 'mp3'}")
    reponse = requests.get(url, timeout=60)
    reponse.raise_for_status()
    with open(chemin, "wb") as fichier:
        fichier.write(reponse.content)
    return chemin


_CACHE_PHOTOS = {}                      # photos de la fiche deja telechargees pour les apercus : adresse -> (image, instant)


def charger_medias(sources_images: list = None, source_logo: tuple = None, avec_cache: bool = False) -> tuple:
    """(images, logo) d'une video : photos de la fiche Google ou importees, logo du client. Photo illisible : ErreurMotion ; logo introuvable : None (jamais bloquant)."""
    maintenant = time.time()
    for ancienne in [u for u, (_, t) in _CACHE_PHOTOS.items() if maintenant - t > 600]:
        _CACHE_PHOTOS.pop(ancienne, None)
    images = []
    for numero, (genre, reference) in enumerate(sources_images or [], 1):
        try:
            if genre == "google":
                if avec_cache and reference in _CACHE_PHOTOS:
                    images.append(_CACHE_PHOTOS[reference][0])
                    continue
                image = telecharger_image(reference)
                if avec_cache and len(_CACHE_PHOTOS) < 24:
                    _CACHE_PHOTOS[reference] = (image, maintenant)
                images.append(image)
            else:
                images.append(ouvrir_image(TELEVERSEES[reference][0]))
        except (ErreurMotion, KeyError) as erreur:
            raise ErreurMotion(f"Photo {numero} indisponible : {erreur}") from erreur
    logo = None
    if source_logo:
        try:
            genre, reference = source_logo
            logo = telecharger_image(reference, True, True) if genre == "url" else ouvrir_image(TELEVERSEES[reference][0], True)
        except (ErreurMotion, KeyError):
            logo = None
    return images, logo


def apercu_scene(scenario: dict, charte: dict, format_video: str, index: int, marque: str = "", ville: str = "", sources_images: list = None, source_logo: tuple = None,
                 style: str = "", tete_bd: dict = None, polices: tuple = None, videos: list = None) -> dict:
    """
    Trois images d'une scene (debut, milieu, fin de son animation) pour la relire avant de generer toute la video : {"images": [data URL JPEG], "duree": secondes}.
    Impossible pendant qu'une video se genere (elle occupe le moteur de dessin).
    """
    if any(e["etat"] == "en_cours" for e in ETATS.values()):
        raise ErreurMotion("Une vidéo se génère en ce moment : l'aperçu sera de nouveau possible à la fin.")
    if not _VERROU_RENDU.acquire(timeout=25):
        raise ErreurMotion("Le moteur de dessin est occupé : réessayez dans un instant.")
    try:
        images, logo = charger_medias(sources_images, source_logo, True)
        scenes, ctx, positions, _ = preparer_rendu(scenario, charte, format_video, marque, ville, images, logo, None, style, None, tete_bd, polices, False, videos)
        if not 0 <= int(index) < len(scenes):
            ctx.nettoyer()
            raise ErreurMotion("Scène introuvable.")
        debut, fin = positions[int(index)]
        duree = fin - debut
        sorties = []
        for t in (0.3 * duree, 0.62 * duree, max(0.5, duree - 0.15)):
            image = scene_a(ctx, scenes, positions, int(index), debut + t).convert("RGB")
            image.thumbnail((420, 420) if format_video == "horizontal" else (300, 540))
            tampon = io.BytesIO()
            image.save(tampon, format="JPEG", quality=78)
            sorties.append("data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode())
        ctx.nettoyer()
        return {"images": sorties, "duree": round(duree, 1)}
    finally:
        _VERROU_RENDU.release()


def voix_du_rendu(scenes: list, voix_off: dict, dossier: str) -> list:
    """
    Voix de chaque scene : la voix enregistree par l'utilisateur quand la scene en a une (« ma voix »), sinon la voix de synthese si la voix off est
    activee. None si aucune scene ne parle.
    """
    enregistrees = {i: motion_extraits.voix(sc["voix_perso"]) for i, sc in enumerate(scenes) if sc.get("voix_perso")}
    enregistrees = {i: v for i, v in enregistrees.items() if v}
    voix = [None] * len(scenes)
    if voix_off:                       # voix de synthese : une phrase par scene (voir synthese_vocale), sauf la ou l'utilisateur a enregistre sa voix
        voix = synthese_vocale.preparer(scenes, voix_off.get("voix"), voix_off.get("ton", "dynamique"), dossier, voix_off.get("voix_personnage", ""), set(enregistrees))
    for i, v in enregistrees.items():
        voix[i] = v
    return voix if any(voix) else None


def demarrer(scenario: dict, charte: dict, format_video: str, marque: str = "", ville: str = "", sources_images: list = None, source_logo: tuple = None,
             url_musique: str = "", bpm: float = None, archiver=None, style: str = "", voix_off: dict = None, tete_bd: dict = None, polices: tuple = None,
             sous_titres: bool = False, scene_couverture: int = 0, videos: list = None, mixage: dict = None) -> str:
    """
    Lance le rendu en tache de fond (un seul a la fois : il occupe le processeur) et renvoie son identifiant. sources_images : [("google", url) ou
    ("import", identifiant)] dans l'ordre des numeros de photos ; source_logo : ("url", adresse) ou ("import", identifiant).
    """
    import tempfile
    with _VERROU:
        _purger()
        if any(e["etat"] == "en_cours" for e in ETATS.values()):
            raise ErreurMotion("Une video est deja en cours de generation : attendez qu'elle soit terminee.")
        identifiant = uuid.uuid4().hex[:12]
        etat = {"etat": "en_cours", "progression": 0.0, "erreur": "", "chemin": "", "duree": 0.0, "cree": time.time(), "format": format_video, "marque": marque}
        ETATS[identifiant] = etat
    dossier = tempfile.mkdtemp(prefix="fiche_locale_motion_")

    def travail():
        with _VERROU_RENDU:
            _travail()

    def _travail():
        try:
            chemin = os.path.join(dossier, "video.mp4")
            images, logo = charger_medias(sources_images, source_logo)
            musique = None
            if url_musique:
                try:
                    musique = telecharger_musique(url_musique, dossier)
                except (requests.RequestException, OSError):
                    musique = None                  # idem pour la musique
            voix = voix_du_rendu(nettoyer_scenario(scenario), voix_off, dossier)
            chemin_couverture = os.path.join(dossier, "couverture.jpg")
            duree = rendre(scenario, charte, format_video, chemin, marque, ville, lambda p: etat.__setitem__("progression", round(p, 3)), musique, images, logo, bpm, style, voix, tete_bd,
                           polices, bool(sous_titres and voix), (chemin_couverture, scene_couverture), videos, etat, mixage)
            if os.path.exists(chemin_couverture):
                etat["couverture"] = chemin_couverture
            if archiver:                       # archive automatique (hebergement + trace par client) : jamais bloquante pour la video elle-meme
                try:
                    etat["archive"] = archiver(chemin, round(duree, 1))
                except Exception as erreur_archive:
                    etat["archive_erreur"] = str(erreur_archive)[:200]
            etat.update(etat="termine", chemin=chemin, duree=round(duree, 1), progression=1.0)
        except Exception as erreur:
            etat.update(etat="erreur", erreur=str(erreur) or erreur.__class__.__name__)

    threading.Thread(target=travail, daemon=True).start()
    return identifiant


def heberger(identifiant: str, heberger_fichier) -> dict:
    """
    Heberge la video terminee en arriere-plan (heberger_fichier(octets, nom) -> adresse publique) pour pouvoir la publier. Un hebergement deja fait
    n'est pas refait ; un hebergement en erreur est relance. Renvoie {"etat": absent / en_cours / pret / erreur, "url", "nom_distant", "erreur"}.
    """
    etat = ETATS.get(identifiant)
    if not etat or etat["etat"] != "termine" or not os.path.exists(etat["chemin"]):
        raise ErreurMotion("La video n'est pas prete (ou n'est plus disponible) : regenerez-la.")
    hebergement = etat.setdefault("hebergement", {"etat": "absent", "url": "", "nom_distant": "", "erreur": ""})
    archive = etat.get("archive")
    if archive and archive.get("url") and hebergement["etat"] in ("absent", "erreur"):
        hebergement.update(etat="pret", url=archive["url"], nom_distant=archive.get("nom_distant", ""), erreur="")      # deja hebergee par l'archive : pas de second envoi
    if hebergement["etat"] in ("absent", "erreur"):
        hebergement.update(etat="en_cours", erreur="")
        chemin_video = etat["chemin"]

        def travail():
            try:
                with open(chemin_video, "rb") as fichier:
                    octets = fichier.read()
                nom = f"motion-{uuid.uuid4().hex[:12]}.mp4"
                hebergement.update(url=heberger_fichier(octets, nom), nom_distant=nom, etat="pret")
                if etat.get("couverture") and os.path.exists(etat["couverture"]):             # l'image de couverture est hebergee avec la video (jamais bloquant)
                    try:
                        with open(etat["couverture"], "rb") as fichier:
                            hebergement["couverture_url"] = heberger_fichier(fichier.read(), nom.replace(".mp4", "-couverture.jpg"))
                    except Exception:
                        pass
            except Exception as erreur:
                hebergement.update(etat="erreur", erreur=f"Hebergement de la video impossible : {str(erreur)[:250]}")

        threading.Thread(target=travail, daemon=True).start()
    return dict(hebergement)
