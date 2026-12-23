"""
Banniere Google (demande de Jonathan, 16/12/2026, pour Belair Anti-Nuisibles) : le visuel d'un post Google Business Profile mis en page comme une
publicite. Photo a gauche (photo du post ou photo IA sans texte), logo officiel de la charte, accroche manuscrite soulignee d'un coup de pinceau,
prestations en pastilles sombres avec leur picto (barre pour les nuisibles), bandeau sombre en bas avec 3 ou 4 atouts, liseré bleu-blanc-rouge en option.
Format 4:3 (1200 x 900), celui des posts Google. Dessinee par le code (Pillow), jamais par une IA d'images : le logo et les textes restent exacts.

Contenu : {"accroche": str, "prestations": [{"texte", "icone"}], "atouts": [{"texte", "icone"}]} (voir valider_contenu).
"""

import math
import os
import re

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import carrousel_visuel as cv
from . import illustrations, polices_client
from .modeles_visuels import _contraste

LARGEUR, HAUTEUR, MARGE = 1200, 900, 44
HAUT_BANDEAU = 150
LARGEUR_PHOTO, DEBUT_FONDU = 640, 470
FOND = (255, 255, 255)
SOMBRE = (22, 22, 22)
CADRAGES = {"gauche": 0.2, "centre": 0.5, "droite": 0.8}
MAX_PRESTATIONS, MAX_ATOUTS = 6, 4
LIMITES = {"accroche": 70, "prestation": 32, "atout": 36}
POLICE_MANUSCRITE = "Kaushan Script"                 # Google Fonts (OFL), telechargee a la demande ; a defaut, Kalam embarquee
FICHIER_MANUSCRITE_SECOURS = os.path.join(cv.DOSSIER_POLICES, "Kalam-Bold.ttf")
DRAPEAU = ((0, 85, 164), (255, 255, 255), (239, 65, 53))

# Pictos proposes a l'IA (fichiers de static/illustrations/icones) : quelques dessins propres a Fiche Locale (nuisibles, trousse) et des icones Tabler.
ICONES = {
    "nuisible-rat": "rat, souris, rongeurs, dératisation",
    "nuisible-cafard": "cafards, blattes, insectes rampants",
    "nuisible-punaise": "punaises de lit, puces",
    "nuisible-mite": "mites, papillons, insectes volants",
    "spray": "pulvérisation, traitement, désinsectisation, nettoyage",
    "trousse-secours": "désinfection, santé, hygiène",
    "droplet": "eau, humidité, plomberie",
    "flame": "chauffage, feu",
    "snowflake": "froid, climatisation",
    "bolt": "rapidité, électricité, intervention rapide",
    "clock": "horaires, disponibilité, délai",
    "calendar-check": "rendez-vous, planning",
    "users": "particuliers et professionnels, équipe",
    "user": "personne, conseiller",
    "heart-handshake": "savoir-faire, confiance, relation",
    "shield-check": "protection, sécurité",
    "medal": "expérience, qualité",
    "thumb-up": "satisfaction",
    "star": "avis clients",
    "map-pin": "zone d'intervention, adresse",
    "map": "secteur, région",
    "home": "maison, domicile, particuliers",
    "building": "immeuble, bureaux, professionnels",
    "building-store": "commerce, boutique",
    "tools": "travaux, réparation, entretien",
    "hammer": "bricolage, construction",
    "brush": "peinture, rénovation",
    "window": "fenêtres, volets, menuiserie",
    "door": "porte, entrée",
    "leaf": "nature, jardin, espaces verts",
    "plant": "plantes, végétal",
    "trees": "arbres, élagage",
    "recycle": "recyclage, débarras",
    "truck-delivery": "livraison, déplacement",
    "car": "voiture, auto",
    "file-text": "devis, document",
    "currency-euro": "prix, devis, financement",
    "phone": "appel, contact",
    "search": "diagnostic, inspection",
    "sparkles": "propreté, éclat",
    "settings": "réglage, maintenance",
    "lock": "serrurerie, sécurité",
    "key": "clés, accès",
    "bed": "chambre, literie, hôtellerie",
    "sofa": "mobilier, intérieur",
    "paw": "animaux",
    "scissors": "coupe, coiffure",
    "stethoscope": "santé, soin",
    "barbell": "sport, coaching",
    "tools-kitchen-2": "restauration, cuisine",
    "circle-check": "validé, inclus",
}
ICONE_DEFAUT = "circle-check"


