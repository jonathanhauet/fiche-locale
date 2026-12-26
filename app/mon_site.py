"""
« Mon site » : page de decision pour jonathanhauet.com (demande de Jonathan du 23/12/2026 : « une page de suivi de mon site avec
Search Console et Analytics pour prendre de bonnes décisions »).

- /mon-site : page privee (Jonathan connecte seulement, aucun lien public). Elle repond a « qu'est-ce que je fais maintenant ? » :
  6 actions au plus, classees par clics a gagner, puis les chiffres cles, l'effet de la refonte et un verdict par page.
- /suivi-site/jonathan : tous les chiffres en detail, avec le moteur generique de suivi_site.py.

Sources, avec les connexions de l'agence : Search Console (recherches, pages, 16 mois), Google Analytics 4 (visites, seulement les
visiteurs qui acceptent les cookies), inspection d'URL (pages qui vendent : sont-elles dans Google ?), etat des adresses (redirection,
erreur), et les vraies demandes de la plateforme (audits gratuits, conversations du chat), qui ne dependent pas des cookies.

Pieges connus, expliques sur la page : bandeau cookies pose le 16/12/2026 (Analytics compte beaucoup moins de monde qu'avant, donc pas
de comparaison a cheval sur cette date), refonte le meme jour (4 semaines completes avant de juger), petits volumes (seuils minimaux).
Les gains sont des ordres de grandeur, calcules avec un taux de clic moyen par position : jamais une promesse.
"""

import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import unquote, urljoin, urlparse

import requests
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from . import chat_site, frequentation_assorh, models, search_console, suivi_site
from . import stats_salveo as moteur
from .database import SessionLocal, obtenir_session

CLE = "jonathan"                                               # entree de suivi_site.SITES
SOURCE = "decisions"                                           # ligne de suivi_site_cache
HOTE = "www.jonathanhauet.com"
PERIODES = (28, 90)
REFONTE = date(2026, 12, 16)                                   # nouvelles pages et bandeau cookies
MESURE_DEMANDES = date(2026, 12, 18)                           # premier jour complet des evenements Analytics (mesure_moderne.html)
JOURS_VERDICT = 28
MAX_ACTIONS = 6
MAX_ADRESSES = 40                                              # adresses verifiees sur le site a chaque lecture, 2 a la fois
REPERES = ((date(2026, 12, 16), "Refonte du site"), (date(2026, 12, 17), "Outils gratuits, guides, pages Apple et Belgique"),
           (date(2026, 12, 21), "Badge Google Partner"))
# Pages qui amenent des clients : elles passent devant les articles, et leur presence dans Google est verifiee.
PAGES_CLES = {
    "/": "Accueil", "/google-business-duo": "Accompagnement", "/conferences-formations": "Conférences et formations",
    "/formation-google-business-domination": "Formation en ligne", "/livre": "Livre", "/audit-seo-local": "Audit local gratuit",
    "/referencement-local-ia": "Référencement local et IA", "/publicite-google-ads": "Publicité Google Ads",
    "/publicite-facebook-instagram-meta-ads": "Publicité Facebook et Instagram", "/creation-site-internet-local": "Création de site local",
    "/expert-annonces-local-services-ads-google": "Local Services Ads", "/suspension-fiche-google-business-la-solution": "Fiche suspendue",
    "/visite-virtuelle-google-royan-charente-maritime": "Visite virtuelle", "/apple-business-connect": "Apple Business",
    "/referencement-local-belgique": "Belgique", "/outils-gratuits": "Outils gratuits", "/contact": "Contact",
}
EVENEMENTS = (("test_fiche_termine", "Tests de fiche terminés"), ("outil_avis_qr_cree", "QR codes d'avis créés"), ("outil_site_teste", "Sites testés"),
              ("outil_recherches_vues", "Recherches Google consultées"), ("outil_ia_teste", "Questions posées à l'IA"),
              ("clic_amazon", "Clics vers le livre sur Amazon"), ("clic_email", "Clics sur ton e-mail"))
SOURCES_IA = {"chatgpt": "ChatGPT", "openai": "ChatGPT", "perplexity": "Perplexity", "gemini": "Gemini", "copilot": "Copilot", "claude": "Claude",
              "mistral": "Mistral"}
# Part des personnes qui cliquent selon la place, valeurs prudentes (les reponses de l'IA de Google prennent une partie des clics).
TAUX_MOYEN = {1: .20, 2: .11, 3: .08, 4: .06, 5: .045, 6: .035, 7: .03, 8: .025, 9: .02, 10: .018}
AUTRES_MARQUES = ("hoodspot",)                                 # recherches de gens qui veulent un autre site : aucune place a gagner
QUESTION = re.compile(r"^(comment|pourquoi|quel|quelle|quels|quelles|combien|qui|que|quoi|est ce|c est quoi|ou|quand)\b")

_en_cours = threading.Event()
_verrou = threading.Lock()


# ---------- outils

