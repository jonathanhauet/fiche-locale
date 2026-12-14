"""
Traits « dessinés à la main » sur les montages (demande de Jonathan, 14/12/2026) : un mot-clé écrit à la main, puis entouré, souligné ou désigné d'une
flèche, le trait se dessinant à l'écran. Tout est dessiné par le code (aucune IA d'images) : des images transparentes à la taille de la vidéo, enchaînées
par FFmpeg comme les cartes animées.

Les moments viennent des mots-clés déjà choisis pour les sous-titres (réglage « traits ») ou des notes de relecture (« à 0:12, entoure gratuit »),
et un trait ne recouvre jamais, dans le temps, un titre, une carte ou une illustration.
"""

import math
import os
import random
import re
import uuid
import zlib

from PIL import Image, ImageDraw, ImageFont

GENRES = ("entoure", "souligne", "fleche")
NOMS_GENRES = {"entoure": "Mot entouré", "souligne": "Mot souligné", "fleche": "Flèche"}
DUREE_TRAIT = 2.4
ECART_MINI = 7.0            # secondes entre deux traits automatiques
DEBUT_MINI = 4.0            # laisse la place a l'accroche
NB_MAX_AUTO = 6
ETAPES = 8
DUREE_ETAPE = 0.075
POLICE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "polices", "Kalam-Bold.ttf")


def nettoyer_mot(texte: str) -> str:
    """Le mot tel qu'on l'écrit à l'écran : sans ponctuation aux bords, 4 mots et 28 caractères au plus."""
    mots = [m.strip(" .,;:!?…\"«»()[]") for m in str(texte or "").split()]
    return " ".join([m for m in mots if m][:4])[:28].strip()


def _cle(mot: str) -> str:
    return re.sub(r"\W+", "", str(mot or "").lower())


def _croise(a: float, b: float, intervalles) -> bool:
    return any(a < fin and b > debut for debut, fin in intervalles)


def planifier(mots: list, cles: set, manuels: list, retires: list, occupes: list, duree: float, automatiques: bool) -> list:
    """
    mots : [{"texte", "debut", "fin"}] sur la chronologie du montage ; cles : mots-clés normalisés (ponctuation retirée, minuscules) ;
    manuels : [(instant, texte, genre)] demandés par note ; retires : [(debut, fin)] où aucun trait n'est voulu ; occupes : fenêtres des titres,
    cartes et illustrations. Renvoie [{"debut", "fin", "texte", "genre"}] dans l'ordre.
    """
    traits = []

    def place(debut: float, texte: str, genre: str) -> bool:
        fin = min(duree, debut + DUREE_TRAIT)
        if fin - debut < 1.0 or not texte or _croise(debut, fin, retires) or _croise(debut, fin, [(t["debut"], t["fin"]) for t in traits]):
            return False
        traits.append({"debut": round(debut, 3), "fin": round(fin, 3), "texte": texte, "genre": genre})
        return True

    for instant, texte, genre in manuels:
        place(max(0.0, instant), nettoyer_mot(texte), genre if genre in GENRES else "entoure")
    if automatiques:
        vus, dernier, rang = {_cle(t["texte"]) for t in traits}, None, 0
        for mot in mots:
            texte = nettoyer_mot(mot.get("texte"))
            cle, debut = _cle(texte), max(0.0, float(mot.get("debut") or 0) - 0.1)
            if rang >= NB_MAX_AUTO or len(cle) < 3 or cle not in cles or cle in vus or debut < DEBUT_MINI:
                continue
            if (dernier is not None and debut - dernier < ECART_MINI) or _croise(debut, debut + DUREE_TRAIT, occupes):
                continue
            if place(debut, texte, GENRES[rang % len(GENRES)]):
                vus.add(cle)
                dernier, rang = debut, rang + 1
    return sorted(traits, key=lambda t: t["debut"])


# --------------------------------------------------------------------------- dessin

def _police(taille: int):
    return ImageFont.truetype(POLICE, taille)


def _courbe(p0, p1, p2, p3, n: int) -> list:
    points = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        points.append(tuple(u ** 3 * p0[k] + 3 * u * u * t * p1[k] + 3 * u * t * t * p2[k] + t ** 3 * p3[k] for k in (0, 1)))
    return points


