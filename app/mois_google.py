"""
Mois de posts Google par espace (demande de Jonathan, 04/12/2026) : un mois (ou plus, ou moins) de posts prepare, relu sur une seule page puis programme
d'un coup sur toutes les fiches d'un espace (GoldUnion France, Italie, Espagne, Royaume-Uni, Etats-Unis...).

Decisions de Jonathan : un mois par espace (sujets, images et charte propres) ; des visuels SANS texte, inspires d'une banque d'images ; un seul texte
par post, identique sur toutes les fiches de l'espace, ou seul le nom de la ville change ({ville}). La charte graphique se regle au niveau de l'espace.

Les posts prepares sont des brouillons (table posts_google_espace). « Programmer » cree un post Google (models.Post, A_PUBLIER, un lot_id par date) sur
chaque fiche : le planificateur habituel les publie. Rien ne part sans le clic de Jonathan.

Ajouts du 04/12 : reecriture d'un seul texte avec une consigne, essai d'un post sur une seule fiche avant les autres (elle ne le recoit pas deux fois),
relance des echecs en un clic, et un lien propre a chaque agence sous le post, marque pour compter les clics.
"""

import io
import json
import logging
import random
import re
import secrets
import threading
import unicodedata
import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests
from fastapi import APIRouter, Body, Depends, File, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from PIL import Image, ImageOps
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import Session

from . import claude_generation, gemini_images, google_business, google_location, google_oauth, google_publish, import_site, models, ovh_upload, stories
from .database import Base, obtenir_session
from .texte_google import REGLES_GOOGLE_POST, nettoyer_texte_google
from .villes_francaises import placer_ville

journal = logging.getLogger("mois_google")

BROUILLON, PROGRAMME = "BROUILLON", "PROGRAMME"
ECHEC, REJETE = "ECHEC_PUBLICATION", "PUBLIE_REJECTED"      # statuts de models.Post qu'on peut relancer
MAX_PAR_APPEL = 6                 # posts rediges en une demande : le navigateur enchaine les demandes
MAX_PAR_ESPACE = 60
MAX_TEXTE = 1500                  # limite Google
MAX_BANQUE = 60
MAX_REFERENCES = 8                # images de la banque jointes a chaque creation d'image
MAX_VILLES_PAR_APPEL = 25
MAX_SITE = 30000                  # caracteres du site donnes a l'IA, repartis entre les pages
MAX_INSPIRATIONS = 8
MAX_HISTORIQUE = 60
PAR_CRENEAU, MINUTES_CRENEAU = 20, 15     # le planificateur publie un post toutes les ~18 s : 20 par quart d'heure au plus

# code -> (libelle affiche, langue pour l'IA, pays pour la saison et les fetes)
LANGUES = {
    "fr": ("Français (France)", "français", "France"),
    "es": ("Espagnol (Espagne)", "espagnol d'Espagne", "Espagne"),
    "it": ("Italien", "italien", "Italie"),
    "en-GB": ("Anglais (Royaume-Uni)", "anglais britannique", "Royaume-Uni"),
    "en-US": ("Anglais (États-Unis)", "anglais américain", "États-Unis"),
    "de": ("Allemand", "allemand", "Allemagne"),
    "pt": ("Portugais", "portugais du Portugal", "Portugal"),
    "nl": ("Néerlandais", "néerlandais", "Pays-Bas"),
}
LANGUE_PAR_SUFFIXE = {"FR": "fr", "ES": "es", "IT": "it", "UK": "en-GB", "US": "en-US", "DE": "de", "PT": "pt", "NL": "nl", "BE": "fr", "CH": "fr"}
LANGUE_PAR_PAYS = {"FR": "fr", "BE": "fr", "LU": "fr", "MC": "fr", "CH": "fr", "ES": "es", "IT": "it", "GB": "en-GB", "IE": "en-GB", "US": "en-US",
                   "DE": "de", "AT": "de", "PT": "pt", "NL": "nl"}
HEURES_DEFAUT = {"en-US": "17:00", "en-GB": "10:00"}          # heure de Paris : le matin ou le midi sur place
# Langues dont les fiches ne sont pas a l'heure de Paris : (fuseau, libelle), le premier par defaut (GoldUnion US est en Californie)
FUSEAUX = {
    "en-US": [("America/Los_Angeles", "Californie"), ("America/Phoenix", "Arizona"), ("America/Denver", "Colorado (montagnes)"),
              ("America/Chicago", "Texas, Chicago (centre)"), ("America/New_York", "New York, Floride (côte est)")],
    "en-GB": [("Europe/London", "Royaume-Uni")],
    "pt": [("Europe/Lisbon", "Portugal")],
}

_MOTS_A_RISQUE = re.compile(
    r"\b(certifi\w*|agr[ée]{2}(?:e|s|es)?|officiel\w*|official\w*|oficial\w*|ufficial\w*|labellis\w*|labels?|garant\w*|guarantee\w*|meilleur\w*|best|"
    r"mejor\w*|miglior\w*|num[ée]ro 1|n[uú]mero uno|numero uno)\b|\bn[°º]\s?1\b|#\s?1\b", re.IGNORECASE)

# Les images de la banque donnent le style, rien d'autre
INSTRUCTION_BANQUE = (
    "The attached images are the brand's mood board. Use them ONLY as style inspiration: color palette, materials, lighting, atmosphere, composition and "
    "level of finish, and keep the same visual style (if they are photographs, create a natural photorealistic photo). Do NOT copy any of them. Do not "
    "reproduce any logo, brand mark, sign, lettering, text or person appearing in them: anyone shown must be a new, generic person. Create a NEW image. "
    "Scene to depict: "
)

# Retouche de l'image actuelle d'un post, d'apres la demande ecrite par Jonathan
INSTRUCTION_RETOUCHE = (
    "The attached image is the current visual of a business post. Edit this image: apply ONLY the change requested below and keep everything else as it is "
    "(framing, people, objects, colors, lighting, style). Do not add any new text, logo or sign. Requested change (it may be written in French): "
)

_verrou_programmation = threading.Lock()


class ErreurMois(RuntimeError):
    pass


class MotARisque(ErreurMois):
    pass


class SansImage(ErreurMois):
    pass


class CharteEspace(Base):
    __tablename__ = "chartes_espaces"

    id = Column(Integer, primary_key=True)
    etiquette_id = Column(Integer, nullable=False, unique=True, index=True)
    marque = Column(String, default="")               # nom de la marque a citer dans les textes
    presentation = Column(Text, default="")           # ce que fait la marque : seule source des textes
    couleurs = Column(String, default="")             # « #aabbcc,#112233 »
    consignes_visuel = Column(Text, default="")
    langue = Column(String, default="")               # "" = deduite de l'espace
    type_appel_action = Column(String, default="CALL")
    url_appel_action = Column(String, default="")
    villes_json = Column(Text, default="")            # {client_id: ville saisie ou lue sur Google}
    exclus_json = Column(Text, default="")            # [client_id] a ne pas programmer


class ImageBanqueEspace(Base):
    __tablename__ = "images_banque_espaces"

    id = Column(Integer, primary_key=True)
    etiquette_id = Column(Integer, nullable=False, index=True)
    image_url = Column(String, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)


class PostEspace(Base):
    __tablename__ = "posts_google_espaces"

    id = Column(Integer, primary_key=True)
    etiquette_id = Column(Integer, nullable=False, index=True)
    sujet = Column(String, default="")                # en francais, pour la relecture
    texte = Column(Text, default="")                  # dans la langue de l'espace, avec {ville}
    scene = Column(Text, default="")                  # description de l'image a creer
    image_url = Column(String, default="")
    avertissement = Column(Text, default="")          # remarque du controle de l'image
    prevu_le = Column(DateTime, nullable=False)       # heure de Paris, sans fuseau
    etat = Column(String, default=BROUILLON, index=True)
    lot_id = Column(String, default="")               # lot de posts Google crees a la programmation
    cree_le = Column(DateTime, default=datetime.utcnow)


class SiteEspace(Base):
    """Site internet de la marque dans le pays de l'espace, lu pour trouver des sujets de posts."""

    __tablename__ = "sites_espaces"

    id = Column(Integer, primary_key=True)
    etiquette_id = Column(Integer, nullable=False, unique=True, index=True)
    url = Column(String, default="")
    texte = Column(Text, default="")
    nb_pages = Column(Integer, default=0)
    lu_le = Column(DateTime, default=datetime.utcnow)


class LiensEspace(Base):
    """Lien propre a chaque agence sous les posts (sinon le lien commun de la charte)."""

    __tablename__ = "liens_espaces"

    id = Column(Integer, primary_key=True)
    etiquette_id = Column(Integer, nullable=False, unique=True, index=True)
    par_fiche = Column(Integer, default=0)
    suivi = Column(Integer, default=1)                # ajoute les reperes utm_ qui permettent de compter les clics
    liens_json = Column(Text, default="")             # {client_id: adresse de la page de l'agence}


class EssaiPostEspace(Base):
    """Publication d'essai d'un post sur une seule fiche, avant de programmer les autres."""

    __tablename__ = "essais_posts_espaces"

    id = Column(Integer, primary_key=True)
    post_id = Column(Integer, nullable=False, index=True)          # PostEspace
    publication_id = Column(Integer, nullable=False)               # models.Post
    url = Column(String, default="")                               # le post vu sur Google
    cree_le = Column(DateTime, default=datetime.utcnow)


