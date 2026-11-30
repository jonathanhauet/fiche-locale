"""
Illustrations animees des videos de motion design (voir illustrations_catalogue.py) :
- icone au trait (Tabler Icons) dessinee a l'ecran, trait apres trait, dans la couleur d'accent du client : on lit les traces du SVG (path, line, circle,
  rect, polyline, polygon, ellipse), on les transforme en lignes brisees, puis on n'en dessine qu'une part de la longueur totale a chaque image ;
- emoji anime de Google (Noto, WebP anime de 512 px) : telecharge une fois, garde en cache, chaque image de l'animation lue a son instant.
Aucune dependance en plus : Pillow et le calcul des courbes suffisent.
"""

import functools
import math
import os
import re
import tempfile
import threading

import requests
from PIL import Image, ImageDraw

from .illustrations_catalogue import CATALOGUE

DOSSIER_ICONES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "illustrations", "icones")
DOSSIER_CACHE_EMOJI = os.path.join(tempfile.gettempdir(), "fiche_locale_noto_emoji")
URL_EMOJI = "https://fonts.gstatic.com/s/e/notoemoji/latest/{code}/512.webp"
SURECHANTILLONNAGE = 3
_VERROU = threading.Lock()


# --------------------------------------------------------------------------- lecture des traces SVG

_RE_NOMBRE = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def _nombres(texte: str) -> list:
    return [float(n) for n in re.findall(_RE_NOMBRE, texte or "")]


