"""
Trois outils gratuits de jonathanhauet.com (demande de Jonathan du 17/12/2026 : « quelque chose d'inédit », « est-ce qu'on peut avoir
quelque chose de gratuit ? », « ok pour les 3 »). Aucune API payante :

- /api/outils/site : « Votre site est-il lisible par Google et les IA ? » (controle de geo_technique : robots.txt et robots des IA,
  pare-feu, sitemap, donnees structurees, texte sans JavaScript, balises) + telephone et ville, lus sur les pages publiques du site ;
- /api/outils/recherches : « Ce que vos clients tapent sur Google » (saisie automatique de Google, google_autocomplete), rangees par intention ;
- /api/outils/ia : « Que repond l'IA ? » : la question posee a Gemini avec la recherche Google (ia_visibilite.interroger_gemini),
  sans analyse par une autre IA (la presence du nom est cherchee par le code). Plafond par jour (OUTILS_IA_PAR_JOUR, 20 par defaut).

Limites par adresse IP et globales, resultats gardes en memoire (un meme site ou une meme question ne refait pas les appels).
CORS pour jonathanhauet.com seulement, comme outil_avis_public.
"""

import os
import re
import time
import unicodedata
from collections import defaultdict, deque
from datetime import date
from urllib.parse import urlparse

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import geo_technique, google_autocomplete, ia_visibilite

ORIGINES = ("https://www.jonathanhauet.com", "https://jonathanhauet.com")
IA_PAR_JOUR = int(os.getenv("OUTILS_IA_PAR_JOUR", "20") or 20)

_appels = defaultdict(deque)
_cache = {}


def trop(cle: str, maximum: int, fenetre_s: int) -> bool:
    maintenant = time.monotonic()
    file = _appels[cle]
    while file and maintenant - file[0] > fenetre_s:
        file.popleft()
    if len(file) >= maximum:
        return True
    file.append(maintenant)
    if len(_appels) > 20000:
        _appels.clear()
    return False


def depuis_cache(cle: str, duree_s: int):
    valeur = _cache.get(cle)
    if valeur and time.monotonic() - valeur[0] < duree_s:
        return valeur[1]
    return None


def garder(cle: str, valeur):
    if len(_cache) > 3000:
        _cache.clear()
    _cache[cle] = (time.monotonic(), valeur)
    return valeur


def entetes(request: Request) -> dict:
    h = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"}
    origine = request.headers.get("origin", "")
    if origine in ORIGINES:
        h["Access-Control-Allow-Origin"] = origine
        h["Vary"] = "Origin"
    return h


def ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def erreur(request: Request, message: str, code: int = 400):
    return JSONResponse({"erreur": message}, status_code=code, headers=entetes(request))


def sans_accents(texte: str) -> str:
    texte = unicodedata.normalize("NFKD", (texte or "").lower().replace("’", "'"))
    return "".join(c for c in texte if not unicodedata.combining(c))


def mot_propre(valeur: str, maximum: int = 40) -> str:
    """Metier ou ville : lettres, chiffres, espaces, tirets et apostrophes seulement."""
    valeur = re.sub(r"\s+", " ", (valeur or "").replace("’", "'")).strip()[:maximum]
    return valeur if len(valeur) >= 2 and re.fullmatch(r"[\w' .\-]+", valeur) else ""


# ------------------------------------------------------------------------------------------------ 1. site lisible par Google et les IA

RE_TEL = re.compile(r"(?<!\d)(?:\+33\s?|0)[1-9](?:[\s.\-]?\d{2}){4}(?!\d)")

CORRECTIFS_PUBLICS = {
    "llms_txt": "Facultatif : un fichier texte /llms.txt peut résumer votre activité et vos pages importantes pour les assistants IA. "
                "Ce n'est pas un standard de Google : à faire après le reste.",
    "json_ld_local": "Ajoutez dans la page d'accueil un bloc de données structurées LocalBusiness (nom, adresse, téléphone, horaires, "
                     "zone desservie). Votre extension SEO ou votre créateur de site le propose souvent.",
}


def numeros(texte: str) -> set:
    return {re.sub(r"\D", "", n).replace("33", "0", 1) if n.startswith("+") else re.sub(r"\D", "", n) for n in RE_TEL.findall(texte or "")}