class FuseauEspace(Base):
    """Fuseau horaire des fiches d'un espace, pour afficher l'heure sur place a cote de l'heure de Paris."""

    __tablename__ = "fuseaux_espaces"

    id = Column(Integer, primary_key=True)
    etiquette_id = Column(Integer, nullable=False, unique=True, index=True)
    fuseau = Column(String, default="")


def _json(texte, defaut):
    try:
        valeur = json.loads(texte) if texte else defaut
    except ValueError:
        return defaut
    return valeur if isinstance(valeur, type(defaut)) else defaut


# ------------------------------------------------------------------ espace

def fiches(db: Session, etiquette_id: int) -> list:
    """Fiches de l'espace reliees a Google (les seules sur lesquelles on peut publier)."""
    return [c for c in db.query(models.Client).filter(models.Client.etiquettes.any(models.Etiquette.id == etiquette_id)).order_by(models.Client.nom)
            if c.account_id and c.location_id]


def donnees_suivi(db: Session, ids: list) -> dict:
    """{client_id: donnees lues sur la fiche par le suivi GoldUnion} (ville, pays)."""
    return {ligne.client_id: _json(ligne.donnees_json, {}) for ligne in db.query(models.SuiviAgence).filter(models.SuiviAgence.client_id.in_(ids or [0]))}


def suffixe_pays(nom: str) -> str:
    """« GoldUnionFR » -> « FR » ; "" sans code pays a la fin du nom."""
    trouve = re.search(r"(?:(?<=[a-zéè])|[ _-])([A-Z]{2})$", (nom or "").strip())
    return trouve.group(1) if trouve and trouve.group(1) in LANGUE_PAR_SUFFIXE else ""


def marque_defaut(nom: str) -> str:
    nom = (nom or "").strip()
    return nom[:-2].rstrip(" _-") if suffixe_pays(nom) else nom


def langue_deduite(db: Session, etiquette, clients: list) -> str:
    suffixe = suffixe_pays(etiquette.nom)
    if suffixe:
        return LANGUE_PAR_SUFFIXE[suffixe]
    pays = Counter(d.get("pays", "").upper() for d in donnees_suivi(db, [c.id for c in clients]).values() if d.get("pays"))
    return LANGUE_PAR_PAYS.get(pays.most_common(1)[0][0], "fr") if pays else "fr"


def charte(db: Session, etiquette) -> CharteEspace:
    """Reglages de l'espace (crees au premier appel)."""
    ligne = db.query(CharteEspace).filter_by(etiquette_id=etiquette.id).first()
    if ligne is None:
        presentation = next((c.contenu_site.strip()[:6000] for c in fiches(db, etiquette.id) if (c.contenu_site or "").strip()), "")
        ligne = CharteEspace(etiquette_id=etiquette.id, marque=marque_defaut(etiquette.nom), presentation=presentation)
        db.add(ligne)
        db.commit()
    return ligne


def langue_de(db: Session, etiquette, reglages, clients: list) -> str:
    return reglages.langue if reglages.langue in LANGUES else langue_deduite(db, etiquette, clients)


def _propre_ville(ville: str) -> str:
    ville = " ".join((ville or "").split())
    ville = re.sub(r"\s+cedex.*$", "", ville, flags=re.IGNORECASE)
    ville = re.sub(r"^(?:(?:achat|rachat) (?:d')?or|compro oro) ", "", ville, flags=re.IGNORECASE)          # « Achat Or Rochefort » -> « Rochefort »
    return ville.title() if ville and (ville.isupper() or ville.islower()) else ville


def villes(db: Session, reglages, clients: list, variables_fiche) -> dict:
    """{client_id: ville} : saisie a la main, sinon celle de la fiche, sinon l'adresse lue sur Google, sinon la fin du nom (« Marque - Ville » ou « Marque | #1 Ville »)."""
    saisies, lues = _json(reglages.villes_json, {}), donnees_suivi(db, [c.id for c in clients])
    resultat = {}
    for client in clients:
        ville = saisies.get(str(client.id)) or (client.localisation_ville or "").strip() or (lues.get(client.id) or {}).get("ville") or ""
        if not ville:
            depuis_nom = variables_fiche(client).get("ville", "")
            if reglages.marque and reglages.marque.lower() in depuis_nom.lower():
                depuis_nom = ""                       # « Compro Oro - GoldUnion Saronno » : la fin du nom n'est pas une ville
            barre = re.search(r"\|\s*(?:#\s?\d+\s+)?([^|#\d]{2,})$", client.nom or "")
            ville = depuis_nom or (barre.group(1) if barre else "")
        resultat[client.id] = _propre_ville(ville)
    return resultat


def avec_ville(texte: str, ville: str, langue: str) -> str:
    """Remplace {ville}, avec les accords du francais (« à Le Mans » -> « au Mans », « de Agen » -> « d'Agen »)."""
    return placer_ville(texte, ville) if langue == "fr" else texte.replace("{ville}", ville)


def mots_a_risque(texte: str) -> list:
    return sorted({m.group(0).lower() for m in _MOTS_A_RISQUE.finditer(texte or "")})


def couleurs_valides(brut) -> list:
    if isinstance(brut, str):
        brut = brut.split(",")
    return [c.strip().lower() for c in (brut or []) if re.fullmatch(r"#[0-9a-fA-F]{6}", str(c).strip())][:4]