def _traces(genre: str, boite: tuple, hasard: random.Random, unite: float) -> list:
    """Les coups de crayon (listes de points) autour du mot dont la boîte est (x0, y0, x1, y1). unite : 1 pour une vidéo verticale 1080 px."""
    x0, y0, x1, y1 = boite
    cx, cy, larg, haut = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0
    tremble = lambda a: (hasard.uniform(-a, a) * unite)
    if genre == "souligne":
        bas = y1 + 14 * unite
        premier = _courbe((x0 - 24 * unite, bas + tremble(6)), (x0 + larg * .3, bas - 14 * unite + tremble(5)), (x0 + larg * .65, bas + 12 * unite + tremble(5)),
                          (x1 + 28 * unite, bas - 12 * unite + tremble(5)), 60)
        second = _courbe((x1 + 4 * unite, bas + 24 * unite + tremble(4)), (x0 + larg * .7, bas + 12 * unite), (x0 + larg * .4, bas + 30 * unite),
                         (x0 + larg * .14, bas + 22 * unite + tremble(4)), 36)
        return [premier, second]
    if genre == "fleche":
        depart = (x1 - larg * .12, y1 + 26 * unite)
        pointe = (cx + larg * .04, y1 + 230 * unite)
        corps = _courbe(depart, (x1 + 70 * unite, y1 + 80 * unite), (pointe[0] + 95 * unite, y1 + 90 * unite), pointe, 60)
        ax, ay = corps[-1][0] - corps[-6][0], corps[-1][1] - corps[-6][1]
        angle = math.atan2(ay, ax)
        cotes = [[(pointe[0] - 62 * unite * math.cos(angle + s), pointe[1] - 62 * unite * math.sin(angle + s)), pointe] for s in (0.55, -0.55)]
        return [corps] + [_courbe(c[0], c[0], c[1], c[1], 10) for c in cotes]
    rx, ry = larg / 2 * 1.16 + 34 * unite, haut / 2 * 1.3 + 22 * unite
    phase, phase2, depart = hasard.uniform(0, 6.28), hasard.uniform(0, 6.28), math.radians(hasard.uniform(160, 200))
    points = []
    for i in range(121):
        a = depart + i / 120 * math.radians(392)          # un peu plus d'un tour : la fin ne retombe pas sur le debut
        r = 1 + 0.035 * math.sin(2 * a + phase) + 0.02 * math.sin(5 * a + phase2) + 0.07 * (i / 120 - .5)
        points.append((cx + rx * r * math.cos(a), cy + ry * r * math.sin(a)))
    return [points]


def _partiel(traces: list, progres: float) -> list:
    total = sum(len(t) for t in traces)
    reste, gardes = int(round(total * max(0.0, min(1.0, progres)))), []
    for trace in traces:
        if reste < 2:
            break
        gardes.append(trace[:reste])
        reste -= len(trace)
    return gardes


def dessiner(texte: str, genre: str, largeur: int, hauteur: int, accent: tuple, progres: float) -> Image.Image:
    """Image transparente à la taille de la vidéo : le mot écrit à la main et la part `progres` (0 à 1) du trait."""
    vertical = hauteur > largeur
    unite = 1.0 if vertical else 0.75
    echelle = 2                                                      # dessin en double taille puis reduction : traits lisses
    taille = int(124 * unite)
    police = _police(taille * echelle)
    largeur_maxi = largeur * (0.70 if vertical else 0.30)
    while police.getlength(texte) / echelle > largeur_maxi and taille > 48:
        taille -= 6
        police = _police(taille * echelle)
    cx, cy = (largeur * 0.5, hauteur * 0.17) if vertical else (largeur * 0.21, hauteur * 0.24)
    toile = Image.new("RGBA", (largeur * echelle, hauteur * echelle), (0, 0, 0, 0))
    d = ImageDraw.Draw(toile)
    x0, y0, x1, y1 = d.textbbox((cx * echelle, cy * echelle), texte, font=police, anchor="mm")
    d.text((cx * echelle, cy * echelle), texte, font=police, anchor="mm", fill=(255, 255, 255, 255), stroke_width=int(5 * unite * echelle), stroke_fill=(18, 18, 22, 235))
    hasard = random.Random(zlib.crc32(f"{texte}|{genre}".encode("utf-8")))
    boite = tuple(v / echelle for v in (x0, y0, x1, y1))
    traces = _partiel(_traces(genre, boite, hasard, unite), progres)
    sombre = sum(k * v for k, v in zip((0.299, 0.587, 0.114), accent)) < 95
    bord = (255, 255, 255, 235) if sombre else (18, 18, 22, 200)          # le trait reste lisible quel que soit le fond de la video
    for couleur, epaisseur in ((bord, 21 * unite), (tuple(accent[:3]) + (255,), 12 * unite)):
        e = int(epaisseur * echelle)
        for trace in traces:
            points = [(x * echelle, y * echelle) for x, y in trace]
            d.line(points, fill=couleur, width=e, joint="curve")
            for x, y in (points[0], points[-1]):
                d.ellipse((x - e / 2, y - e / 2, x + e / 2, y + e / 2), fill=couleur)
    return toile.resize((largeur, hauteur), Image.LANCZOS)


def sequence(dossier: str, trait: dict, largeur: int, hauteur: int, accent: tuple) -> tuple:
    """Écrit les images du trait qui se dessine ; renvoie (première image, liste FFmpeg « concat »)."""
    repertoire = os.path.join(dossier, f"trait-{uuid.uuid4().hex[:8]}")
    os.makedirs(repertoire, exist_ok=True)
    lignes, premiere, dernier = ["ffconcat version 1.0"], None, None
    for rang in range(ETAPES + 1):
        chemin = os.path.join(repertoire, f"e{rang:02d}.png")
        dessiner(trait["texte"], trait["genre"], largeur, hauteur, accent, rang / ETAPES).save(chemin, compress_level=1)
        dernier = chemin.replace(os.sep, "/")
        premiere = premiere or chemin
        lignes += [f"file '{dernier}'", f"duration {0.12 if rang == 0 else DUREE_ETAPE:.3f}"]
    lignes.append(f"file '{dernier}'")          # le dernier fichier doit etre repete pour que sa duree soit respectee
    liste = os.path.join(repertoire, "sequence.txt")
    with open(liste, "w", encoding="utf-8") as fichier:
        fichier.write("\n".join(lignes) + "\n")
    return premiere, liste
