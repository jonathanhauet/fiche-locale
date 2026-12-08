"""
Dessin des stories Instagram (1080 x 1920) pour le Studio Stories (voir stories.py). Trois looks : « magazine » (photo plein ecran), « affiche »
(aplats de couleur, tres grand texte) et « epure » (fond clair, photo en arche). Chaque look a deux mises en page : titre + texte, ou avis client.
Aucun appel reseau ici : la photo et le logo sont fournis deja ouverts.

Chaque look compose une « scene » (elements poses avec leur effet) : l'image fixe est la derniere image de la scene, la video (7 secondes) la meme
scene animee - zoom lent sur la photo, texte revele ligne par ligne, volets. Ni rebond, ni halo, ni objets qui flottent.

Regles : le texte ne touche jamais les bords hauts et bas recouverts par Instagram, n'est jamais rogne (accents et jambages compris), et la couleur
du texte est choisie selon le fond (jamais clair sur clair).
"""

import io
import math
import os
import subprocess
import tempfile
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont

LARGEUR, HAUTEUR = 1080, 1920
DUREE, IMAGES_PAR_SECONDE = 7.0, 25
ZOOM_DEPART = 1.12
DUREES_EFFETS = {"monte": 0.7, "volet": 0.8, "essuie": 0.6, "fondu": 0.5}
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

    def poser(self, scene, x, y, couleur, delai, centre=False, ombre=False, pas=0.12):
        """Chaque ligne devient un element de la scene, revele par le bas dans son propre cadre (accents et jambages compris)."""
        haut, bas = _metriques(self.police)
        marge, base = 6, y + self.haut
        for rang, ligne in enumerate(self.lignes):
            largeur = _largeur(self.police, ligne, self.espacement)
            gauche = x - largeur / 2 if centre else x
            taille = (int(math.ceil(largeur)) + 2 * marge + 4, int(math.ceil(haut + bas)) + 2 * marge)
            calque = Image.new("RGBA", taille, tuple(couleur[:3]) + (0,))          # fond de la meme couleur : pas de liseré sombre
            self._ligne(ImageDraw.Draw(calque), marge, marge + haut, ligne, couleur)
            if ombre:
                fond = Image.new("RGBA", taille, (0, 0, 0, 0))
                self._ligne(ImageDraw.Draw(fond), marge, marge + haut + 3, ligne, (0, 0, 0, 90))
                calque = Image.alpha_composite(fond, calque)
            scene.calque(calque, int(round(gauche)) - marge, int(round(base - haut)) - marge, "monte", delai + rang * pas)
            base += self.pas

    def _ligne(self, dessin, x, base, ligne, couleur):
        if not self.espacement:
            dessin.text((x, base), ligne, font=self.police, fill=couleur, anchor="ls")
            return
        for lettre in ligne:
            dessin.text((x, base), lettre, font=self.police, fill=couleur, anchor="ls")
            x += self.police.getlength(lettre) + self.espacement


def _etoiles(scene, x, y, note, taille, couleur, delai, centre=False):
    note = max(1, min(5, int(note or 5)))
    pas, k3 = taille * 1.18, 3                                   # dessinees en triple puis reduites : bords lisses
    largeur = int((note - 1) * pas + taille) + 2
    if centre:
        x -= largeur / 2
    masque = Image.new("L", (largeur * k3, (taille + 2) * k3), 0)
    dessin = ImageDraw.Draw(masque)
    for k in range(note):
        cx, cy, points = (k * pas + taille / 2) * k3, (taille / 2) * k3, []
        for i in range(10):
            rayon = (taille / 2 if i % 2 == 0 else taille / 4.6) * k3
            angle = -math.pi / 2 + i * math.pi / 5
            points.append((cx + rayon * math.cos(angle), cy + rayon * math.sin(angle)))
        dessin.polygon(points, fill=255)
    calque = Image.new("RGBA", (largeur, taille + 2), tuple(couleur[:3]) + (0,))
    calque.putalpha(masque.resize(calque.size, Image.LANCZOS))
    scene.calque(calque, int(x), int(y), "essuie", delai)


# ------------------------------------------------------------------ la scene

def _avance(t, delai: float, effet: str) -> float:
    """Part accomplie d'un effet a l'instant t (None : image fixe, tout est en place), avec un ralenti de fin."""
    if t is None or effet is None:
        return 1.0
    p = min(max((t - delai) / DUREES_EFFETS[effet], 0.0), 1.0)
    return 1 - (1 - p) ** 3


