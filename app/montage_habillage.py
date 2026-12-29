"""
Habillages nommés du montage d'une vidéo face caméra (demande et accord de Jonathan, 29/12/2026), pour le format vertical.

« Vitrine » : un fond clair du début à la fin, la personne détourée dans un cadre arrondi d'où sa tête dépasse, un objet en 3D qui illustre ce qu'elle dit
(bibliothèque `app/bibliotheque_video/objets`, images créées une fois puis réutilisées), les mots qui apparaissent quand ils sont dits, les mots forts en
italique de couleur.

« Preuve » : la personne en plein écran, un titre lisible sans le son au début, la fiche Google redessinée avec ses vraies données (nom, note, horaires,
photos) au moment où elle en parle, entourée d'un trait rouge à la main, et les mots au fil de la voix.

C'est une seconde passe, comme titre_derriere.py : le montage normal est d'abord rendu (coupes, cadrage, son, musique) sans sous-titres ni effets, puis chaque
image est recomposée ici. Le détourage (MODNet) tourne sur le serveur : aucune image ne part chez un tiers et le visage n'est jamais modifié.
"""

import math
import os
import queue
import re
import subprocess
import threading
import unicodedata

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import titre_derriere

DOSSIER_APP = os.path.dirname(os.path.abspath(__file__))
OBJETS = os.path.join(DOSSIER_APP, "bibliotheque_video", "objets")
POLICES = os.path.join(DOSSIER_APP, "static", "polices")
L, H, FPS = 1080, 1920, 25
TAILLE_MASQUE = (288, 512)                     # multiples de 32 (MODNet) ; 384 x 672 ne donne pas mieux a l'oeil et prend deux fois plus de temps
STYLES = {"vitrine": "Vitrine", "preuve": "Preuve"}
DUREE_MAX = {"vitrine": 65.0, "preuve": 300.0}          # « Vitrine » detoure la personne sur toute la video : limitee a une minute
ENCRE, BLANC, GRIS = (13, 22, 44), (255, 255, 255), (112, 120, 140)
JAUNE, ROUGE = (255, 196, 12), (226, 52, 40)

# mot dit (debut du mot, sans accents) -> objet de la bibliotheque / element de la fiche
MOTS_OBJETS = (
    ("horloge", ("horaire", "heure", "ouvert", "fermet", "minute", "rapid", "delai", "temps", "soir", "matin", "dimanche", "urgence")),
    ("appareil", ("photo", "image", "video", "visuel")),
    ("etoile", ("avis", "note", "etoile", "satisf", "recommand", "confiance")),
    ("repere", ("adresse", "carte", "maps", "quartier", "ville", "itineraire", "proche", "pres", "secteur", "zone")),
    ("loupe", ("cherch", "recherch", "google", "trouv", "verifi", "test", "internet", "site")),
    ("boutique", ("boutique", "commerce", "magasin", "entreprise", "fiche", "etablissement", "restaurant", "salon", "activite")),
)
MOTS_FICHE = (("horaires", ("horaire", "heure", "ouvert", "fermet")), ("photos", ("photo", "image")), ("avis", ("avis", "note", "etoile")),
              ("nom", ("fiche", "google", "cherch", "recherch", "trouv")))


class ErreurHabillage(RuntimeError):
    pass


def couleur_lisible(accent) -> tuple:
    """La couleur de la charte si elle se lit sur fond clair et porte du texte blanc (contraste d'au moins 3), sinon un bleu soutenu."""
    accent = tuple(int(c) for c in tuple(accent)[:3])
    r, v, b = (c / 255 / 12.92 if c <= 10 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in accent)
    return accent if 1.05 / (0.2126 * r + 0.7152 * v + 0.0722 * b + 0.05) >= 3 else (26, 115, 232)


