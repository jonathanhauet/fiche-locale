"""
Direction « Keynote » du motion design (demande de Jonathan, 29/12/2026 : « le montage façon Apple amélioré est très bien » pour les clients).

Même scénario et même éditeur que les autres directions ; seul le dessin change : une idée par plan et en très grand, coupes rythmées à l'intérieur de chaque
scène, fonds noir, blanc et couleur de la marque en alternance, chiffres qui roulent comme un compteur, personnes détourées (le mot passe derrière elles, ou
elles sortent de leur carte), mur de photos en perspective. Les types de scène absents d'ici (recherche, personnage, carte, fiche...) gardent leur dessin habituel.

Le détourage utilise MODNet (voir titre_derriere.py), sur le serveur : aucune photo ne part chez un tiers, et rien n'est modifié sur les visages. Si la photo
ne montre pas clairement une personne (ou si le modèle manque), la photo est montrée en plein cadre, sans détourage.

Chaque fonction de scène reçoit (ctx, scene, t, visible) : t depuis le début de la scène, visible = temps réellement à l'écran avant la coupe suivante.
"""

import math

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from . import motion_video as mv
from . import titre_derriere

NOIR, BLANC, GRIS = (10, 10, 12), (250, 250, 252), (122, 122, 132)
ARRIVEE = 0.2                    # duree de l'arrivee d'un plan : flou de mouvement
PART_PERSONNE = (0.06, 0.72)     # part de l'image couverte par une personne pour que le detourage soit utilisable
PART_INCERTAINE = 0.35           # au-dela, le masque est trop flou (pas une personne) : on ne detoure pas
COTE_DETOURAGE = 640


def expo(x: float) -> float:
    return 0.0 if x <= 0 else 1.0 if x >= 1 else 1 - 2 ** (-10 * x)


# --------------------------------------------------------------------------- couleurs et texte

def fonds(ctx) -> list:
    """[(fond, encre, couleur des mots mis en valeur)] : noir, blanc, couleur de la marque."""
    candidats = [ctx.t["accent"], ctx.t["accent2"]]
    aplat = ctx.t["accent"]
    return [(NOIR, BLANC, mv.accent_lisible(candidats, NOIR)), (BLANC, NOIR, mv.accent_lisible(candidats, BLANC)), (aplat, mv.encre_sur(aplat), mv.encre_sur(aplat))]


def plan(ctx, couleur: tuple) -> Image.Image:
    return Image.new("RGB", (ctx.l, ctx.h), couleur)


def texte(texte_: str, taille: int, couleur: tuple) -> Image.Image:
    return mv.image_texte(texte_, mv.GRAS, max(10, int(taille)), couleur)


def taille_pour(texte_: str, maximum: int, largeur: float) -> int:
    """La plus grande taille (au plus `maximum`) a laquelle le texte tient sur la largeur."""
    reference = mv.largeur_texte(texte_ or " ", mv.GRAS, 100) or 1
    return max(10, int(min(maximum, 100 * largeur / reference)))


def poser(image: Image.Image, calque: Image.Image, cx: float, cy: float, echelle: float = 1.0, alpha: float = 1.0) -> None:
    if alpha <= 0.01:
        return
    if abs(echelle - 1) > 0.002:
        calque = calque.resize((max(1, int(calque.width * echelle)), max(1, int(calque.height * echelle))), Image.BICUBIC)
    mv.coller(image, calque, int(cx - calque.width / 2), int(cy - calque.height / 2), min(1.0, alpha))


def monter(image: Image.Image, calque: Image.Image, cx: float, cy: float, p: float) -> None:
    """Le texte monte depuis une fente invisible."""
    if p <= 0:
        return
    dy = int(calque.height * (1 - min(1.0, p)))
    if dy >= calque.height:
        return
    visible = calque.crop((0, 0, calque.width, calque.height - dy))
    mv.coller(image, visible, int(cx - calque.width / 2), int(cy - calque.height / 2 + dy), 1.0)


def mots_de(brut: str) -> list:
    """[(mot, mis en valeur)] ; les marques *surlignage* et _serif_ designent les mots forts. La ponctuation seule reste collee au mot precedent."""
    mots, fort = [], False
    for morceau in str(brut or "").split():
        ouvre = morceau.startswith(("*", "_"))
        ferme = morceau.rstrip("?!.,;:").endswith(("*", "_"))
        mot = mv.sans_balises(morceau)
        fort = fort or ouvre
        if mot and mots and all(c in "?!:;%»." for c in mot):
            mots[-1] = (mots[-1][0] + " " + mot, mots[-1][1])
        elif mot:
            mots.append((mot, fort))
        if ferme:
            fort = False
    return mots


def lignes_de(mots: list, taille: int, largeur: float) -> list:
    lignes, ligne = [], []
    for mot in mots:
        essai = " ".join(m for m, _ in ligne + [mot])
        if ligne and mv.largeur_texte(essai, mv.GRAS, taille) > largeur:
            lignes.append(ligne)
            ligne = [mot]
        else:
            ligne.append(mot)
    return lignes + ([ligne] if ligne else [])