def extrait_site(texte: str, budget: int = MAX_SITE) -> str:
    """Le site raccourci en gardant le debut de CHAQUE page (les couper a la fin ne laisserait que l'accueil et les premieres pages)."""
    if len(texte or "") <= budget:
        return texte or ""
    pages = [p for p in re.split(r"(?m)^(?==== Page : )", texte) if p.strip()]
    part = max(600, budget // max(len(pages), 1))
    return "\n".join(p[:part].rstrip() for p in pages)[:budget]


def historique_fiche(db: Session, client) -> list:
    """Posts deja publies d'une fiche, du plus recent au plus ancien : ceux visibles sur Google (tous outils confondus), sinon ceux envoyes par la plateforme."""
    posts = []
    try:
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
        for p in google_business.lister_posts(identifiants, client.account_id, client.location_id) if identifiants else []:
            if (p.get("texte") or "").strip():
                posts.append({"texte": p["texte"], "date": p.get("date_creation", "")[:10], "tri": p.get("date_creation_brute", ""), "image": p.get("url_image") or ""})
    except Exception as e:
        journal.warning("Posts Google de %s illisibles : %s", client.nom, e)
    if not posts:
        for p in db.query(models.Post).filter(models.Post.client_id == client.id, models.Post.statut.like("PUBLIE%")):
            if (p.texte or "").strip():
                jour = p.date_prevue or (p.cree_le.date() if p.cree_le else None)
                posts.append({"texte": p.texte, "date": jour.strftime("%d/%m/%Y") if jour else "", "tri": jour.isoformat() if jour else "", "image": p.image_url or ""})
    posts.sort(key=lambda p: p["tri"], reverse=True)
    return [{"texte": p["texte"], "date": p["date"], "image": p["image"]} for p in posts[:MAX_HISTORIQUE]]


def fuseau_de(db: Session, etiquette_id: int, langue: str) -> str:
    """Fuseau des fiches de l'espace ; "" quand elles sont a l'heure de Paris."""
    possibles = [code for code, _ in FUSEAUX.get(langue, [])]
    ligne = db.query(FuseauEspace).filter_by(etiquette_id=etiquette_id).first()
    return ligne.fuseau if ligne and ligne.fuseau in possibles else (possibles[0] if possibles else "")


# ------------------------------------------------------------------ liens

def reglage_liens(db: Session, etiquette_id: int) -> LiensEspace:
    """Reglage des liens de l'espace (non enregistre tant que rien n'a ete choisi)."""
    return (db.query(LiensEspace).filter_by(etiquette_id=etiquette_id).first()
            or LiensEspace(etiquette_id=etiquette_id, par_fiche=0, suivi=1, liens_json=""))


def marquer(url: str, repere: str) -> str:
    """Ajoute les reperes utm_ : Google Analytics du site compte ainsi les clics venus des posts, agence par agence."""
    simple = unicodedata.normalize("NFKD", repere or "").encode("ascii", "ignore").decode().lower()
    morceaux = urlsplit(url)
    garde = [(c, v) for c, v in parse_qsl(morceaux.query, keep_blank_values=True) if not c.lower().startswith("utm_")]
    garde += [("utm_source", "google"), ("utm_medium", "organic"), ("utm_campaign", "post-fiche-google")]
    contenu = re.sub(r"[^a-z0-9]+", "-", simple).strip("-")
    if contenu:
        garde.append(("utm_content", contenu))
    return urlunsplit(morceaux._replace(query=urlencode(garde)))


def lien_pour(reglages, liens, client, ville: str) -> str:
    """Adresse du bouton pour cette fiche ; "" quand le bouton n'a pas de lien (« Appeler » ou aucun)."""
    if (reglages.type_appel_action or "") in ("", "CALL"):
        return ""
    commun = (reglages.url_appel_action or "").strip()
    if liens is None or not liens.par_fiche:
        return commun
    adresse = _json(liens.liens_json, {}).get(str(client.id)) or commun
    return marquer(adresse, ville or client.nom) if adresse and liens.suivi else adresse


# ------------------------------------------------------------------ redaction

SCHEMA = {"type": "object", "properties": {"posts": {"type": "array", "items": {"type": "object", "properties": {
    "numero": {"type": "integer"}, "sujet": {"type": "string"}, "texte": {"type": "string"}, "scene": {"type": "string"}},
    "required": ["numero", "sujet", "texte", "scene"], "additionalProperties": False}}}, "required": ["posts"], "additionalProperties": False}


def _regles(pays: str) -> str:
    return (
        "RÈGLES POUR LE TEXTE :\n"
        "- Écris {ville} (exactement ainsi, entre accolades, sans le traduire) une ou deux fois à la place du nom de la ville, après la préposition qui "
        "convient dans la langue (en français : « à {ville} »). Aucune autre variable, aucune ville, adresse ou région citée en clair, même si les informations en citent.\n"
        "- En français, place {ville} UNIQUEMENT après « à » ou « de », ou juste après le nom de la marque (« notre agence Marque {ville} ») : la plateforme "
        "accorde alors elle-même (« au Mans », « d'Agen »). Jamais après « en », « sur », « vers » ou « dans », et pas d'adjectif tiré du nom de la ville.\n"
        f"- Adapte la saison, les fêtes et les usages à ce pays ({pays}) et à la date de publication. Jamais la date en toutes lettres, ni « aujourd'hui », « cette semaine ».\n"
        "- Chaque post est lu à SA date : un événement, une promotion ou une opération datés d'avant (sur le site ou dans les posts d'inspiration) sont passés, ne les présente jamais comme à venir. "
        "« Cette année » est l'année de la date du post, « l'an prochain » la suivante.\n"
        "- N'invente rien : aucun prix, cours, chiffre, horaire, offre, délai, service ou témoignage absent des informations, du site et des consignes.\n"
        f"- {REGLES_GOOGLE_POST}\n"
        "- Pas de hashtag, pas de tiret cadratin. Ni « certifié », « agréé », « officiel », « label », « garanti », ni superlatif ni promesse absolue, dans la langue du post comme en français.\n"
        f"- {claude_generation.CONSIGNE_STYLE_NATUREL}\n"
    )


def rediger(reglages, langue: str, nb_fiches: int, dates: list, consignes: str, deja_traites: list, site: str = "", inspirations: list = None) -> list:
    """[{"sujet", "texte", "scene", "date"}] dans l'ordre des dates."""
    _, nom_langue, pays = LANGUES[langue]
    liste = "\n".join(f"{k}. {stories.date_lisible(d)} {d.year}" for k, d in enumerate(dates, 1))
    prompt = (
        f"Tu écris des Google Posts (fiches d'établissement Google) pour le réseau « {reglages.marque} », qui a {nb_fiches} agence(s) : {pays}. "
        "Le même texte est publié sur toutes ces agences ; seul le nom de la ville change.\n\n"
        f"INFORMATIONS SUR L'ENTREPRISE (source de vérité) :\n{reglages.presentation[:14000] or '(voir le site ci-dessous)'}\n\n"
        + (f"CONTENU DU SITE INTERNET de la marque (autre source de vérité : puise-y des sujets variés, d'une page à l'autre) :\n{extrait_site(site)}\n\n" if site.strip() else "")
        + ("POSTS DÉJÀ PUBLIÉS CHOISIS COMME INSPIRATION : reprends leurs sujets, leur angle et leur ton, en réécrivant entièrement. Ne recopie aucune phrase, "
           "et n'en reprends ni les villes, ni les dates, ni les offres, ni les chiffres (ils peuvent être périmés ou propres à une agence) :\n"
           + "\n---\n".join(inspirations) + "\n\n" if inspirations else "")
        + (f"CONSIGNES POUR CETTE PÉRIODE (prioritaires, les faits qu'elles donnent sont vrais) :\n{consignes}\n\n" if consignes else "")
        + f"SUJETS DÉJÀ TRAITÉS (ne pas répéter) : {'; '.join(deja_traites[:60]) or '(aucun)'}\n\n"
        f"POSTS À ÉCRIRE, avec leur date de publication :\n{liste}\n\n"
        "Pour chaque post, renvoie son numéro et :\n"
        "- sujet : 3 à 8 mots EN FRANÇAIS qui résument le post ;\n"
        f"- texte : le post, EN {nom_langue.upper()}, entre 600 et 1100 caractères, paragraphes courts séparés par une ligne vide ;\n"
        "- scene : en anglais, la description en 1 à 3 phrases d'une image qui l'illustre (sujet concret, décor, lumière), sans aucun texte, logo ni enseigne"
        + (f" ; elle respecte ces consignes visuelles : {reglages.consignes_visuel[:600]}" if reglages.consignes_visuel.strip() else "") + ".\n\n"
        + _regles(pays)
        + "- Un sujet différent à chaque post.\n"
    )
    jetons = 1500 * len(dates) + 600
    reponse = claude_generation._json_claude(prompt, SCHEMA, max_tokens=jetons)
    interdits = sorted({m for p in reponse.get("posts", []) for m in mots_a_risque(str(p.get("texte") or ""))})
    if interdits:
        reponse = claude_generation._json_claude(
            f"{prompt}\n\nATTENTION : une première version utilisait des mots interdits ({', '.join(interdits)}). N'en utilise aucun, ni leurs variantes.",
            SCHEMA, max_tokens=jetons)
    par_numero = {p.get("numero"): p for p in reponse.get("posts", []) if isinstance(p, dict)}
    resultat = []
    for k, quand in enumerate(dates, 1):
        p = par_numero.get(k) or {}
        texte = nettoyer_texte_google(claude_generation._nettoyer_texte_genere(str(p.get("texte") or ""))).strip()
        if texte:
            resultat.append({"sujet": claude_generation._nettoyer_texte_genere(str(p.get("sujet") or "")).strip()[:120], "texte": texte,
                             "scene": str(p.get("scene") or "").strip()[:900], "date": quand})
    return resultat


def reecrire(reglages, langue: str, post, demande: str, site: str = "") -> dict:
    """Un seul post reecrit selon la consigne de Jonathan : {"sujet", "texte"}."""
    _, nom_langue, pays = LANGUES[langue]
    schema = {"type": "object", "properties": {"sujet": {"type": "string"}, "texte": {"type": "string"}}, "required": ["sujet", "texte"], "additionalProperties": False}
    prompt = (
        f"Tu réécris un Google Post du réseau « {reglages.marque} » ({pays}), publié à l'identique sur toutes ses agences ; seul le nom de la ville change.\n\n"
        f"INFORMATIONS SUR L'ENTREPRISE (source de vérité) :\n{reglages.presentation[:8000] or '(voir le site ci-dessous)'}\n\n"
        + (f"CONTENU DU SITE INTERNET de la marque (autre source de vérité) :\n{extrait_site(site, 12000)}\n\n" if site.strip() else "")
        + f"DATE DE PUBLICATION : {stories.date_lisible(post.prevu_le)} {post.prevu_le.year}\n\n"
        f"POST ACTUEL :\n{post.texte}\n\n"
        f"CONSIGNE DE RÉÉCRITURE (prioritaire, les faits qu'elle donne sont vrais) :\n{demande}\n\n"
        "Applique la consigne et garde le reste. Renvoie :\n"
        "- sujet : 3 à 8 mots EN FRANÇAIS qui résument le nouveau post ;\n"
        f"- texte : le post réécrit, EN {nom_langue.upper()}, {MAX_TEXTE - 200} caractères au plus, paragraphes courts séparés par une ligne vide.\n\n"
        + _regles(pays)
    )
    reponse = claude_generation._json_claude(prompt, schema, max_tokens=2500)
    interdits = mots_a_risque(str(reponse.get("texte") or ""))
    if interdits:
        reponse = claude_generation._json_claude(
            f"{prompt}\n\nATTENTION : une première version utilisait des mots interdits ({', '.join(interdits)}). N'en utilise aucun, ni leurs variantes.",
            schema, max_tokens=2500)
    texte = nettoyer_texte_google(claude_generation._nettoyer_texte_genere(str(reponse.get("texte") or ""))).strip()
    if not texte:
        raise ErreurMois("L'IA n'a rien proposé : réessaie.")
    return {"sujet": claude_generation._nettoyer_texte_genere(str(reponse.get("sujet") or "")).strip()[:120] or post.sujet, "texte": texte[:MAX_TEXTE]}


def traduire(texte: str) -> str:
    """Traduction francaise pour la relecture (jamais publiee)."""
    schema = {"type": "object", "properties": {"francais": {"type": "string"}}, "required": ["francais"], "additionalProperties": False}
    return claude_generation._json_claude(
        "Traduis fidèlement ce post en français, sans rien ajouter ni embellir. Garde {ville} tel quel.\n\n" + texte, schema, max_tokens=2000)["francais"]


# ------------------------------------------------------------------ images

def _en_jpeg(octets: bytes, cote_max: int = 2048) -> bytes:
    try:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(octets)))
        image.load()
    except Exception:
        raise ErreurMois("Image illisible : utilise un fichier JPG ou PNG.")
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        fond = Image.new("RGB", image.size, "white")
        fond.paste(image, mask=image.split()[-1])
        image = fond
    image = image.convert("RGB")
    image.thumbnail((cote_max, cote_max))
    tampon = io.BytesIO()
    image.save(tampon, "JPEG", quality=90)
    return tampon.getvalue()


def references(db: Session, etiquette_id: int) -> list:
    """Quelques images de la banque, tirees au hasard (les images changent d'un post a l'autre)."""
    urls = [i.image_url for i in db.query(ImageBanqueEspace).filter_by(etiquette_id=etiquette_id)]
    random.shuffle(urls)
    images = []
    for url in urls[:MAX_REFERENCES]:
        try:
            images.append(_en_jpeg(requests.get(url, timeout=20).content, 1536))
        except Exception:
            continue
    return images