# --------------------------------------------------------------------------- contenu

def _texte(valeur, maxi: int) -> str:
    return re.sub(r"\s+", " ", str(valeur or "")).strip()[:maxi]


def _icone(valeur) -> str:
    nom = str(valeur or "").strip()
    return nom if nom in ICONES else ICONE_DEFAUT


def valider_contenu(brut) -> dict:
    """Contenu nettoye : accroche, 1 a 6 prestations, 0 a 4 atouts (textes coupes a leur longueur maximale, pictos du catalogue seulement)."""
    brut = brut if isinstance(brut, dict) else {}

    def liste(cle, maxi, limite):
        sortie = []
        for element in brut.get(cle) or []:
            if isinstance(element, str):
                element = {"texte": element}
            if not isinstance(element, dict):
                continue
            texte = _texte(element.get("texte"), limite)
            if texte:
                sortie.append({"texte": texte, "icone": _icone(element.get("icone"))})
        return sortie[:maxi]

    return {
        "accroche": _texte(brut.get("accroche"), LIMITES["accroche"]),
        "prestations": liste("prestations", MAX_PRESTATIONS, LIMITES["prestation"]),
        "atouts": liste("atouts", MAX_ATOUTS, LIMITES["atout"]),
    }


def textes(contenu: dict) -> str:
    """Tous les textes du visuel, pour la recherche des mots a risque."""
    return " ".join([contenu.get("accroche", "")] + [e["texte"] for e in contenu.get("prestations", []) + contenu.get("atouts", [])])


# --------------------------------------------------------------------------- outils de dessin

def _manuscrite(taille: int) -> ImageFont.FreeTypeFont:
    for fichier in (polices_client.chemin(POLICE_MANUSCRITE, 400), FICHIER_MANUSCRITE_SECOURS):
        if fichier:
            try:
                return ImageFont.truetype(fichier, taille)
            except OSError:
                continue
    return cv._police("gras", taille)


def _tient(d, texte: str, police, largeur: float, lignes_max: int) -> bool:
    """Le texte tient-il en lignes_max lignes, sans mot plus large que la zone ?"""
    lignes = cv._lignes(d, texte, police, largeur)
    return len(lignes) <= lignes_max and all(d.textlength(l, font=police) <= largeur for l in lignes)


def _equilibrer(d, lignes: list, police) -> list:
    """Deux lignes de longueurs proches (jamais un mot seul sur la 2e ligne)."""
    if len(lignes) != 2:
        return lignes
    mots = " ".join(lignes).split()
    coupes = [(" ".join(mots[:k]), " ".join(mots[k:])) for k in range(1, len(mots))]
    return list(min(coupes, key=lambda c: max(d.textlength(c[0], font=police), d.textlength(c[1], font=police))))


def _lignes_ajustees(d, texte: str, police_de, taille_max: int, taille_min: int, largeur: int, lignes_max: int):
    """(police, lignes) : la plus grande taille ou le texte tient en lignes_max lignes."""
    taille = taille_max
    while True:
        police = police_de(taille)
        lignes = cv._lignes(d, texte, police, largeur)
        if (len(lignes) <= lignes_max and all(d.textlength(l, font=police) <= largeur for l in lignes)) or taille <= taille_min:
            return police, lignes[:lignes_max]
        taille -= 2