def mettre_en_page(mots: list, maximum: int, largeur: float, hauteur: float) -> tuple:
    """(lignes, taille) : le plus gros corps qui tient dans la boite."""
    taille = int(maximum)
    while True:
        lignes = lignes_de(mots, taille, largeur)
        large = max((mv.largeur_texte(" ".join(m for m, _ in l), mv.GRAS, taille) for l in lignes), default=0)
        if (large <= largeur and len(lignes) * taille * 1.12 <= hauteur) or taille <= maximum * 0.3:
            return lignes, taille
        taille = int(taille * 0.93)


def titre(ctx, image, brut: str, cy: float, maximum: int, hauteur: float, t: float, encre: tuple, fort: tuple, decalage: float = 0.08) -> float:
    """Bloc de titre centre sur cy, revele ligne apres ligne ; renvoie sa hauteur."""
    lignes, taille = mettre_en_page(mots_de(brut), ctx.px(maximum), ctx.l * 0.88, hauteur)
    pas = int(taille * 1.12)
    y = cy - pas * len(lignes) / 2 + pas / 2
    for i, ligne in enumerate(lignes):
        calques = [texte(mot, taille, fort if fortement else encre) for mot, fortement in ligne]
        espace = taille * 0.27
        total = sum(c.width - 20 for c in calques) + espace * (len(calques) - 1)
        x = ctx.l / 2 - total / 2
        p = expo((t - i * decalage) / 0.35)
        for calque in calques:
            monter(image, calque, x + (calque.width - 20) / 2, y + i * pas, p)
            x += calque.width - 20 + espace
    return pas * len(lignes)


def bloc(ctx, image, brut: str, cy: float, maximum: int, hauteur: float, couleur: tuple, p: float = 1.0) -> None:
    """Petit texte courant centre (sous-titre, legende), qui apparait en montant legerement."""
    if not str(brut or "").strip() or p <= 0:
        return
    calque = mv.bloc_texte(str(brut), mv.NORMAL, ctx.px(maximum), ctx.l * 0.84, hauteur, couleur, False, True)
    poser(image, calque, ctx.l / 2, cy + (1 - expo(p)) * ctx.px(30), 1.0, p * 2)


def voile_bas(ctx, image: Image.Image, force: float = 0.85, depart: float = 0.5) -> None:
    masque = ctx.__dict__.setdefault("kn", {}).get(("voile", force, depart))
    if masque is None:
        colonne = Image.new("L", (1, ctx.h))
        colonne.putdata([int(255 * force * mv.borne((y / ctx.h - depart) / max(0.05, 0.9 - depart))) for y in range(ctx.h)])
        masque = ctx.kn[("voile", force, depart)] = colonne.resize((ctx.l, ctx.h))
    image.paste((0, 0, 0), (0, 0), masque)


def etoile(dessin: ImageDraw.ImageDraw, cx: float, cy: float, rayon: float, couleur: tuple) -> None:
    if rayon > 0.5:
        dessin.polygon(mv._etoile((cx, cy), rayon), fill=couleur)


def etoiles(image: Image.Image, ctx, cy: float, rayon: float, couleur: tuple, t: float, nombre: int = 5) -> None:
    dessin = ImageDraw.Draw(image)
    for i in range(5):
        a = expo((t - i * 0.09) / 0.25)
        if a > 0 and i < nombre:
            etoile(dessin, ctx.l / 2 + (i - 2) * rayon * 2.25, cy, rayon * a * (1 + 0.45 * (1 - a)), couleur)


# --------------------------------------------------------------------------- detourage des personnes