class Scene:
    def __init__(self, fond: tuple):
        self.fond, self.elements = tuple(fond), []

    def calque(self, image, x, y, effet=None, delai=0.0):
        self.elements.append(("calque", image.convert("RGBA"), int(x), int(y), effet, delai))

    def rectangle(self, x, y, largeur, hauteur, couleur, effet=None, delai=0.0):
        self.calque(Image.new("RGBA", (largeur, hauteur), tuple(couleur[:3]) + (255,)), x, y, effet, delai)

    def photo(self, source, x, y, largeur, hauteur, c, masque=None, effet=None, delai=0.0, focale=(0.5, 0.4)):
        """Photo recadree dans son cadre ; en video elle se dezoome lentement de 112 % a 100 %."""
        grande = recadrer(source, round(largeur * ZOOM_DEPART), round(hauteur * ZOOM_DEPART), focale) if source else None
        aplat = None if source else Image.new("RGB", (largeur, hauteur), _melange(c["principale"], c["fond"], 0.25))
        self.elements.append(("photo", grande, aplat, int(x), int(y), int(largeur), int(hauteur), masque, effet, delai))

    def multiplie(self, image, x, y, delai=0.0):
        """Logo pose par transparence sur un fond clair (son fond blanc disparait)."""
        self.elements.append(("multiplie", image.convert("RGB"), int(x), int(y), delai))

    def image(self, t=None) -> Image.Image:
        toile = Image.new("RGB", (self.largeur, self.hauteur), self.fond)
        for element in self.elements:
            if element[0] == "calque":
                _, calque, x, y, effet, delai = element
                self._coller(toile, calque, calque, x, y, effet, _avance(t, delai, effet))
            elif element[0] == "photo":
                _, grande, aplat, x, y, l, h, masque, effet, delai = element
                if grande is None:
                    vue = aplat
                elif t is None:
                    vue = grande.resize((l, h), Image.LANCZOS)
                else:
                    zoom = ZOOM_DEPART - (ZOOM_DEPART - 1) * (1 - (1 - min(t / DUREE, 1.0)) ** 2)
                    lv, hv = grande.width / zoom, grande.height / zoom          # la vue entiere (zoom 1) a la fin
                    gx, gy = (grande.width - lv) / 2, (grande.height - hv) / 2
                    vue = grande.resize((l, h), Image.BICUBIC, box=(gx, gy, gx + lv, gy + hv))
                self._coller(toile, vue, masque, x, y, effet, _avance(t, delai, effet))
            else:
                _, logo, x, y, delai = element
                part = _avance(t, delai, "fondu")
                if part > 0:
                    dessous = toile.crop((x, y, x + logo.width, y + logo.height))
                    dessus = ImageChops.multiply(dessous, logo)
                    toile.paste(dessus if part >= 1 else Image.blend(dessous, dessus, part), (x, y))
        return toile

    @staticmethod
    def _coller(toile, image, masque, x, y, effet, part):
        if part <= 0:
            return
        l, h = image.size
        if effet == "fondu" and part < 1:
            alpha = masque.getchannel("A") if masque is not None and masque.mode == "RGBA" else (masque or Image.new("L", (l, h), 255))
            toile.paste(image, (x, y), alpha.point(lambda v: int(v * part)))
            return
        if effet in ("monte", "volet", "essuie") and part < 1:
            if effet == "essuie":                                     # de la gauche vers la droite
                boite, position = (0, 0, max(1, round(l * part)), h), (x, y)
            elif effet == "volet":                                    # le cadre se decouvre de bas en haut
                visible = max(1, round(h * part))
                boite, position = (0, h - visible, l, h), (x, y + h - visible)
            else:                                                     # la ligne monte dans son cadre
                decalage = min(h - 1, round(h * (1 - part)))
                boite, position = (0, 0, l, h - decalage), (x, y + decalage)
            image, masque = image.crop(boite), masque.crop(boite) if masque is not None else None
            x, y = position
        toile.paste(image, (x, y), masque)

    largeur, hauteur = LARGEUR, HAUTEUR

    def reduite(self, facteur: float):
        """La meme scene en plus petit (apercu anime, bien plus rapide a calculer)."""
        def t(v):
            return max(1, round(v * facteur))

        def p(v):
            return round(v * facteur)

        petite = Scene(self.fond)
        petite.largeur, petite.hauteur = t(self.largeur) // 2 * 2, t(self.hauteur) // 2 * 2
        for e in self.elements:
            if e[0] == "calque":
                petite.elements.append(("calque", e[1].resize((t(e[1].width), t(e[1].height)), Image.LANCZOS), p(e[2]), p(e[3]), e[4], e[5]))
            elif e[0] == "photo":
                _, grande, aplat, x, y, l, h, masque, effet, delai = e
                petite.elements.append((
                    "photo", grande.resize((t(grande.width), t(grande.height)), Image.LANCZOS) if grande else None,
                    aplat.resize((t(l), t(h))) if aplat else None, p(x), p(y), t(l), t(h),
                    masque.resize((t(l), t(h)), Image.LANCZOS) if masque else None, effet, delai))
            else:
                petite.elements.append(("multiplie", e[1].resize((t(e[1].width), t(e[1].height)), Image.LANCZOS), p(e[2]), p(e[3]), e[4]))
        return petite