def chemin(url: str) -> str:
    """« https://www.jonathanhauet.com/Livre/?x#a » -> « /livre »."""
    brut = unquote(urlparse(url).path if "://" in (url or "") else (url or "").split("?")[0].split("#")[0])
    return "/" + brut.strip("/").lower() if brut.strip("/") else "/"


def nom_page(c: str, titres: dict = None) -> str:
    return PAGES_CLES.get(c) or (titres or {}).get(c) or moteur.nom_page("https://" + HOTE + c)


def taux_moyen(position: float) -> float:
    place = max(1, round(position))
    return TAUX_MOYEN.get(place, .006 if place <= 20 else .001)


def ecart_net(apres: int, avant: int) -> bool:
    """Vrai si l'ecart entre deux comptages depasse ce que le hasard explique (petits volumes : 56 clics contre 77 ne prouve rien)."""
    return abs(apres - avant) > 2 * (apres + avant) ** .5


def evolution(apres: int, avant: int):
    e = moteur.evolution(apres, avant)
    if e and e["lecture"] != "neutre" and not ecart_net(apres, avant):
        return {"texte": e["texte"] + ", peut-être le hasard", "lecture": "neutre"}
    return e


def _jour(d: date) -> str:
    return moteur._jour(d.isoformat()) + (f" {d.year}" if d.year != date.today().year else "")


# ---------- lecture

def etat_adresse(url: str) -> dict:
    """{"code", "vers"} : une redirection vers une autre page du site donne son chemin. Une erreur 5xx est revue une fois (hebergement lent)."""
    for essai in (0, 1):
        try:
            r = requests.head(url, timeout=8, allow_redirects=False, headers={"User-Agent": "Mozilla/5.0 (compatible; FicheLocale)"})
        except requests.RequestException:
            return {"code": 0, "vers": ""}
        if r.status_code < 500 or essai:
            break
        time.sleep(2)
    vers = urljoin(url, r.headers.get("Location", "")) if r.status_code in (301, 302, 307, 308) else ""
    return {"code": r.status_code, "vers": chemin(vers) if vers and urlparse(vers).netloc.endswith("jonathanhauet.com") else ""}


def lire_titres() -> dict:
    """{chemin: titre} des pages et articles publies (API publique de WordPress), pour ne pas afficher des adresses sans accents."""
    titres = {}
    for genre in ("pages", "posts"):
        r = requests.get(f"https://{HOTE}/wp-json/wp/v2/{genre}", params={"per_page": 100, "_fields": "link,title"}, timeout=15,
                         headers={"User-Agent": "Mozilla/5.0 (compatible; FicheLocale)"})
        if r.status_code == 200:
            titres.update({chemin(x["link"]): html.unescape(x["title"]["rendered"]) for x in r.json()})
    return titres


def lire_search_console(identifiants, propriete: str, debut: date, fin: date) -> dict:
    nb = (fin - debut).days + 1
    d0, f0 = debut - timedelta(days=nb), debut - timedelta(days=1)
    lignes = lambda dim, d, f, n: [moteur._ligne(r) for r in moteur._lire(identifiants, propriete, d, f, [dim], n)]
    return {
        "pages": lignes("page", debut, fin, 1000), "pages_ref": lignes("page", d0, f0, 1000),
        "requetes": lignes("query", debut, fin, 2000), "requetes_ref": lignes("query", d0, f0, 2000),
        "couples": [{"recherche": r["keys"][0], "page": r["keys"][1], "clics": int(r.get("clicks", 0)), "affichages": int(r.get("impressions", 0)),
                     "position": float(r.get("position", 0))} for r in moteur._lire(identifiants, propriete, debut, fin, ["query", "page"], 5000)],
    }


def lire_analytics(identifiants, propriete: str, debut: date, fin: date) -> dict:
    nb = (fin - debut).days + 1
    d0, f0 = debut - timedelta(days=nb), debut - timedelta(days=1)

    def rapport(dims, metriques, d=debut, f=fin, filtre=None, limite=250):
        corps = {"dateRanges": [{"startDate": d.isoformat(), "endDate": f.isoformat()}], "dimensions": [{"name": x} for x in dims],
                 "metrics": [{"name": m} for m in metriques], "limit": limite}
        if filtre:
            corps["dimensionFilter"] = {"filter": {"fieldName": filtre[0], "stringFilter": {"matchType": filtre[1], "value": filtre[2]}}}
        return [{"cle": x[0], "v": [int(m) for m in v]} for x, v in suivi_site._ga4(identifiants, propriete, corps)]

    # demandes par page d'arrivee : la page de remerciement (toute la periode) et generate_lead (depuis le 17/12, voit aussi l'audit et
    # le chat) ; le plus grand des deux, car un meme formulaire declenche les deux
    merci = ("pagePath", "BEGINS_WITH", "/confirmation-demande")
    demandes = {}
    for x in rapport(["landingPage"], ["sessions"], filtre=merci) + rapport(["landingPage"], ["eventCount"], filtre=("eventName", "EXACT", "generate_lead")):
        demandes[x["cle"]] = max(demandes.get(x["cle"], 0), x["v"][0])
    return {
        "canaux": rapport(["sessionDefaultChannelGroup"], ["sessions"]), "canaux_ref": rapport(["sessionDefaultChannelGroup"], ["sessions"], d0, f0),
        "sources": rapport(["sessionSource"], ["sessions"]), "arrivees": rapport(["landingPage"], ["sessions", "engagedSessions"]),
        "evenements": rapport(["eventName"], ["eventCount"]),
        "demandes": [{"cle": c, "v": [n]} for c, n in demandes.items()],
        "formulaires": sum(x["v"][0] for x in rapport(["pagePath"], ["sessions"], filtre=merci)),
    }


