"""
GEO (etre cite par les IA) : ce que l'audit regarde en plus des reponses de ChatGPT et Gemini.

- Pages citables : la page d'accueil dit-elle tout de suite ce que fait l'entreprise et ou (« reponse directe »), donne-t-elle des faits verifiables
  (chiffres, prix, delais, annees, tableau) et des questions / reponses ? Les IA citent les pages qui repondent vite et avec des faits.
- Mentions : sur quels sites tiers (presse, forums, Reddit, YouTube...) parle-t-on de l'entreprise ? Une mention, meme sans lien, compte pour les IA.
- Recherches des IA (« fan-outs ») : les recherches que ChatGPT et Gemini lancent vraiment pour repondre (relevees par ia_visibilite), regroupees.
"""

import html as html_stdlib
import re
import unicodedata
from urllib.parse import urlparse

# ---------------------------------------------------------------------------------------------------------------- outils texte

def _compact(texte: str) -> str:
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in unicodedata.normalize("NFD", texte or "") if unicodedata.category(c) != "Mn").lower())


def _texte(fragment: str) -> str:
    return " ".join(html_stdlib.unescape(re.sub(r"(?s)<[^>]+>", " ", fragment or "")).split())


def _sans_habillage(html: str) -> str:
    """Page sans scripts, styles, en-tete, menu ni pied de page : ce qui reste, c'est le contenu."""
    page = re.sub(r"(?is)<(script|style|noscript|svg|template)\b.*?</\1>", " ", html or "")
    return re.sub(r"(?is)<(header|nav|footer|aside)\b.*?</\1>", " ", page)


MOTS_VIDES = {"pour", "dans", "avec", "chez", "sans", "votre", "notre", "entreprise", "service", "services", "societe", "agence", "magasin", "boutique", "centre"}


def mots_activite(categorie: str) -> list:
    """Mots qui disent l'activite (categories de la fiche) : « Plombier » -> ["plombier"], « Achat d'or » -> ["achat"] ; 4 lettres au moins, sans mots vides ni doublons."""
    mots = [m for m in re.split(r"[^a-z0-9]+", "".join(c for c in unicodedata.normalize("NFD", (categorie or "").lower()) if unicodedata.category(c) != "Mn")) if len(m) >= 4]
    return list(dict.fromkeys(m for m in mots if m not in MOTS_VIDES))[:10]


# ---------------------------------------------------------------------------------------------------------------- pages citables

RE_FAITS = [
    r"\b\d[\d\s.,]*\s?(?:€|euros?\b)", r"\b\d+(?:[.,]\d+)?\s?%", r"\b(?:depuis|en|fondée? en|créée? en)\s(?:19|20)\d{2}\b",
    r"\b\d+\s(?:ans|années)\s(?:d['’]expérience|de métier|d['’]activité)", r"\b\d[\d\s.]*\s(?:clients|chantiers|interventions|réalisations|projets|avis|familles|élèves|patients|salariés|adhérents)\b",
    r"\b\d+\s?(?:h|heures?)\s?/\s?(?:24|7)\b|\b24\s?h\s?/\s?24\b|\b7\s?j\s?/\s?7\b", r"\b(?:sous|en)\s\d+\s(?:h|heures?|jours?|minutes?)\b", r"\b\d+\s?(?:km|kilomètres)\b",
    r"\b\d+(?:[.,]\d)?\s?/\s?5\b",
]