def _coup_de_pinceau(d, x0: float, x1: float, y: float, couleur: tuple, epaisseur: float) -> None:
    """Trait de pinceau legerement courbe, fin aux deux bouts."""
    pas = max(40, int(x1 - x0))
    for k in range(pas + 1):
        t = k / pas
        x = x0 + (x1 - x0) * t
        yy = y - math.sin(math.pi * t) * epaisseur * 0.9 + (t - 0.5) * epaisseur * 0.6
        rayon = epaisseur / 2 * math.sin(math.pi * t) ** 0.45
        if rayon > 0.4:
            d.ellipse((x - rayon, yy - rayon, x + rayon, yy + rayon), fill=couleur)


def _picto(nom: str, diametre: int, marque: tuple, barre: bool) -> Image.Image:
    """Picto rond : barre (cercle blanc cercle de la couleur de marque, trait en travers) ou plein (couleur de marque, icone blanche)."""
    f = 3
    grand = diametre * f
    image = Image.new("RGBA", (grand, grand), (0, 0, 0, 0))
    d = ImageDraw.Draw(image)
    if barre:
        anneau = max(3, int(grand * 0.075))
        d.ellipse((0, 0, grand - 1, grand - 1), fill=marque + (255,))
        d.ellipse((anneau, anneau, grand - 1 - anneau, grand - 1 - anneau), fill=(255, 255, 255, 255))
        cote = int(grand * 0.66)
        icone = illustrations.dessiner_icone(nom, cote, SOMBRE, 1.0, 2.0)
        image.alpha_composite(icone, ((grand - cote) // 2, (grand - cote) // 2))
        decalage = (grand / 2 - anneau) * 0.72
        centre = grand / 2
        d.line((centre - decalage, centre - decalage, centre + decalage, centre + decalage), fill=marque + (255,), width=anneau)
    else:
        d.ellipse((0, 0, grand - 1, grand - 1), fill=marque + (255,))
        cote = int(grand * 0.56)
        teinte = (255, 255, 255) if _contraste((255, 255, 255), marque) >= 3 else SOMBRE
        icone = illustrations.dessiner_icone(nom, cote, teinte, 1.0, 2.0)
        image.alpha_composite(icone, ((grand - cote) // 2, (grand - cote) // 2))
    return image.resize((diametre, diametre), Image.LANCZOS)


def _logo_pret(logo: Image.Image, largeur_max: int, hauteur_max: int) -> Image.Image:
    logo = logo.convert("RGBA")
    boite = logo.getbbox()                     # marges transparentes retirees : le logo prend toute la place prevue
    if logo.getchannel("A").getextrema()[0] == 255:          # logo opaque (fond blanc) : on rogne ses marges blanches
        boite = ImageOps.invert(logo.convert("L")).point(lambda v: 255 if v > 12 else 0).getbbox() or boite
    if boite:
        logo = logo.crop(boite)
    ratio = min(largeur_max / logo.width, hauteur_max / logo.height)
    return logo.resize((max(1, round(logo.width * ratio)), max(1, round(logo.height * ratio))), Image.LANCZOS)


def _photo_fondue(image: Image.Image, photo: Image.Image, hauteur_zone: int, cadrage: float) -> None:
    """Photo a gauche, qui se fond dans le fond clair vers la droite (la zone de texte reste nette et lisible)."""
    photo = ImageOps.fit(photo.convert("RGB"), (LARGEUR_PHOTO, hauteur_zone), Image.LANCZOS, centering=(cadrage, 0.4))
    masque = Image.new("L", (LARGEUR_PHOTO, hauteur_zone), 255)
    dm = ImageDraw.Draw(masque)
    largeur_fondu = LARGEUR_PHOTO - DEBUT_FONDU
    for x in range(DEBUT_FONDU, LARGEUR_PHOTO):
        t = (x - DEBUT_FONDU) / largeur_fondu
        dm.line((x, 0, x, hauteur_zone), fill=int(255 * (1 - t * t * (3 - 2 * t))))
    image.paste(photo, (0, 0), masque)


# --------------------------------------------------------------------------- blocs

def _pastilles(image: Image.Image, prestations: list, x0: int, x1: int, y0: int, y1: int, marque: tuple, barre: bool) -> None:
    """Prestations en pastilles sombres, sur 2 colonnes (1 s'il n'y en a que 3 ou moins et peu de place), picto qui deborde a gauche."""
    if not prestations:
        return
    d = ImageDraw.Draw(image)
    colonnes = 1 if len(prestations) <= 3 else 2
    rangees = math.ceil(len(prestations) / colonnes)
    ecart_x, ecart_y = 22, 16
    largeur_col = (x1 - x0 - ecart_x * (colonnes - 1)) / colonnes
    haut = min(76, int((y1 - y0 - ecart_y * (rangees - 1)) / rangees))
    diametre = haut + 10
    zone_texte = largeur_col - diametre - 14 - 20
    taille = 26
    while taille > 15:                         # meme taille pour toutes les pastilles : la plus grande qui tient partout en 2 lignes
        police = cv._police("gras", taille)
        if all(_tient(d, p["texte"], police, zone_texte, 2) and len(cv._lignes(d, p["texte"], police, zone_texte)) * taille * 1.15 <= haut - 8
               for p in prestations):
            break
        taille -= 1
    police = cv._police("gras", taille)
    hauteur_totale = rangees * haut + (rangees - 1) * ecart_y
    y_depart = y0 + max(0, (y1 - y0 - hauteur_totale) / 2)
    for i, prestation in enumerate(prestations):
        colonne, rangee = (i // rangees, i % rangees) if colonnes == 2 else (0, i)
        x = x0 + colonne * (largeur_col + ecart_x)
        y = y_depart + rangee * (haut + ecart_y)
        d.rounded_rectangle((x + diametre / 2, y, x + largeur_col, y + haut), radius=haut // 2, fill=SOMBRE)
        lignes = cv._lignes(d, prestation["texte"], police, zone_texte)[:2]
        interligne = taille * 1.15
        y_texte = y + haut / 2 - (len(lignes) - 1) * interligne / 2
        for ligne in lignes:
            d.text((x + diametre + 14, y_texte), ligne, font=police, fill=(255, 255, 255), anchor="lm")
            y_texte += interligne
        picto = _picto(prestation["icone"], diametre, marque, barre and prestation["icone"].startswith("nuisible-"))     # on ne barre que les nuisibles, jamais « Diagnostic » ou « Matelas »
        image.alpha_composite(picto, (int(x), int(y + haut / 2 - diametre / 2)))
        d = ImageDraw.Draw(image)


def _bandeau(image: Image.Image, atouts: list, marque: tuple, drapeau: bool) -> None:
    """Bandeau sombre du bas : un picto et 1 ou 2 lignes par atout, separes par de fins traits verticaux."""
    d = ImageDraw.Draw(image)
    haut = HAUTEUR - HAUT_BANDEAU
    d.rectangle((0, haut, LARGEUR, HAUTEUR), fill=SOMBRE)
    if drapeau:
        tiers = LARGEUR / 3
        for k, couleur in enumerate(DRAPEAU):
            d.rectangle((round(k * tiers), haut - 8, round((k + 1) * tiers), haut), fill=couleur)
    elif _contraste(marque, FOND) >= 1.5:
        d.rectangle((0, haut - 6, LARGEUR, haut), fill=marque)
    if not atouts:
        return
    teinte_icone = marque if _contraste(marque, SOMBRE) >= 3 else (255, 255, 255)
    largeur_case = (LARGEUR - 2 * MARGE) / len(atouts)
    zone = largeur_case - 36
    taille = 25
    while taille > 15:
        police = cv._police("gras", taille)
        if all(_tient(d, a["texte"], police, zone, 2) for a in atouts):
            break
        taille -= 1
    police = cv._police("gras", taille)
    cote_icone = 46
    for i, atout in enumerate(atouts):
        centre = MARGE + largeur_case * (i + 0.5)
        if i:
            x_sep = MARGE + largeur_case * i
            d.line((x_sep, haut + 30, x_sep, HAUTEUR - 30), fill=(90, 90, 90), width=2)
        lignes = cv._lignes(d, atout["texte"], police, zone)[:2]
        interligne = taille * 1.18
        bloc = cote_icone + 12 + len(lignes) * interligne
        y = haut + (HAUT_BANDEAU - bloc) / 2
        icone = illustrations.dessiner_icone(atout["icone"], cote_icone, teinte_icone, 1.0, 2.0)
        image.alpha_composite(icone, (int(centre - cote_icone / 2), int(y)))
        d = ImageDraw.Draw(image)
        y += cote_icone + 12 + interligne / 2
        for ligne in lignes:
            d.text((centre, y), ligne, font=police, fill=(255, 255, 255), anchor="mm")
            y += interligne


# --------------------------------------------------------------------------- rendu

def dessiner(contenu: dict, couleur: str, logo: Image.Image = None, photo: Image.Image = None, nom: str = "", pictos_barres: bool = False,
             drapeau: bool = False, cadrage: str = "centre") -> Image.Image:
    """La banniere (RGB, 1200 x 900). Sans photo, le texte occupe toute la largeur ; sans logo, le nom de l'entreprise le remplace."""
    contenu = valider_contenu(contenu)
    marque = cv._rgb(couleur)
    if _contraste(marque, FOND) < 2.2:          # couleur de marque trop pale pour les pictos et le soulignement : on fonce
        marque = cv._melange(marque, SOMBRE, 0.45)
    image = Image.new("RGBA", (LARGEUR, HAUTEUR), FOND + (255,))
    bas_zone = HAUTEUR - HAUT_BANDEAU
    if photo is not None:
        rgb = image.convert("RGB")
        _photo_fondue(rgb, photo, bas_zone, CADRAGES.get(cadrage, 0.5))
        image = rgb.convert("RGBA")
        x0, x1 = LARGEUR_PHOTO - 40, LARGEUR - MARGE
    else:
        x0, x1 = MARGE + 40, LARGEUR - MARGE - 40
    d = ImageDraw.Draw(image)
    largeur = x1 - x0
    centre = (x0 + x1) / 2
    y = MARGE

    if logo is not None:
        pret = _logo_pret(logo, min(440, largeur), 170 if contenu["prestations"] else 230)
        image.alpha_composite(pret, (int(centre - pret.width / 2), y))
        y += pret.height + 22
    elif nom:
        police, lignes = _lignes_ajustees(d, nom, lambda t: cv._police("gras", t), 64, 30, largeur, 2)
        for ligne in lignes:
            d.text((centre, y), ligne, font=police, fill=SOMBRE, anchor="ma")
            y += police.size * 1.1
        y += 18
    d = ImageDraw.Draw(image)

    if contenu["accroche"]:
        police, lignes = _lignes_ajustees(d, contenu["accroche"], _manuscrite, 58, 30, largeur - 10, 2)
        lignes = _equilibrer(d, lignes, police)
        interligne = police.size * 1.18
        for ligne in lignes:
            d.text((centre, y + interligne / 2), ligne, font=police, fill=SOMBRE, anchor="mm")
            y += interligne
        large = min(largeur * 0.8, max(d.textlength(l, font=police) for l in lignes) * 0.95)
        _coup_de_pinceau(d, centre - large / 2, centre + large / 2, y + 14, marque, 10)
        y += 44

    x_pastilles = LARGEUR_PHOTO - 130 if photo is not None else x0      # les pastilles ont leur propre fond sombre : elles peuvent empieter sur le fondu de la photo
    _pastilles(image, contenu["prestations"], x_pastilles, x1, int(y + 6), bas_zone - 34, marque, pictos_barres)
    _bandeau(image, contenu["atouts"], marque, drapeau)
    return image.convert("RGB")
