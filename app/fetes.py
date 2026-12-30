"""
Jours feries francais et grandes dates commerciales, affiches dans le calendrier des publications (demande du 29/12/2026, idee reprise de
Hootsuite). Tout est calcule, rien n'est lu a l'exterieur. « avance » : nombre de jours avant la date ou proposer la publication.
"""

from datetime import date, timedelta

LUNDI, MERCREDI, JEUDI, DIMANCHE = 0, 2, 3, 6


def paques(annee: int) -> date:
    a, b, c = annee % 19, annee // 100, annee % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 19 * l) // 433
    mois = (h + l - 7 * m + 90) // 25
    return date(annee, mois, (h + l - 7 * m + 33 * mois + 19) % 32)


def _nieme(annee: int, mois: int, jour_semaine: int, n: int) -> date:
    premier = date(annee, mois, 1)
    return premier + timedelta(days=(jour_semaine - premier.weekday()) % 7 + 7 * (n - 1))


def _dernier(annee: int, mois: int, jour_semaine: int) -> date:
    fin = date(annee + mois // 12, mois % 12 + 1, 1) - timedelta(days=1)
    return fin - timedelta(days=(fin.weekday() - jour_semaine) % 7)


def soldes_hiver(annee: int) -> date:
    """2e mercredi de janvier, avance au 1er s'il tombe apres le 12 (regle du Code de commerce)."""
    jour = _nieme(annee, 1, MERCREDI, 2)
    return jour - timedelta(days=7) if jour.day > 12 else jour


def soldes_ete(annee: int) -> date:
    """Dernier mercredi de juin, avance d'une semaine s'il tombe apres le 28."""
    jour = _dernier(annee, 6, MERCREDI)
    return jour - timedelta(days=7) if jour.day > 28 else jour


def _annee(annee: int) -> list:
    """[(date, nom, ferie, avance, « a l'occasion de ... »)]."""
    p = paques(annee)
    meres = _dernier(annee, 5, DIMANCHE)
    if meres == p + timedelta(days=49):                       # jour de la Pentecote : reportee au 1er dimanche de juin
        meres = _nieme(annee, 6, DIMANCHE, 1)
    epiphanie = _nieme(annee, 1, DIMANCHE, 1)
    if epiphanie.day == 1:
        epiphanie += timedelta(days=7)
    return [
        (date(annee, 1, 1), "Jour de l'an", True, 0, "la nouvelle année (vœux)"),
        (epiphanie, "Épiphanie", False, 2, "l'Épiphanie (la galette)"),
        (soldes_hiver(annee), "Soldes d'hiver", False, 0, "le début des soldes d'hiver"),
        (date(annee, 2, 2), "Chandeleur", False, 1, "la Chandeleur"),
        (date(annee, 2, 14), "Saint-Valentin", False, 4, "la Saint-Valentin"),
        (p - timedelta(days=47), "Mardi gras", False, 2, "Mardi gras"),
        (_nieme(annee, 3, DIMANCHE, 1), "Fête des grands-mères", False, 4, "la fête des grands-mères"),
        (date(annee, 3, 8), "Droits des femmes", False, 0, "la Journée internationale des droits des femmes"),
        (date(annee, 3, 20), "Printemps", False, 0, "l'arrivée du printemps"),
        (p, "Pâques", False, 4, "Pâques"),
        (p + timedelta(days=1), "Lundi de Pâques", True, 0, "le lundi de Pâques"),
        (date(annee, 5, 1), "1er mai", True, 1, "le 1er mai"),
        (date(annee, 5, 8), "8 mai", True, 0, "le 8 mai"),
        (p + timedelta(days=39), "Ascension", True, 2, "le week-end de l'Ascension"),
        (p + timedelta(days=50), "Lundi de Pentecôte", True, 2, "le week-end de la Pentecôte"),
        (meres, "Fête des mères", False, 6, "la fête des mères"),
        (_nieme(annee, 6, DIMANCHE, 3), "Fête des pères", False, 6, "la fête des pères"),
        (date(annee, 6, 21), "Été et musique", False, 0, "l'arrivée de l'été et la Fête de la musique"),
        (soldes_ete(annee), "Soldes d'été", False, 0, "le début des soldes d'été"),
        (date(annee, 7, 14), "14 juillet", True, 0, "le 14 juillet"),
        (date(annee, 8, 15), "15 août", True, 0, "le 15 août"),
        (date(annee, 9, 1), "Rentrée", False, 0, "la rentrée"),
        (date(annee, 10, 31), "Halloween", False, 4, "Halloween"),
        (date(annee, 11, 1), "Toussaint", True, 2, "la Toussaint"),
        (date(annee, 11, 11), "11 novembre", True, 0, "le 11 novembre"),
        (_nieme(annee, 11, JEUDI, 4) + timedelta(days=1), "Black Friday", False, 3, "le Black Friday"),
        (date(annee, 12, 25), "Noël", True, 5, "Noël"),
        (date(annee, 12, 31), "Saint-Sylvestre", False, 0, "le réveillon de la Saint-Sylvestre"),
    ]


def entre(debut: date, fin: date) -> list:
    trouves = [e for annee in range(debut.year, fin.year + 1) for e in _annee(annee) if debut <= e[0] <= fin]
    return [{"date": j.isoformat(), "nom": nom, "ferie": ferie, "avance": avance, "occasion": occasion}
            for j, nom, ferie, avance, occasion in sorted(trouves, key=lambda e: e[0])]
