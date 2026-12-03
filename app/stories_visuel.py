"""
Dessin des stories Instagram (1080 x 1920) pour le Studio Stories (voir stories.py). Trois looks : « magazine » (photo plein ecran), « affiche »
(aplats de couleur, tres grand texte) et « epure » (fond clair, photo en arche). Chaque look a deux mises en page : titre + texte, ou avis client.
Aucun appel reseau ici : la photo et le logo sont fournis deja ouverts.

Regles : le texte ne touche jamais les bords hauts et bas recouverts par Instagram, n'est jamais rogne (accents et jambages compris), et la couleur
du texte est choisie selon le fond (jamais clair sur clair).
"""

import io
import math
import os
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont

LARGEUR, HAUTEUR = 1080, 1920
DOSSIER_POLICES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "polices")
ELEGANTE, AFFICHE, TEXTE, GRAS = "DMSerifDisplay-Regular.ttf", "BebasNeue-Regular.ttf", "Poppins-Regular.ttf", "Poppins-Bold.ttf"

STYLES = {
    "magazine": ("Magazine", "Photo plein écran, typo élégante"),
    "affiche": ("Affiche", "Aplats de couleur, très grand texte"),
    "epure": ("Épuré", "Fond clair, photo en arche, beaucoup d'air"),
}
# (nom affiche, couleur principale, accent, fond clair) ; None = couleur de la charte du client
PALETTES = {
    "marque": ("Couleur de la marque", None, None, "#f3eadb"),
    "nuit": ("Bleu nuit et soleil", "#1d2b45", "#f2b441", "#f4efe6"),
    "terre": ("Terre cuite", "#9c4a34", "#e8b98a", "#f6ecdd"),
    "foret": ("Vert profond", "#1f4d3f", "#f0805c", "#f1ede2"),
    "encre": ("Noir et blanc", "#1b1b1d", None, "#f1f1ee"),
}
COULEUR_DEFAUT, ACCENT_DEFAUT = "#2f4858", "#f0805c"
BLANC, NOIR = (255, 255, 255), (20, 20, 22)


def _rgb(valeur: str) -> tuple:
    v = (valeur or "").lstrip("#")
    return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))


def _melange(a: tuple, b: tuple, part: float) -> tuple:
    return tuple(round(x * (1 - part) + y * part) for x, y in zip(a, b))