def _masque(photo: Image.Image):
    """Masque (image L a la taille de la photo) de la ou des personnes, ou None quand la photo n'en montre pas clairement."""
    if titre_derriere.indisponible():
        return None
    import numpy as np
    echelle = COTE_DETOURAGE / max(photo.size)
    l, h = (max(32, int(round(c * echelle / 32)) * 32) for c in photo.size)
    session = titre_derriere._session()
    try:
        m = titre_derriere.masque(session, np.asarray(photo.convert("RGB").resize((l, h), Image.BILINEAR)))
    finally:
        del session
    plein = m > 0.5
    part = float(plein.mean())
    if not PART_PERSONNE[0] <= part <= PART_PERSONNE[1]:
        return None
    if float(((m > 0.1) & (m < 0.9)).mean()) > PART_INCERTAINE * part:
        return None
    # les petits morceaux isoles (un monument, un passant au loin) disparaissent
    reduit = Image.fromarray((plein * 255).astype("uint8")).resize((l // 4, h // 4), Image.NEAREST)
    petit = np.asarray(reduit) > 127
    vu, morceaux = np.zeros(petit.shape, bool), []
    for y0, x0 in zip(*np.nonzero(petit)):
        if vu[y0, x0]:
            continue
        pile, points = [(y0, x0)], []
        vu[y0, x0] = True
        while pile:
            y, x = pile.pop()
            points.append((y, x))
            for v, u in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= v < petit.shape[0] and 0 <= u < petit.shape[1] and petit[v, u] and not vu[v, u]:
                    vu[v, u] = True
                    pile.append((v, u))
        morceaux.append(points)
    if not morceaux:
        return None
    grand = max(len(p) for p in morceaux)
    garde = np.zeros(petit.shape, np.uint8)
    for points in morceaux:
        if len(points) > 0.1 * grand:
            for y, x in points:
                garde[y, x] = 255
    garde = Image.fromarray(garde).filter(ImageFilter.MaxFilter(5)).resize((l, h), Image.BILINEAR)
    m = m * (np.asarray(garde, dtype="float32") / 255)
    return titre_derriere._vers_image(m, photo.width, photo.height)


def plein_ecran(ctx, numero) -> tuple:
    """(photo recadree a la taille de l'ecran, personne detouree RGBA ou None, boite de la personne)."""
    memo = ctx.__dict__.setdefault("kn", {})
    cle = ("plein", int(numero))
    if cle not in memo:
        image = mv.recadrer(ctx.photo(numero).convert("RGB"), ctx.l, ctx.h, 1.0, focale=ctx.focale(numero))
        try:
            masque = _masque(image)
        except Exception:                 # le detourage n'est qu'un plus : jamais bloquant
            masque = None
        personne, boite = None, None
        if masque is not None:
            boite = masque.point(lambda v: 255 if v > 128 else 0).getbbox()
            if boite and boite[1] > ctx.h * 0.04:            # il faut de la place au-dessus de la tete
                personne = image.convert("RGBA")
                personne.putalpha(masque)
        memo[cle] = (image, personne, boite if personne is not None else None)
    return memo[cle]


def personne_entiere(ctx, numero):
    """La ou les personnes de la photo entiere (sans la recadrer : personne n'est coupe sur les cotes), detourees, ou None."""
    memo = ctx.__dict__.setdefault("kn", {})
    cle = ("entiere", int(numero))
    if cle not in memo:
        image = ctx.photo(numero).convert("RGB")
        image.thumbnail((1600, 1600))
        try:
            masque = _masque(image)
        except Exception:
            masque = None
        rgba = None
        boite = masque.point(lambda v: 255 if v > 128 else 0).getbbox() if masque is not None else None
        if boite:
            rgba = image.convert("RGBA")
            rgba.putalpha(masque)
            rgba = rgba.crop(boite)
        memo[cle] = rgba
    return memo[cle]


def zoom_sur(image: Image.Image, echelle: float, ax: float, ay: float) -> Image.Image:
    return image.transform(image.size, Image.AFFINE, (1 / echelle, 0, ax - ax / echelle, 0, 1 / echelle, ay - ay / echelle), resample=Image.BICUBIC)


# --------------------------------------------------------------------------- l'accroche

def decoupage_hook(sc: dict, visible: float) -> tuple:
    """(eclairs, instant de la phrase entiere) : la phrase defile d'abord mot par mot en plein ecran, puis s'affiche entiere."""
    mots = mots_de(sc.get("texte"))
    groupes, attente = [], []
    for mot, fort in mots:
        attente.append((mot, fort))
        if len(mot.strip(" ?!.,;:")) > 3:
            groupes.append(attente)
            attente = []
    if attente:
        if groupes:
            groupes[-1] += attente
        else:
            groupes.append(attente)
    fin = max(1.0, visible * 0.42)
    nombre = min(len(groupes), int((visible - fin) / 0.3))
    if len(groupes) < 3 or nombre < 2:
        return [], 0.0
    eclairs = [[m for g in groupes[i * len(groupes) // nombre:(i + 1) * len(groupes) // nombre] for m in g] for i in range(nombre)]
    return eclairs, visible - fin


def accroche(ctx, sc: dict, t: float, visible: float) -> Image.Image:
    eclairs, instant = decoupage_hook(sc, visible)
    palette = fonds(ctx)
    if eclairs and t < instant:
        pas = instant / len(eclairs)
        k = min(len(eclairs) - 1, int(t / pas))
        fond, encre, fort = palette[(ctx.indice_scene + k) % 3]
        image = plan(ctx, fond)
        mots = " ".join(m for m, _ in eclairs[k])
        taille = taille_pour(mots, ctx.px(300), ctx.l * 0.86)
        arrivee = expo((t - k * pas) / 0.22)
        poser(image, texte(mots, taille, fort if any(f for _, f in eclairs[k]) else encre), ctx.l / 2, ctx.h / 2, 1.16 - 0.16 * arrivee)
        return image
    local = t - instant
    fond, encre, fort = palette[(ctx.indice_scene + len(eclairs)) % 3]
    image = plan(ctx, fond)
    sous = sc.get("sous_texte")
    cy = ctx.h * (0.45 if sous else 0.5)
    hauteur = titre(ctx, image, sc.get("texte", ""), cy, 190, ctx.h * 0.5, local, encre, fort)
    bloc(ctx, image, sous, cy + hauteur / 2 + ctx.px(110), 52, ctx.px(200), mv.melanger(encre, fond, 0.3), (local - 0.35) / 0.4)
    return zoom_sur(image, 1.0 + 0.035 * mv.borne(local / max(0.5, visible - instant)), ctx.l / 2, ctx.h / 2)


def mots_chocs(ctx, sc: dict, t: float, visible: float) -> Image.Image:
    phrases, k, local, _ = mv._phrase_mots(sc, t)
    fond, encre, fort = fonds(ctx)[(ctx.indice_scene + k) % 3]
    image = plan(ctx, fond)
    titre(ctx, image, phrases[k], ctx.h / 2, 250, ctx.h * 0.6, local + 0.1, encre, fort, 0.05)
    return zoom_sur(image, 1.1 - 0.1 * expo(local / 0.22), ctx.l / 2, ctx.h / 2)


# --------------------------------------------------------------------------- chiffre, liste, etape

def chiffre(ctx, sc: dict, t: float, visible: float) -> Image.Image:
    """Compteur a rouleaux (les chiffres defilent comme sur un vrai compteur) ; une valeur comme « 24/7 » s'affiche telle quelle."""
    fond, encre, fort = fonds(ctx)[1]
    image = plan(ctx, fond)
    brut = str(sc.get("valeur") or "0").strip()
    suffixe = str(sc.get("suffixe") or "").strip()
    en_etoiles = suffixe in ("★", "⭐", "*", "étoiles", "etoiles")
    compact = brut.replace(" ", "").replace(" ", "")
    cy = ctx.h * 0.42
    largeur_suffixe = 0 if en_etoiles or not suffixe else 0.14
    if compact.isdigit() and len(compact) <= 7:
        cible = int(compact)
        v = cible * expo(t / 1.15)
        if cible - v < 0.6:
            v = cible
        chiffres = str(cible)
        ref = mv.largeur_texte("0", mv.GRAS, 100)
        taille = int(min(ctx.px(560), ctx.h * 0.3, 100 * ctx.l * (0.86 - largeur_suffixe) / (ref * len(chiffres) * 1.02)))
        pas = mv.largeur_texte("0", mv.GRAS, taille) * 1.02
        haut = int(taille * 1.04)
        x = ctx.l * (0.5 - largeur_suffixe / 2) - pas * len(chiffres) / 2
        for i in range(len(chiffres)):
            rang = 10 ** (len(chiffres) - 1 - i)
            if v < rang and rang > 1:                                   # pas de zero devant
                continue
            chiffre_ = int(v // rang) % 10
            glisse = v - int(v) if rang == 1 else max(0.0, (v % rang) - (rang - 1))
            fenetre = Image.new("RGB", (int(pas) + 4, haut), fond)
            for k in (0, 1):
                poser(fenetre, texte(str((chiffre_ + k) % 10), taille, encre), fenetre.width / 2, haut / 2 + (k - glisse) * haut)
            image.paste(fenetre, (int(x + i * pas), int(cy - haut / 2)))
        fin_x = x + pas * len(chiffres)
    else:
        taille = taille_pour(brut, int(min(ctx.px(430), ctx.h * 0.26)), ctx.l * (0.86 - largeur_suffixe))
        calque = texte(brut, taille, encre)
        a = expo(t / 0.4)
        cx = ctx.l * (0.5 - largeur_suffixe / 2)
        poser(image, calque, cx, cy, 1.25 - 0.25 * a, t / 0.1)
        fin_x = cx + calque.width / 2
    bas = cy + taille * 0.62
    if en_etoiles:
        etoiles(image, ctx, bas + ctx.px(80), ctx.px(62), (255, 184, 0), t - 0.6)
        bas += ctx.px(160)
    elif suffixe:
        calque = texte(suffixe, taille_pour(suffixe, int(taille * 0.36), ctx.l * 0.18), fort)
        poser(image, calque, min(ctx.l - calque.width / 2, fin_x + calque.width / 2), cy + taille * 0.18, 1.0, (t - 0.35) / 0.25)
    if sc.get("libelle"):
        titre(ctx, image, sc["libelle"], bas + ctx.px(150), 104, ctx.px(330), t - 0.25, encre, fort)
    bloc(ctx, image, sc.get("legende"), ctx.h * 0.86, 40, ctx.px(120), GRIS, (t - 1.2) / 0.4)
    return image


def liste(ctx, sc: dict, t: float, visible: float) -> Image.Image:
    """Les points defilent comme une roulette : celui qu'on lit est au centre et en couleur, les autres s'effacent."""
    fond, encre, fort = fonds(ctx)[0]
    image = plan(ctx, fond)
    elements = [mv.sans_balises(str(x)) for x in (sc.get("items") or []) if str(x).strip()][:5]
    if not elements:
        return accroche(ctx, {"texte": sc.get("titre") or sc.get("texte", "")}, t, visible)
    depart = 0.2
    pas = max(0.3, (visible - depart - 0.25) / len(elements))
    i = max(0, min(len(elements) - 1, int((t - depart) / pas)))
    position = 0.0 if i == 0 else i - 1 + expo((t - depart - i * pas) / 0.25)
    pages = [mettre_en_page([(m, False) for m in e.split()], ctx.px(150), ctx.l * 0.86, ctx.h * 0.2) for e in elements]
    taille = min(p[1] for p in pages)
    ecart_y = max(len(lignes_de([(m, False) for m in e.split()], taille, ctx.l * 0.86)) for e in elements) * taille * 1.12 + ctx.px(90)
    for j, element in enumerate(elements):
        distance = j - position
        y = ctx.h * 0.55 + distance * ecart_y
        if not ctx.h * 0.2 < y < ctx.h * 0.95:
            continue
        actif = abs(distance) < 0.5
        gris = int(max(40, 104 - 40 * (abs(distance) - 1)))
        lignes = lignes_de([(m, False) for m in element.split()], taille, ctx.l * 0.86)
        for k, ligne in enumerate(lignes):
            calque = texte(" ".join(m for m, _ in ligne), taille, fort if actif else (gris, gris, gris + 6))
            poser(image, calque, ctx.l / 2, y + (k - (len(lignes) - 1) / 2) * taille * 1.12, 1.08 - 0.14 * min(1.0, abs(distance)))
    if sc.get("titre"):
        titre(ctx, image, sc["titre"], ctx.h * 0.12, 74, ctx.h * 0.14, t, encre, fort)
    return image


def etape(ctx, sc: dict, t: float, visible: float) -> Image.Image:
    fond, encre, fort = fonds(ctx)[2 if ctx.indice_scene % 2 else 1]
    image = plan(ctx, fond)
    numero = str(sc.get("numero") or "01")
    a = expo(t / 0.4)
    poser(image, texte(numero, ctx.px(380), fort), ctx.l / 2, ctx.h * 0.27, 1.3 - 0.3 * a, t / 0.08)
    hauteur = titre(ctx, image, sc.get("titre") or sc.get("texte", ""), ctx.h * 0.53, 140, ctx.h * 0.24, t - 0.15, encre, fort)
    if sc.get("titre"):
        bloc(ctx, image, mv.sans_balises(sc.get("texte", "")), ctx.h * 0.53 + hauteur / 2 + ctx.px(130), 64, ctx.px(280), mv.melanger(encre, fond, 0.25), (t - 0.5) / 0.4)
    return image


# --------------------------------------------------------------------------- avis et citations

def citation(ctx, sc: dict, t: float, visible: float) -> Image.Image:
    fond, encre, fort = fonds(ctx)[0]
    image = plan(ctx, fond)
    jaune = (255, 190, 20)
    etoiles(image, ctx, ctx.h * 0.22, ctx.px(52), jaune, t - 0.05)
    hauteur = titre(ctx, image, sc.get("texte", ""), ctx.h * 0.5, 100, ctx.h * 0.4, t - 0.2, encre, fort, 0.12)
    bloc(ctx, image, sc.get("auteur"), ctx.h * 0.5 + hauteur / 2 + ctx.px(110), 58, ctx.px(140), GRIS, (t - 0.8) / 0.4)
    return image


def avis(ctx, sc: dict, t: float, visible: float) -> Image.Image:
    """La note en tres grand qui monte avec ses etoiles, puis, s'il y a un temoignage, une coupe sur ses mots."""
    note = mv._note_en_nombre(sc.get("valeur"))
    temoignage = str(sc.get("texte") or "").strip()
    bascule = visible * 0.45 if temoignage and note > 0 else (0.0 if temoignage else visible + 9)
    if t >= bascule:
        return citation(ctx, sc, t - bascule, visible - bascule)
    fond, encre, fort = fonds(ctx)[1]
    image = plan(ctx, fond)
    affiche = f"{note * expo(t / 0.9):.1f}".replace(".", ",")
    poser(image, texte(affiche, min(ctx.px(520), int(ctx.h * 0.28)), encre), ctx.l / 2, ctx.h * 0.4, 1.15 - 0.15 * expo(t / 0.4), t / 0.1)
    etoiles(image, ctx, ctx.h * 0.6, ctx.px(64), (255, 184, 0), t - 0.45, int(round(note)))
    if sc.get("suffixe"):
        bloc(ctx, image, mv.sanitiser_suffixe_avis(sc["suffixe"]), ctx.h * 0.69, 68, ctx.px(140), (84, 84, 94), (t - 0.8) / 0.4)
    return image


# --------------------------------------------------------------------------- marque et appel a l'action

def marque(ctx, sc: dict, t: float, visible: float) -> Image.Image:
    fond, encre, fort = fonds(ctx)[1]
    image = plan(ctx, fond)
    nom = mv.sans_balises(sc.get("nom") or ctx.marque or "")
    y_nom = ctx.h * 0.56
    if ctx.logo is not None:
        logo = ctx.logo.convert("RGBA")
        echelle = min(ctx.px(520) / logo.width, ctx.h * 0.2 / logo.height)
        logo = logo.resize((max(1, int(logo.width * echelle)), max(1, int(logo.height * echelle))), Image.LANCZOS)
        a = expo(t / 0.45)
        poser(image, logo, ctx.l / 2, ctx.h * 0.34, 0.7 + 0.3 * a, t / 0.12)
    else:
        y_nom = ctx.h * 0.46
    hauteur = titre(ctx, image, nom, y_nom, 170, ctx.h * 0.22, t - 0.2, encre, fort)
    bloc(ctx, image, mv.sans_balises(sc.get("accroche", "")), y_nom + hauteur / 2 + ctx.px(110), 74, ctx.px(260), fort, (t - 0.6) / 0.4)
    return image


def appel(ctx, sc: dict, t: float, visible: float) -> Image.Image:
    """Dernier ecran : le titre, le bouton a la couleur de la marque, les coordonnees, et la personne du client s'il y en a une sur les photos."""
    fond, encre, fort = fonds(ctx)[0]
    image = plan(ctx, fond)
    personne = None
    if ctx.format == "vertical":
        meilleure = 0
        for numero in ([sc["photo"]] if sc.get("photo") else []) + list(range(1, len(ctx.images) + 1))[:6]:
            rgba = personne_entiere(ctx, numero) if ctx.photo(numero) is not None else None
            if rgba is None:
                continue
            presence = rgba.height / max(rgba.width, 1)        # une silhouette haute remplit mieux le bas de l'ecran qu'un groupe tres large
            if presence > meilleure:
                meilleure, personne = presence, rgba
            if numero == sc.get("photo"):                       # la photo demandee pour ce dernier ecran l'emporte
                break
    contacts = [l.strip() for l in str(sc.get("contact") or "").split("\n") if l.strip()][:3]
    haut = ctx.h * (0.07 if personne is not None else 0.30)
    hauteur = titre(ctx, image, sc.get("texte", ""), haut + ctx.h * 0.05, 128, ctx.h * 0.2, t, encre, fort)
    y = haut + ctx.h * 0.05 + hauteur / 2 + ctx.px(130)
    a = expo((t - 0.35) / 0.4)
    if a > 0:
        libelle = mv.sans_balises(sc.get("bouton") or "Contactez-nous")
        sur = ctx.t["sur_accent"]
        calque = texte(libelle, taille_pour(libelle, ctx.px(70), ctx.l * 0.7), sur)
        l, h = calque.width + ctx.px(110), int(calque.height + ctx.px(60))
        bouton = Image.new("RGBA", (l * 2, h * 2), (0, 0, 0, 0))
        ImageDraw.Draw(bouton).rounded_rectangle((0, 0, l * 2 - 1, h * 2 - 1), radius=h, fill=ctx.t["accent"] + (255,))
        bouton = bouton.resize((l, h), Image.LANCZOS)
        bouton.alpha_composite(calque, ((l - calque.width) // 2, (h - calque.height) // 2))
        poser(image, bouton, ctx.l / 2, y, 0.6 + 0.4 * a, a * 2)
    y += ctx.px(150)
    for i, ligne in enumerate(contacts):
        calque = texte(ligne, taille_pour(ligne, ctx.px(96 if i == 0 else 62), ctx.l * 0.86), encre if i == 0 else (170, 170, 180))
        monter(image, calque, ctx.l / 2, y, expo((t - 0.55 - 0.15 * i) / 0.4))
        y += calque.height + ctx.px(20)
    if personne is not None:
        place = ctx.h - y - ctx.px(10)
        if place > ctx.h * 0.2:
            echelle = min(place / personne.height, ctx.l * 0.94 / personne.width)
            grande = personne.resize((max(1, int(personne.width * echelle)), max(1, int(personne.height * echelle))), Image.LANCZOS)
            a = expo((t - 0.15) / 0.6)
            glisse = int((1 - a) * (ctx.h - y))
            # un aplat de la couleur du client derriere la personne : des vetements sombres ne se perdent pas dans le fond noir
            carte_haut = ctx.h - int(grande.height * 0.72)
            ImageDraw.Draw(image).rounded_rectangle((ctx.px(50), carte_haut + glisse, ctx.l - ctx.px(50), ctx.h + ctx.px(80) + glisse), radius=ctx.px(60), fill=ctx.t["accent"])
            image.paste(grande, (int((ctx.l - grande.width) / 2), ctx.h - grande.height + glisse), grande)
    return image


# --------------------------------------------------------------------------- photos

def photo(ctx, sc: dict, t: float, visible: float) -> Image.Image:
    if ctx.photo(sc.get("photo")) is None:
        return accroche(ctx, {**sc, "texte": sc.get("texte") or sc.get("sous_texte", "")}, t, visible)
    image, personne, boite = plein_ecran(ctx, sc["photo"])
    legende = str(sc.get("texte") or "")
    mots = mv.sans_balises(legende).split()
    avance = mv.borne(t / max(0.5, visible))
    if personne is not None and mots and len(mv.sans_balises(legende)) <= 18:
        return _derriere(ctx, sc, image, personne, boite, t, avance)
    if personne is not None and mots and ctx.format == "vertical":
        return _qui_depasse(ctx, sc, image, personne, boite, t, avance)
    echelle = 1.0 + 0.2 * (1 - expo(t / 0.4)) + 0.06 * avance
    fx, fy = ctx.focale(sc.get("photo"))
    sortie = zoom_sur(image, echelle, ctx.l * fx, ctx.h * fy)
    if legende or sc.get("sous_texte"):
        voile_bas(ctx, sortie, 0.9, 0.45)
        sous = sc.get("sous_texte")
        hauteur = titre(ctx, sortie, legende, ctx.h * (0.74 if sous else 0.78), 120, ctx.h * 0.24, t - 0.12, BLANC, mv.accent_lisible([ctx.t["accent"], ctx.t["accent2"]], NOIR))
        bloc(ctx, sortie, sous, ctx.h * 0.74 + hauteur / 2 + ctx.px(80), 46, ctx.px(160), (215, 215, 222), (t - 0.45) / 0.4)
    return sortie


def _derriere(ctx, sc, image, personne, boite, t, avance) -> Image.Image:
    """Le mot passe derriere la personne, qui avance un peu plus vite que le decor."""
    z = 1.03 + 0.025 * avance
    fond = zoom_sur(image, z, ctx.l / 2, ctx.h / 2)
    flou = 3.5 * expo(t / 0.5)
    if flou > 0.3:
        fond = fond.filter(ImageFilter.GaussianBlur(flou))
    qui = zoom_sur(personne, z, ctx.l / 2, ctx.h / 2)
    lettres = mv.sans_balises(sc.get("texte", ""))
    taille = taille_pour(lettres, ctx.px(330), ctx.l * 0.92)
    tete = ctx.h / 2 + (boite[1] - ctx.h / 2) * z
    a = expo(t / 0.55)
    y = max(taille * 0.75, tete - taille * 0.18) + (1 - a) * ctx.px(330)
    poser(fond, texte(lettres, taille, BLANC), ctx.l / 2, y, 1.0 + 0.05 * avance, t / 0.12)
    qui = zoom_sur(qui, 1.0 + 0.08 * avance, (boite[0] + boite[2]) / 2, ctx.h)
    fond.paste(qui, (0, 0), qui)
    if sc.get("sous_texte"):
        voile_bas(ctx, fond, 0.85, 0.55)
        titre(ctx, fond, sc["sous_texte"], ctx.h * 0.82, 76, ctx.h * 0.16, t - 0.35, BLANC, BLANC)
    return fond


def _qui_depasse(ctx, sc, image, personne, boite, t, avance) -> Image.Image:
    """Une carte d'ou la personne sort : sa tete depasse du cadre."""
    fond_, encre, fort = fonds(ctx)[2]
    sortie = plan(ctx, fond_)
    memo = ctx.__dict__.setdefault("kn", {})
    cle = ("floue", int(sc["photo"]))
    if cle not in memo:
        memo[cle] = image.filter(ImageFilter.GaussianBlur(ctx.px(22)))
    decalage = int(ctx.h * 0.36 - boite[1])                        # le haut de la tete toujours au meme endroit, sous le titre
    carte_haut, carte_bas = int(ctx.h * 0.36 + (boite[3] - boite[1]) * 0.24), int(ctx.h * 0.93)
    carte_haut = min(carte_haut, carte_bas - ctx.px(500))
    montee = int((1 - expo(t / 0.45)) * ctx.h * 0.4)
    masque = Image.new("L", (ctx.l, ctx.h), 0)
    ImageDraw.Draw(masque).rounded_rectangle((ctx.px(50), carte_haut + montee, ctx.l - ctx.px(50), carte_bas + montee), radius=ctx.px(56), fill=255)
    sortie.paste(memo[cle], (0, 0), masque)
    s = 1.0 + 0.11 * expo((t - 0.25) / 0.6) + 0.02 * avance
    qui = zoom_sur(personne, s, ctx.l / 2, boite[3])
    calque = Image.new("RGBA", (ctx.l, ctx.h), (0, 0, 0, 0))
    calque.paste(qui, (0, decalage + montee))
    zone = masque.copy()                                             # dans la carte, et librement au-dessus d'elle
    ImageDraw.Draw(zone).rectangle((ctx.px(50), 0, ctx.l - ctx.px(50), carte_haut + montee + ctx.px(60)), fill=255)
    sortie.paste(calque, (0, 0), ImageChops.multiply(calque.getchannel("A"), zone))
    titre(ctx, sortie, sc.get("texte", ""), ctx.h * 0.18, 140, ctx.h * 0.22, t - 0.08, encre, fort)
    return sortie


def _coefficients(quad: list, l: int, h: int) -> tuple:
    """Perspective PIL : point de l'ecran -> point de la grande planche."""
    import numpy as np
    a, b = [], []
    for (x, y), (u, v) in zip(quad, ((0, 0), (l, 0), (l, h), (0, h))):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        b.append(u)
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b.append(v)
    return tuple(np.linalg.solve(np.array(a, float), np.array(b, float)))


def mur(ctx, sc: dict, t: float, visible: float) -> Image.Image:
    """Mur de photos en perspective qui defile, puis la photo choisie avance au premier plan et remplit l'ecran."""
    numeros = [n for n in (sc.get("photos") or []) if ctx.photo(n) is not None]
    tous = [n for n in range(1, len(ctx.images) + 1) if ctx.photo(n) is not None]
    legende = sc.get("titre") or sc.get("texte") or ""
    if not numeros:
        return accroche(ctx, {**sc, "texte": legende}, t, visible)
    choisie = numeros[0]
    if len(tous) < 3:                                                # trop peu de photos pour un mur : elles se succedent en plein ecran
        pas = max(0.5, visible / len(numeros))
        k = min(len(numeros) - 1, int(t / pas))
        return photo(ctx, {"photo": numeros[k], "texte": legende, "sous_texte": sc.get("sous_texte")}, t - k * pas, pas)
    cl, ch, g = ctx.px(460), ctx.px(600), ctx.px(28)
    colonnes, rangs = (4, 5) if ctx.format == "vertical" else (6, 3)
    lp, hp = colonnes * cl + (colonnes - 1) * g, rangs * ch + (rangs - 1) * g
    fin_mur = max(0.7, min(visible * 0.55, visible - 0.9))
    u = mv.borne(min(t, fin_mur) / fin_mur)
    avance = ctx.px(520) * (0.5 * expo(u * 0.8) + 0.5 * u)
    memo = ctx.__dict__.setdefault("kn", {})
    planche = Image.new("RGB", (lp, hp), NOIR)
    arrondi = memo.get("tuile")
    if arrondi is None:
        arrondi = memo["tuile"] = Image.new("L", (cl, ch), 0)
        ImageDraw.Draw(arrondi).rounded_rectangle((0, 0, cl - 1, ch - 1), radius=ctx.px(40), fill=255)
    for col in range(colonnes):
        for i in range(-2, rangs + 3):
            numero = tous[(i * colonnes + col * 3) % len(tous)]
            y = i * (ch + g) - avance if col % 2 == 0 else i * (ch + g) + avance - ctx.px(560)
            if -ch < y < hp:
                cle = ("mur", numero)
                if cle not in memo:
                    memo[cle] = mv.recadrer(ctx.photo(numero).convert("RGB"), cl, ch, 1.02, focale=ctx.focale(numero))
                planche.paste(memo[cle], (col * (cl + g), int(y)), arrondi)
    p = expo(u * 0.9)
    rx, rz, k = math.radians(46 - 30 * p), math.radians(-20 + 13 * p), 0.78 + 0.16 * p + 0.06 * u
    quad = []
    for x, y in ((-lp / 2, -hp / 2), (lp / 2, -hp / 2), (lp / 2, hp / 2), (-lp / 2, hp / 2)):
        x, y = x * math.cos(rz) - y * math.sin(rz), x * math.sin(rz) + y * math.cos(rz)
        y, z = y * math.cos(rx), -y * math.sin(rx)
        f = ctx.px(3000) / (ctx.px(3000) + z)
        quad.append((ctx.l / 2 + x * f * k, ctx.h / 2 + y * f * k))
    image = planche.transform((ctx.l, ctx.h), Image.PERSPECTIVE, _coefficients(quad, lp, hp), resample=Image.BILINEAR)
    if t > fin_mur:
        q = expo((t - fin_mur) / 0.55)
        l, h = int(cl * 0.5 + (ctx.l - cl * 0.5) * q), int(ch * 0.5 + (ctx.h - ch * 0.5) * q)
        carte = mv.recadrer(ctx.photo(choisie).convert("RGB"), l, h, 1.02 + 0.07 * (t - fin_mur), focale=ctx.focale(choisie)).convert("RGBA")
        if q < 0.99:
            masque = Image.new("L", (l, h), 0)
            ImageDraw.Draw(masque).rounded_rectangle((0, 0, l - 1, h - 1), radius=max(1, int(ctx.px(60) * (1 - q))), fill=255)
            carte.putalpha(masque)
            carte = carte.rotate((1 - q) * 14, resample=Image.BICUBIC, expand=True)
        image.paste(carte, ((ctx.l - carte.width) // 2, (ctx.h - carte.height) // 2), carte)
        if q > 0.6 and legende:
            voile_bas(ctx, image, 0.85, 0.5)
            titre(ctx, image, legende, ctx.h * 0.8, 124, ctx.h * 0.22, t - fin_mur - 0.3, BLANC, mv.accent_lisible([ctx.t["accent"], ctx.t["accent2"]], NOIR))
    return image


# --------------------------------------------------------------------------- assemblage et sons

SCENES = {"hook": accroche, "mots": mots_chocs, "chiffre": chiffre, "liste": liste, "etape": etape, "citation": citation, "avis": avis, "marque": marque,
          "cta": appel, "photo": photo, "mosaique": mur, "realisation": mur}


def gere(type_scene: str) -> bool:
    return type_scene in SCENES


def visible_de(sc: dict, derniere: bool) -> float:
    return float(sc.get("duree") or 3.0) - (0.0 if derniere else mv.DUREE_TRANSITION)


def scene(ctx, sc: dict, t: float, derniere: bool):
    """Image de la scene a l'instant t, ou None quand ce type garde son dessin habituel. Flou de mouvement pendant l'arrivee du plan."""
    dessin = SCENES.get(sc["type"])
    if dessin is None:
        return None
    visible = visible_de(sc, derniere)
    t = max(0.0, t)
    image = dessin(ctx, sc, t, visible)
    if t < ARRIVEE:
        for k in (1, 2):
            image = Image.blend(image, dessin(ctx, sc, t + k / 100, visible), 1.0 / (k + 1))
    return image


def evenements(scenes: list, positions: list) -> list:
    """[(instant, nom du son)] : un son par coupe et par element qui arrive (memes sons que les autres directions)."""
    sortie = []
    for i, (sc, (debut, _)) in enumerate(zip(scenes, positions)):
        visible = visible_de(sc, i == len(scenes) - 1)
        genre = sc["type"]
        sortie.append((debut + 0.03, "impact" if i == 0 or genre in ("cta", "marque") else "whoosh"))
        if genre == "hook":
            eclairs, instant = decoupage_hook(sc, visible)
            sortie += [(debut + k * instant / len(eclairs), "clic") for k in range(1, len(eclairs))]
            if eclairs:
                sortie.append((debut + instant, "impact"))
        elif genre == "mots":
            nombre = len([p for p in sc.get("items") or [] if str(p).strip()][:5]) or 1
            sortie += [(debut + k * float(sc.get("duree") or 3.0) / nombre, "impact") for k in range(1, nombre)]
        elif genre == "liste":
            nombre = len([p for p in sc.get("items") or [] if str(p).strip()][:5]) or 1
            pas = max(0.3, (visible - 0.45) / nombre)
            sortie += [(debut + 0.2 + k * pas, "clic") for k in range(nombre)]
        elif genre == "chiffre":
            sortie.append((debut + 1.1, "ding"))
        elif genre in ("citation", "avis"):
            sortie += [(debut + 0.35, "pop"), (debut + 0.85, "ding")]
        elif genre == "cta":
            sortie.append((debut + 0.45, "pop"))
        elif genre in ("mosaique", "realisation"):
            sortie.append((debut + max(0.7, min(visible * 0.55, visible - 0.9)), "impact"))
    gardes, dernier = [], -1.0
    for instant, nom in sorted(sortie):
        if instant - dernier >= 0.2:
            gardes.append((round(instant, 2), nom))
            dernier = instant
    return gardes