def normal(mot: str) -> str:
    sans = unicodedata.normalize("NFKD", str(mot)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", sans)


def trouver(mot: str, table: tuple):
    m = normal(mot)
    for nom, racines in table:
        if any(m.startswith(r) for r in racines):
            return nom
    return None


def refus(style: str, format_sortie: str, duree: float, mots: list) -> str:
    """"" quand ce montage peut recevoir l'habillage, sinon la raison a afficher."""
    if style not in STYLES:
        return "Habillage inconnu."
    if format_sortie != "vertical":
        return f"Le style « {STYLES[style]} » n'existe qu'au format vertical."
    if duree > DUREE_MAX[style]:
        return (f"Le style « {STYLES[style]} » est limité aux vidéos de {int(DUREE_MAX[style] // 60)} minute{'s' if DUREE_MAX[style] >= 120 else ''}"
                f" (celle-ci dure {int(duree)} secondes)." + (" « Preuve » accepte les vidéos plus longues." if style == "vitrine" else ""))
    if not mots:
        return f"Le style « {STYLES[style]} » a besoin de la transcription de la voix, et aucune parole n'a été repérée."
    return indisponible(style)


def sons_des_plans(style: str, mots: list, duree: float, titre: str) -> list:
    """[(instant, nom du bruitage)] : un son quand le cadre change de place ou qu'un objet, une carte arrive."""
    plans = plans_de(mots, duree)
    geos = placer(plans, titre) if style == "vitrine" else []
    sons_ = [(0.15, "impact")] if titre else []
    for i, plan in enumerate(plans):
        if style == "preuve":
            if plan["fiche"]:
                sons_.append((max(plan["debut"], plan["fiche"][1] - 0.15), "pop"))
        elif i:
            if geos[i] is not geos[i - 1]:
                sons_.append((plan["debut"], "whoosh"))
            elif plan["objet"] or plan["fiche"]:
                sons_.append((plan["debut"] + 0.05, "pop"))
    gardes, dernier = [], -1.0
    for t, nom in sorted(sons_):
        if t - dernier >= 0.5:
            gardes.append((round(t, 3), nom))
            dernier = t
    return gardes[:80]


def indisponible(style: str) -> str:
    """"" quand l'habillage est possible sur ce serveur, sinon la raison."""
    if style not in STYLES:
        return "Habillage inconnu."
    if style == "vitrine":
        return titre_derriere.indisponible()
    return ""


# --------------------------------------------------------------------------- petits outils de dessin

_cache = {}


def borne(x):
    return max(0.0, min(1.0, x))


def expo(x):
    return 0.0 if x <= 0 else 1.0 if x >= 1 else 1 - 2 ** (-10 * x)


def ressort(t):
    return 0.0 if t <= 0 else 1 - math.exp(-9 * t) * math.cos(13 * t)


def police(nom: str, taille: int):
    cle = ("p", nom, taille)
    if cle not in _cache:
        _cache[cle] = ImageFont.truetype(os.path.join(POLICES, nom), taille)
    return _cache[cle]


def texte(t: str, taille: int, couleur: tuple, nom: str = "Poppins-Bold.ttf") -> Image.Image:
    cle = ("t", t, taille, couleur, nom)
    if cle not in _cache:
        f = police(nom, max(8, int(taille)))
        asc, desc = f.getmetrics()
        im = Image.new("RGBA", (int(f.getlength(t)) + 20, asc + desc + 20), couleur + (0,))
        ImageDraw.Draw(im).text((10, 10), t, font=f, fill=couleur + (255,))
        _cache[cle] = im
    return _cache[cle]


def italique(t: str, taille: int, couleur: tuple) -> Image.Image:
    """DM Serif n'a pas d'italique fournie : on la penche."""
    cle = ("i", t, taille, couleur)
    if cle not in _cache:
        droit = texte(t, taille, couleur, "DMSerifDisplay-Regular.ttf")
        pente = 0.2
        l, h = droit.width + int(pente * droit.height), droit.height
        a = droit.getchannel("A").transform((l, h), Image.AFFINE, (1, pente, -pente * h * 0.85, 0, 1, 0), resample=Image.BICUBIC)
        im = Image.new("RGBA", (l, h), couleur + (255,))
        im.putalpha(a)
        _cache[cle] = im.crop((a.getbbox()[0] - 8 if a.getbbox() else 0, 0, (a.getbbox()[2] if a.getbbox() else l) + 8, h))
    return _cache[cle]


def poser(image, couche, cx, cy, echelle=1.0, alpha=1.0):
    if alpha <= 0.01 or echelle <= 0.02:
        return
    if abs(echelle - 1) > 0.002:
        couche = couche.resize((max(1, int(couche.width * echelle)), max(1, int(couche.height * echelle))), Image.BICUBIC)
    masque = couche.getchannel("A")
    if alpha < 0.99:
        masque = masque.point(lambda v: int(v * alpha))
    image.paste(couche, (int(cx - couche.width / 2), int(cy - couche.height / 2)), masque)


def ombre(couche, force=80, flou=22):
    cle = ("o", id(couche), force)
    if cle not in _cache:
        a = Image.new("L", (couche.width + 120, couche.height + 120), 0)
        a.paste(couche.getchannel("A"), (60, 82))
        o = Image.new("RGBA", a.size, (30, 45, 95, 0))
        o.putalpha(a.filter(ImageFilter.GaussianBlur(flou)).point(lambda v: v * force // 255))
        _cache[cle] = o
    return _cache[cle]


def surgir(image, couche, cx, cy, t, angle=0.0, flotte=0.0):
    """La couche arrive avec un leger depassement, son ombre avec elle."""
    k = ressort(t)
    if k <= 0.03:
        return
    cy += flotte * math.sin(t * 2.6)
    o = ombre(couche)
    if angle:
        couche, o = couche.rotate(angle, resample=Image.BICUBIC, expand=True), o.rotate(angle, resample=Image.BICUBIC, expand=True)
    a = borne(t / 0.07)
    poser(image, o, cx, cy, 0.35 + 0.65 * k, a)
    poser(image, couche, cx, cy, 0.35 + 0.65 * k, a)


def arrondie(largeur: int, hauteur: int, rayon: int, couleur=(255, 255, 255, 255)) -> Image.Image:
    cle = ("r", largeur, hauteur, rayon, couleur)
    if cle not in _cache:
        im = Image.new("RGBA", (largeur * 2, hauteur * 2), (0, 0, 0, 0))
        ImageDraw.Draw(im).rounded_rectangle((0, 0, largeur * 2 - 1, hauteur * 2 - 1), radius=rayon * 2, fill=couleur)
        _cache[cle] = im.resize((largeur, hauteur), Image.LANCZOS)
    return _cache[cle]


def bandeau(t: str, taille: int, fond: tuple, encre: tuple, largeur_max: int = 1000) -> Image.Image:
    cle = ("b", t, taille, fond, encre)
    if cle not in _cache:
        c = italique(t, taille, encre)
        while c.width + 56 > largeur_max and taille > 40:
            taille -= 6
            c = italique(t, taille, encre)
        im = Image.new("RGBA", (c.width + 56, int(taille * 1.3)), fond + (255,))
        im.alpha_composite(c, (28, max(0, (im.height - c.height) // 2)))
        _cache[cle] = im
    return _cache[cle]


def objet(nom: str, taille: int):
    cle = ("obj", nom, taille)
    if cle not in _cache:
        chemin = os.path.join(OBJETS, f"{nom}.png")
        if not os.path.exists(chemin):
            _cache[cle] = None
        else:
            im = Image.open(chemin).convert("RGBA")
            e = taille / max(im.size)
            _cache[cle] = im.resize((int(im.width * e), int(im.height * e)), Image.LANCZOS)
    return _cache[cle]


# --------------------------------------------------------------------------- le decoupage en plans

def mots_de(phrases: list, chronometres) -> list:
    """[{"texte", "debut", "fin"}] de tout le montage (les mots sans lettre ni chiffre sont colles au precedent)."""
    mots = []
    for phrase in phrases:
        for m in chronometres(phrase):
            if mots and not normal(m["texte"]):
                mots[-1] = {**mots[-1], "texte": mots[-1]["texte"] + " " + m["texte"], "fin": m["fin"]}
            else:
                mots.append(dict(m))
    return mots


def plans_de(mots: list, duree: float) -> list:
    """Un plan par idee : on coupe a la fin d'une phrase ou d'une proposition, sans plan de moins de 1,1 s ni de plus de 3,6 s."""
    plans, courant = [], []
    for i, m in enumerate(mots):
        courant.append(m)
        suivant = mots[i + 1] if i + 1 < len(mots) else None
        longueur = m["fin"] - courant[0]["debut"]
        fin_idee = m["texte"].rstrip().endswith((".", "?", "!", ":", ";", "…")) or (suivant is not None and suivant["debut"] - m["fin"] > 0.45)
        # « vos horaires, vos photos, vos avis » : chaque chose citee a son plan, son objet et sa carte
        ici = next((o for o in (trouver(x["texte"], MOTS_OBJETS) for x in courant) if o), None)
        apres = next((o for o in (trouver(x["texte"], MOTS_OBJETS) for x in mots[i + 1:i + 3]) if o), None)
        nouvelle_chose = m["texte"].endswith(",") and longueur >= 0.3 and ici and apres and ici != apres
        if suivant is None or nouvelle_chose or (fin_idee and longueur >= 0.55) or (m["texte"].endswith(",") and longueur >= 1.8) or suivant["fin"] - courant[0]["debut"] > (4.4 if suivant["texte"].rstrip().endswith((".", "?", "!")) else 3.6):
            plans.append({"mots": courant, "debut": courant[0]["debut"]})
            courant = []
    for i, plan in enumerate(plans):
        plan["debut"] = 0.0 if i == 0 else max(0.0, plan["debut"] - 0.08)
    for i, plan in enumerate(plans):
        plan["fin"] = plans[i + 1]["debut"] if i + 1 < len(plans) else duree
        plan["objet"] = next((o for o in (trouver(m["texte"], MOTS_OBJETS) for m in plan["mots"]) if o), None)
        plan["fiche"] = next(((e, m["debut"]) for e, m in ((trouver(m["texte"], MOTS_FICHE), m) for m in plan["mots"]) if e), None)
    return plans


def groupes(mots: list, maximum: int = 17) -> list:
    """Lignes de sous-titres courtes : [[mot, ...], ...]."""
    lignes, ligne = [], []
    for m in mots:
        essai = " ".join(x["texte"] for x in ligne + [m])
        if ligne and (len(essai) > maximum or ligne[-1]["texte"].endswith((".", "?", "!"))):
            lignes.append(ligne)
            ligne = []
        ligne.append(m)
    return lignes + ([ligne] if ligne else [])


def lignes_visibles(plan: dict, ts: float, nombre: int = 2) -> list:
    """Les `nombre` lignes a l'ecran a l'instant ts : par paires, la suivante remplace la precedente."""
    if "lignes" not in plan:
        plan["lignes"] = groupes(plan["mots"])
    lignes = plan["lignes"]
    dites = [i for i, l in enumerate(lignes) if l[0]["debut"] <= ts + 0.03]
    if not dites:
        return []
    paire = dites[-1] // nombre * nombre
    return lignes[paire:paire + nombre]


def est_fort(mot: str, forts: set) -> bool:
    return normal(mot) in forts or (trouver(mot, MOTS_OBJETS) is not None and len(normal(mot)) > 3)


def phrase_claire(image, lignes: list, ts: float, cy: float, taille: int, forts: set, accent: tuple):
    """Sous-titres de « Vitrine » : chaque mot monte quand il est dit, les mots forts en italique de couleur."""
    if not lignes:
        return
    y = cy - (len(lignes) - 1) * taille * 0.72
    for ligne in lignes:
        couches = []
        for m in ligne:
            fort = est_fort(m["texte"], forts)
            couches.append((italique(m["texte"], int(taille * 1.2), accent) if fort else texte(m["texte"], taille, ENCRE), fort, m["debut"]))
        largeurs = [c.width - (16 if fort else 20) for c, fort, _ in couches]
        espace = taille * 0.26
        total = sum(largeurs) + espace * (len(couches) - 1)
        k = min(1.0, 1000 / total)
        x = L / 2 - total * k / 2
        for (c, fort, debut), l in zip(couches, largeurs):
            a = expo((ts - debut + 0.03) / 0.22)
            if a > 0:
                poser(image, c, x + l * k / 2, y + (1 - a) * 34, k, borne((ts - debut + 0.03) / 0.08))
            x += (l + espace) * k
        y += taille * 1.45


def titre_en_deux(titre: str) -> tuple:
    """(debut en droit, fin en italique sur un bandeau)."""
    mots = titre.split()
    if len(mots) < 3:
        return "", titre
    coupe = max(1, len(mots) // 2)
    for i, m in enumerate(mots[:-1]):
        if m.endswith((":", ",", "?", ".")):
            coupe = i + 1
    return " ".join(mots[:coupe]).rstrip(":,"), " ".join(mots[coupe:])


# --------------------------------------------------------------------------- Vitrine

BAS = (1185, 120, 960, 2000, 0.80, 112)          # haut, gauche, droite, bas, echelle, depassement de la tete
MILIEU = (350, 100, 980, 1500, 0.90, 108)
SERRE = (350, 100, 980, 1500, 1.04, 108)
ADRESSE = re.compile(r"[\w-]+\.(?:fr|com|be|net|org|eu|io)\b", re.I)


def fond_clair() -> Image.Image:
    if "fond" not in _cache:
        petit = Image.new("RGB", (270, 480), (238, 242, 251))
        d = ImageDraw.Draw(petit)
        d.ellipse((60, -130, 410, 220), fill=(214, 228, 255))
        d.ellipse((-160, 250, 160, 570), fill=(255, 243, 214))
        for x in range(-480, 300, 74):
            d.line((x, 0, x + 270, 480), fill=(248, 250, 255), width=14)
        _cache["fond"] = petit.filter(ImageFilter.GaussianBlur(13)).resize((L, H), Image.BICUBIC)
    return _cache["fond"].copy()


def _cadre(g, haut, d, bas, y0, y1):
    """(masque de la carte, zone ou la personne se voit, ombre) pour une place du cadre ; garde en memoire."""
    cle = ("cadre", g, haut, d, bas, y0)
    if cle not in _cache:
        carte = Image.new("L", (L, H), 0)
        ImageDraw.Draw(carte).rounded_rectangle([g, haut, d, bas], radius=64, fill=255)
        ombre_ = Image.new("L", (L // 4, H // 4), 0)
        ImageDraw.Draw(ombre_).rounded_rectangle([g // 4, (haut + 26) // 4, d // 4, bas // 4], radius=16, fill=90)
        zone = carte.crop((g, y0, d, y1))
        ImageDraw.Draw(zone).rectangle([0, 0, d - g, haut + 70 - y0], fill=255)
        if len(_cache) > 600:                  # les glissements du cadre creent beaucoup de places
            for k in [k for k in _cache if k[0] == "cadre"]:
                del _cache[k]
        _cache[cle] = (carte, zone, ombre_.filter(ImageFilter.GaussianBlur(9)).resize((L, H), Image.BILINEAR))
    return _cache[cle]


def cadre_personne(image, video, masque, geo, tete: float, accent: tuple):
    """La personne detouree dans un cadre arrondi a la couleur d'accent, la tete qui depasse par le haut."""
    haut, g, d, bas, s, sort = geo
    haut, g, d, bas, sort = int(haut), int(g), int(d), int(bas), int(sort)
    y0, y1 = max(0, haut - sort - 60), min(H, bas)
    carte, zone, ombre_ = _cadre(g, haut, d, bas, y0, y1)
    image.paste((35, 60, 130), (0, 0), ombre_)
    cle = ("aplat", accent)
    if cle not in _cache:
        sombre = tuple(int(c * 0.6) for c in accent)
        clair = tuple(int(c + (255 - c) * 0.25) for c in accent)
        m = Image.radial_gradient("L").resize((L * 2, H)).crop((L // 2, 0, L // 2 + L, H))
        _cache[cle] = Image.composite(Image.new("RGB", (L, H), sombre), Image.new("RGB", (L, H), clair), m)
    image.paste(_cache[cle], (0, 0), carte)
    # seule la partie visible est agrandie (c'est ce qui coute le plus) ; le masque reste a sa petite taille
    x_src, y_src = g / s + 540 - 540 / s, y0 / s + tete - (haut - sort) / s
    fx, fy = masque.width / L, masque.height / H
    qui = video.transform((d - g, y1 - y0), Image.AFFINE, (1 / s, 0, x_src, 0, 1 / s, y_src), resample=Image.BILINEAR)
    alpha = masque.transform((d - g, y1 - y0), Image.AFFINE, (fx / s, 0, x_src * fx, 0, fy / s, y_src * fy), resample=Image.BILINEAR)
    alpha = alpha.point(lambda v: 0 if v < 70 else 255 if v > 190 else int((v - 70) * 255 / 120))
    image.paste(qui, (g, y0), ImageChops.multiply(alpha, zone))


def placer(plans: list, titre: str) -> list:
    """Place du cadre et objet de chaque plan : jamais le meme objet deux fois de suite, et le cadre change quand rien n'illustre."""
    geos, precedent = [], None
    for i, plan in enumerate(plans):
        if plan["objet"] == precedent and not plan["fiche"]:
            plan["objet"] = None
        precedent = plan["objet"] or precedent
        if i == 0:
            plan["objet"] = plan["objet"] or "loupe"
            geo = BAS
        elif (plan["fiche"] and plan["fiche"][0] != "nom") or (plan["objet"] and not (len(geos) >= 3 and all(x is BAS for x in geos[-3:]))):
            geo = BAS
        else:
            geo = SERRE if geos[-1] is MILIEU else MILIEU
        geos.append(geo)
    return geos


def image_vitrine(etat: dict, video: Image.Image, masque: Image.Image, ts: float) -> Image.Image:
    plans = etat["plans"]
    i = max(k for k, p in enumerate(plans) if ts >= p["debut"] - 0.001)
    plan = plans[i]
    t = ts - plan["debut"]
    place = etat["geos"][i]
    q = expo(t / 0.24)
    avant = etat["geos"][i - 1] if i else place
    geo = tuple(a + (b - a) * q for a, b in zip(avant, place))
    image = fond_clair()
    cadre_personne(image, video, masque, geo, etat["tete"], etat["accent"])
    accroche = i == 0 and etat["titre"]
    if accroche:
        debut, fin = titre_en_deux(etat["titre"])
        a = expo((t + 0.12) / 0.25)
        if debut:
            c = texte(debut, 92, ENCRE)
            poser(image, c, L / 2, 130 - (1 - a) * 60, min(1.0, 1000 / c.width))
        surgir(image, bandeau(fin, 112, etat["accent"], BLANC), L / 2, 285, t + 0.1, angle=-2)
    # le mot fort en tres grand quand aucun objet n'occupe le haut, et l'adresse d'un site dans une pastille : retires des sous-titres
    if "lignes" not in plan:
        adresse = next((m for m in plan["mots"] if ADRESSE.search(m["texte"])), None)
        geant = None
        if not plan["objet"] and not adresse:
            geant = next((m for m in plan["mots"] if normal(m["texte"]) in etat["forts"] and len(normal(m["texte"])) > 3), None)
        plan["adresse"], plan["geant"] = adresse, geant
        plan["lignes"] = groupes([m for m in plan["mots"] if m is not adresse and m is not geant])
    geant, adresse = plan["geant"], plan["adresse"]
    nom = plan["objet"]
    carte = None
    if plan["fiche"] and plan["fiche"][0] != "nom" and etat["fiche"] and place is BAS and not accroche and ts >= plan["fiche"][1] - 0.15:
        carte = carte_fiche(plan["fiche"][0], etat["fiche"])[0]
    lignes = lignes_visibles(plan, ts) if etat["sous_titres"] else []
    if place is BAS:
        if nom:
            o = objet(nom, 300 if carte is not None else 340 if accroche else 560)
            if o is not None:
                surgir(image, o, L / 2, 225 if carte is not None else 575 if accroche else 470, t + 0.05, flotte=10)
        if carte is not None:
            surgir(image, carte, L / 2, 580, ts - plan["fiche"][1] + 0.15)
        y = 925 if accroche else 915 if (nom or carte is not None) else 700
        phrase_claire(image, lignes, ts, y, 90, etat["forts"], etat["accent"])
        if adresse and ts >= adresse["debut"] - 0.05:
            surgir(image, pastille(adresse["texte"].strip(" .,!?"), 72), L / 2, 480, ts - adresse["debut"] + 0.05)
    else:
        phrase_claire(image, lignes, ts, 1690, 96, etat["forts"], etat["accent"])
        if geant and ts >= geant["debut"] - 0.05:
            c = italique(geant["texte"].strip(" .,!?:;"), 190, etat["accent"])
            if c.width > 1000:
                c = italique(geant["texte"].strip(" .,!?:;"), int(190 * 1000 / c.width), etat["accent"])
            surgir(image, c, L / 2, 135, ts - geant["debut"] + 0.05)
        elif adresse and ts >= adresse["debut"] - 0.05:
            surgir(image, pastille(adresse["texte"].strip(" .,!?"), 72), L / 2, 160, ts - adresse["debut"] + 0.05)
        elif nom:
            o = objet(nom, 270)
            if o is not None:
                surgir(image, o, 900 if i % 2 else 180, 210, t + 0.05, angle=-8 if i % 2 else 8, flotte=10)
    return image


def pastille(t: str, taille: int) -> Image.Image:
    cle = ("pastille", t, taille)
    if cle not in _cache:
        c = texte(t, taille, BLANC)
        im = arrondie(c.width + 90, int(taille * 2.0), int(taille), ENCRE + (255,)).copy()
        im.alpha_composite(c, (45, (im.height - c.height) // 2))
        if im.width > 1000:
            im = im.resize((1000, int(im.height * 1000 / im.width)), Image.LANCZOS)
        _cache[cle] = im
    return _cache[cle]


# --------------------------------------------------------------------------- Preuve

def ellipse_main(image, cx, cy, rx, ry, p):
    """Entoure d'un trait rouge a la main, qui se dessine (p de 0 a 1)."""
    if p <= 0:
        return
    points = []
    for i in range(int(64 * min(1.0, p)) + 1):
        a = -2.3 + i / 64 * 2 * math.pi * 1.09
        r = 1.0 + 0.05 * math.sin(a * 2.1 + 1.0) + 0.04 * i / 64
        points.append((cx + rx * r * math.cos(a), cy + ry * r * math.sin(a)))
    if len(points) > 1:
        ImageDraw.Draw(image).line(points, fill=ROUGE, width=9, joint="curve")


def etoiles(dessin, x, y, rayon, note):
    for i in range(5):
        cx = x + i * rayon * 2.2
        pts = [(cx + (rayon if k % 2 == 0 else rayon * 0.45) * math.sin(k * math.pi / 5), y - (rayon if k % 2 == 0 else rayon * 0.45) * math.cos(k * math.pi / 5)) for k in range(10)]
        dessin.polygon(pts, fill=(251, 188, 4) if i + 0.5 <= note else (218, 220, 224))


def carte_fiche(element: str, fiche: dict):
    """(carte, (x, y, rx, ry) a entourer) dessinee avec les vraies donnees de la fiche, ou (None, None) quand la donnee manque."""
    cle = ("fiche", element, id(fiche))
    if cle in _cache:
        return _cache[cle]
    note, total = fiche.get("note"), fiche.get("total")
    resultat = (None, None)
    if element == "nom" and fiche.get("nom"):
        c = arrondie(940, 300 if note else 220, 40).copy()
        n = texte(fiche["nom"], 62, (32, 33, 36))
        if n.width > 860:
            n = n.resize((860, int(n.height * 860 / n.width)), Image.LANCZOS)
        c.alpha_composite(n, (40, 30))
        y = 130
        if note:
            valeur = f"{note:.1f}".replace(".", ",")
            c.alpha_composite(texte(valeur, 46, (32, 33, 36), "Poppins-Regular.ttf"), (40, y))
            etoiles(ImageDraw.Draw(c), 160, y + 40, 22, note)
            c.alpha_composite(texte(f"({total})", 46, (95, 99, 104), "Poppins-Regular.ttf"), (405, y))
            y += 80
        if fiche.get("categorie"):
            c.alpha_composite(texte(fiche["categorie"], 40, (95, 99, 104), "Poppins-Regular.ttf"), (40, y))
        resultat = (c, (300, 170, 290, 50) if note else (460, 80, 440, 62))
    elif element == "horaires" and fiche.get("horaires"):
        jours = fiche["horaires"][:4]
        c = arrondie(940, 120 + 90 * len(jours), 40).copy()
        c.alpha_composite(texte("Horaires", 52, (32, 33, 36)), (40, 24))
        for k, (jour, heures) in enumerate(jours):
            c.alpha_composite(texte(jour, 46, (32, 33, 36), "Poppins-Regular.ttf"), (40, 110 + 90 * k))
            h = texte(heures, 46, (32, 33, 36), "Poppins-Regular.ttf")
            c.alpha_composite(h, (900 - h.width, 110 + 90 * k))
        h = texte(jours[0][1], 46, (32, 33, 36), "Poppins-Regular.ttf")
        resultat = (c, (900 - h.width // 2, 110 + h.height // 2, h.width // 2 + 26, 46))
    elif element == "photos" and fiche.get("photos"):
        vignettes = fiche["photos"][:3]
        c = arrondie(940, 400, 40).copy()
        c.alpha_composite(texte("Photos", 52, (32, 33, 36)), (40, 20))
        for k, photo in enumerate(vignettes):
            e = max(276 / photo.width, 270 / photo.height)
            v = photo.convert("RGB").resize((max(276, int(photo.width * e)), max(270, int(photo.height * e))), Image.LANCZOS)
            v = v.crop(((v.width - 276) // 2, (v.height - 270) // 2, (v.width - 276) // 2 + 276, (v.height - 270) // 2 + 270))
            c.paste(v, (40 + k * 292, 105), arrondie(276, 270, 24))
        resultat = (c, None)                                   # les photos parlent d'elles-memes, sans cercle
    elif element == "avis" and note:
        c = arrondie(940, 280, 40).copy()
        valeur = f"{note:.1f}".replace(".", ",")
        c.alpha_composite(texte(valeur, 150, (32, 33, 36)), (50, 20))
        etoiles(ImageDraw.Draw(c), 440, 100, 40, note)
        a = texte(f"{total} avis Google", 50, (26, 115, 232))
        c.alpha_composite(a, (420, 160))
        resultat = (c, (420 + a.width // 2, 160 + a.height // 2, a.width // 2 + 30, 52))
    _cache[cle] = resultat
    return resultat


def sous_titres_video(image, plan: dict, ts: float, cy: float):
    """Sous-titres de « Preuve » : blancs avec une ombre, le mot en cours en jaune."""
    lignes = lignes_visibles(plan, ts, 1)
    if not lignes:
        return
    ligne = lignes[0]
    courant = max((k for k, m in enumerate(ligne) if m["debut"] <= ts + 0.03), default=0)
    couches = [texte(m["texte"], 88, JAUNE if k == courant else BLANC) for k, m in enumerate(ligne) if m["debut"] <= ts + 0.03]
    largeurs = [c.width - 20 for c in couches]
    total = sum(largeurs) + 24 * (len(couches) - 1)
    k_ = min(1.0, 1010 / max(1, total))
    x = L / 2 - total * k_ / 2
    for c, l in zip(couches, largeurs):
        cle = ("halo", id(c))
        if cle not in _cache:
            a = Image.new("L", (c.width + 40, c.height + 40), 0)
            a.paste(c.getchannel("A"), (20, 24))
            o = Image.new("RGBA", a.size, (0, 0, 0, 0))
            o.putalpha(a.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.GaussianBlur(7)).point(lambda v: min(255, v * 2) * 210 // 255))
            _cache[cle] = o
        poser(image, _cache[cle], x + l * k_ / 2, cy, k_)
        poser(image, c, x + l * k_ / 2, cy, k_)
        x += (l + 24) * k_


def image_preuve(etat: dict, video: Image.Image, ts: float) -> Image.Image:
    plans = etat["plans"]
    image = video.copy()
    if not plans:
        return image
    i = max(k for k, p in enumerate(plans) if ts >= p["debut"] - 0.001)
    plan = plans[i]
    fiche = etat["fiche"] or {}
    carte, cercle, debut_carte = None, None, 0.0
    if plan["fiche"]:
        element, instant = plan["fiche"]
        debut_carte = max(plan["debut"], instant - 0.15)
        if ts >= debut_carte:
            carte, cercle = carte_fiche(element, fiche)
    banniere_visible = bool(etat["titre"]) and ts < min(3.0, plan["fin"] if i == 0 else 3.0)
    if banniere_visible:
        debut, fin = titre_en_deux(etat["titre"])
        c = arrondie(1000, 250 if debut else 160, 36).copy()
        if debut:
            a = texte(debut, 66, ENCRE)
            poser_dans(c, a, 500, 72, 940)
            poser_dans(c, texte(fin, 66, etat["accent"]), 500, 168, 940)
        else:
            poser_dans(c, texte(fin, 66, ENCRE), 500, 80, 940)
        poser(image, c, L / 2, 230, 0.9 + 0.1 * ressort(ts + 0.15))
    if carte is not None:
        t = ts - debut_carte
        a = expo(t / 0.22)
        cy = 1530
        avec = carte.copy()
        if cercle:
            ellipse_main(avec, *cercle, expo((t - 0.25) / 0.5))
        poser(image, ombre(arrondie(*carte.size, 40)), L / 2, cy + (1 - a) * 90, 1.0, a)
        poser(image, avec, L / 2, cy + (1 - a) * 90, 0.9 + 0.1 * a, borne(a * 1.3))
        if etat["sous_titres"]:
            sous_titres_video(image, plan, ts, cy - carte.height / 2 - 95)
    elif etat["sous_titres"]:
        sous_titres_video(image, plan, ts, 1475)
    return image


def poser_dans(carte, couche, cx, cy, largeur_max):
    if couche.width > largeur_max:
        couche = couche.resize((largeur_max, int(couche.height * largeur_max / couche.width)), Image.LANCZOS)
    carte.alpha_composite(couche, (int(cx - couche.width / 2), int(cy - couche.height / 2)))


# --------------------------------------------------------------------------- la seconde passe

def _corps(a: Image.Image):
    """Zone de la personne (sans les morceaux de decor accroches au detourage), ou None. Calculee en petit : les filtres de rang sont trop lents."""
    petit = a.resize((144, 256), Image.BILINEAR).point(lambda v: 255 if v > 128 else 0)
    germe = petit.filter(ImageFilter.BoxBlur(3)).point(lambda v: 255 if v >= 250 else 0)      # retire les attaches fines
    x = next((x for x in (72, 54, 90, 38, 106) if germe.getpixel((x, 235)) == 255), None)
    if x is None:
        return None
    ImageDraw.floodfill(germe, (x, 235), 128)
    corps = germe.point(lambda v: 255 if v == 128 else 0).filter(ImageFilter.BoxBlur(5)).point(lambda v: 255 if v > 8 else 0)
    return corps.resize(TAILLE_MASQUE, Image.BILINEAR)


def _masque_de(session, image: Image.Image, memo: dict) -> Image.Image:
    """Masque de la personne sur une image de la video, a la petite taille du modele."""
    import numpy as np
    m = titre_derriere.masque(session, np.asarray(image.resize(TAILLE_MASQUE, Image.BILINEAR)))
    a = Image.fromarray((m * 255).astype("uint8"), "L")
    if memo.setdefault("rang", 0) % 4 == 0:
        memo["corps"] = _corps(a)
    memo["rang"] += 1
    return ImageChops.darker(a, memo["corps"]) if memo.get("corps") is not None else a


def _detourer(session, lire, file, stop):
    """Lit la video et detoure une image sur deux (l'intermediaire prend la moyenne), pendant que les images precedentes se dessinent."""
    def donner(element) -> bool:
        while not stop.is_set():
            try:
                file.put(element, timeout=0.5)
                return True
            except queue.Full:
                continue
        return False

    try:
        memo = {}
        image = lire()
        masque = _masque_de(session, image, memo) if image is not None else None
        while image is not None:
            milieu = lire()
            suivante = lire() if milieu is not None else None
            apres = _masque_de(session, suivante, memo) if suivante is not None else masque
            if not donner((image, masque)) or (milieu is not None and not donner((milieu, Image.blend(masque, apres, 0.5)))):
                return
            image, masque = suivante, apres
        donner(None)
    except BaseException as erreur:
        donner(erreur)


def _fiche_prete(fiche: dict) -> dict:
    """Les photos de la fiche sont gardees en fichiers avec le montage : on les ouvre au moment de dessiner."""
    if not fiche:
        return {}
    photos = []
    for photo in fiche.get("photos") or []:
        try:
            photos.append(photo if isinstance(photo, Image.Image) else Image.open(photo).convert("RGB"))
        except OSError:
            continue
    return {**fiche, "photos": photos}


def appliquer(chemin: str, style: str, mots: list, titre: str, mots_forts, accent: tuple, ffmpeg: str, duree: float, fiche: dict = None, sous_titres: bool = True,
              progression=None) -> str:
    """
    Renvoie le chemin d'une NOUVELLE video (suffixe -style), le son recopie tel quel ; leve ErreurHabillage si c'est impossible.
    mots : [{"texte", "debut", "fin"}] sur la chronologie du montage (voir mots_de). accent : couleur des mots forts et du cadre.
    """
    raison = indisponible(style)
    if raison:
        raise ErreurHabillage(raison)
    if not mots:
        raise ErreurHabillage("Aucune parole repérée : cet habillage a besoin des mots.")
    _cache.clear()
    accent = couleur_lisible(accent)
    etat = {"plans": plans_de(mots, duree), "titre": " ".join(str(titre or "").split()), "forts": {normal(m) for m in mots_forts or []},
            "accent": accent, "fiche": _fiche_prete(fiche), "tete": None, "geos": [], "sous_titres": sous_titres}
    if style == "vitrine":
        etat["geos"] = placer(etat["plans"], etat["titre"])
    sortie = os.path.splitext(chemin)[0] + f"-{style}.mp4"
    octets = L * H * 3
    lecture = subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", chemin, "-vf", f"fps={FPS},scale={L}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    ecriture = subprocess.Popen([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{L}x{H}", "-r", str(FPS), "-i", "pipe:0",
                                 "-i", chemin, "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                                 "-c:a", "copy", "-movflags", "+faststart", "-shortest", sortie], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    total = max(1, int(duree * FPS))
    stop, fil = threading.Event(), None

    def lire():
        bloc = lecture.stdout.read(octets)
        return Image.frombytes("RGB", (L, H), bloc) if len(bloc) == octets else None

    def ecrire(image, rang):
        ecriture.stdin.write(image.tobytes())
        if progression and rang % 25 == 0:
            progression(borne(rang / total))

    try:
        rang = 0
        if style == "preuve":
            image = lire()
            while image is not None:
                ecrire(image_preuve(etat, image, rang / FPS), rang)
                image, rang = lire(), rang + 1
        else:
            file = queue.Queue(maxsize=6)
            fil = threading.Thread(target=_detourer, args=(titre_derriere._session(), lire, file, stop), daemon=True)
            fil.start()
            while True:
                element = file.get(timeout=300)
                if element is None:
                    break
                if isinstance(element, BaseException):
                    raise element
                image, masque = element
                if etat["tete"] is None:
                    boite = masque.point(lambda v: 255 if v > 128 else 0).getbbox()
                    if not boite:
                        raise ErreurHabillage("Aucune personne repérée dans la vidéo.")
                    etat["tete"] = boite[1] * H / masque.height
                ecrire(image_vitrine(etat, image, masque, rang / FPS), rang)
                rang += 1
        if not rang:
            raise ErreurHabillage("La vidéo du montage est illisible.")
        ecriture.stdin.close()
        ecriture.wait(timeout=600)
        if ecriture.returncode != 0 or not os.path.exists(sortie):
            raise ErreurHabillage("L'encodage de l'habillage a échoué.")
        return sortie
    except Exception:
        ecriture.kill()
        if os.path.exists(sortie):
            try:
                os.remove(sortie)
            except OSError:
                pass
        raise
    finally:
        stop.set()
        lecture.kill()
        if fil:
            fil.join(timeout=60)
        _cache.clear()