def lire(db: Session, aujourd_hui: date) -> dict:
    """Toutes les sources. La Search Console est indispensable ; une panne d'Analytics ou de l'inspection est notee sans bloquer le reste."""
    identifiants, propriete = suivi_site.acces_search_console(db, CLE)
    rang = aujourd_hui.year * 12 + aujourd_hui.month - 1 - 15
    jours = sorted((moteur._ligne(r) for r in moteur._lire(identifiants, propriete, date(rang // 12, rang % 12 + 1, 1), aujourd_hui, ["date"], 600)),
                   key=lambda j: j["cle"])
    fin = date.fromisoformat(jours[-1]["cle"]) if jours else aujourd_hui - timedelta(days=search_console.RETARD_DONNEES_JOURS)
    d = {"fin": fin.isoformat(), "jours": jours, "periodes": {}, "erreurs": {}, "inspection": {}, "adresses": {}}
    analytics = frequentation_assorh.identifiants_analytics(db)
    if not analytics:
        d["erreurs"]["analytics"] = "Google Analytics n'est pas autorisé sur la connexion Search Console de la plateforme : reconnecte-la en laissant la case Analytics cochée."
    for nb in PERIODES:
        debut = fin - timedelta(days=nb - 1)
        p = {"du": debut.isoformat(), "au": fin.isoformat(), "sc": lire_search_console(identifiants, propriete, debut, fin), "ga": {}}
        if analytics and "analytics" not in d["erreurs"]:
            try:
                p["ga"] = lire_analytics(analytics, suivi_site.SITES[CLE]["ga4"], debut, fin)
            except Exception as erreur:                        # noqa: BLE001 - le reste de la page garde son interet
                d["erreurs"]["analytics"] = str(erreur)[:400]
        d["periodes"][str(nb)] = p
    adresse = lambda c: f"https://{HOTE}{c if c == '/' else c + '/'}"

    vues = {}                                                  # adresse exacte la plus affichee : la Search Console compare a la lettre pres
    for l in d["periodes"][str(max(PERIODES))]["sc"]["pages"]:
        url = l["cle"].split("#")[0]
        if l["affichages"] > vues.get(chemin(url), ("", 0))[1]:
            vues[chemin(url)] = (url, l["affichages"])

    def inspecter(c):
        try:
            etat = search_console.inspecter_url(identifiants, propriete, adresse(c))
            autre = vues.get(c, ("", 0))[0]
            if not etat["indexee"] and autre and autre != adresse(c):
                etat = search_console.inspecter_url(identifiants, propriete, autre)
            return etat, ""
        except Exception as erreur:                            # noqa: BLE001 - quota ou lenteur de Google
            return None, str(erreur)[:300]
    with ThreadPoolExecutor(5) as groupe:                      # une inspection prend plusieurs secondes chez Google
        for c, (etat, erreur) in zip(PAGES_CLES, groupe.map(inspecter, PAGES_CLES)):
            if etat:
                d["inspection"][c] = etat
            else:
                d["erreurs"]["inspection"] = erreur
    # adresses : les pages qui comptaient (periode d'avant) ou qui comptent, pour rattacher les anciennes a leur redirection
    poids = {}
    for p in d["periodes"].values():
        for l in p["sc"]["pages"] + p["sc"]["pages_ref"]:
            if urlparse(l["cle"]).netloc in (HOTE, "jonathanhauet.com"):
                c = chemin(l["cle"])
                poids[c] = max(poids.get(c, 0), l["clics"] * 100 + l["affichages"])
    a_voir = sorted(poids, key=lambda x: -poids[x])[:MAX_ADRESSES]
    with ThreadPoolExecutor(2) as groupe:                      # 2 a la fois : au-dela, l'hebergement du site renvoie des erreurs 500
        for i in range(0, len(a_voir), 4):
            lot = a_voir[i:i + 4]
            d["adresses"].update(zip(lot, groupe.map(lambda c: etat_adresse(adresse(c)), lot)))
            if all(not d["adresses"][c]["code"] for c in lot):  # le site ne repond pas a la plateforme : inutile d'insister
                d["erreurs"]["adresses"] = "ton site n'a pas répondu à la vérification : les redirections et les pages en erreur ne sont pas prises en compte cette fois."
                break
    try:
        d["titres"] = lire_titres()
    except Exception:                                          # noqa: BLE001 - sans les titres, on affiche l'adresse mise en forme
        d["titres"] = {}
    return d


# ---------- calculs

def _regrouper(lignes: list, redirige: dict) -> dict:
    """Pages par chemin ; une ancienne adresse redirigee compte avec sa nouvelle page."""
    pages = {}
    for l in lignes:
        c = chemin(l["cle"])
        c = redirige.get(c, c)
        p = pages.setdefault(c, {"clics": 0, "affichages": 0, "somme": 0.0})
        p["clics"] += l["clics"]
        p["affichages"] += l["affichages"]
        p["somme"] += l["position"] * l["affichages"]
    for p in pages.values():
        p["position"] = p.pop("somme") / p["affichages"] if p["affichages"] else 0.0
    return pages


def _cause_baisse(p: dict, r: dict) -> tuple:
    """(explication, quoi faire) en comparant places et affichages."""
    recul = p["position"] - r["position"] if p["affichages"] and r["affichages"] else 0
    vues = (p["affichages"] - r["affichages"]) / r["affichages"] if r["affichages"] else 0
    if not p["affichages"]:
        return "Google ne la montre plus du tout.", "Ouvre la page, puis demande une indexation dans la Search Console (Inspection de l'URL)."
    if recul >= 1.5:
        return (f"Elle a perdu des places : {moteur.nombre(r['position'], 1)}e en moyenne avant, {moteur.nombre(p['position'], 1)}e maintenant.",
                "Compare avec les pages qui sont passées devant : complète et mets à jour la tienne sur ce qu'elles expliquent mieux.")
    if vues <= -.25:
        return ("Sa place n'a presque pas bougé, mais elle est moins montrée : moins de gens font cette recherche.",
                "Ne change rien pour l'instant : c'est souvent la saison. Regarde de nouveau dans un mois.")
    return ("Elle est toujours aussi visible, mais on clique moins dessus.",
            "Réécris le titre et la description affichés dans Google (All in One SEO) : dis plus vite ce que la personne va trouver.")


def actions(d: dict, nb: int, est_marque) -> list:
    """Actions classees : pages en erreur ou absentes de Google d'abord, puis clics a gagner (les pages qui vendent comptent double)."""
    p = d["periodes"][str(nb)]
    sc = p["sc"]
    redirige = {c: e["vers"] for c, e in d["adresses"].items() if e.get("vers") and e["vers"] != c}
    pages, ref = _regrouper(sc["pages"], redirige), _regrouper(sc["pages_ref"], redirige)
    mois = 30 / nb
    liste = []
    nom_page = lambda c: globals()["nom_page"](c, d.get("titres"))

    def ajouter(genre, c, titre, pourquoi, faire, score, gain=0, preuves=()):
        cle = c in PAGES_CLES
        liste.append({"genre": genre, "page": c, "nom": nom_page(c) if c else "", "url": f"https://{HOTE}{c if c == '/' else c + '/'}" if c else "", "cle": cle,
                      "titre": titre, "pourquoi": pourquoi, "faire": faire, "score": score * (2 if cle and score < 900 else 1), "gain": round(gain * mois),
                      "preuves": list(preuves)[:4]})

    for c, e in d["adresses"].items():
        vu = pages.get(c, {}).get("affichages", 0) + ref.get(c, {}).get("affichages", 0)
        if e["code"] in (404, 410) and vu >= 20:
            ajouter("erreur", c, f"Répare « {nom_page(c)} »", f"Google montre encore cette page ({moteur._s(vu, 'affichage')}), mais elle répond « page introuvable ».",
                    "Crée une redirection vers la page la plus proche (WordPress › Outils › Redirection).", 950 + min(vu, 40))
    absentes = [c for c, i in d["inspection"].items() if not i["indexee"]]
    if absentes:
        ajouter("absente", absentes[0] if len(absentes) == 1 else "", f"Fais entrer {len(absentes)} pages importantes dans Google" if len(absentes) > 1
                else f"Fais entrer « {nom_page(absentes[0])} » dans Google",
                "Une page absente de Google ne peut amener personne.",
                "Search Console › colle l'adresse dans la barre du haut › « Demander une indexation ». Une dizaine par jour au maximum.", 900,
                preuves=[f"{nom_page(c)} : {d['inspection'][c]['etat'] or 'état inconnu'}" for c in absentes])
        liste[-1]["preuves"] = [f"{nom_page(c)} : {d['inspection'][c]['etat'] or 'état inconnu'}" for c in absentes]

    # recherches sans le nom de Jonathan, page par page
    seuil = 20 if nb <= 28 else 40
    par_page, par_recherche = {}, {}
    for x in sc["couples"]:
        c = chemin(x["page"])
        c = redirige.get(c, c)
        if est_marque(x["recherche"]) or any(a in x["recherche"].lower() for a in AUTRES_MARQUES):
            continue
        par_recherche.setdefault(x["recherche"], {}).setdefault(c, []).append(x)
        if x["affichages"] >= seuil and x["position"] <= 20:
            par_page.setdefault(c, []).append(x)
    place_de = lambda q, c: min((x["position"] for a, l in par_recherche[q].items() if a != c for x in l if x["affichages"] >= seuil / 2), default=99)
    for c, xs in par_page.items():
        xs = [x for x in xs if place_de(x["recherche"], c) > x["position"] - 3]       # une autre page du site est deja bien mieux placee : ne pas la concurrencer
        ignorees = [x for x in xs if x["position"] < 3 and x["affichages"] >= 30 and x["clics"] / x["affichages"] < .02]
        hautes = [x for x in xs if x["position"] < 4.5 and x not in ignorees]
        basses = [x for x in xs if x["position"] >= 4.5]
        manque = lambda x, cible: max(0.0, x["affichages"] * cible - x["clics"])
        gain_titre = sum(manque(x, taux_moyen(x["position"])) for x in hautes)
        gain_place = sum(manque(x, taux_moyen(3)) for x in basses) * .5                # on n'atteint pas la 3e place partout
        if sum(x["affichages"] for x in ignorees) >= 100:
            ajouter("invisible", c, f"Regarde ce que Google affiche au-dessus de « {nom_page(c)} »",
                    f"Elle est tout en haut pour {moteur._s(len(ignorees), 'recherche')}, et presque personne ne clique : {moteur._s(sum(x['affichages'] for x in ignorees), 'affichage')}, "
                    f"{moteur._s(sum(x['clics'] for x in ignorees), 'clic')}. Ce n'est pas normal à cette place. Souvent, des annonces, des fiches Maps ou la réponse de l'IA passent devant, "
                    "ou bien ce sont des outils de suivi de positions qui font la recherche, pas des clients.",
                    "Tape ces recherches en navigation privée, sur ton téléphone. Si ton résultat est caché sous le reste, vise d'autres recherches. S'il est bien visible, réécris son titre.",
                    8, preuves=[f"« {x['recherche']} » : {moteur._place(x['position'])} place, {moteur._s(x['affichages'], 'affichage')}, {moteur._s(x['clics'], 'clic')}"
                                for x in sorted(ignorees, key=lambda x: -x["affichages"])])
        dire = lambda l: [f"« {x['recherche']} » : {moteur._place(x['position'])} place, {moteur._s(x['affichages'], 'affichage')}, {moteur._s(x['clics'], 'clic')}"
                          for x in sorted(l, key=lambda x: -x["affichages"])]
        if gain_place >= gain_titre and gain_place * mois >= 2:
            page2 = sum(x["affichages"] for x in basses if x["position"] > 10) > sum(x["affichages"] for x in basses) / 2
            ajouter("places", c, f"Fais monter « {nom_page(c)} »",
                    f"Google la montre pour {moteur._s(len(basses), 'recherche')} où elle est " + ("surtout en 2e page." if page2 else "sous les premières places."),
                    ("Ajoute une partie qui répond précisément à ces recherches, avec leurs mots dans un sous-titre, et 2 ou 3 liens vers cette page depuis d'autres pages du site."
                     if page2 else "Réponds à ces recherches dès le début de la page, avec leurs mots dans le titre ou un sous-titre."), gain_place * mois, gain_place, dire(basses))
        elif gain_titre * mois >= 2:
            questions = sum(1 for x in hautes if QUESTION.match(moteur._sans_accents(x["recherche"]).replace("-", " ")))
            ajouter("titre", c, f"Donne plus envie de cliquer sur « {nom_page(c)} »", "Elle est déjà en haut de Google, mais peu de gens cliquent."
                    + (" Pour les questions, l'IA de Google répond souvent à ta place : le gain peut être plus faible." if questions > len(hautes) / 2 else ""),
                    "Réécris le titre et la description affichés dans Google (All in One SEO) : le bénéfice d'abord, moins de 60 caractères.", gain_titre * mois, gain_titre, dire(hautes))
    # deux pages pour la meme recherche
    for q, groupes in par_recherche.items():
        tot = {c: sum(x["affichages"] for x in l) for c, l in groupes.items()}
        somme = sum(tot.values())
        fortes = sorted([c for c, v in tot.items() if v >= .3 * somme], key=lambda c: -tot[c])
        if somme >= seuil * 3 and len(fortes) >= 2:
            a, b = fortes[:2]
            place = min(sum(x["position"] * x["affichages"] for x in groupes[c]) / tot[c] for c in (a, b))
            if place > 3:
                gain = max(0.0, somme * taux_moyen(max(3, place - 2)) - sum(x["clics"] for l in groupes.values() for x in l)) * .5
                ajouter("concurrence", a, f"Choisis une seule page pour « {q} »", f"Google hésite entre « {nom_page(a)} » et « {nom_page(b)} » : elles se gênent.",
                        f"Garde la meilleure, et fais un lien depuis l'autre avec les mots « {q} ». Si elles disent la même chose, regroupe-les.", gain * mois, gain,
                        [f"{nom_page(c)} : {moteur._s(tot[c], 'affichage')}" for c in (a, b)])
    # pages qui perdent des clics
    for c, r in ref.items():
        n = pages.get(c, {"clics": 0, "affichages": 0, "position": 0.0})
        perte = r["clics"] - n["clics"]
        if any(a in c for a in AUTRES_MARQUES):
            continue
        if perte >= max(5, .3 * r["clics"]) and ecart_net(n["clics"], r["clics"]) and d["adresses"].get(c, {}).get("code") not in (404, 410):
            pourquoi, faire = _cause_baisse(n, r)
            ajouter("baisse", c, f"Regarde pourquoi « {nom_page(c)} » baisse", f"{moteur._s(r['clics'], 'clic')} avant, {n['clics']} maintenant. {pourquoi}", faire, perte * mois)
    # pages vues mais sans demande (seulement quand la mesure couvre toute la periode)
    if p["ga"] and date.fromisoformat(p["du"]) >= MESURE_DEMANDES:
        demandes = {chemin(x["cle"]) for x in p["ga"]["demandes"]}
        for x in p["ga"]["arrivees"]:
            c = chemin(x["cle"])
            if c in PAGES_CLES and c not in demandes and x["v"][0] >= 30:
                ajouter("demande", c, f"Rends le contact plus évident sur « {nom_page(c)} »", f"{moteur._s(x['v'][0], 'visite')} ont commencé ici, sans aucune demande mesurée.",
                        "Vérifie qu'un bouton est visible sans faire défiler, et qu'il propose l'audit gratuit plutôt qu'un simple « Contact ».", x["v"][0] / 10)
    liste.sort(key=lambda a: -a["score"])
    gardees, vues = [], set()
    for a in liste:                                            # une seule action par page (« invisible » est un constat a part)
        cle = (a["page"], a["genre"] == "invisible")
        if a["page"] and cle in vues:
            continue
        vues.add(cle)
        gardees.append(a)
    return gardees[:MAX_ACTIONS]


def _refonte(jours: list, fin: date) -> dict:
    """Avant / apres la refonte, en clics Google par jour. Verdict seulement apres 4 semaines completes."""
    par = {j["cle"]: j for j in jours}
    total = lambda d, n: sum(par.get((d + timedelta(days=i)).isoformat(), {}).get("clics", 0) for i in range(n))
    n = (fin - REFONTE).days + 1
    if n < 1:
        return {}
    avant = total(REFONTE - timedelta(days=JOURS_VERDICT), JOURS_VERDICT) / JOURS_VERDICT
    mesure = min(n, JOURS_VERDICT)
    apres = total(REFONTE, mesure) / mesure
    pret = REFONTE + timedelta(days=JOURS_VERDICT - 1 + search_console.RETARD_DONNEES_JOURS)
    r = {"fini": n >= JOURS_VERDICT, "jours": mesure, "sur": JOURS_VERDICT, "avant": moteur.nombre(avant, 1), "apres": moteur.nombre(apres, 1), "pret": _jour(pret)}
    if r["fini"]:
        r["evo"] = moteur.evolution(apres, avant)
        an = lambda d, k: sum(par.get(moteur._an_dernier(d + timedelta(days=i)).isoformat(), {}).get("clics", 0) for i in range(k))
        a0, a1 = an(REFONTE - timedelta(days=JOURS_VERDICT), JOURS_VERDICT), an(REFONTE, JOURS_VERDICT)
        if a0:
            r["saison"] = f"L'an dernier, sur les mêmes dates et sans refonte, les clics avaient changé de {'+' if a1 >= a0 else '−'}{abs(round(100 * (a1 - a0) / a0))} %."
    return r


def _semaines(jours: list, fin: date, nb: int = 16) -> list:
    """Clics Google par semaine complete (lundi a dimanche), avec les reperes."""
    par = {j["cle"]: j for j in jours}
    lundi = fin - timedelta(days=fin.weekday())
    if fin.weekday() < 6:
        lundi -= timedelta(days=7)
    semaines = []
    for i in range(nb - 1, -1, -1):
        d = lundi - timedelta(days=7 * i)
        if jours and d.isoformat() < jours[0]["cle"]:
            continue
        lignes = [par.get((d + timedelta(days=k)).isoformat(), {}) for k in range(7)]
        clics, vues = sum(l.get("clics", 0) for l in lignes), sum(l.get("affichages", 0) for l in lignes)
        semaines.append({"nom": f"Semaine du {moteur._jour(d.isoformat())}", "court": f"{d.day}/{d.month:02d}", "clics": clics, "affichages": moteur.nombre(vues),
                         "reperes": [t for j, t in REPERES if d <= j < d + timedelta(days=7)]})
    maxi = max((s["clics"] for s in semaines), default=0) or 1
    return [dict(s, hauteur=round(100 * s["clics"] / maxi, 1), bulle=f"{s['nom']} : {moteur._s(s['clics'], 'clic')}, {s['affichages']} affichages"
                 + "".join(f" · {t}" for t in s["reperes"])) for s in semaines]


def _verdict(p: dict, r: dict, indexee) -> tuple:
    net = ecart_net(p["clics"], r["clics"])
    if indexee is False:
        return "Absente de Google", "mal"
    if net and p["clics"] - r["clics"] <= -max(5, .3 * r["clics"]):
        return "En baisse", "mal"
    if p["affichages"] < 10:
        return "Presque invisible", "attention"
    if net and p["clics"] - r["clics"] >= max(5, .3 * r["clics"]):
        return "En hausse", "bien"
    if p["position"] > 10:
        return "Souvent en 2e page ou plus loin", "attention"
    return "Stable", "neutre"


def demandes_plateforme(db: Session, nb: int, maintenant: datetime = None) -> dict:
    """Vraies demandes des nb derniers jours (et des nb jours d'avant) : audits gratuits et conversations du chat commencees par un visiteur."""
    maintenant = maintenant or datetime.utcnow()
    d1, d0 = maintenant - timedelta(days=nb), maintenant - timedelta(days=2 * nb)

    def compter(modele, *filtres):
        base = db.query(modele).filter(*filtres)
        return base.filter(modele.cree_le >= d1).count(), base.filter(modele.cree_le >= d0, modele.cree_le < d1).count()
    audits = compter(models.LeadAudit)
    chats = compter(chat_site.ConversationChat, chat_site.ConversationChat.visiteur_ecrit_le.isnot(None))
    return {"audits": audits[0], "audits_ref": audits[1], "chats": chats[0], "chats_ref": chats[1]}


def vue(d: dict, nb: int, demandes: dict, est_marque) -> dict:
    p = d["periodes"][str(nb)]
    sc, ga = p["sc"], p["ga"]
    debut, fin = date.fromisoformat(p["du"]), date.fromisoformat(p["au"])
    par = {j["cle"]: j for j in d["jours"]}
    tranche = lambda a, n: [par[c] for c in ((a + timedelta(days=i)).isoformat() for i in range(n)) if c in par]
    t, r = moteur._totaux(tranche(debut, nb)), moteur._totaux(tranche(debut - timedelta(days=nb), nb))
    sans_nom = lambda l: sum(x["clics"] for x in l if not est_marque(x["cle"]))
    n1, n0 = sans_nom(sc["requetes"]), sans_nom(sc["requetes_ref"])
    vs = f"{nb} jours d'avant : "
    tuiles = [
        {"titre": "Clics depuis Google", "valeur": moteur.nombre(t["clics"]), "evo": evolution(t["clics"], r["clics"]), "vs": vs + moteur.nombre(r["clics"]), "source": "Search Console"},
        {"titre": "Clics sans ton nom", "valeur": moteur.nombre(n1), "evo": evolution(n1, n0), "vs": vs + moteur.nombre(n0),
         "source": "Des gens qui ne te connaissaient pas. Google cache les recherches rares : c'est un minimum."},
        {"titre": "Affichages dans Google", "valeur": moteur.nombre(t["affichages"]), "evo": moteur.evolution(t["affichages"], r["affichages"]), "vs": vs + moteur.nombre(r["affichages"]), "source": "Search Console"},
        {"titre": "Demandes reçues", "valeur": moteur.nombre(demandes["audits"] + demandes["chats"] + ga.get("formulaires", 0)), "evo": None, "vs": "",
         "source": f"{moteur._s(demandes['audits'], 'audit gratuit').replace('audit gratuits', 'audits gratuits')}, {moteur._s(demandes['chats'], 'chat')}"
                   + (f", {moteur._s(ga['formulaires'], 'formulaire')} (les formulaires ne sont comptés que si la personne accepte les cookies)." if ga
                      else ". Les formulaires de contact et de devis ne sont pas comptés : Analytics n'est pas lu.")},
    ]
    redirige = {c: e["vers"] for c, e in d["adresses"].items() if e.get("vers") and e["vers"] != c}
    pages, ref = _regrouper(sc["pages"], redirige), _regrouper(sc["pages_ref"], redirige)
    arrivees, leads = {}, {}
    for x in ga.get("arrivees", []):
        arrivees[chemin(x["cle"])] = arrivees.get(chemin(x["cle"]), 0) + x["v"][0]
    for x in ga.get("demandes", []):
        leads[chemin(x["cle"])] = leads.get(chemin(x["cle"]), 0) + x["v"][0]
    vide = {"clics": 0, "affichages": 0, "position": 0.0}

    def ligne(c):
        a, b = pages.get(c, vide), ref.get(c, vide)
        verdict, lecture = _verdict(a, b, d["inspection"].get(c, {}).get("indexee"))
        return {"nom": nom_page(c, d.get("titres")), "url": f"https://{HOTE}{c if c == '/' else c + '/'}", "clics": a["clics"], "avant": b["clics"], "affichages": moteur.nombre(a["affichages"]),
                "position": moteur.nombre(a["position"], 1) if a["affichages"] else "—", "visites": arrivees.get(c, 0) if ga else "—", "demandes": leads.get(c, 0) if ga else "—",
                "verdict": verdict, "lecture": lecture}
    autres = sorted((c for c in {*pages, *ref} if c not in PAGES_CLES), key=lambda c: (-pages.get(c, vide)["clics"], -pages.get(c, vide)["affichages"]))[:20]
    canaux = sorted(ga.get("canaux", []), key=lambda x: -x["v"][0])
    visites = sum(x["v"][0] for x in canaux)
    google = sum(x["v"][0] for x in canaux if x["cle"] == "Organic Search")
    ia = {}
    for x in ga.get("sources", []):
        nom = next((n for m, n in SOURCES_IA.items() if m in x["cle"].lower()), "")
        if nom:
            ia[nom] = ia.get(nom, 0) + x["v"][0]
    evts = {x["cle"]: x["v"][0] for x in ga.get("evenements", [])}
    comparable = debut - timedelta(days=nb) >= REFONTE         # avant le bandeau cookies, Analytics comptait tout le monde
    canaux_ref = {x["cle"]: x["v"][0] for x in ga.get("canaux_ref", [])}
    return {
        "nb": nb, "du": _jour(debut), "au": _jour(fin), "tuiles": tuiles, "actions": actions(d, nb, est_marque), "refonte": _refonte(d["jours"], fin),
        "semaines": _semaines(d["jours"], fin), "cles": sorted((ligne(c) for c in PAGES_CLES), key=lambda x: (-x["clics"], x["nom"])), "autres": [ligne(c) for c in autres],
        "ga": bool(ga), "visites": visites, "clics": t["clics"], "google": google, "comparable": comparable,
        "canaux": [{"nom": {"AI Assistant": "Assistants IA"}.get(x["cle"]) or suivi_site.CANAUX.get(x["cle"], x["cle"]), "nb": x["v"][0], "part": round(100 * x["v"][0] / (visites or 1)),
                    "evo": moteur.evolution(x["v"][0], canaux_ref.get(x["cle"], 0)) if comparable else None} for x in canaux],
        "ia": sorted(ia.items(), key=lambda x: -x[1]), "usages": [(nom, evts.get(c, 0)) for c, nom in EVENEMENTS],
        "cookies": debut < REFONTE, "date_refonte": _jour(REFONTE), "erreurs": d["erreurs"],
    }


# ---------- lecture en arriere-plan

def rafraichir(db: Session, aujourd_hui: date = None) -> str:
    with _verrou:
        _en_cours.set()
        try:
            return suivi_site._garder(db, CLE, SOURCE, lambda: lire(db, aujourd_hui or date.today()))
        finally:
            _en_cours.clear()


def _fond():
    db = SessionLocal()
    try:
        rafraichir(db)
    except Exception:                                          # noqa: BLE001 - tache de fond : la page garde l'ancien cache
        pass
    finally:
        _en_cours.clear()
        db.close()


def _lancer():
    _en_cours.set()
    threading.Thread(target=_fond, daemon=True).start()


def relancer_si_perime(db: Session) -> bool:
    if _en_cours.is_set():
        return True
    ligne = suivi_site._ligne(db, CLE, SOURCE)
    attente = suivi_site.DELAI_APRES_ERREUR if ligne and ligne.erreur else suivi_site.DUREE_CACHE
    if ligne and ligne.essai_le and datetime.utcnow() - ligne.essai_le < attente:
        return False
    _lancer()
    return True


def creer_routeur(templates) -> APIRouter:
    routeur = APIRouter()

    @routeur.get("/mon-site", response_class=HTMLResponse)
    def page(request: Request, periode: str = "28", db: Session = Depends(obtenir_session)):
        if not request.session.get("user_id"):
            return RedirectResponse("/connexion")
        en_lecture = relancer_si_perime(db)
        ligne = suivi_site._ligne(db, CLE, SOURCE)
        d = suivi_site._donnees(ligne)
        nb = 90 if periode == "90" else 28
        v = vue(d, nb, demandes_plateforme(db, nb), suivi_site.est_marque(CLE)) if d else {}
        return templates.TemplateResponse(request, "mon_site.html", {
            "page_actuelle": "mon_site", "v": v, "periodes": PERIODES, "nb": nb, "en_lecture": en_lecture, "erreur": ligne.erreur if ligne else "",
            "maj": suivi_site._date_heure(ligne.maj_le) if ligne else ""})

    @routeur.get("/mon-site/etat")
    def etat(request: Request):
        if not request.session.get("user_id"):
            return JSONResponse({"en_lecture": False}, status_code=401)
        return {"en_lecture": _en_cours.is_set()}

    @routeur.post("/mon-site/actualiser")
    def actualiser(request: Request, db: Session = Depends(obtenir_session)):
        if not request.session.get("user_id"):
            return RedirectResponse("/connexion", status_code=303)
        ligne = suivi_site._ligne(db, CLE, SOURCE)
        if not _en_cours.is_set() and not (ligne and ligne.essai_le and datetime.utcnow() - ligne.essai_le < suivi_site.DELAI_ACTUALISER):
            _lancer()
        return RedirectResponse("/mon-site", status_code=303)

    return routeur
