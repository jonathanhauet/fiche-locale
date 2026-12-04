"""
Affiche de marque pour « Programmer une periode » (demande de Jonathan, 04/12/2026 : des images mises en page comme les publicites AssoRH) :
photo en haut, logo sur sa pastille, surtitre, titre en deux couleurs, texte, atouts, bouton et site, aux couleurs, polices, logo et decor
de la charte du client. Dessinee par le code (Pillow), jamais par une IA d'images : le logo et les textes restent exacts.
Contenu : les champs du modele « annonce » (voir modeles_visuels).
"""

from PIL import Image, ImageDraw, ImageOps

from . import carrousel_visuel as cv
from .modeles_visuels import _contraste, _lisible, _pastilles

LARGEUR, MARGE = 1080, 72
HAUTEURS = {"1:1": 1080, "4:5": 1350}
HAUTEUR_PHOTO = {1080: 470, 1350: 600}
HAUTEUR_BOUTON = 80
FONDS = {"clair": "Fond clair", "plein": "Fond à la couleur de la marque"}


def _couleurs(p: dict, marque: tuple) -> tuple:
    """(titre, suite du titre, texte courant) : toujours lisibles sur le fond."""
    fond = p["fond"]
    clair = cv._luminance(fond) > 0.5
    titre = marque if clair and _contraste(marque, fond) >= 7 else p["texte"]
    accent = _lisible(p["accent2"], fond)
    if _contraste(accent, titre) < 1.6:
        titre = p["texte"]
        accent = _lisible(marque if clair else p["accent"], fond)
    return titre, accent, _lisible(p["doux"], fond)