def _luminance(c: tuple) -> float:
    def canal(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * canal(c[0]) + 0.7152 * canal(c[1]) + 0.0722 * canal(c[2])


def contraste(a: tuple, b: tuple) -> float:
    clair, sombre = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (clair + 0.05) / (sombre + 0.05)


def _lisible_sur(fond: tuple, *preferees) -> tuple:
    """Premiere couleur preferee assez lisible sur ce fond, sinon blanc ou quasi noir (le plus contraste)."""
    for couleur in preferees:
        if contraste(couleur, fond) >= 3:
            return couleur
    return max((BLANC, NOIR), key=lambda c: contraste(c, fond))


def couleurs(palette: str, couleur_client: str = "", accent_client: str = "") -> dict:
    """Couleurs d'un look : la palette choisie, completee par la charte du client."""
    _, principale, accent, fond = PALETTES.get(palette) or PALETTES["marque"]
    principale = principale or couleur_client or COULEUR_DEFAUT
    if not accent:
        accent = (couleur_client if palette == "encre" else accent_client) or ACCENT_DEFAUT
    principale, accent, fond = _rgb(principale), _rgb(accent), _rgb(fond)
    return {"principale": principale, "accent": accent, "fond": fond, "nuit": _melange(principale, (0, 0, 0), 0.55)}


# ------------------------------------------------------------------ texte

@lru_cache(maxsize=128)
def _police(nom: str, taille: int):
    return ImageFont.truetype(os.path.join(DOSSIER_POLICES, nom), taille)


def typographie(texte: str) -> str:
    """Espaces insecables du francais : une ligne ne commence jamais par « ? », « ! », « : », « ; », « » » ou « % »."""
    texte = " ".join((texte or "").split())
    for signe in ("?", "!", ":", ";", "»", "%"):
        texte = texte.replace(" " + signe, " " + signe)
    return texte.replace("« ", "« ").replace("avis Google", "avis Google")


def _largeur(police, texte: str, espacement: float = 0) -> float:
    return police.getlength(texte) + espacement * max(len(texte) - 1, 0)


def _couper(texte: str, police, largeur: int, espacement: float = 0) -> list:
    lignes, courante = [], ""
    for mot in texte.split(" "):
        essai = f"{courante} {mot}" if courante else mot
        if courante and _largeur(police, essai, espacement) > largeur:
            lignes.append(courante)
            courante = mot
        else:
            courante = essai
    return lignes + [courante] if courante else lignes


def _metriques(police) -> tuple:
    """(hauteur au-dessus de la ligne de base, accents compris ; profondeur des jambages)."""
    return -police.getbbox("ÉÀÂ|", anchor="ls")[1], police.getbbox("gjpqy", anchor="ls")[3]


class Bloc:
    """Paragraphe mis a la taille de sa place : hauteur exacte, accents et jambages compris."""

    def __init__(self, texte, nom_police, taille_max, taille_min, largeur, lignes_max, interligne, hauteur_max=None, espacement=0.0):
        texte = typographie(texte)
        taille = taille_max
        while True:
            police = _police(nom_police, taille)
            esp = espacement * taille
            lignes = _couper(texte, police, largeur, esp) if texte else []
            haut, bas = _metriques(police)
            hauteur = haut + (len(lignes) - 1) * taille * interligne + bas if lignes else 0
            tient = len(lignes) <= lignes_max and all(_largeur(police, l, esp) <= largeur for l in lignes) and (hauteur_max is None or hauteur <= hauteur_max)
            if tient or taille <= taille_min:
                break
            taille = max(taille_min, taille - max(2, taille // 24))
        if not tient:                                    # dernier recours (texte beaucoup trop long) : coupe nette avec points de suspension
            lignes = lignes[:lignes_max]
            while lignes and (hauteur_max is not None and haut + (len(lignes) - 1) * taille * interligne + bas > hauteur_max) and len(lignes) > 1:
                lignes.pop()
            derniere = lignes[-1]
            while derniere and _largeur(police, derniere + "…", esp) > largeur:
                derniere = derniere[:-1]
            lignes[-1] = derniere.rstrip(" ,;:.") + "…"
            lignes = [l if _largeur(police, l, esp) <= largeur else l[: max(1, int(len(l) * largeur / _largeur(police, l, esp)) - 1)] + "…" for l in lignes]
            hauteur = haut + (len(lignes) - 1) * taille * interligne + bas
        self.police, self.taille, self.lignes, self.espacement = police, taille, lignes, espacement * taille
        self.pas, self.haut, self.hauteur = taille * interligne, haut, int(math.ceil(hauteur))
        self.largeur_max = int(max((_largeur(police, l, self.espacement) for l in lignes), default=0))

    def dessiner(self, dessin, x, y, couleur, centre=False, ombre=False):
        """x : bord gauche (ou milieu si centre) ; y : haut du bloc."""
        base = y + self.haut
        for ligne in self.lignes:
            gauche = x - _largeur(self.police, ligne, self.espacement) / 2 if centre else x
            if ombre:
                self._ligne(dessin, gauche, base + 3, ligne, (0, 0, 0, 90))
            self._ligne(dessin, gauche, base, ligne, couleur)
            base += self.pas

    def _ligne(self, dessin, x, base, ligne, couleur):
        if not self.espacement:
            dessin.text((x, base), ligne, font=self.police, fill=couleur, anchor="ls")
            return
        for lettre in ligne:
            dessin.text((x, base), lettre, font=self.police, fill=couleur, anchor="ls")
            x += self.police.getlength(lettre) + self.espacement


def _etoiles(dessin, x, y, note, taille, couleur, centre=False):
    note = max(1, min(5, int(note or 5)))
    pas = taille * 1.18
    if centre:
        x -= (note * pas - (pas - taille)) / 2
    for k in range(note):
        cx, cy, points = x + k * pas + taille / 2, y + taille / 2, []
        for i in range(10):
            rayon = taille / 2 if i % 2 == 0 else taille / 4.6
            angle = -math.pi / 2 + i * math.pi / 5
            points.append((cx + rayon * math.cos(angle), cy + rayon * math.sin(angle)))
        dessin.polygon(points, fill=couleur)


# ------------------------------------------------------------------ images

def recadrer(photo: Image.Image, largeur: int, hauteur: int, focale=(0.5, 0.4)) -> Image.Image:
    """Recadrage « cover » autour du point du sujet, par defaut un peu au-dessus du centre (une tete ne doit pas etre coupee)."""
    echelle = max(largeur / photo.width, hauteur / photo.height)
    taille = (max(largeur, round(photo.width * echelle)), max(hauteur, round(photo.height * echelle)))
    grande = photo.convert("RGB").resize(taille, Image.LANCZOS)
    x = min(max(round(taille[0] * focale[0] - largeur / 2), 0), taille[0] - largeur)
    y = min(max(round(taille[1] * focale[1] - hauteur / 2), 0), taille[1] - hauteur)
    return grande.crop((x, y, x + largeur, y + hauteur))


def _photo_ou_aplat(photo, largeur, hauteur, c):
    return recadrer(photo, largeur, hauteur) if photo else Image.new("RGB", (largeur, hauteur), _melange(c["principale"], c["fond"], 0.25))


def _logo_utile(logo):
    """Logo recadre sur son dessin (RGBA), ou None."""
    if logo is None:
        return None
    logo = logo.convert("RGBA")
    boite = logo.getchannel("A").getbbox()
    return logo.crop(boite) if boite else None


def _logo_clair(logo) -> bool:
    """Logo blanc ou tres clair sur fond transparent : il lui faut un fond sombre."""
    petit = logo.resize((60, max(1, round(60 * logo.height / logo.width))))
    pixels = [p for p in petit.getdata() if p[3] > 128]
    if not pixels or len(pixels) > 0.92 * petit.width * petit.height:      # image pleine (fond compris) : son fond est le sien
        return False
    return sum(0.299 * r + 0.587 * v + 0.114 * b for r, v, b, _ in pixels) / len(pixels) > 205


def _masque_arrondi(largeur, hauteur, rayons) -> Image.Image:
    """Masque aux coins arrondis (haut, bas), lisse (dessine en double puis reduit)."""
    haut, bas = (min(r, largeur // 2, hauteur // 2) * 2 for r in rayons)
    l, h = largeur * 2, hauteur * 2
    masque = Image.new("L", (l, h), 0)
    d = ImageDraw.Draw(masque)
    d.rounded_rectangle((0, 0, l - 1, h // 2 + haut), radius=haut, fill=255)
    bas_image = Image.new("L", (l, h), 0)
    ImageDraw.Draw(bas_image).rounded_rectangle((0, h // 2 - bas, l - 1, h - 1), radius=bas, fill=255)
    d.rectangle((0, h // 2, l, h), fill=0)
    masque.paste(bas_image.crop((0, h // 2, l, h)), (0, h // 2))
    return masque.resize((largeur, hauteur), Image.LANCZOS)


def _pastille_logo(image, logo, nom, boite_x, y_haut, hauteur, ancre="centre"):
    """Le logo dans une pastille (blanche, ou sombre si le logo est clair) ; sans logo, le nom de l'entreprise."""
    logo = _logo_utile(logo)
    marge_x, marge_y = int(hauteur * 0.24), int(hauteur * 0.13)
    if logo:
        h = hauteur - 2 * marge_y
        l = round(logo.width * h / logo.height)
        if l > 560:
            l, h = 560, max(1, round(logo.height * 560 / logo.width))
        contenu = logo.resize((l, h), Image.LANCZOS)
        fond = (24, 24, 26) if _logo_clair(logo) else BLANC
    else:
        bloc = Bloc(nom, GRAS, int(hauteur * 0.24), 24, 560, 2, 1.2)
        l, h, fond = bloc.largeur_max, bloc.hauteur, BLANC
    largeur = max(l + 2 * marge_x, hauteur)
    x = int(boite_x - largeur / 2) if ancre == "centre" else int(boite_x - largeur)
    pastille = Image.new("RGB", (largeur, hauteur), fond)
    if logo:
        pastille.paste(contenu, ((largeur - l) // 2, (hauteur - h) // 2), contenu)
    else:
        bloc.dessiner(ImageDraw.Draw(pastille), largeur / 2, (hauteur - h) / 2, NOIR, centre=True)
    image.paste(pastille, (x, y_haut), _masque_arrondi(largeur, hauteur, (hauteur // 2, hauteur // 2)))


def _logo_fondu(image, logo, nom, y_haut, hauteur, c):
    """Logo pose directement sur un fond clair (les fonds blancs du fichier disparaissent) ; pastille sombre pour un logo clair."""
    utile = _logo_utile(logo)
    if utile is None:
        Bloc(nom, GRAS, 40, 26, 800, 2, 1.25).dessiner(ImageDraw.Draw(image), LARGEUR / 2, y_haut + hauteur / 3, _lisible_sur(c["fond"], c["nuit"]), centre=True)
        return
    if _logo_clair(utile):
        _pastille_logo(image, logo, nom, LARGEUR // 2, y_haut, hauteur)
        return
    h = hauteur
    l = round(utile.width * h / utile.height)
    if l > 620:
        l, h = 620, max(1, round(utile.height * 620 / utile.width))
    sur_blanc = Image.new("RGB", (l, h), BLANC)
    petit = utile.resize((l, h), Image.LANCZOS)
    sur_blanc.paste(petit, (0, 0), petit)
    x, y = (LARGEUR - l) // 2, y_haut + (hauteur - h) // 2
    image.paste(ImageChops.multiply(image.crop((x, y, x + l, y + h)), sur_blanc), (x, y))


def _degrade(couleur: tuple) -> Image.Image:
    """Voile du look magazine : leger en haut, transparent au centre, dense en bas."""
    points = ((0.0, 0.52), (0.30, 0.0), (0.42, 0.0), (0.70, 0.62), (1.0, 0.84))
    colonne = Image.new("L", (1, HAUTEUR))
    for y in range(HAUTEUR):
        t = y / (HAUTEUR - 1)
        for (a, va), (b, vb) in zip(points, points[1:]):
            if a <= t <= b:
                colonne.putpixel((0, y), round(255 * (va + (vb - va) * (t - a) / (b - a))))
                break
    voile = Image.new("RGBA", (LARGEUR, HAUTEUR), couleur + (0,))
    voile.putalpha(colonne.resize((LARGEUR, HAUTEUR)))
    return voile


def _badge_texte(story) -> str:
    if story.get("badge_note") and story.get("badge_nb"):
        return f"{story['badge_note']}/5 sur {story['badge_nb']} avis"
    return ""


def _signature(story) -> str:
    return f"{story['auteur']} · avis Google" if story.get("auteur") else "Avis Google"


def _citation(story) -> str:
    texte = " ".join((story.get("texte") or "").split()).strip(" «»\"")
    return f"« {texte} »"


# ------------------------------------------------------------------ looks

def _magazine(story, c, photo, logo, nom):
    image = _photo_ou_aplat(photo, LARGEUR, HAUTEUR, c).convert("RGBA")
    image.alpha_composite(_degrade(_melange(c["principale"], (0, 0, 0), 0.8)))
    d = ImageDraw.Draw(image, "RGBA")
    marge, utile = 86, LARGEUR - 172
    Bloc((story.get("surtitre") or "").upper(), GRAS, 37, 24, utile, 1, 1.2, espacement=0.28).dessiner(d, marge, 270, BLANC, ombre=True)
    bas = 1553
    accent = c["accent"] if contraste(c["accent"], (30, 30, 30)) >= 2.2 else BLANC
    if story.get("rubrique") == "avis":
        signature = Bloc(_signature(story), TEXTE, 42, 30, utile, 2, 1.4)
        y = bas - signature.hauteur
        signature.dessiner(d, marge, y, BLANC, ombre=True)
        y -= 43 + 9
        d.rectangle((marge, y, marge + 151, y + 8), fill=accent)
        citation = Bloc(_citation(story), ELEGANTE, 100, 54, utile, 8, 1.18, hauteur_max=y - 54 - 520)
        y -= 54 + citation.hauteur
        citation.dessiner(d, marge, y, BLANC, ombre=True)
        _etoiles(d, marge, y - 92, story.get("note"), 58, (255, 209, 102))
        if _badge_texte(story):
            badge = Bloc(_badge_texte(story), GRAS, 34, 26, utile - 60, 1, 1.2)
            d.rounded_rectangle((marge, 340, marge + badge.largeur_max + 56, 340 + badge.hauteur + 32), radius=(badge.hauteur + 32) // 2, fill=(255, 255, 255, 235))
            badge.dessiner(d, marge + 28, 356, NOIR)
    else:
        texte = Bloc(story.get("texte"), TEXTE, 46, 34, utile, 3, 1.5)
        y = bas - texte.hauteur
        texte.dessiner(d, marge, y, BLANC, ombre=True)
        y -= (43 if texte.lignes else 0) + 9
        d.rectangle((marge, y, marge + 151, y + 8), fill=accent)
        titre = Bloc(story.get("titre"), ELEGANTE, 167, 68, utile, 3, 1.05, hauteur_max=y - 54 - 420)
        titre.dessiner(d, marge, y - 54 - titre.hauteur, BLANC, ombre=True)
    image = image.convert("RGB")
    _pastille_logo(image, logo, nom, LARGEUR // 2, HAUTEUR - 140 - 173, 173)
    return image


def _affiche(story, c, photo, logo, nom):
    avis = story.get("rubrique") == "avis"
    fond = c["fond"] if avis else c["principale"]
    image = Image.new("RGB", (LARGEUR, HAUTEUR), fond)
    d = ImageDraw.Draw(image)
    marge, utile = 76, LARGEUR - 152
    haut_photo = 1075 if avis else 922
    image.paste(_photo_ou_aplat(photo, LARGEUR, HAUTEUR - haut_photo, c), (0, haut_photo))
    if avis:
        encre = _lisible_sur(fond, c["nuit"])
        _etoiles(d, marge, 262, story.get("note"), 58, _lisible_sur(fond, c["accent"], _melange(c["accent"], (0, 0, 0), 0.3), c["principale"]))
        signature = Bloc(_signature(story), GRAS, 42, 30, 590, 2, 1.35)          # le rond de la note occupe la droite
        citation = Bloc(_citation(story), AFFICHE, 162, 66, utile, 7, 1.0, hauteur_max=870 - 370 - 40 - signature.hauteur)
        citation.dessiner(d, marge, 370, encre)
        signature.dessiner(d, marge, 370 + citation.hauteur + 40, encre)
        if story.get("badge_note") and story.get("badge_nb"):
            diametre, x, y = 324, LARGEUR - 65 - 324, haut_photo - 162
            rond = Image.new("RGB", (diametre, diametre), c["accent"])
            dr = ImageDraw.Draw(rond)
            sur_accent = _lisible_sur(c["accent"], c["nuit"])
            Bloc(f"{story['badge_note']}/5", AFFICHE, 130, 80, 280, 1, 1.0).dessiner(dr, diametre / 2, 80, sur_accent, centre=True)
            Bloc(f"{story['badge_nb']} avis", AFFICHE, 52, 34, 260, 1, 1.0).dessiner(dr, diametre / 2, 205, sur_accent, centre=True)
            image.paste(rond, (x, y), _masque_arrondi(diametre, diametre, (diametre // 2, diametre // 2)))
    else:
        titre_couleur = _lisible_sur(fond, c["fond"], c["nuit"])
        surtitre = Bloc((story.get("surtitre") or "").upper(), AFFICHE, 70, 44, utile, 1, 1.0, espacement=0.14)
        surtitre.dessiner(d, marge, 259, _lisible_sur(fond, BLANC, c["nuit"]))
        depart = 259 + surtitre.hauteur + 34
        titre = Bloc((story.get("titre") or "").upper(), AFFICHE, 270, 100, utile, 3, 0.98, hauteur_max=825 - depart)
        titre.dessiner(d, marge, depart, titre_couleur)
        if (story.get("texte") or "").strip():
            etiquette = Bloc(story.get("texte"), GRAS, 43, 32, 760, 3, 1.35)
            l, h = etiquette.largeur_max + 86, etiquette.hauteur + 56
            calque = Image.new("RGBA", (l, h), c["accent"] + (255,))
            etiquette.dessiner(ImageDraw.Draw(calque), 43, 28, _lisible_sur(c["accent"], c["nuit"], BLANC))
            calque = calque.rotate(2, resample=Image.BICUBIC, expand=True)
            image.paste(calque, (marge - 4, haut_photo - calque.height // 2), calque)
    _pastille_logo(image, logo, nom, LARGEUR - 65, HAUTEUR - 151 - 160, 160, ancre="droite")
    return image


def _epure(story, c, photo, logo, nom):
    fond = c["fond"]
    image = Image.new("RGB", (LARGEUR, HAUTEUR), fond)
    d = ImageDraw.Draw(image)
    encre = _lisible_sur(fond, c["nuit"])
    Bloc((story.get("surtitre") or "").upper(), GRAS, 36, 24, LARGEUR - 194, 1, 1.2, espacement=0.26).dessiner(
        d, LARGEUR / 2, 248, _lisible_sur(fond, c["principale"], c["nuit"]), centre=True)
    haut_logo, hauteur_logo = 1722, 146
    if story.get("rubrique") == "avis":
        citation = Bloc(_citation(story), ELEGANTE, 80, 46, 736, 9, 1.3, hauteur_max=620)
        signature = Bloc(_signature(story), TEXTE, 38, 28, 736, 2, 1.4)
        hauteur = 140 + 58 + 46 + citation.hauteur + 54 + signature.hauteur + 80
        haut = 475
        d.rounded_rectangle((86, haut, LARGEUR - 86, haut + hauteur), radius=43, fill=BLANC)
        diametre = 216
        rond = _photo_ou_aplat(photo, diametre, diametre, c)
        d.ellipse((LARGEUR // 2 - diametre // 2 - 15, 367 - 15, LARGEUR // 2 + diametre // 2 + 15, 367 + diametre + 15), fill=fond)
        image.paste(rond, (LARGEUR // 2 - diametre // 2, 367), _masque_arrondi(diametre, diametre, (diametre // 2, diametre // 2)))
        y = haut + 140
        _etoiles(d, LARGEUR / 2, y, story.get("note"), 58, (224, 161, 0), centre=True)
        y += 58 + 46
        citation.dessiner(d, LARGEUR / 2, y, NOIR if contraste(c["nuit"], BLANC) < 4.5 else c["nuit"], centre=True)
        y += citation.hauteur + 54
        signature.dessiner(d, LARGEUR / 2, y, (86, 94, 92), centre=True)
        if _badge_texte(story):
            Bloc(_badge_texte(story), GRAS, 36, 28, 800, 1, 1.2).dessiner(d, LARGEUR / 2, haut + hauteur + 50, _lisible_sur(fond, c["principale"], c["nuit"]), centre=True)
    else:
        titre = Bloc(story.get("titre"), ELEGANTE, 104, 66, LARGEUR - 160, 2, 1.1)
        texte = Bloc(story.get("texte"), TEXTE, 41, 32, LARGEUR - 194, 2, 1.5)
        bloc = titre.hauteur + (30 + texte.hauteur if texte.lignes else 0)
        haut_texte = 1668 - bloc
        haut_arche, largeur_arche = 392, LARGEUR - 194
        hauteur_arche = haut_texte - 52 - haut_arche
        arche = _photo_ou_aplat(photo, largeur_arche, hauteur_arche, c)
        image.paste(arche, (97, haut_arche), _masque_arrondi(largeur_arche, hauteur_arche, (largeur_arche // 2, 32)))
        titre.dessiner(d, LARGEUR / 2, haut_texte, encre, centre=True)
        texte.dessiner(d, LARGEUR / 2, haut_texte + titre.hauteur + 30, encre, centre=True)
    _logo_fondu(image, logo, nom, haut_logo, hauteur_logo, c)
    return image


_DESSINS = {"magazine": _magazine, "affiche": _affiche, "epure": _epure}


def dessiner(story: dict, style: str, teintes: dict, photo=None, logo=None, nom: str = "") -> Image.Image:
    """story : rubrique, surtitre, titre, texte (la citation pour un avis), auteur, note, badge_note, badge_nb."""
    return _DESSINS.get(style, _magazine)(story, teintes, photo, logo, nom).convert("RGB")


def en_jpeg(image: Image.Image, largeur: int = None, qualite: int = 91) -> bytes:
    if largeur and largeur < image.width:
        image = image.resize((largeur, round(image.height * largeur / image.width)), Image.LANCZOS)
    tampon = io.BytesIO()
    image.save(tampon, "JPEG", quality=qualite, optimize=True)
    return tampon.getvalue()