def prompt_image(scene: str, reglages) -> str:
    couleurs = couleurs_valides(reglages.couleurs)
    morceaux = [scene.strip().rstrip(".") + "."]
    if couleurs:
        morceaux.append(f"Brand color palette to bring into the scene naturally (decor, objects, light): dominant {couleurs[0]}"
                        + (f", accents {', '.join(couleurs[1:])}" if couleurs[1:] else "") + ". Never write these color codes.")
    if (reglages.consignes_visuel or "").strip():
        morceaux.append("Visual instructions from the brand: " + " ".join(reglages.consignes_visuel.split())[:600])
    return " ".join(morceaux)


def creer_image(db: Session, post, reglages) -> None:
    """Image 4:3 sans texte ni logo, controlee et refaite 2 fois au plus, inspiree de la banque de l'espace."""
    scene = (post.scene or "").strip()
    if not scene:
        scene = claude_generation.prompt_image_depuis_texte(post.texte)
    images = references(db, post.etiquette_id)
    prompt, consigne, octets, problemes = prompt_image(scene, reglages), "", b"", []
    for _ in range(3):
        octets = gemini_images.generer_image(
            prompt + consigne, aspect_ratio="4:3", images_reference=images or None, sans_logo=True,
            **({"instruction_personne": INSTRUCTION_BANQUE, "nettoyer_interdictions_visage": False} if images else {}))
        try:
            controle = claude_generation.controler_image(octets)
        except Exception:
            problemes = []
            break
        if not controle["probleme"]:
            problemes = []
            break
        problemes = controle["elements"]
        consigne = ("\n\nIMPORTANT: the previous attempt was rejected because it showed: " + "; ".join(problemes[:4])
                    + ". Compose the shot differently so that none of this is visible.")
    post.scene = scene
    changer_image(db, post, _heberger_image(post, _en_jpeg(octets)),
                  ("Contrôle de l'image : " + ", ".join(problemes) + ". Vérifie-la, ou refais-la.") if problemes else "")


def _heberger_image(post, octets: bytes) -> str:
    return ovh_upload.envoyer_octets(octets, f"mois-google-{post.etiquette_id}-{post.id}-{secrets.token_hex(4)}.jpg")


def retoucher_image(db: Session, post, demande: str) -> None:
    """L'IA modifie l'image actuelle selon la demande ; le reste de l'image est garde."""
    actuelle = _en_jpeg(requests.get(post.image_url, timeout=30).content)
    octets = gemini_images.generer_image(demande, aspect_ratio="4:3", images_reference=[actuelle], texte_autorise=True,
                                         instruction_personne=INSTRUCTION_RETOUCHE, nettoyer_interdictions_visage=False)
    changer_image(db, post, _heberger_image(post, _en_jpeg(octets)))


def modifiable_image(db: Session, post) -> None:
    """L'image se change tant qu'au moins une publication reste a faire (en attente ou en echec)."""
    if post.etat == PROGRAMME:
        bilan = bilan_lot(db, post.lot_id)
        if not bilan["attente"] and not bilan["echecs"]:
            raise ErreurMois("Ce post est déjà parti : son image ne se change plus ici.")


def changer_image(db: Session, post, url: str, avertissement: str = "") -> None:
    """Nouvelle image d'un post ; s'il est programme, aussi sur les publications pas encore parties."""
    post.image_url, post.avertissement = url, avertissement
    if post.etat == PROGRAMME:
        db.query(models.Post).filter(models.Post.lot_id == post.lot_id, models.Post.statut == "A_PUBLIER",
                                     (models.Post.id_post_google == "") | models.Post.id_post_google.is_(None)).update(
            {"image_url": url}, synchronize_session=False)
    db.commit()


# ------------------------------------------------------------------ programmation

def _heures_etalees(db: Session, quand: datetime, nombre: int) -> list:
    """Heures « HH:MM » a partir de l'heure demandee : au plus PAR_CRENEAU posts Google par quart d'heure, tous clients confondus."""
    occupees = Counter(h for (h,) in db.query(models.Post.heure_prevue).filter(models.Post.statut == "A_PUBLIER", models.Post.date_prevue == quand.date()))
    creneau, dernier, heures = quand, quand.replace(hour=23, minute=45), []
    for _ in range(nombre):
        while occupees[creneau.strftime("%H:%M")] >= PAR_CRENEAU and creneau < dernier:
            creneau += timedelta(minutes=MINUTES_CRENEAU)
        heure = creneau.strftime("%H:%M")
        occupees[heure] += 1
        heures.append(heure)
    return heures


def verifier(posts: list, clients: list, villes_connues: dict, reglages, langue: str, forcer: bool, sans_image: bool, liens=None, date_requise: bool = True) -> None:
    """Tout est verifie avant de creer le moindre post : un seul refus et rien n'est programme."""
    if not clients:
        raise ErreurMois("Aucune fiche cochée dans cet espace.")
    if not posts:
        raise ErreurMois("Aucun brouillon à programmer.")
    action = reglages.type_appel_action or ""
    if liens is not None and liens.par_fiche:
        if action in ("", "CALL"):
            raise ErreurMois("Pour un lien par agence, choisis un bouton comme « En savoir plus » : « Appeler » n'a pas de lien.")
        sans_lien = [c.nom for c in clients if not lien_pour(reglages, liens, c, villes_connues.get(c.id, "")).startswith(("http://", "https://"))]
        if sans_lien:
            raise ErreurMois(f"Lien manquant pour {len(sans_lien)} fiche(s) : {', '.join(sans_lien[:5])}{'…' if len(sans_lien) > 5 else ''}. "
                             "Complète-le dans « Les fiches », ou mets un lien commun dans la charte.")
    elif action not in ("", "CALL") and not reglages.url_appel_action.strip().startswith(("http://", "https://")):
        raise ErreurMois("Le bouton choisi a besoin d'un lien (https://…) : ajoute-le dans la charte.")
    maintenant = stories.maintenant_local()
    sans_ville = [c.nom for c in clients if not villes_connues.get(c.id)]
    for post in posts:
        jour = stories.date_lisible(post.prevu_le)
        if not post.texte.strip():
            raise ErreurMois(f"{jour} : le texte est vide.")
        if date_requise and post.prevu_le <= maintenant:
            raise ErreurMois(f"{jour} : la date est passée, choisis-en une nouvelle.")
        autres = [v for v in re.findall(r"\{[^{}]*\}", post.texte) if v != "{ville}"]
        if autres:
            raise ErreurMois(f"{jour} : « {autres[0]} » n'est pas reconnu. Seule la variable {{ville}} existe ici.")
        if "{ville}" in post.texte and sans_ville:
            raise ErreurMois(f"Ville inconnue pour {len(sans_ville)} fiche(s) : {', '.join(sans_ville[:5])}{'…' if len(sans_ville) > 5 else ''}. "
                             "Complète-la dans « Les fiches », ou décoche ces fiches.")
        if max(len(avec_ville(post.texte, villes_connues.get(c.id, ""), langue)) for c in clients) > MAX_TEXTE:
            raise ErreurMois(f"{jour} : texte trop long, {MAX_TEXTE} caractères au plus avec le nom de la ville.")
    if not forcer:
        risques = sorted({m for p in posts for m in mots_a_risque(p.texte)})
        if risques:
            raise MotARisque(f"Mot à vérifier : « {' », « '.join(risques)} ».")
    if not sans_image and any(not p.image_url for p in posts):
        raise SansImage("Des posts n'ont pas d'image.")


def _contenu(post, client, reglages, langue: str, ville: str, liens) -> dict:
    """Ce qui est publie sur une fiche, d'apres le post et les reglages actuels."""
    return {"titre": post.sujet[:80], "texte": avec_ville(post.texte, ville, langue), "image_url": post.image_url,
            "type_appel_action": reglages.type_appel_action or "", "url_appel_action": lien_pour(reglages, liens, client, ville)}


def _est_parti(publication) -> bool:
    """La fiche a deja ce post sur Google (un echec ou un rejet ne compte pas)."""
    return bool(publication is not None and publication.statut not in (ECHEC, REJETE)
                and (publication.id_post_google or publication.statut.startswith("PUBLIE")))


def _retirer_publication(db: Session, publication) -> None:
    db.query(EssaiPostEspace).filter_by(publication_id=publication.id).delete()
    db.delete(publication)


def programmer(db: Session, etiquette, variables_fiche, forcer: bool = False, sans_image: bool = False) -> tuple:
    """Cree les posts Google (A_PUBLIER) de tous les brouillons sur toutes les fiches cochees. Renvoie (posts prepares, fiches)."""
    with _verrou_programmation:                        # un double clic ne programme pas deux fois
        reglages = charte(db, etiquette)
        toutes = fiches(db, etiquette.id)
        exclus = set(_json(reglages.exclus_json, []))
        clients = [c for c in toutes if c.id not in exclus]
        langue = langue_de(db, etiquette, reglages, toutes)
        brouillons = db.query(PostEspace).filter_by(etiquette_id=etiquette.id, etat=BROUILLON).order_by(PostEspace.prevu_le).all()
        connues = villes(db, reglages, clients, variables_fiche)
        liens = reglage_liens(db, etiquette.id)
        verifier(brouillons, clients, connues, reglages, langue, forcer, sans_image, liens)
        for post in brouillons:
            existantes = {p.client_id: p for p in db.query(models.Post).filter(models.Post.lot_id == post.lot_id)} if post.lot_id else {}
            a_faire = [c for c in clients if not _est_parti(existantes.get(c.id))]       # la fiche d'essai ne le recoit pas deux fois
            post.lot_id, post.etat = post.lot_id or uuid.uuid4().hex[:12], PROGRAMME
            for client, heure in zip(a_faire, _heures_etalees(db, post.prevu_le, len(a_faire))):
                if client.id in existantes:
                    _retirer_publication(db, existantes[client.id])                      # essai refuse : remplace
                db.add(models.Post(client_id=client.id, lot_id=post.lot_id, statut="A_PUBLIER", date_prevue=post.prevu_le.date(), heure_prevue=heure,
                                   **_contenu(post, client, reglages, langue, connues.get(client.id, ""), liens)))
            db.flush()
        db.commit()
        return len(brouillons), len(clients)