def analyser_site(url: str, ville: str = "") -> dict:
    resultat = geo_technique.controler_site(url)
    page = resultat["page"]
    controles = []
    for c in resultat["controles"]:
        c = dict(c)
        if c["code"] in CORRECTIFS_PUBLICS and c["statut"] != "ok":
            c["correctif"] = CORRECTIFS_PUBLICS[c["code"]]
        controles.append(c)

    tels = numeros(page.get("extrait_texte", ""))
    contact = next((u for u in resultat.get("sitemap_urls", []) if "contact" in u.lower() and urlparse(u).netloc == urlparse(resultat["url"]).netloc), "")
    tels_contact = set()
    if contact:
        code, html, _, _ = geo_technique._get(contact)
        if code == 200:
            tels_contact = numeros(geo_technique.analyser_page(html).get("extrait_texte", ""))
    tous = tels | tels_contact
    if not tous:
        controles.append(geo_technique._controle(
            "telephone", "Téléphone écrit sur le site", "avertissement",
            "Aucun numéro de téléphone n'a été trouvé en texte sur la page d'accueil" + (" ni sur la page contact." if contact else "."),
            "Écrivez votre numéro en texte (pas seulement dans une image), le même que sur votre fiche Google."))
    elif len(tous) > 1:
        controles.append(geo_technique._controle(
            "telephone", "Un seul numéro de téléphone", "avertissement",
            f"{len(tous)} numéros différents apparaissent sur le site : Google et les IA ne savent pas lequel est le bon.",
            "Gardez partout le même numéro principal, identique à celui de votre fiche Google."))
    else:
        controles.append(geo_technique._controle(
            "telephone", "Téléphone écrit sur le site", "ok",
            "Le même numéro de téléphone est écrit en texte" + (" sur l'accueil et la page contact." if tels and tels_contact else ".")))

    if ville:
        v = sans_accents(ville)
        if v in sans_accents(page.get("titre", "") + " " + page.get("description", "")):
            controles.append(geo_technique._controle("ville", f"« {ville} » dans le titre de l'accueil", "ok",
                                                     "La ville apparaît dans le titre ou la description de la page d'accueil."))
        elif v in sans_accents(page.get("extrait_texte", "")):
            controles.append(geo_technique._controle(
                "ville", f"« {ville} » dans le titre de l'accueil", "avertissement",
                "La ville est dans le texte de la page, mais pas dans son titre ni sa description.",
                "Mettez le métier et la ville dans le titre de la page d'accueil (ex. « Plombier à Saintes | Votre nom »)."))
        else:
            controles.append(geo_technique._controle(
                "ville", f"« {ville} » sur la page d'accueil", "probleme",
                "La ville n'apparaît ni dans le titre ni dans le texte de la page d'accueil.",
                "Dites clairement où vous travaillez : ville et secteur dans le titre et dans le texte."))

    points = {"ok": 1.0, "avertissement": 0.5, "probleme": 0.0}
    score = round(100 * sum(points[c["statut"]] for c in controles) / len(controles))
    return {"url": resultat["url"], "score": score, "titre_page": page.get("titre", "")[:120],
            "controles": [{k: c[k] for k in ("code", "titre", "statut", "detail", "correctif")} for c in controles]}


# ------------------------------------------------------------------------------------------------ 2. ce que les clients tapent sur Google

INTENTIONS = [
    ("urgence", "Urgence et disponibilité", ("urgence", "urgent", "dimanche", "nuit", "24h", "24/24", "week end", "weekend", "ferie", "ouvert", "rapide", "aujourd'hui", "aujourd")),
    ("prix", "Prix et devis", ("prix", "tarif", "cout", "combien", "pas cher", "devis", "€", "euro", "gratuit", "promo")),
    ("avis", "Avis et confiance", ("avis", "meilleur", "meilleure", "recommande", "recommandation", "top", "classement", "bon", "bonne", "serieux", "arnaque", "note")),
    ("proximite", "Proximité", ("pres de", "proche", "autour", "proximite", "secteur", "environs", "quartier")),
]


def contient(recherche: str, mot: str) -> bool:
    """Mot entier (« devis » ne prend pas « Devisse »), debut de mot pour les racines longues (« recommand »), expression pour « pas cher »."""
    jetons = re.findall(r"[a-z0-9€/]+", sans_accents(recherche))
    cible = sans_accents(mot).strip()
    if " " in cible:
        return f" {cible} " in f" {' '.join(jetons)} "
    return any(j == cible or (len(cible) >= 6 and j.startswith(cible)) for j in jetons)