# ------------------------------------------------------------------ images

def recadrer(photo: Image.Image, largeur: int, hauteur: int, focale=(0.5, 0.4)) -> Image.Image:
    """Recadrage « cover » autour du point du sujet, par defaut un peu au-dessus du centre (une tete ne doit pas etre coupee)."""
    echelle = max(largeur / photo.width, hauteur / photo.height)
    taille = (max(largeur, round(photo.width * echelle)), max(hauteur, round(photo.height * echelle)))
    grande = photo.convert("RGB").resize(taille, Image.LANCZOS)
    x = min(max(round(taille[0] * focale[0] - largeur / 2), 0), taille[0] - largeur)
    y = min(max(round(taille[1] * focale[1] - hauteur / 2), 0), taille[1] - hauteur)
    return grande.crop((x, y, x + largeur, y + hauteur))


def _logo_utile(logo):
    """Logo recadre sur son dessin (RGBA), ou None. Un fichier plein a fond blanc est rogne au dessin : sinon le logo, entoure de ses marges,
    devient illisible dans la pastille."""
    if logo is None:
        return None
    logo = logo.convert("RGBA")
    boite = logo.getchannel("A").getbbox()
    if not boite:
        return None
    logo = logo.crop(boite)
    coins = [logo.getpixel((x, y)) for x in (0, logo.width - 1) for y in (0, logo.height - 1)]
    if logo.getchannel("A").getextrema()[0] > 250 and all(min(c[:3]) >= 238 for c in coins):
        ecart = ImageChops.difference(logo.convert("RGB"), Image.new("RGB", logo.size, BLANC))
        dessin = ecart.convert("L").point(lambda v: 255 if v > 24 else 0).getbbox()
        if dessin:
            logo = logo.crop(dessin)
    return logo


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