def essayer(db: Session, etiquette, post, client_id: int, variables_fiche, expliquer, forcer: bool = False, sans_image: bool = False) -> dict:
    """Publie tout de suite un brouillon sur UNE fiche, pour voir le rendu sur Google avant de programmer les autres."""
    with _verrou_programmation:
        db.refresh(post)
        if post.etat != BROUILLON:
            raise ErreurMois("Ce post est déjà programmé.")
        toutes = fiches(db, etiquette.id)
        client = next((c for c in toutes if c.id == client_id), None)
        if client is None:
            raise ErreurMois("Choisis une fiche de cet espace.")
        if client.dernier_statut_validation in ("non_valide", "inaccessible"):
            raise ErreurMois("Cette fiche n'est pas validée par Google : choisis-en une autre.")
        reglages, liens = charte(db, etiquette), reglage_liens(db, etiquette.id)
        langue, connues = langue_de(db, etiquette, reglages, toutes), villes(db, reglages, [client], variables_fiche)
        verifier([post], [client], connues, reglages, langue, forcer, sans_image, liens, date_requise=False)
        existante = db.query(models.Post).filter(models.Post.lot_id == post.lot_id, models.Post.client_id == client.id).first() if post.lot_id else None
        if _est_parti(existante):
            raise ErreurMois("Ce post est déjà publié sur cette fiche.")
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
        if not identifiants:
            raise ErreurMois("Google n'est pas connecté pour cette fiche.")
        if existante:
            _retirer_publication(db, existante)
        post.lot_id = post.lot_id or uuid.uuid4().hex[:12]
        maintenant = stories.maintenant_local()
        publication = models.Post(client_id=client.id, lot_id=post.lot_id, statut="BROUILLON", date_prevue=maintenant.date(), heure_prevue=maintenant.strftime("%H:%M"),
                                  **_contenu(post, client, reglages, langue, connues.get(client.id, ""), liens))
        db.add(publication)
        db.flush()
        essai = EssaiPostEspace(post_id=post.id, publication_id=publication.id)
        db.add(essai)
        db.commit()
        try:
            etat = google_publish.publier_et_verifier(db, identifiants, publication)
        except Exception as e:
            raise ErreurMois(f"Google a refusé l'essai. {expliquer(str(e))}")
        try:
            essai.url = google_publish.verifier_etat_post(identifiants, publication.id_post_google).get("searchUrl", "")
        except Exception as e:
            journal.warning("Lien de l'essai du post %s illisible : %s", post.id, e)
        db.commit()
        return {"etat": etat, "url": essai.url or ""}


def bilan_lot(db: Session, lot_id: str) -> dict:
    statuts = [s for (s,) in db.query(models.Post.statut).filter(models.Post.lot_id == lot_id)]
    return {"total": len(statuts), "attente": statuts.count("A_PUBLIER"), "publies": sum(1 for s in statuts if s.startswith("PUBLIE") and s != REJETE),
            "echecs": statuts.count(ECHEC) + statuts.count(REJETE)}


def echecs_detail(db: Session, lot_id: str, noms: dict, expliquer) -> list:
    """[(raison en clair, [fiches])] pour les publications refusees d'un lot."""
    raisons = {}
    for p in db.query(models.Post).filter(models.Post.lot_id == lot_id, models.Post.statut.in_((ECHEC, REJETE))).order_by(models.Post.client_id):
        raison = ("Google a rejeté le post après publication (texte ou image contraires à ses règles)." if p.statut == REJETE
                  else expliquer(p.erreur_publication) or "Raison non précisée.")
        raisons.setdefault(raison, []).append(noms.get(p.client_id) or f"fiche {p.client_id}")
    return list(raisons.items())


def relancer(db: Session, etiquette, post, variables_fiche) -> int:
    """Remet en file les publications refusees d'un post, dans quelques minutes, avec les reglages et l'image actuels."""
    with _verrou_programmation:
        lignes = db.query(models.Post).filter(models.Post.lot_id == post.lot_id, models.Post.statut.in_((ECHEC, REJETE))).all()
        if not lignes:
            return 0
        reglages, liens, toutes = charte(db, etiquette), reglage_liens(db, etiquette.id), fiches(db, etiquette.id)
        clients = {c.id: c for c in toutes}
        langue, connues = langue_de(db, etiquette, reglages, toutes), villes(db, reglages, toutes, variables_fiche)
        quand = stories.maintenant_local().replace(second=0, microsecond=0)
        quand += timedelta(minutes=5 - quand.minute % 5)
        for ligne, heure in zip(lignes, _heures_etalees(db, quand, len(lignes))):
            client = clients.get(ligne.client_id)
            if client:
                for champ, valeur in _contenu(post, client, reglages, langue, connues.get(client.id, ""), liens).items():
                    setattr(ligne, champ, valeur)
            ligne.statut, ligne.erreur_publication, ligne.id_post_google = "A_PUBLIER", "", ""
            ligne.date_prevue, ligne.heure_prevue = quand.date(), heure
        db.commit()
        return len(lignes)


def deprogrammer(db: Session, post) -> int:
    """Retire les posts Google pas encore partis. Si aucun n'est parti (hors essai), le post redevient un brouillon."""
    with _verrou_programmation:
        essais = {e.publication_id for e in db.query(EssaiPostEspace).filter_by(post_id=post.id)}
        retires = 0
        restants = 0
        for ligne in db.query(models.Post).filter(models.Post.lot_id == post.lot_id).all():
            if ligne.statut == "A_PUBLIER" and not ligne.id_post_google:
                _retirer_publication(db, ligne)
                retires += 1
            elif ligne.id not in essais:
                restants += 1
        if not restants:
            post.etat = BROUILLON
            if not db.query(EssaiPostEspace).filter_by(post_id=post.id).count():
                post.lot_id = ""
        db.commit()
        return retires


# ------------------------------------------------------------------ routes