def ranger(suggestions: list) -> list:
    groupes = {cle: [] for cle, _, _ in INTENTIONS}
    autres = []
    for s in suggestions:
        cle = next((c for c, _, mots in INTENTIONS if any(contient(s, m) for m in mots)), None)
        (groupes[cle] if cle else autres).append(s)
    sortie = [{"cle": c, "titre": t, "recherches": groupes[c]} for c, t, _ in INTENTIONS if groupes[c]]
    if autres:
        sortie.append({"cle": "autres", "titre": "Autres recherches", "recherches": autres})
    return sortie


METIER_EMPLOI = ("devenir", "formation", "salaire", "cap ", "alternance", "apprenti", "emploi", "recrutement", "recrute", "offre d'emploi",
                 "ecole", "fiche metier", "metier de", "stage", "interim", "convention collective", "bac pro", "diplome", "chomage", "independant", "auto entrepreneur",
                 "gagne", "en france", "anglais", "traduction", "synonyme", "definition", "black friday", "soldes")
SUFFIXES_METIER = ("prix", "tarif", "devis", "avis", "urgence", "pas cher", "dimanche", "week end", "nuit", "pres de chez moi", "combien coute",
                   "ou trouver", "rapide", "agree", "garantie", "intervention")


def _mots(texte: str) -> list:
    return re.findall(r"[a-z0-9]+", sans_accents(texte))


def utile(recherche: str) -> bool:
    n = " " + " ".join(_mots(recherche)) + " "
    return not any(" " + m in n for m in METIER_EMPLOI)


def du_metier(recherche: str, metier: str) -> bool:
    """Tous les mots principaux du metier, mot pour mot (« boulangerie » ne prend pas « Boulanger », l'enseigne d'electromenager)."""
    mots = set(_mots(recherche))
    principaux = [m for m in _mots(metier) if len(m) >= 4] or _mots(metier)
    return all(m in mots for m in principaux)


def chercher_recherches(metier: str, ville: str) -> dict:
    """Recherches locales (« metier ville ... » qui contiennent bien la ville : la saisie de Google complete aussi vers d'autres villes),
    puis recherches sur le metier lui-meme (prix, urgence, avis..., questions), sans celles qui parlent d'emploi ou de formation."""
    mots_ville = _mots(ville)
    local = google_autocomplete.rechercher(f"{metier} {ville}")
    locales = [s for s in local["suggestions"] + local["questions"]
               if all(m in _mots(s) for m in mots_ville) and utile(s) and du_metier(s, metier)]
    requetes = [f"{metier} {suffixe}" for suffixe in SUFFIXES_METIER] + [f"{p} {metier}" for p in google_autocomplete.PREFIXES_QUESTIONS]
    generales = sorted((s for s in google_autocomplete._executer_en_parallele(requetes) if utile(s) and du_metier(s, metier) and s not in locales), key=str.lower)
    questions = [s for s in generales if _mots(s)[:1] and _mots(s)[0] in {"comment", "pourquoi", "combien", "quand", "ou", "quel", "quelle", "qui", "quels", "quelles", "est"}]
    generales = [s for s in generales if s not in questions]
    locales, generales, questions = locales[:80], generales[:60], questions[:30]
    return {"metier": metier, "ville": ville, "total": len(locales) + len(generales) + len(questions),
            "locales": locales, "groupes": ranger(generales), "questions": questions}


# ------------------------------------------------------------------------------------------------ 3. que repond l'IA ?

MOTS_JURIDIQUES = {"sarl", "sas", "sasu", "eurl", "sa", "ei", "eirl", "sci", "ets", "etablissements", "et", "fils", "&", "le", "la", "les", "l", "de", "du", "des"}
_jour = {"date": None, "nombre": 0}


def nom_cite(nom: str, texte: str) -> bool:
    n, t = sans_accents(nom), sans_accents(texte)
    n = re.sub(r"[^a-z0-9' ]+", " ", n)
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    if len(n.strip()) >= 3 and f" {n.strip()} " in f" {t} ":
        return True
    mots = [m for m in n.split() if m not in MOTS_JURIDIQUES and len(m) >= 3]
    return bool(mots) and len(" ".join(mots)) >= 5 and f" {' '.join(mots)} " in f" {t} "


def quota_du_jour() -> bool:
    if _jour["date"] != date.today():
        _jour.update(date=date.today(), nombre=0)
    if _jour["nombre"] >= IA_PAR_JOUR:
        return False
    _jour["nombre"] += 1
    return True


def question_ia(metier: str, ville: str) -> str:
    return f"Je cherche un {metier} à {ville}. Lesquels me conseilles-tu ? Donne quelques noms d'entreprises avec une phrase pour chacune."