def _arc(depart, rx, ry, angle, grand, sens, arrivee, pas: int = 24) -> list:
    """Points d'un arc elliptique SVG (conversion vers la forme centree, recommandation SVG 1.1, annexe F.6)."""
    (x1, y1), (x2, y2) = depart, arrivee
    if rx == 0 or ry == 0 or (x1 == x2 and y1 == y2):
        return [arrivee]
    rx, ry, phi = abs(rx), abs(ry), math.radians(angle % 360)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    xp, yp = cos_p * dx + sin_p * dy, -sin_p * dx + cos_p * dy
    lam = (xp * xp) / (rx * rx) + (yp * yp) / (ry * ry)
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * yp * yp - ry * ry * xp * xp
    den = rx * rx * yp * yp + ry * ry * xp * xp
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if grand == sens:
        coef = -coef
    cxp, cyp = coef * rx * yp / ry, -coef * ry * xp / rx
    cx, cy = cos_p * cxp - sin_p * cyp + (x1 + x2) / 2, sin_p * cxp + cos_p * cyp + (y1 + y2) / 2

    def angle_vecteur(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = angle_vecteur(1, 0, (xp - cxp) / rx, (yp - cyp) / ry)
    dt = angle_vecteur((xp - cxp) / rx, (yp - cyp) / ry, (-xp - cxp) / rx, (-yp - cyp) / ry)
    if not sens and dt > 0:
        dt -= 2 * math.pi
    elif sens and dt < 0:
        dt += 2 * math.pi
    n = max(4, int(pas * abs(dt) / math.pi))
    return [(cx + rx * math.cos(t1 + dt * k / n) * cos_p - ry * math.sin(t1 + dt * k / n) * sin_p,
             cy + rx * math.cos(t1 + dt * k / n) * sin_p + ry * math.sin(t1 + dt * k / n) * cos_p) for k in range(1, n + 1)]


def _bezier(points: list, pas: int = 14) -> list:
    """Points d'une courbe de Bezier quadratique ou cubique (sans le point de depart)."""
    resultat = []
    for k in range(1, pas + 1):
        t = k / pas
        if len(points) == 3:
            (x0, y0), (x1, y1), (x2, y2) = points
            resultat.append(((1 - t) ** 2 * x0 + 2 * (1 - t) * t * x1 + t * t * x2, (1 - t) ** 2 * y0 + 2 * (1 - t) * t * y1 + t * t * y2))
        else:
            (x0, y0), (x1, y1), (x2, y2), (x3, y3) = points
            a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
            resultat.append((a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3))
    return resultat


def traces_chemin(d: str) -> list:
    """Attribut d d'un <path> -> liste de lignes brisees [[(x, y), ...], ...] (une par sous-chemin)."""
    jetons = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|" + _RE_NOMBRE, d or "")
    traces, courant, x, y, debut = [], [], 0.0, 0.0, (0.0, 0.0)
    dernier_ctrl, commande, i = None, "", 0

    def lire(n):
        nonlocal i
        valeurs = [float(v) for v in jetons[i:i + n]]
        i += n
        return valeurs

    while i < len(jetons):
        if re.fullmatch(r"[A-Za-z]", jetons[i]):
            commande = jetons[i]
            i += 1
            if commande in "Zz":
                if courant:
                    courant.append(debut)
                    traces.append(courant)
                courant, (x, y), dernier_ctrl = [], debut, None
                continue
        if i >= len(jetons) or re.fullmatch(r"[A-Za-z]", jetons[i]):
            continue
        relatif = commande.islower()
        c = commande.upper()
        if c == "M":
            nx, ny = lire(2)
            x, y = (x + nx, y + ny) if relatif else (nx, ny)
            if courant:
                traces.append(courant)
            courant, debut, dernier_ctrl = [(x, y)], (x, y), None
            commande = "l" if relatif else "L"                       # les paires suivantes d'un M sont des L
        elif c == "L":
            nx, ny = lire(2)
            x, y = (x + nx, y + ny) if relatif else (nx, ny)
            courant.append((x, y)); dernier_ctrl = None
        elif c == "H":
            (nx,) = lire(1)
            x = x + nx if relatif else nx
            courant.append((x, y)); dernier_ctrl = None
        elif c == "V":
            (ny,) = lire(1)
            y = y + ny if relatif else ny
            courant.append((x, y)); dernier_ctrl = None
        elif c in "CS":
            if c == "C":
                x1, y1, x2, y2, nx, ny = lire(6)
                p1 = (x + x1, y + y1) if relatif else (x1, y1)
            else:
                x2, y2, nx, ny = lire(4)
                p1 = (2 * x - dernier_ctrl[0], 2 * y - dernier_ctrl[1]) if dernier_ctrl else (x, y)
            p2 = (x + x2, y + y2) if relatif else (x2, y2)
            fin = (x + nx, y + ny) if relatif else (nx, ny)
            courant += _bezier([(x, y), p1, p2, fin])
            dernier_ctrl, (x, y) = p2, fin
        elif c in "QT":
            if c == "Q":
                x1, y1, nx, ny = lire(4)
                p1 = (x + x1, y + y1) if relatif else (x1, y1)
            else:
                nx, ny = lire(2)
                p1 = (2 * x - dernier_ctrl[0], 2 * y - dernier_ctrl[1]) if dernier_ctrl else (x, y)
            fin = (x + nx, y + ny) if relatif else (nx, ny)
            courant += _bezier([(x, y), p1, fin])
            dernier_ctrl, (x, y) = p1, fin
        elif c == "A":
            rx, ry, angle, grand, sens, nx, ny = lire(7)
            fin = (x + nx, y + ny) if relatif else (nx, ny)
            courant += _arc((x, y), rx, ry, angle, int(grand), int(sens), fin)
            (x, y), dernier_ctrl = fin, None
        else:
            i += 1
    if courant:
        traces.append(courant)
    return [t for t in traces if len(t) >= 2]


def _attribut(balise: str, nom: str) -> str:
    m = re.search(rf'\s{nom}="([^"]*)"', balise)
    return m.group(1) if m else ""


def _ellipse(cx, cy, rx, ry, pas: int = 48) -> list:
    return [(cx + rx * math.cos(2 * math.pi * k / pas - math.pi / 2), cy + ry * math.sin(2 * math.pi * k / pas - math.pi / 2)) for k in range(pas + 1)]


@functools.lru_cache(maxsize=256)
def traces_icone(nom: str) -> tuple:
    """Traces d'une icone Tabler (coordonnees 0 a 24), dans l'ordre du fichier ; le carre invisible de cadrage (stroke="none") est ignore."""
    chemin = os.path.join(DOSSIER_ICONES, os.path.basename(nom) + ".svg")
    with open(chemin, encoding="utf-8") as fichier:
        svg = fichier.read()
    traces = []
    for balise in re.findall(r"<(?:path|line|circle|rect|polyline|polygon|ellipse)\b[^>]*>", svg):
        if 'stroke="none"' in balise:
            continue
        genre = re.match(r"<(\w+)", balise).group(1)
        if genre == "path":
            traces += traces_chemin(_attribut(balise, "d"))
        elif genre == "line":
            traces.append([(float(_attribut(balise, "x1") or 0), float(_attribut(balise, "y1") or 0)), (float(_attribut(balise, "x2") or 0), float(_attribut(balise, "y2") or 0))])
        elif genre in ("circle", "ellipse"):
            r = float(_attribut(balise, "r") or 0)
            rx, ry = (r, r) if genre == "circle" else (float(_attribut(balise, "rx") or 0), float(_attribut(balise, "ry") or 0))
            traces.append(_ellipse(float(_attribut(balise, "cx") or 0), float(_attribut(balise, "cy") or 0), rx, ry))
        elif genre == "rect":
            x, y, l, h = (float(_attribut(balise, k) or 0) for k in ("x", "y", "width", "height"))
            rayon = min(float(_attribut(balise, "rx") or _attribut(balise, "ry") or 0), l / 2, h / 2)
            if rayon > 0:
                d = (f"M{x + rayon} {y}H{x + l - rayon}A{rayon} {rayon} 0 0 1 {x + l} {y + rayon}V{y + h - rayon}A{rayon} {rayon} 0 0 1 {x + l - rayon} {y + h}"
                     f"H{x + rayon}A{rayon} {rayon} 0 0 1 {x} {y + h - rayon}V{y + rayon}A{rayon} {rayon} 0 0 1 {x + rayon} {y}Z")
                traces += traces_chemin(d)
            else:
                traces.append([(x, y), (x + l, y), (x + l, y + h), (x, y + h), (x, y)])
        else:
            valeurs = _nombres(_attribut(balise, "points"))
            points = list(zip(valeurs[0::2], valeurs[1::2]))
            if genre == "polygon" and points:
                points.append(points[0])
            if len(points) >= 2:
                traces.append(points)
    return tuple(tuple(t) for t in traces)


def _longueur(trace) -> float:
    return sum(math.dist(a, b) for a, b in zip(trace, trace[1:]))


# --------------------------------------------------------------------------- dessin progressif d'une icone

def dessiner_icone(nom: str, taille: int, couleur: tuple, avance: float = 1.0, epaisseur: float = 2.0) -> Image.Image:
    """
    Icone au trait (RGBA, taille x taille) dont seule une part `avance` (0 a 1) de la longueur totale est tracee : le crayon parcourt les traits dans l'ordre
    du dessin, extremites arrondies comme dans les fichiers d'origine. Dessinee en 3x puis reduite pour des bords lisses.
    """
    f = SURECHANTILLONNAGE
    grand = taille * f
    marge = 0.06 * grand
    echelle = (grand - 2 * marge) / 24
    largeur = max(2, int(round(epaisseur * echelle)))
    image = Image.new("RGBA", (grand, grand), (0, 0, 0, 0))
    d = ImageDraw.Draw(image)
    traces = [[(marge + x * echelle, marge + y * echelle) for x, y in t] for t in traces_icone(nom)]
    longueurs = [_longueur(t) for t in traces]
    reste = max(0.0, min(1.0, avance)) * sum(longueurs)
    rayon = largeur / 2
    plein = couleur[:3] + (255,)
    for trace, longueur in zip(traces, longueurs):
        if reste <= 0:
            break
        points = [trace[0]]
        if reste >= longueur:
            points = trace
            reste -= longueur
        else:
            parcouru = 0.0
            for a, b in zip(trace, trace[1:]):
                segment = math.dist(a, b)
                if parcouru + segment >= reste:
                    part = (reste - parcouru) / segment if segment else 0
                    points.append((a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part))
                    break
                points.append(b)
                parcouru += segment
            reste = 0
        if len(points) >= 2:
            d.line(points, fill=plein, width=largeur, joint="curve")
        for px, py in (points[0], points[-1]):                       # bouts ronds
            d.ellipse((px - rayon, py - rayon, px + rayon, py + rayon), fill=plein)
    return image.resize((taille, taille), Image.LANCZOS)


# --------------------------------------------------------------------------- emoji animes de Google

def chemin_emoji(code: str) -> str:
    return os.path.join(DOSSIER_CACHE_EMOJI, re.sub(r"[^0-9a-f_]", "", code.lower()) + ".webp")


def telecharger_emoji(code: str) -> str:
    """Fichier WebP anime de l'emoji (telecharge une seule fois depuis les serveurs de Google, puis garde en cache) ; '' si indisponible."""
    if not re.fullmatch(r"[0-9a-f]{2,6}(?:_[0-9a-f]{2,6})*", code or ""):
        return ""
    chemin = chemin_emoji(code)
    with _VERROU:
        if os.path.exists(chemin) and os.path.getsize(chemin) > 1000:
            return chemin
        try:
            reponse = requests.get(URL_EMOJI.format(code=code), timeout=20)
            if reponse.status_code != 200 or not reponse.content.startswith(b"RIFF") or len(reponse.content) > 6 * 1024 * 1024:
                return ""
            os.makedirs(DOSSIER_CACHE_EMOJI, exist_ok=True)
            with open(chemin, "wb") as fichier:
                fichier.write(reponse.content)
            return chemin
        except (requests.RequestException, OSError):
            return ""


@functools.lru_cache(maxsize=24)
def images_emoji(code: str, taille: int) -> tuple:
    """(images RGBA a la taille voulue, durees en secondes) de l'animation de l'emoji ; vide s'il n'a pas pu etre lu."""
    chemin = telecharger_emoji(code)
    if not chemin:
        return (), ()
    try:
        source = Image.open(chemin)
        images, brutes = [], []
        for n in range(getattr(source, "n_frames", 1)):
            source.seek(n)
            images.append(source.convert("RGBA").resize((taille, taille), Image.LANCZOS))
            brutes.append(source.info.get("duration"))
        connues = sorted(d for d in brutes if d)                         # Pillow ne donne pas toujours la duree de la 1re image : on prend la duree habituelle
        habituelle = connues[len(connues) // 2] if connues else 40
        return tuple(images), tuple(max(0.02, (d or habituelle) / 1000) for d in brutes)
    except Exception:
        return (), ()


def image_emoji(code: str, taille: int, t: float) -> Image.Image:
    """Image de l'animation de l'emoji a l'instant t (en boucle), ou None."""
    images, durees = images_emoji(code, taille)
    if not images:
        return None
    total = sum(durees)
    position = t % total if total else 0
    for image, duree in zip(images, durees):
        if position < duree:
            return image
        position -= duree
    return images[-1]


# --------------------------------------------------------------------------- catalogue

def valide(identifiant: str) -> bool:
    return identifiant in CATALOGUE


def icone_de(identifiant: str) -> str:
    return CATALOGUE[identifiant][1] if identifiant in CATALOGUE else ""


def emoji_de(identifiant: str) -> str:
    return CATALOGUE[identifiant][2] if identifiant in CATALOGUE else ""


def choix_pour_page() -> list:
    """[[identifiant, libelle], ...] tries par libelle, pour la liste de la page Video motion (« Aucune » en tete)."""
    return [["", "Aucune"]] + sorted(([k, v[0]] for k, v in CATALOGUE.items()), key=lambda c: c[1].lower())


def liste_pour_ia() -> str:
    """Identifiants et sens, pour la consigne de l'IA : « horloge (Horloge, délai, rapidité), ... »."""
    return ", ".join(f"{k} ({v[0]})" for k, v in CATALOGUE.items())