def _pastille_logo(scene, logo, nom, boite_x, y_haut, hauteur, delai, ancre="centre"):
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
    pastille = pastille.convert("RGBA")
    pastille.putalpha(_masque_arrondi(largeur, hauteur, (hauteur // 2, hauteur // 2)))
    scene.calque(pastille, x, y_haut, "fondu", delai)


def _logo_fondu(scene, logo, nom, y_haut, hauteur, c, delai):
    """Logo pose directement sur un fond clair (les fonds blancs du fichier disparaissent) ; pastille sombre pour un logo clair."""
    utile = _logo_utile(logo)
    if utile is None:
        Bloc(nom, GRAS, 40, 26, 800, 2, 1.25).poser(scene, LARGEUR / 2, y_haut + hauteur / 3, _lisible_sur(c["fond"], c["nuit"]), delai, centre=True)
        return
    if _logo_clair(utile):
        _pastille_logo(scene, logo, nom, LARGEUR // 2, y_haut, hauteur, delai)
        return
    h = hauteur
    l = round(utile.width * h / utile.height)
    if l > 620:
        l, h = 620, max(1, round(utile.height * 620 / utile.width))
    sur_blanc = Image.new("RGB", (l, h), BLANC)
    petit = utile.resize((l, h), Image.LANCZOS)
    sur_blanc.paste(petit, (0, 0), petit)
    scene.multiplie(sur_blanc, (LARGEUR - l) // 2, y_haut + (hauteur - h) // 2, delai)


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
    scene = Scene(_melange(c["principale"], (0, 0, 0), 0.8))
    scene.photo(photo, 0, 0, LARGEUR, HAUTEUR, c)
    scene.calque(_degrade(_melange(c["principale"], (0, 0, 0), 0.8)), 0, 0)
    marge, utile = 86, LARGEUR - 172
    Bloc((story.get("surtitre") or "").upper(), GRAS, 37, 24, utile, 1, 1.2, espacement=0.28).poser(scene, marge, 270, BLANC, 0.2, ombre=True)
    bas = 1553
    accent = c["accent"] if contraste(c["accent"], (30, 30, 30)) >= 2.2 else BLANC
    if story.get("rubrique") == "avis":
        signature = Bloc(_signature(story), TEXTE, 42, 30, utile, 2, 1.4)
        y_signature = bas - signature.hauteur
        y_trait = y_signature - 52
        citation = Bloc(_citation(story), ELEGANTE, 100, 54, utile, 8, 1.18, hauteur_max=y_trait - 54 - 520)
        y = y_trait - 54 - citation.hauteur
        _etoiles(scene, marge, y - 92, story.get("note"), 58, (255, 209, 102), 0.35)
        citation.poser(scene, marge, y, BLANC, 0.5, ombre=True)
        scene.rectangle(marge, y_trait, 151, 8, accent, "essuie", 1.25)
        signature.poser(scene, marge, y_signature, BLANC, 1.4, ombre=True)
        if _badge_texte(story):
            badge = Bloc(_badge_texte(story), GRAS, 34, 26, utile - 60, 1, 1.2)
            fond = Image.new("RGBA", (badge.largeur_max + 56, badge.hauteur + 32), (255, 255, 255, 235))
            fond.putalpha(_masque_arrondi(fond.width, fond.height, (fond.height // 2, fond.height // 2)))
            badge.dessiner(ImageDraw.Draw(fond), 28, 16, NOIR)
            scene.calque(fond, marge, 340, "fondu", 0.8)
    else:
        texte = Bloc(story.get("texte"), TEXTE, 46, 34, utile, 3, 1.5)
        y_texte = bas - texte.hauteur
        y_trait = y_texte - (43 if texte.lignes else 0) - 9
        titre = Bloc(story.get("titre"), ELEGANTE, 167, 68, utile, 3, 1.05, hauteur_max=y_trait - 54 - 420)
        titre.poser(scene, marge, y_trait - 54 - titre.hauteur, BLANC, 0.35, ombre=True, pas=0.15)
        scene.rectangle(marge, y_trait, 151, 8, accent, "essuie", 0.75)
        texte.poser(scene, marge, y_texte, BLANC, 0.9, ombre=True, pas=0.1)
    _pastille_logo(scene, logo, nom, LARGEUR // 2, HAUTEUR - 140 - 173, 173, 1.3)
    return scene


def _affiche(story, c, photo, logo, nom):
    avis = story.get("rubrique") == "avis"
    fond = c["fond"] if avis else c["principale"]
    scene = Scene(fond)
    marge, utile = 76, LARGEUR - 152
    haut_photo = 1075 if avis else 922
    scene.photo(photo, 0, haut_photo, LARGEUR, HAUTEUR - haut_photo, c, effet="volet", delai=0.0)
    if avis:
        encre = _lisible_sur(fond, c["nuit"])
        _etoiles(scene, marge, 262, story.get("note"), 58, _lisible_sur(fond, c["accent"], _melange(c["accent"], (0, 0, 0), 0.3), c["principale"]), 0.3)
        signature = Bloc(_signature(story), GRAS, 42, 30, 590, 2, 1.35)          # le rond de la note occupe la droite
        citation = Bloc(_citation(story), AFFICHE, 162, 66, utile, 7, 1.0, hauteur_max=870 - 370 - 40 - signature.hauteur)
        citation.poser(scene, marge, 370, encre, 0.45, pas=0.11)
        signature.poser(scene, marge, 370 + citation.hauteur + 40, encre, 1.2)
        if story.get("badge_note") and story.get("badge_nb"):
            diametre, x, y = 324, LARGEUR - 65 - 324, haut_photo - 162
            rond = Image.new("RGB", (diametre, diametre), c["accent"])
            dr = ImageDraw.Draw(rond)
            sur_accent = _lisible_sur(c["accent"], c["nuit"])
            Bloc(f"{story['badge_note']}/5", AFFICHE, 130, 80, 280, 1, 1.0).dessiner(dr, diametre / 2, 80, sur_accent, centre=True)
            Bloc(f"{story['badge_nb']} avis", AFFICHE, 52, 34, 260, 1, 1.0).dessiner(dr, diametre / 2, 205, sur_accent, centre=True)
            rond = rond.convert("RGBA")
            rond.putalpha(_masque_arrondi(diametre, diametre, (diametre // 2, diametre // 2)))
            scene.calque(rond, x, y, "fondu", 1.35)
    else:
        titre_couleur = _lisible_sur(fond, c["fond"], c["nuit"])
        surtitre = Bloc((story.get("surtitre") or "").upper(), AFFICHE, 70, 44, utile, 1, 1.0, espacement=0.14)
        surtitre.poser(scene, marge, 259, _lisible_sur(fond, BLANC, c["nuit"]), 0.25)
        depart = 259 + surtitre.hauteur + 34
        titre = Bloc((story.get("titre") or "").upper(), AFFICHE, 270, 100, utile, 3, 0.98, hauteur_max=825 - depart)
        titre.poser(scene, marge, depart, titre_couleur, 0.4, pas=0.13)
        if (story.get("texte") or "").strip():
            etiquette = Bloc(story.get("texte"), GRAS, 43, 32, 760, 3, 1.35)
            l, h = etiquette.largeur_max + 86, etiquette.hauteur + 56
            calque = Image.new("RGBA", (l, h), c["accent"] + (255,))
            etiquette.dessiner(ImageDraw.Draw(calque), 43, 28, _lisible_sur(c["accent"], c["nuit"], BLANC))
            calque = calque.rotate(2, resample=Image.BICUBIC, expand=True)
            scene.calque(calque, marge - 4, haut_photo - calque.height // 2, "essuie", 0.95)
    _pastille_logo(scene, logo, nom, LARGEUR - 65, HAUTEUR - 151 - 160, 160, 1.5 if avis else 1.2, ancre="droite")
    return scene


def _epure(story, c, photo, logo, nom):
    fond = c["fond"]
    scene = Scene(fond)
    encre = _lisible_sur(fond, c["nuit"])
    Bloc((story.get("surtitre") or "").upper(), GRAS, 36, 24, LARGEUR - 194, 1, 1.2, espacement=0.26).poser(
        scene, LARGEUR / 2, 248, _lisible_sur(fond, c["principale"], c["nuit"]), 0.2, centre=True)
    haut_logo, hauteur_logo = 1722, 146
    if story.get("rubrique") == "avis":
        citation = Bloc(_citation(story), ELEGANTE, 80, 46, 736, 9, 1.3, hauteur_max=620)
        signature = Bloc(_signature(story), TEXTE, 38, 28, 736, 2, 1.4)
        hauteur = 140 + 58 + 46 + citation.hauteur + 54 + signature.hauteur + 80
        haut = 475
        carte = Image.new("RGBA", (LARGEUR - 172, hauteur), BLANC + (255,))
        carte.putalpha(_masque_arrondi(carte.width, hauteur, (43, 43)))
        scene.calque(carte, 86, haut, "volet", 0.15)
        diametre = 216
        anneau = Image.new("RGBA", (diametre + 30, diametre + 30), tuple(fond) + (255,))
        anneau.putalpha(_masque_arrondi(anneau.width, anneau.height, (anneau.width // 2, anneau.width // 2)))
        scene.calque(anneau, LARGEUR // 2 - anneau.width // 2, 367 - 15, "fondu", 0.5)
        scene.photo(photo, LARGEUR // 2 - diametre // 2, 367, diametre, diametre, c,
                    masque=_masque_arrondi(diametre, diametre, (diametre // 2, diametre // 2)), effet="fondu", delai=0.5)
        y = haut + 140
        _etoiles(scene, LARGEUR / 2, y, story.get("note"), 58, (224, 161, 0), 0.7, centre=True)
        y += 58 + 46
        citation.poser(scene, LARGEUR / 2, y, NOIR if contraste(c["nuit"], BLANC) < 4.5 else c["nuit"], 0.85, centre=True, pas=0.1)
        y += citation.hauteur + 54
        signature.poser(scene, LARGEUR / 2, y, (86, 94, 92), 1.5, centre=True)
        if _badge_texte(story):
            Bloc(_badge_texte(story), GRAS, 36, 28, 800, 1, 1.2).poser(
                scene, LARGEUR / 2, haut + hauteur + 50, _lisible_sur(fond, c["principale"], c["nuit"]), 1.65, centre=True)
    else:
        titre = Bloc(story.get("titre"), ELEGANTE, 104, 66, LARGEUR - 160, 2, 1.1)
        texte = Bloc(story.get("texte"), TEXTE, 41, 32, LARGEUR - 194, 2, 1.5)
        bloc = titre.hauteur + (30 + texte.hauteur if texte.lignes else 0)
        haut_texte = 1668 - bloc
        haut_arche, largeur_arche = 392, LARGEUR - 194
        hauteur_arche = haut_texte - 52 - haut_arche
        scene.photo(photo, 97, haut_arche, largeur_arche, hauteur_arche, c,
                    masque=_masque_arrondi(largeur_arche, hauteur_arche, (largeur_arche // 2, 32)), effet="volet", delai=0.1)
        titre.poser(scene, LARGEUR / 2, haut_texte, encre, 0.6, centre=True, pas=0.14)
        texte.poser(scene, LARGEUR / 2, haut_texte + titre.hauteur + 30, encre, 0.95, centre=True, pas=0.1)
    _logo_fondu(scene, logo, nom, haut_logo, hauteur_logo, c, 1.7 if story.get("rubrique") == "avis" else 1.3)
    return scene


_DESSINS = {"magazine": _magazine, "affiche": _affiche, "epure": _epure}


def composer(story: dict, style: str, teintes: dict, photo=None, logo=None, nom: str = "") -> Scene:
    """story : rubrique, surtitre, titre, texte (la citation pour un avis), auteur, note, badge_note, badge_nb."""
    return _DESSINS.get(style, _magazine)(story, teintes, photo, logo, nom)


def dessiner(story: dict, style: str, teintes: dict, photo=None, logo=None, nom: str = "") -> Image.Image:
    """L'image fixe : la story une fois tout en place."""
    return composer(story, style, teintes, photo, logo, nom).image()


def en_jpeg(image: Image.Image, largeur: int = None, qualite: int = 91) -> bytes:
    if largeur and largeur < image.width:
        image = image.resize((largeur, round(image.height * largeur / image.width)), Image.LANCZOS)
    tampon = io.BytesIO()
    image.save(tampon, "JPEG", quality=qualite, optimize=True)
    return tampon.getvalue()


def en_video(scene: Scene, largeur: int = LARGEUR, duree: float = DUREE, images_par_seconde: int = IMAGES_PAR_SECONDE) -> bytes:
    """MP4 (H.264 + piste son muette, format accepte par Instagram) de la scene animee."""
    from .montage_video import FFMPEG
    if largeur < scene.largeur:
        scene = scene.reduite(largeur / scene.largeur)
    with tempfile.TemporaryDirectory() as dossier:
        sortie = os.path.join(dossier, "story.mp4")
        commande = [
            FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{scene.largeur}x{scene.hauteur}", "-r", str(images_par_seconde), "-i", "-",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-threads", "2", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
            "-c:a", "aac", "-b:a", "96k", "-t", f"{duree:.2f}", "-movflags", "+faststart", sortie,
        ]
        with open(os.path.join(dossier, "erreurs.txt"), "w+b") as erreurs:
            processus = subprocess.Popen(commande, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=erreurs)
            try:
                for i in range(int(duree * images_par_seconde)):
                    processus.stdin.write(scene.image(i / images_par_seconde).tobytes())
                processus.stdin.close()
            except (BrokenPipeError, OSError):
                pass
            try:
                processus.wait(timeout=180)
            except subprocess.TimeoutExpired:
                processus.kill()
                processus.wait()
            erreurs.seek(0)
            message = erreurs.read().decode("utf-8", "replace")[-300:]
        if processus.returncode != 0 or not os.path.exists(sortie):
            raise RuntimeError(f"Video de la story impossible : {message or 'ffmpeg a echoue.'}")
        with open(sortie, "rb") as fichier:
            return fichier.read()