def analyser_page(html: str, categorie: str = "", ville: str = "") -> dict:
    """
    Lisibilite de la page pour une IA :
    {"reponse_directe": {"activite": bool, "ville": bool, "extrait": str}, "faits": {"nb": int, "exemples": [...], "tableau": bool},
     "faq": {"questions": int, "schema": bool, "exemples": [...]}}.
    La « reponse directe » se cherche dans le titre principal et les deux premiers paragraphes de contenu (hors menu et en-tete).
    """
    contenu = _sans_habillage(html)
    titres_h1 = [_texte(m) for m in re.findall(r"(?is)<h1\b[^>]*>(.*?)</h1>", contenu)]
    paragraphes = [p for p in (_texte(m) for m in re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", contenu)) if len(p) >= 60][:2]
    debut = " ".join(titres_h1[:1] + paragraphes)
    debut_compact = _compact(debut)
    activite = any(m in debut_compact for m in mots_activite(categorie)) if categorie else False
    ville_ok = bool(ville) and _compact(ville) in debut_compact

    texte = _texte(contenu)
    exemples = []
    for motif in RE_FAITS:
        for m in re.finditer(motif, texte, re.I):
            valeur = " ".join(m.group(0).split())
            if valeur.lower() not in (e.lower() for e in exemples):
                exemples.append(valeur)
    tableau = len(re.findall(r"(?is)<tr\b", contenu)) >= 2 or bool(re.search(r"(?is)<dl\b.*?<dt\b", contenu))

    schema = bool(re.search(r'"@type"\s*:\s*"FAQPage"', html or ""))
    questions = []
    for m in re.findall(r"(?is)<(?:h[2-5]|summary|dt|strong|button)\b[^>]*>(.*?)</(?:h[2-5]|summary|dt|strong|button)>", contenu):
        q = _texte(m)
        if q.endswith("?") and 12 <= len(q) <= 160 and q not in questions:
            questions.append(q)
    return {
        "reponse_directe": {"activite": activite, "ville": ville_ok, "extrait": debut[:280]},
        "faits": {"nb": len(exemples), "exemples": exemples[:6], "tableau": tableau},
        "faq": {"questions": len(questions), "schema": schema, "exemples": questions[:4]},
    }


# ---------------------------------------------------------------------------------------------------------------- mentions sur d'autres sites

PRESSE = ("ouest-france", "sudouest", "lavoixdunord", "ladepeche", "leparisien", "francebleu", "actu.fr", "20minutes", "lefigaro", "lemonde", "laprovence",
          "letelegramme", "midilibre", "lanouvellerepublique", "leprogres", "ledauphine", "estrepublicain", "dna.fr", "nicematin", "varmatin", "charentelibre",
          "larep", "lindependant", "bfmtv", "france3-regions", "francetvinfo", "liberation", "lexpress", "lejdd", "courrier-picard", "paris-normandie", "lamontagne",
          "lunion", "lest-eclair", "lejsl", "le-bien-public", "ledauphine", "republicain-lorrain", "corsematin", "lyonne", "maville", "petitbleu", "centrepresseaveyron",
          "la-croix", "challenges", "capital", "ouest-france.fr", "presse")
FORUMS = ("reddit", "quora", "forum", "doctissimo", "commentcamarche", "futura-sciences", "hardware.fr", "jeuxvideo.com", "routard", "voyageforum")
VIDEOS = ("youtube", "youtu.be", "tiktok", "dailymotion", "vimeo")
RESEAUX = ("facebook", "instagram", "linkedin", "x.com", "twitter", "pinterest", "threads")
ANNUAIRES = ("pagesjaunes", "yelp", "trustpilot", "tripadvisor", "justacote", "mappy", "118712", "118000", "societe.com", "pappers", "infogreffe", "manageo",
             "verif.com", "annuaire", "hoodspot", "cylex", "kompass", "lesbonnesadresses", "starofservice", "habitatpresto", "travaux.com", "google.", "apple.com",
             "bing.com", "waze", "foursquare", "planity", "doctolib", "avis-verifies", "guide", "petitfute", "michelin", "lafourchette", "thefork", "booking",
             "airbnb", "leboncoin", "kelest", "infobel", "europages", "corporama", "score3", "dirigeant", "entreprises.lefigaro", "local.fr", "laposte")
LIBELLES_MENTIONS = {"presse": "Presse et médias", "forums": "Forums et Reddit", "videos": "Vidéos (YouTube…)", "autres": "Autres sites (blogs, partenaires…)"}


def _categorie(domaine: str) -> str:
    for nom, liste in (("videos", VIDEOS), ("forums", FORUMS), ("reseaux", RESEAUX), ("annuaires", ANNUAIRES), ("presse", PRESSE)):
        if any(m in domaine for m in liste):
            return nom
    return "autres"


def classer_mentions(items: list, domaine_site: str = "") -> dict:
    """
    Resultats Google d'une recherche sur le nom de l'entreprise -> mentions par categorie, sans son propre site :
    {"presse": [...], "forums": [...], "videos": [...], "autres": [...], "annuaires": [...], "reseaux": [...], "tiers": int}
    (« tiers » : presse + forums + videos + autres, ce qui compte pour etre cite par une IA en plus des annuaires).
    """
    propre = (domaine_site or "").lower().removeprefix("www.")
    resultat = {c: [] for c in ("presse", "forums", "videos", "autres", "annuaires", "reseaux")}
    vus = set()
    for item in items or []:
        if item.get("type") not in (None, "organic", "video", "discussions_and_forums", "top_stories", "news"):
            continue
        url = item.get("url") or ""
        domaine = (item.get("domain") or urlparse(url).netloc or "").lower().removeprefix("www.")
        if not domaine or (propre and (domaine == propre or domaine.endswith("." + propre))) or url in vus:
            continue
        vus.add(url)
        resultat[_categorie(domaine)].append({"domaine": domaine, "url": url, "titre": (item.get("title") or domaine)[:120]})
    resultat["tiers"] = sum(len(resultat[c]) for c in ("presse", "forums", "videos", "autres"))
    return resultat


def chercher_mentions(nom: str, ville: str, domaine_site: str = "") -> dict:
    """Recherche Google « "Nom" Ville » (30 resultats, DataForSEO) puis classement des sites qui en parlent."""
    from . import citations

    requete = f'"{nom}" {ville}'.strip()
    items = citations._appeler_dataforseo(citations.URL_GOOGLE_ORGANIC, [{"keyword": requete, "location_name": "France", "language_code": "fr", "device": "desktop", "depth": 30}])
    return {"requete": requete, **classer_mentions(items, domaine_site)}


# ---------------------------------------------------------------------------------------------------------------- recherches lancees par les IA

def regrouper_recherches(par_moteur: list) -> list:
    """[(moteur, [recherches...]), ...] -> [{"requete", "moteurs": [...], "nb"}], les recherches identiques (casse, accents) regroupees, les plus frequentes d'abord."""
    noms = {"chatgpt": "ChatGPT", "gemini": "Gemini", "mode_ia": "Mode IA de Google"}
    groupes = {}
    for moteur, recherches in par_moteur:
        for r in recherches or []:
            r = " ".join(str(r).split())
            if not r:
                continue
            g = groupes.setdefault(_compact(r), {"requete": r, "moteurs": [], "nb": 0})
            g["nb"] += 1
            if noms.get(moteur, moteur) not in g["moteurs"]:
                g["moteurs"].append(noms.get(moteur, moteur))
    return sorted(groupes.values(), key=lambda g: (-g["nb"], g["requete"].lower()))[:20]