def _message(d, element: dict, y: float, echelle: float, titre_base: int, couleurs: tuple, p: dict, dessiner: bool) -> float:
    """Surtitre, titre en deux couleurs, texte et atouts a partir de y ; renvoie le bas du bloc (dessiner=False : mesure seulement)."""
    couleur_titre, accent, corps = couleurs
    zone = LARGEUR - 2 * MARGE

    def paragraphe(texte, style, taille, teinte, interligne):
        nonlocal y
        police = cv._police(style, max(16, int(taille * echelle)))
        for ligne in cv._lignes(d, texte, police, zone):
            if dessiner:
                d.text((MARGE, y), ligne, font=police, fill=teinte)
            y += police.size * interligne

    if element.get("surtitre"):
        paragraphe(element["surtitre"].upper(), "gras", 26, accent, 1.3)
        y += 18 * echelle
    for champ, teinte in (("titre", couleur_titre), ("titre_accent", accent)):
        if element.get(champ):
            paragraphe(element[champ], "gras", titre_base, teinte, 1.1)
    if element.get("texte"):
        y += 26 * echelle
        paragraphe(element["texte"], "normal", 31, corps, 1.32)

    atouts = _pastilles(element.get("pastilles", ""))
    if atouts:
        police = cv._police("gras", max(16, int(25 * echelle)))
        haut = int(police.size * 2.05)
        clair = cv._luminance(p["fond"]) > 0.5
        fond_atout = (255, 255, 255) if clair else cv._melange(p["fond"], p["texte"], 0.14)
        y += 28 * echelle
        x = MARGE
        for atout in atouts:
            largeur = int(d.textlength(atout, font=police)) + 40
            if x > MARGE and x + largeur > LARGEUR - MARGE:
                x, y = MARGE, y + haut + 12
            if dessiner:
                d.rounded_rectangle((x, y, x + largeur, y + haut), radius=haut // 2, fill=fond_atout)
                d.text((x + 20, y + haut / 2), atout, font=police, fill=p["texte"], anchor="lm")
            x += largeur + 14
        y += haut
    return y


def _hauteur_logo(logo, style: str) -> int:
    """Hauteur de la pastille que dessinera cv._coller_logo."""
    ratio = min(220 / logo.width, 96 / logo.height)
    largeur, hauteur = max(1, round(logo.width * ratio)), max(1, round(logo.height * ratio))
    return (max(largeur, hauteur) if style == "cercle" else hauteur) + 36


def _fleche(d, x: float, y: float, couleur: tuple) -> None:
    """Fleche dessinee : certaines polices de charte n'ont pas le caractere."""
    d.line((x, y, x + 30, y), fill=couleur, width=4)
    d.line((x + 19, y - 10, x + 30, y), fill=couleur, width=4)
    d.line((x + 19, y + 10, x + 30, y), fill=couleur, width=4)


def dessiner(element: dict, fond_choisi: str, couleur: str, secondaires: list = None, decor: str = "auto", graine: int = 0, logo: Image.Image = None,
             photo: Image.Image = None, format_voulu: str = "4:5", logo_style: str = "pastille", logo_couleur_fond: str = "") -> Image.Image:
    """L'affiche (1080x1350 ou 1080x1080). Le texte est reduit autant que necessaire pour tenir entre le logo et le bouton."""
    hauteur = HAUTEURS.get(format_voulu, HAUTEURS["4:5"])
    marque = cv._rgb(couleur)
    p = cv._avec_secondaire(cv._palette(fond_choisi if fond_choisi in FONDS else "clair", marque), secondaires)
    fond = p["fond"]
    image = Image.new("RGB", (LARGEUR, hauteur), fond)

    bas_entete = MARGE
    if photo is not None:
        bas_photo = HAUTEUR_PHOTO[hauteur]
        image.paste(ImageOps.fit(photo.convert("RGB"), (LARGEUR, bas_photo), Image.LANCZOS, centering=(0.5, 0.35)), (0, 0))
        bas_entete = bas_photo + 40

    d = ImageDraw.Draw(image)
    style_decor = cv.style_decor_effectif(decor, graine)
    if style_decor == "bande":
        cv._bande_degradee(d, p, marque, hauteur, 16)
    elif style_decor != "aucun":
        d.rectangle((0, 0, 12, hauteur), fill=p["accent2"])

    if logo is not None:
        haut_pastille = _hauteur_logo(logo, logo_style)
        haut_logo = HAUTEUR_PHOTO[hauteur] - haut_pastille // 2 if photo is not None else MARGE
        cv._coller_logo(image, logo, haut_logo, "haut_gauche", logo_style, logo_couleur_fond, zone=(LARGEUR, hauteur, MARGE))
        bas_entete = haut_logo + haut_pastille + 34
        d = ImageDraw.Draw(image)

    haut_bouton = hauteur - MARGE - HAUTEUR_BOUTON
    couleurs = _couleurs(p, marque)
    disponible = haut_bouton - 34 - bas_entete
    titre_base = (62 if hauteur == 1080 else 74) if photo is not None else 94
    def ajuster(contenu):
        echelle = 1.0
        while echelle > 0.5 and _message(d, contenu, 0, echelle, titre_base, couleurs, p, False) > disponible:
            echelle -= 0.04
        return echelle

    echelle = ajuster(element)
    if photo is not None and echelle < 0.85 and element.get("pastilles"):          # sous une photo, les atouts cedent la place avant que le titre ne rapetisse
        element = {**element, "pastilles": ""}
        echelle = ajuster(element)
    bloc = _message(d, element, 0, echelle, titre_base, couleurs, p, False)
    _message(d, element, bas_entete + max(0, (disponible - bloc) / 2), echelle, titre_base, couleurs, p, True)

    couleur_titre = couleurs[0]
    milieu = haut_bouton + HAUTEUR_BOUTON / 2
    if element.get("bouton"):
        police = cv._police("gras", 30)
        largeur = int(d.textlength(element["bouton"], font=police)) + 30 + 16 + 72
        fond_bouton = couleur_titre
        texte_bouton = fond if _contraste(fond, fond_bouton) >= 4.5 else (255, 255, 255) if cv._luminance(fond_bouton) < 0.5 else (25, 25, 25)
        d.rounded_rectangle((MARGE, haut_bouton, MARGE + largeur, haut_bouton + HAUTEUR_BOUTON), radius=HAUTEUR_BOUTON // 2, fill=fond_bouton)
        d.text((MARGE + 36, milieu), element["bouton"], font=police, fill=texte_bouton, anchor="lm")
        _fleche(d, MARGE + largeur - 36 - 30, milieu, texte_bouton)
    if element.get("site"):
        police = cv._police("gras", 28)
        d.text((LARGEUR - MARGE, milieu), element["site"], font=police, fill=couleur_titre, anchor="rm")
    return image