def creer_routeur(templates, utilisateur_connecte, rediriger_si_non_connecte, variables_fiche, references_fiche_google, expliquer) -> APIRouter:
    routeur = APIRouter(prefix="/mois-google")

    def refus(message: str, code: int = 400, **plus):
        return JSONResponse({"erreur": message, **plus}, status_code=code)

    def espace_ou_erreur(request, db, etiquette_id):
        if not utilisateur_connecte(request):
            return None, refus("Session expirée : recharge la page.", 401)
        etiquette = db.get(models.Etiquette, etiquette_id)
        return (etiquette, None) if etiquette else (None, refus("Espace introuvable.", 404))

    def post_ou_erreur(request, db, post_id):
        if not utilisateur_connecte(request):
            return None, None, refus("Session expirée : recharge la page.", 401)
        post = db.get(PostEspace, post_id)
        etiquette = db.get(models.Etiquette, post.etiquette_id) if post else None
        if not post or not etiquette:
            return None, None, refus("Post introuvable.", 404)
        return post, etiquette, None

    def ajouter_banque(db, etiquette_id: int, urls: list) -> int:
        deja = {i.image_url for i in db.query(ImageBanqueEspace).filter_by(etiquette_id=etiquette_id)}
        place, ajoutees = MAX_BANQUE - len(deja), 0
        for url in urls:
            if url and url not in deja and ajoutees < place:
                db.add(ImageBanqueEspace(etiquette_id=etiquette_id, image_url=url))
                deja.add(url)
                ajoutees += 1
        db.commit()
        return ajoutees

    @routeur.get("", response_class=HTMLResponse)
    def liste(request: Request, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        lignes = []
        for etiquette in db.query(models.Etiquette).filter(models.Etiquette.isolee == True).order_by(models.Etiquette.nom):  # noqa: E712
            clients = fiches(db, etiquette.id)
            posts = db.query(PostEspace).filter_by(etiquette_id=etiquette.id).all()
            a_venir = [p.prevu_le for p in posts if p.etat == PROGRAMME and p.prevu_le > stories.maintenant_local()]
            reglages = db.query(CharteEspace).filter_by(etiquette_id=etiquette.id).first()
            langue = reglages.langue if reglages and reglages.langue in LANGUES else langue_deduite(db, etiquette, clients)
            lignes.append({"etiquette": etiquette, "fiches": len(clients), "langue": LANGUES[langue][0],
                           "brouillons": sum(1 for p in posts if p.etat == BROUILLON), "jusquau": stories.date_lisible(max(a_venir)) if a_venir else ""})
        return templates.TemplateResponse(request, "mois_google.html", {"lignes": lignes})

    @routeur.get("/{etiquette_id:int}", response_class=HTMLResponse)
    def page(etiquette_id: int, request: Request, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        etiquette = db.get(models.Etiquette, etiquette_id)
        if not etiquette:
            return HTMLResponse("Espace introuvable.", status_code=404)
        reglages, clients = charte(db, etiquette), fiches(db, etiquette_id)
        langue = langue_de(db, etiquette, reglages, clients)
        connues, exclus = villes(db, reglages, clients, variables_fiche), set(_json(reglages.exclus_json, []))
        cartes, limite = [], stories.maintenant_local() - timedelta(days=15)
        liens = reglage_liens(db, etiquette_id)
        adresses, noms = _json(liens.liens_json, {}), {c.id: c.nom for c in clients}
        for post in db.query(PostEspace).filter_by(etiquette_id=etiquette_id).order_by(PostEspace.prevu_le, PostEspace.id):
            bilan = bilan_lot(db, post.lot_id) if post.etat == PROGRAMME else None
            if bilan and not bilan["attente"] and not bilan["echecs"] and post.prevu_le < limite:
                continue
            exemple = next((c for c in clients if c.id not in exclus and connues.get(c.id)), None)
            essais = []
            for essai in db.query(EssaiPostEspace).filter_by(post_id=post.id).order_by(EssaiPostEspace.id):
                publication = db.get(models.Post, essai.publication_id)
                if publication:
                    raison = "" if _est_parti(publication) else "Google l'a rejeté." if publication.statut == REJETE else expliquer(publication.erreur_publication)
                    essais.append({"fiche": noms.get(publication.client_id, ""), "parti": _est_parti(publication), "url": essai.url, "raison": raison})
            cartes.append({"post": post, "bilan": bilan, "mots": mots_a_risque(post.texte), "essais": essais,
                           "echecs": echecs_detail(db, post.lot_id, noms, expliquer) if bilan and bilan["echecs"] else [],
                           "exemple": connues.get(exemple.id) if exemple else ""})
        autres = {s.id for s in db.query(models.Etiquette).filter(models.Etiquette.isolee == True)} - {etiquette_id}  # noqa: E712
        ids = [c.id for c in clients]
        lots = {c["post"].lot_id for c in cartes if c["post"].lot_id}
        hors_page = db.query(models.Post.lot_id, models.Post.date_prevue).filter(
            models.Post.client_id.in_(ids or [0]), models.Post.statut == "A_PUBLIER", models.Post.date_prevue >= stories.maintenant_local().date()).all()
        hors_page = [d for lot, d in hors_page if lot not in lots]
        derniers = [c["post"].prevu_le.date() for c in cartes]
        depart = max([stories.maintenant_local().date()] + derniers) + timedelta(days=1)
        toutes_fiches = db.query(models.Client).order_by(models.Client.nom).all()
        ids_espace = set(ids)
        return templates.TemplateResponse(request, "mois_google_espace.html", {
            "espace": etiquette, "charte": reglages, "langue": langue, "langues": {k: v[0] for k, v in LANGUES.items()},
            "site": db.query(SiteEspace).filter_by(etiquette_id=etiquette_id).first(),
            "site_suggere": next((c.site_web for c in clients if (c.site_web or "").strip()), ""),
            "couleurs": couleurs_valides(reglages.couleurs), "banque": db.query(ImageBanqueEspace).filter_by(etiquette_id=etiquette_id).order_by(ImageBanqueEspace.id).all(),
            "liens": liens, "sans_lien": sum(1 for c in clients if c.id not in exclus and not adresses.get(str(c.id))),
            "liens_identiques": len(adresses) > 1 and len(set(adresses.values())) == 1,
            "total_echecs": sum(c["bilan"]["echecs"] for c in cartes if c["bilan"]), "posts_en_echec": sum(1 for c in cartes if c["echecs"]),
            "fiches": [{"id": c.id, "nom": c.nom, "ville": connues.get(c.id, ""), "exclue": c.id in exclus, "lien": adresses.get(str(c.id), ""),
                        "validation": c.dernier_statut_validation in ("non_valide", "inaccessible")} for c in clients],
            "nb_fiches": sum(1 for c in clients if c.id not in exclus), "sans_ville": sum(1 for c in clients if c.id not in exclus and not connues.get(c.id)),
            "references": sorted(toutes_fiches, key=lambda c: (c.id not in ids_espace, c.nom.lower())), "ids_espace": ids_espace,
            "autres_espaces": db.query(models.Etiquette).filter(models.Etiquette.id.in_(autres or {0})).order_by(models.Etiquette.nom).all(),
            "actions": google_publish.OPTIONS_APPEL_ACTION, "cartes": cartes, "depart": depart.isoformat(), "heure": HEURES_DEFAUT.get(langue, "09:00"),
            "a_programmer": sum(1 for c in cartes if c["post"].etat == BROUILLON), "hors_page": len(hors_page),
            "hors_page_jusquau": max(hors_page).strftime("%d/%m/%Y") if hors_page else "",
            "fuseau": fuseau_de(db, etiquette_id, langue), "fuseaux": FUSEAUX.get(langue, []),
            "date_lisible": stories.date_lisible, "max_par_appel": MAX_PAR_APPEL, "max_posts": MAX_PAR_ESPACE, "max_texte": MAX_TEXTE,
            "max_inspirations": MAX_INSPIRATIONS,
            "par_creneau": PAR_CRENEAU,
        })

    # ---------- charte et fiches

    @routeur.post("/{etiquette_id:int}/charte")
    def enregistrer_charte(etiquette_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        reglages = charte(db, etiquette)
        for cle, maximum in (("marque", 80), ("presentation", 14000), ("consignes_visuel", 1000), ("url_appel_action", 500)):
            if cle in corps:
                setattr(reglages, cle, str(corps[cle] or "").strip()[:maximum])
        if "couleurs" in corps:
            reglages.couleurs = ",".join(couleurs_valides(corps["couleurs"]))
        if "langue" in corps:
            reglages.langue = corps["langue"] if corps["langue"] in LANGUES else ""
        if "type_appel_action" in corps:
            if corps["type_appel_action"] not in dict(google_publish.OPTIONS_APPEL_ACTION):
                return refus("Bouton inconnu.")
            reglages.type_appel_action = corps["type_appel_action"]
        if "ville" in corps:                                           # {"id": 12, "nom": "Agen"}
            saisie = corps["ville"] if isinstance(corps["ville"], dict) else {}
            toutes = _json(reglages.villes_json, {})
            cle, nom = str(saisie.get("id")), " ".join(str(saisie.get("nom") or "").split())[:80]
            toutes[cle] = nom
            if not nom:
                toutes.pop(cle, None)
            reglages.villes_json = json.dumps(toutes, ensure_ascii=False)
        if "fuseau" in corps:
            if corps["fuseau"] not in [code for choix in FUSEAUX.values() for code, _ in choix]:
                return refus("Fuseau inconnu.")
            ligne = db.query(FuseauEspace).filter_by(etiquette_id=etiquette_id).first()
            if ligne is None:
                ligne = FuseauEspace(etiquette_id=etiquette_id)
                db.add(ligne)
            ligne.fuseau = corps["fuseau"]
        if "exclus" in corps:
            reglages.exclus_json = json.dumps([int(i) for i in corps["exclus"] or [] if str(i).isdigit()])
        db.commit()
        return {"ok": True}

    @routeur.post("/{etiquette_id:int}/banque")
    def ajouter_images(etiquette_id: int, request: Request, fichiers: list[UploadFile] = File(...), db: Session = Depends(obtenir_session)):
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        place = MAX_BANQUE - db.query(ImageBanqueEspace).filter_by(etiquette_id=etiquette_id).count()
        if place <= 0:
            return refus(f"La banque est pleine ({MAX_BANQUE} images) : supprimes-en d'abord.")
        try:
            urls = [ovh_upload.envoyer_octets(_en_jpeg(f.file.read(), 1600), f"banque-espace-{etiquette_id}-{secrets.token_hex(6)}.jpg") for f in fichiers[:place]]
        except Exception as e:
            return refus(f"Envoi impossible : {e}")
        return {"ok": True, "nombre": ajouter_banque(db, etiquette_id, urls)}

    @routeur.post("/{etiquette_id:int}/banque/{image_id:int}/supprimer")
    def retirer_image(etiquette_id: int, image_id: int, request: Request, db: Session = Depends(obtenir_session)):
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        image = db.get(ImageBanqueEspace, image_id)
        if not image or image.etiquette_id != etiquette_id:
            return refus("Image introuvable.", 404)
        db.delete(image)                      # le fichier reste en ligne : il peut servir a une autre charte ou a la fiche d'origine
        db.commit()
        return {"ok": True}

    @routeur.post("/{etiquette_id:int}/reprendre-fiche")
    def reprendre_fiche(etiquette_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        """S'inspirer de la charte d'une fiche : ses couleurs, ses photos d'ambiance (sinon ses photos Google) et sa presentation."""
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        client = db.get(models.Client, int(corps.get("client_id") or 0))
        if not client:
            return refus("Choisis une fiche.")
        reglages, repris = charte(db, etiquette), []
        couleurs = couleurs_valides([client.couleur_marque or client.wordpress_couleur or ""] + (client.couleurs_secondaires or "").split(","))
        if couleurs:
            reglages.couleurs = ",".join(couleurs)
            repris.append(f"{len(couleurs)} couleur(s)")
        if not reglages.presentation.strip() and (client.contenu_site or "").strip():
            reglages.presentation = client.contenu_site.strip()[:6000]
            repris.append("la présentation")
        db.commit()
        nombre = ajouter_banque(db, etiquette_id, [p.image_url for p in client.photos_ambiance][:20])
        if not client.photos_ambiance:
            try:
                urls = [ovh_upload.envoyer_octets(o, f"banque-espace-{etiquette_id}-{secrets.token_hex(6)}.jpg") for o in references_fiche_google(db, client)]
                nombre = ajouter_banque(db, etiquette_id, urls)
            except Exception as e:
                journal.warning("Photos Google de %s pour la charte : %s", client.nom, e)
        if nombre:
            repris.append(f"{nombre} image(s)")
        if not repris:
            return refus("Cette fiche n'a ni couleurs, ni images d'ambiance, ni photos lisibles.")
        return {"ok": True, "message": "Repris : " + ", ".join(repris) + "."}

    @routeur.post("/{etiquette_id:int}/reprendre-espace")
    def reprendre_espace(etiquette_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        """La meme charte graphique d'un espace a l'autre (couleurs, consignes visuelles, banque d'images), et la presentation si elle manque ; pas la langue."""
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        source = db.query(CharteEspace).filter_by(etiquette_id=int(corps.get("etiquette_id") or 0)).first()
        if not source or source.etiquette_id == etiquette_id:
            return refus("Cet espace n'a pas encore de charte.")
        reglages = charte(db, etiquette)
        reglages.couleurs = source.couleurs or reglages.couleurs
        reglages.consignes_visuel = source.consignes_visuel or reglages.consignes_visuel
        presentation = not reglages.presentation.strip() and bool((source.presentation or "").strip())
        if presentation:
            reglages.presentation = source.presentation
        du_site = db.query(SiteEspace).filter_by(etiquette_id=source.etiquette_id).first()
        if du_site and not db.query(SiteEspace).filter_by(etiquette_id=etiquette_id).first():
            db.add(SiteEspace(etiquette_id=etiquette_id, url=du_site.url, texte=du_site.texte, nb_pages=du_site.nb_pages, lu_le=du_site.lu_le))
            presentation_ou_site = True
        else:
            presentation_ou_site = False
        db.commit()
        nombre = ajouter_banque(db, etiquette_id, [i.image_url for i in db.query(ImageBanqueEspace).filter_by(etiquette_id=source.etiquette_id)])
        return {"ok": True, "message": f"Charte reprise ({nombre} image(s) ajoutée(s) à la banque)."
                + (" La présentation aussi : relis-la, tout n'est peut-être pas vrai dans ce pays." if presentation else "")
                + (" Le site aussi : remplace-le si ce pays a le sien." if presentation_ou_site else "")}

    @routeur.post("/{etiquette_id:int}/villes/lire")
    def lire_villes(etiquette_id: int, request: Request, db: Session = Depends(obtenir_session)):
        """Lit sur Google l'adresse des fiches dont la ville est inconnue (par petits paquets)."""
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        reglages, clients = charte(db, etiquette), fiches(db, etiquette_id)
        connues = villes(db, reglages, clients, variables_fiche)
        saisies, identifiants, trouvees = _json(reglages.villes_json, {}), {}, 0
        for client in [c for c in clients if not connues.get(c.id)][:MAX_VILLES_PAR_APPEL]:
            try:
                if client.compte_google_id not in identifiants:
                    identifiants[client.compte_google_id] = google_oauth.obtenir_identifiants(db, client.compte_google_id)
                infos = google_location.obtenir_infos_fiche(identifiants[client.compte_google_id], client.location_id)
                ville = _propre_ville((infos.get("storefrontAddress") or {}).get("locality") or "")
            except Exception as e:
                journal.warning("Ville de %s illisible : %s", client.nom, e)
                continue
            if ville:
                saisies[str(client.id)] = ville
                trouvees += 1
        reglages.villes_json = json.dumps(saisies, ensure_ascii=False)
        db.commit()
        return {"ok": True, "trouvees": trouvees, "restantes": sum(1 for v in villes(db, reglages, clients, variables_fiche).values() if not v)}

    # ---------- liens propres a chaque agence

    def liens_enregistres(db, etiquette_id: int) -> LiensEspace:
        ligne = reglage_liens(db, etiquette_id)
        if ligne.id is None:
            db.add(ligne)
        return ligne

    @routeur.post("/{etiquette_id:int}/liens")
    def enregistrer_liens(etiquette_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        reglages, ligne, message = charte(db, etiquette), liens_enregistres(db, etiquette_id), ""
        if "par_fiche" in corps:
            ligne.par_fiche = 1 if corps["par_fiche"] else 0
            if ligne.par_fiche and (reglages.type_appel_action or "") in ("", "CALL"):
                reglages.type_appel_action = "LEARN_MORE"
                message = "Bouton passé à « En savoir plus » : c'est lui qui porte le lien."
        if "suivi" in corps:
            ligne.suivi = 1 if corps["suivi"] else 0
        if "lien" in corps:                                            # {"id": 12, "url": "https://…"}
            saisie = corps["lien"] if isinstance(corps["lien"], dict) else {}
            toutes = _json(ligne.liens_json, {})
            cle, adresse = str(saisie.get("id")), str(saisie.get("url") or "").strip()[:500]
            if adresse and not adresse.startswith(("http://", "https://")):
                adresse = "https://" + adresse
            toutes[cle] = adresse
            if not adresse:
                toutes.pop(cle, None)
            ligne.liens_json = json.dumps(toutes, ensure_ascii=False)
        db.commit()
        return {"ok": True, "message": message}

    @routeur.post("/{etiquette_id:int}/liens/lire")
    def lire_liens(etiquette_id: int, request: Request, corps: dict = Body(default={}), db: Session = Depends(obtenir_session)):
        """Reprend le site indique sur chaque fiche Google (souvent la page de l'agence), par petits paquets."""
        _, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        ligne, clients = liens_enregistres(db, etiquette_id), fiches(db, etiquette_id)
        toutes, identifiants, trouves = _json(ligne.liens_json, {}), {}, 0
        depart = max(0, int(corps.get("depuis") or 0))
        for client in clients[depart:depart + MAX_VILLES_PAR_APPEL]:
            if toutes.get(str(client.id)):
                continue
            try:
                if client.compte_google_id not in identifiants:
                    identifiants[client.compte_google_id] = google_oauth.obtenir_identifiants(db, client.compte_google_id)
                adresse = str(google_location.obtenir_infos_fiche(identifiants[client.compte_google_id], client.location_id).get("websiteUri") or "").strip()
            except Exception as e:
                journal.warning("Site de la fiche %s illisible : %s", client.nom, e)
                continue
            if adresse.startswith(("http://", "https://")):
                toutes[str(client.id)] = adresse[:500]
                trouves += 1
        ligne.liens_json = json.dumps(toutes, ensure_ascii=False)
        db.commit()
        suivant = depart + MAX_VILLES_PAR_APPEL
        return {"ok": True, "trouves": trouves, "suivant": suivant if suivant < len(clients) else None,
                "restants": sum(1 for c in clients if not toutes.get(str(c.id)))}

    # ---------- site et historique, sources d'idees

    @routeur.post("/{etiquette_id:int}/site")
    def lire_le_site(etiquette_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        adresse = str(corps.get("url") or "").strip()[:300]
        ligne = db.query(SiteEspace).filter_by(etiquette_id=etiquette_id).first()
        if not adresse:                                      # champ vide : on oublie le site
            if ligne:
                db.delete(ligne)
                db.commit()
            return {"ok": True, "message": "Site retiré."}
        try:
            resultat = import_site.importer(adresse)
        except Exception as e:
            return refus(f"Site illisible : {e}", 502)
        if ligne is None:
            ligne = SiteEspace(etiquette_id=etiquette_id)
            db.add(ligne)
        ligne.url, ligne.texte, ligne.nb_pages, ligne.lu_le = adresse, resultat["texte"], len(resultat["pages"]), datetime.utcnow()
        db.commit()
        return {"ok": True, "message": f"Site lu : {ligne.nb_pages} page(s). " + (resultat.get("avertissement") or "")}

    @routeur.get("/{etiquette_id:int}/historique/{client_id:int}")
    def historique(etiquette_id: int, client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        _, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        client = db.get(models.Client, client_id)
        if not client:
            return refus("Fiche introuvable.", 404)
        return {"posts": historique_fiche(db, client)}

    # ---------- posts

    @routeur.post("/{etiquette_id:int}/preparer")
    def preparer(etiquette_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        try:
            dates = sorted(datetime.strptime(str(d)[:16], "%Y-%m-%dT%H:%M") for d in corps.get("dates") or [])
        except ValueError:
            return refus("Dates invalides.")
        if not dates or len(dates) > MAX_PAR_APPEL:
            return refus("Réglages invalides.")
        if dates[0] <= stories.maintenant_local():
            return refus("La période commence dans le passé : change la date de départ.")
        reglages, clients = charte(db, etiquette), fiches(db, etiquette_id)
        if not clients:
            return refus("Aucune fiche Google dans cet espace.")
        site = db.query(SiteEspace).filter_by(etiquette_id=etiquette_id).first()
        if len(reglages.presentation.strip()) < 40 and not (site and site.texte.strip()):
            return refus("Dans la charte (étape 1), fais lire le site de la marque ou décris ce qu'elle fait.")
        inspirations = [" ".join(str(t).split())[:1500] for t in (corps.get("inspirations") or []) if str(t).strip()][:MAX_INSPIRATIONS]
        if db.query(PostEspace).filter_by(etiquette_id=etiquette_id, etat=BROUILLON).count() + len(dates) > MAX_PAR_ESPACE:
            return refus(f"{MAX_PAR_ESPACE} brouillons au plus : programme ou supprime les précédents.")
        deja = [p.sujet for p in db.query(PostEspace).filter_by(etiquette_id=etiquette_id).order_by(PostEspace.id.desc()).limit(60) if p.sujet]
        try:
            rediges = rediger(reglages, langue_de(db, etiquette, reglages, clients), len(clients), dates, str(corps.get("consignes") or "").strip()[:2000], deja,
                              site.texte if site else "", inspirations)
            if not rediges:
                raise ErreurMois("L'IA n'a rien proposé : réessaie.")
        except Exception as e:
            journal.warning("Preparation du mois de %s : %s", etiquette.nom, e)
            return refus(f"Impossible de préparer les posts : {e}", 502)
        nouveaux = [PostEspace(etiquette_id=etiquette_id, sujet=p["sujet"], texte=p["texte"], scene=p["scene"], prevu_le=p["date"], etat=BROUILLON) for p in rediges]
        db.add_all(nouveaux)
        db.commit()
        return {"ok": True, "ids": [p.id for p in nouveaux]}

    @routeur.post("/post/{post_id:int}")
    def enregistrer(post_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        post, _, erreur = post_ou_erreur(request, db, post_id)
        if erreur:
            return erreur
        if post.etat != BROUILLON:
            return refus("Ce post est programmé : déprogramme-le pour le modifier.")
        if "texte" in corps:
            texte = str(corps["texte"] or "").replace("\r\n", "\n").strip()
            if len(texte) > MAX_TEXTE:
                return refus(f"Trop long : {MAX_TEXTE} caractères au plus.")
            post.texte = texte
        if "sujet" in corps:
            post.sujet = str(corps["sujet"] or "").strip()[:120]
        if "scene" in corps:
            post.scene = str(corps["scene"] or "").strip()[:900]
        if corps.get("quand"):
            try:
                post.prevu_le = datetime.strptime(str(corps["quand"])[:16], "%Y-%m-%dT%H:%M")
            except ValueError:
                return refus("Date invalide.")
        db.commit()
        return {"ok": True, "mots": mots_a_risque(post.texte)}

    @routeur.post("/post/{post_id:int}/reecrire")
    def reecriture(post_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        post, etiquette, erreur = post_ou_erreur(request, db, post_id)
        if erreur:
            return erreur
        if post.etat != BROUILLON:
            return refus("Ce post est programmé : déprogramme-le pour le modifier.")
        demande = " ".join(str(corps.get("demande") or "").split())[:600]
        if len(demande) < 3:
            return refus("Écris ce que tu veux changer.")
        reglages, site = charte(db, etiquette), db.query(SiteEspace).filter_by(etiquette_id=etiquette.id).first()
        try:
            nouveau = reecrire(reglages, langue_de(db, etiquette, reglages, fiches(db, etiquette.id)), post, demande, site.texte if site else "")
        except Exception as e:
            journal.warning("Reecriture du post d'espace %s : %s", post_id, e)
            return refus(f"Réécriture impossible : {e}", 502)
        precedent = {"texte": post.texte, "sujet": post.sujet}
        post.texte, post.sujet = nouveau["texte"], nouveau["sujet"]
        db.commit()
        return {"ok": True, "precedent": precedent}

    @routeur.post("/post/{post_id:int}/essayer")
    def essai_sur_une_fiche(post_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        post, etiquette, erreur = post_ou_erreur(request, db, post_id)
        if erreur:
            return erreur
        try:
            resultat = essayer(db, etiquette, post, int(corps.get("client_id") or 0), variables_fiche, expliquer,
                               bool(corps.get("forcer")), bool(corps.get("sans_image")))
        except MotARisque as e:
            db.rollback()
            return refus(str(e), mot=True)
        except ErreurMois as e:
            db.rollback()
            return refus(str(e), image=isinstance(e, SansImage))
        return {"ok": True, **resultat}

    @routeur.post("/post/{post_id:int}/relancer")
    def relance(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
        post, etiquette, erreur = post_ou_erreur(request, db, post_id)
        if erreur:
            return erreur
        return {"ok": True, "nombre": relancer(db, etiquette, post, variables_fiche)}

    @routeur.post("/{etiquette_id:int}/relancer")
    def relance_espace(etiquette_id: int, request: Request, db: Session = Depends(obtenir_session)):
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        posts = db.query(PostEspace).filter_by(etiquette_id=etiquette_id, etat=PROGRAMME).all()
        return {"ok": True, "nombre": sum(relancer(db, etiquette, p, variables_fiche) for p in posts)}

    @routeur.post("/post/{post_id:int}/image-ia")
    def image_ia(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
        post, etiquette, erreur = post_ou_erreur(request, db, post_id)
        if erreur:
            return erreur
        precedente = post.image_url
        try:
            modifiable_image(db, post)
            creer_image(db, post, charte(db, etiquette))
        except ErreurMois as e:
            db.rollback()
            return refus(str(e))
        except Exception as e:
            db.rollback()
            journal.warning("Image du post d'espace %s : %s", post_id, e)
            return refus(f"Image impossible à créer : {e}", 502)
        return {"ok": True, "avertissement": post.avertissement, "precedente": precedente}

    @routeur.post("/post/{post_id:int}/image-retoucher")
    def image_retouchee(post_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        post, _, erreur = post_ou_erreur(request, db, post_id)
        if erreur:
            return erreur
        demande = " ".join(str(corps.get("demande") or "").split())[:600]
        if not post.image_url:
            return refus("Ce post n'a pas encore d'image : crée-la d'abord.")
        if len(demande) < 4:
            return refus("Écris ce que tu veux changer.")
        precedente = post.image_url
        try:
            modifiable_image(db, post)
            retoucher_image(db, post, demande)
        except ErreurMois as e:
            db.rollback()
            return refus(str(e))
        except Exception as e:
            db.rollback()
            journal.warning("Retouche de l'image du post d'espace %s : %s", post_id, e)
            return refus(f"Retouche impossible : {e}", 502)
        return {"ok": True, "precedente": precedente}

    @routeur.post("/post/{post_id:int}/image")
    def image_envoyee(post_id: int, request: Request, fichier: UploadFile = File(...), db: Session = Depends(obtenir_session)):
        post, _, erreur = post_ou_erreur(request, db, post_id)
        if erreur:
            return erreur
        precedente = post.image_url
        try:
            modifiable_image(db, post)
            octets = _en_jpeg(fichier.file.read())
            if min(Image.open(io.BytesIO(octets)).size) < 250:
                raise ErreurMois("Image trop petite : Google demande au moins 250 pixels de côté.")
            changer_image(db, post, _heberger_image(post, octets))
        except Exception as e:
            db.rollback()
            return refus(str(e))
        return {"ok": True, "precedente": precedente}

    @routeur.post("/post/{post_id:int}/image-precedente")
    def image_precedente(post_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        post, _, erreur = post_ou_erreur(request, db, post_id)
        if erreur:
            return erreur
        url = str(corps.get("url") or "")
        if f"mois-google-{post.etiquette_id}-{post.id}-" not in url:          # uniquement une ancienne image de CE post
            return refus("Image inconnue.")
        try:
            modifiable_image(db, post)
        except ErreurMois as e:
            return refus(str(e))
        changer_image(db, post, url)
        return {"ok": True}

    @routeur.post("/post/{post_id:int}/traduire")
    def traduction(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
        post, _, erreur = post_ou_erreur(request, db, post_id)
        if erreur:
            return erreur
        try:
            return {"ok": True, "francais": traduire(post.texte)}
        except Exception as e:
            return refus(f"Traduction impossible : {e}", 502)

    @routeur.post("/post/{post_id:int}/supprimer")
    def supprimer(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
        post, _, erreur = post_ou_erreur(request, db, post_id)
        if erreur:
            return erreur
        if post.etat == PROGRAMME and bilan_lot(db, post.lot_id)["attente"]:
            return refus("Déprogramme-le d'abord.")
        db.query(EssaiPostEspace).filter_by(post_id=post.id).delete()
        db.delete(post)
        db.commit()
        return {"ok": True}

    @routeur.post("/post/{post_id:int}/deprogrammer")
    def route_deprogrammer(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
        post, _, erreur = post_ou_erreur(request, db, post_id)
        if erreur:
            return erreur
        if post.etat != PROGRAMME:
            return refus("Ce post n'est pas programmé.")
        return {"ok": True, "retires": deprogrammer(db, post)}

    @routeur.post("/{etiquette_id:int}/programmer")
    def route_programmer(etiquette_id: int, request: Request, corps: dict = Body(default={}), db: Session = Depends(obtenir_session)):
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        try:
            nombre, nb_fiches = programmer(db, etiquette, variables_fiche, bool(corps.get("forcer")), bool(corps.get("sans_image")))
        except MotARisque as e:
            db.rollback()
            return refus(str(e), mot=True)
        except ErreurMois as e:
            db.rollback()
            return refus(str(e), image=isinstance(e, SansImage))
        return {"ok": True, "nombre": nombre, "fiches": nb_fiches}

    @routeur.post("/{etiquette_id:int}/supprimer-brouillons")
    def supprimer_brouillons(etiquette_id: int, request: Request, db: Session = Depends(obtenir_session)):
        etiquette, erreur = espace_ou_erreur(request, db, etiquette_id)
        if erreur:
            return erreur
        brouillons = db.query(PostEspace).filter_by(etiquette_id=etiquette_id, etat=BROUILLON)
        db.query(EssaiPostEspace).filter(EssaiPostEspace.post_id.in_([p.id for p in brouillons] or [0])).delete(synchronize_session=False)
        nombre = brouillons.delete()
        db.commit()
        return {"ok": True, "nombre": nombre}

    return routeur