def domaines_sources(sources: list) -> list:
    """Sites consultes, par domaine (les liens de Gemini passent par des redirections temporaires de Google : on ne les garde pas)."""
    domaines = []
    for s in sources:
        d = s.get("domaine", "")
        if not d or "vertexaisearch" in d:
            d = ia_visibilite.domaine_depuis(s.get("titre", "")) if "." in (s.get("titre") or "") else ""
        if d and re.fullmatch(r"[a-z0-9.\-]+\.[a-z]{2,}", d) and d not in domaines:
            domaines.append(d)
    return domaines[:12]


def interroger(metier: str, ville: str) -> dict:
    recherches = []
    texte, sources = ia_visibilite.interroger_gemini(question_ia(metier, ville), recherches=recherches)
    return {"question": question_ia(metier, ville), "assistant": "Gemini (avec la recherche Google)", "texte": (texte or "")[:5000],
            "sources": domaines_sources(sources),
            "recherches": recherches[:10], "date": date.today().strftime("%d/%m/%Y")}


# ------------------------------------------------------------------------------------------------ routes

routeur = APIRouter()


@routeur.get("/api/outils/site")
def outil_site(request: Request, url: str = "", ville: str = ""):
    ville = mot_propre(ville)
    try:
        adresse = geo_technique.normaliser_url(url[:300])
    except geo_technique.ErreurControle:
        return erreur(request, "Entrez l'adresse de votre site (ex. www.monsite.fr).")
    cle = f"site|{urlparse(adresse).netloc.lower()}{urlparse(adresse).path}|{sans_accents(ville)}"
    deja = depuis_cache(cle, 3600)
    if deja:
        return JSONResponse(deja, headers=entetes(request))
    if trop("site|" + ip(request), 4, 600) or trop("site|tous", 40, 3600):
        return erreur(request, "Beaucoup de tests en ce moment : réessayez dans quelques minutes.", 429)
    try:
        return JSONResponse(garder(cle, analyser_site(adresse, ville)), headers=entetes(request))
    except geo_technique.ErreurControle as e:
        return erreur(request, str(e))
    except Exception:
        return erreur(request, "Le site n'a pas pu être analysé. Vérifiez l'adresse et réessayez.", 502)


@routeur.get("/api/outils/recherches")
def outil_recherches(request: Request, metier: str = "", ville: str = ""):
    metier, ville = mot_propre(metier), mot_propre(ville)
    if not metier or not ville:
        return erreur(request, "Indiquez votre métier et votre ville (lettres seulement).")
    cle = f"rech|{sans_accents(metier)}|{sans_accents(ville)}"
    deja = depuis_cache(cle, 86400)
    if deja:
        return JSONResponse(deja, headers=entetes(request))
    if trop("rech|" + ip(request), 5, 600) or trop("rech|tous", 40, 3600):
        return erreur(request, "Beaucoup de recherches en ce moment : réessayez dans quelques minutes.", 429)
    try:
        return JSONResponse(garder(cle, chercher_recherches(metier, ville)), headers=entetes(request))
    except Exception:
        return erreur(request, "Google n'a pas répondu. Réessayez dans un instant.", 502)


@routeur.get("/api/outils/ia")
def outil_ia(request: Request, metier: str = "", ville: str = "", nom: str = ""):
    metier, ville = mot_propre(metier), mot_propre(ville)
    nom = re.sub(r"\s+", " ", (nom or "")).strip()[:80]
    if not metier or not ville:
        return erreur(request, "Indiquez votre métier et votre ville (lettres seulement).")
    cle = f"ia|{sans_accents(metier)}|{sans_accents(ville)}"
    resultat = depuis_cache(cle, 7 * 86400)
    if not resultat:
        if trop("ia|" + ip(request), 3, 86400):
            return erreur(request, "Vous avez fait vos tests du jour : revenez demain.", 429)
        if not quota_du_jour():
            return erreur(request, "Le nombre de tests gratuits du jour est atteint : revenez demain.", 429)
        try:
            resultat = garder(cle, interroger(metier, ville))
        except Exception:
            return erreur(request, "L'assistant n'a pas répondu. Réessayez un peu plus tard.", 502)
    sortie = dict(resultat)
    sortie["nom"] = nom
    sortie["cite"] = nom_cite(nom, resultat["texte"]) if len(nom) >= 3 else None
    return JSONResponse(sortie, headers=entetes(request))
