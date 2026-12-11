"""
Studio Stories (demande de Jonathan, 03/12/2026) : stories Instagram pour tous les clients, 2 a 3 par semaine.

Parcours : Jonathan choisit un look parmi plusieurs propositions et le verrouille pour le client ; l'IA prepare les stories des semaines suivantes
(textes d'apres les informations du client, citations d'avis mot pour mot, vraies photos) ; Jonathan relit et programme ; le client voit chaque story a
l'avance sur sa page de suivi /p/<jeton> et peut demander une modification, ce qui la met en pause ; sinon elle part a la date prevue.
Ni lien ni sondage (l'API Instagram ne le permet pas). Dessin et animation : stories_visuel.py. Chaque story programmee devient une video de
7 secondes, fabriquee en tache de fond (preparer_videos) ; l'image fixe reste le repli si la video ne peut pas etre faite.
"""

import io
import json
import logging
import re
import secrets
import threading
import unicodedata
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from fastapi import APIRouter, Body, Depends, File, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, Response
from PIL import Image, ImageOps
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import Session

from . import claude_generation, google_business, instagram_publish, meta_publish, models, notifications, ovh_upload, photos_posts
from . import stories_visuel as visuel
from .database import Base, obtenir_session

journal = logging.getLogger("stories")

BROUILLON, PROGRAMMEE, EN_PAUSE, EN_COURS, PUBLIEE, ECHEC = "BROUILLON", "PROGRAMMEE", "EN_PAUSE", "EN_COURS", "PUBLIEE", "ECHEC"
NOMS_ETATS = {BROUILLON: "À relire", PROGRAMMEE: "Programmée", EN_PAUSE: "En pause", EN_COURS: "Publication en cours", PUBLIEE: "Publiée", ECHEC: "Échec"}
RUBRIQUES = {"vedette": "Mise en avant", "avis": "Avis client", "pratique": "Info pratique", "conseil": "Conseil", "coulisses": "Coulisses"}
SURTITRES = {"vedette": "À la une", "avis": "Ils en parlent", "pratique": "En pratique", "conseil": "Le conseil", "coulisses": "En coulisses"}
CYCLE = ["vedette", "avis", "pratique", "vedette", "conseil", "avis", "coulisses"]
JOURS_PUBLICATION = {2: (1, 4), 3: (0, 2, 4)}                 # mardi et vendredi ; lundi, mercredi et vendredi
MAX_SURTITRE, MAX_TITRE, MAX_TEXTE, MAX_CITATION, MAX_AUTEUR = 28, 40, 100, 180, 30
MAX_CONTEXTE = 14000
NB_AVIS_PROPOSES = 25
MAX_PHOTOS_AJOUTEES = 60
JOURS_PUBLIEES_AFFICHEES = 30
MINUTES_PUBLICATION_BLOQUEE = 30
# Instagram telecharge lui-meme l'image de la story et echoue parfois pendant plusieurs minutes (« Media download has failed », 2207052) alors que le fichier est
# bien en ligne (incident Viviendo du 11/12/2026). La story reste alors programmee et repart quelques minutes plus tard, 3 fois au plus, avant d'etre notee en echec.
MARQUE_NOUVEL_ESSAI = "Nouvel essai "
MAX_NOUVEAUX_ESSAIS = 3
MINUTES_ENTRE_ESSAIS = 10
SIGNES_TELECHARGEMENT_RATE = ("2207052", "2207003", "mediadownloadhasfailed")


def _essais_deja_faits(story) -> int:
    m = re.match(rf"{MARQUE_NOUVEL_ESSAI}(\d+)/", story.erreur or "")
    return int(m.group(1)) if m else 0


def _telechargement_rate(erreur) -> bool:
    return any(signe in str(erreur).replace(" ", "").lower() for signe in SIGNES_TELECHARGEMENT_RATE)
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️‍]")


ESSAIS_MAX_VIDEO = 3
_verrou_rendu = threading.Lock()                 # une seule video fabriquee a la fois (memoire et processeur du serveur)
_apercus_simultanes = threading.Semaphore(2)
_marque = {}                                     # couleur_marque, couleurs_secondaires, nom_affiche : donnes par main.py (voir creer_routeur)
_MOTS_A_RISQUE = re.compile(r"\b(certifi\w*|agr[ée]{2}(?:e|s|es)?|officiel\w*|labellis\w*|labels?|garanti\w*|meilleur\w*|num[ée]ro 1)\b|\bn°\s?1\b", re.IGNORECASE)


class ErreurStory(RuntimeError):
    pass


class ReglageStory(Base):
    """Look verrouille et ressources de stories d'un client."""

    __tablename__ = "stories_reglages"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, nullable=False, unique=True, index=True)
    style = Column(String, default="")
    palette = Column(String, default="marque")
    couleur = Column(String, default="")              # couleur principale choisie ici ; vide = charte du client
    logo_url = Column(String, default="")             # logo envoye ici ; vide = celui de la fiche client
    photos_json = Column(Text, default="[]")          # photos ajoutees par Jonathan
    exemples_json = Column(Text, default="")          # 3 stories d'exemple pour comparer les looks
    verrouille_le = Column(DateTime, nullable=True)


class Story(Base):
    __tablename__ = "stories"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, nullable=False, index=True)
    rubrique = Column(String, default="vedette")
    surtitre = Column(String, default="")
    titre = Column(String, default="")
    texte = Column(Text, default="")                  # la citation pour un avis
    auteur = Column(String, default="")
    note = Column(Integer, nullable=True)
    badge_note = Column(String, default="")
    badge_nb = Column(Integer, nullable=True)
    review_id = Column(String, default="")
    photo_url = Column(String, default="")
    image_url = Column(String, default="")            # image finale en ligne (celle que le client voit et qu'Instagram publie)
    publier_le = Column(DateTime, nullable=False)     # heure de Paris, sans fuseau
    etat = Column(String, default=BROUILLON, index=True)
    demande = Column(Text, default="")                # modification demandee par le client
    erreur = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)
    maj_le = Column(DateTime, default=datetime.utcnow)
    publie_le = Column(DateTime, nullable=True)


class VideoStory(Base):
    """Video animee d'une story : valable tant que l'image de la story n'a pas change (source)."""

    __tablename__ = "stories_videos"

    id = Column(Integer, primary_key=True)
    story_id = Column(Integer, nullable=False, unique=True, index=True)
    url = Column(String, default="")
    source = Column(String, default="")               # image_url de la story au moment de la fabrication
    essais = Column(Integer, default=0)
    erreur = Column(Text, default="")


def mots_a_risque(story) -> list:
    """Mots interdits dans les textes que nous ecrivons (la citation d'un avis, mots du client, n'est pas concernee)."""
    lire = story.get if isinstance(story, dict) else lambda cle: getattr(story, cle, "")
    champs = ["surtitre"] if lire("rubrique") == "avis" else ["surtitre", "titre", "texte"]
    return [m.group(0) for champ in champs for m in _MOTS_A_RISQUE.finditer(lire(champ) or "")]


def maintenant_local() -> datetime:
    return datetime.now(ZoneInfo("Europe/Brussels")).replace(tzinfo=None)


def date_lisible(quand: datetime) -> str:
    return f"{JOURS[quand.weekday()]} {'1er' if quand.day == 1 else quand.day} {MOIS[quand.month - 1]} à {quand:%H:%M}"


def reglage_de(db: Session, client_id: int, creer: bool = False):
    reglage = db.query(ReglageStory).filter_by(client_id=client_id).first()
    if reglage is None and creer:
        reglage = ReglageStory(client_id=client_id, palette="marque", photos_json="[]")
        db.add(reglage)
        db.commit()
    return reglage


def _liste_json(texte) -> list:
    try:
        valeur = json.loads(texte or "[]")
    except ValueError:
        return []
    return valeur if isinstance(valeur, list) else []


def instagram_pret(client) -> bool:
    return bool(client.instagram_id_meta and client.token_instagram)


# ------------------------------------------------------------------ images

_cache_images = OrderedDict()
MAX_IMAGES_EN_CACHE = 40
MAX_OCTETS_IMAGE = 25 * 1024 * 1024


def _telecharger(url: str):
    if not (url or "").startswith(("http://", "https://")):
        return None
    connue = _cache_images.get(url)                    # plusieurs apercus se chargent en meme temps : une seule lecture du cache
    if connue is not None:
        return connue
    adresses = [url]
    if "googleusercontent.com" in url or "ggpht.com" in url:
        adresses.insert(0, re.sub(r"=[^/=]*$", "", url) + "=s2048")          # la grande taille d'une photo de fiche Google
    for adresse in adresses:
        try:
            reponse = requests.get(adresse, timeout=20)
        except requests.RequestException:
            continue
        if reponse.status_code == 200 and 0 < len(reponse.content) <= MAX_OCTETS_IMAGE:
            _cache_images[url] = reponse.content
            while len(_cache_images) > MAX_IMAGES_EN_CACHE:
                _cache_images.popitem(last=False)
            return reponse.content
    return None


def _ouvrir(url: str):
    octets = _telecharger(url)
    if not octets:
        return None
    try:
        image = Image.open(io.BytesIO(octets))
        image.load()
        return ImageOps.exif_transpose(image)
    except Exception:
        return None


def donnees_story(story) -> dict:
    return {c: getattr(story, c) for c in ("rubrique", "surtitre", "titre", "texte", "auteur", "note", "badge_note", "badge_nb")}


# ------------------------------------------------------------------ contenus

def _texte_avis(commentaire: str) -> str:
    """Texte d'origine d'un avis Google (sans la traduction ajoutee par Google)."""
    texte = commentaire or ""
    if "(Original)" in texte:
        texte = texte.split("(Original)", 1)[1]
    elif "(Translated by Google)" in texte:
        avant, apres = texte.split("(Translated by Google)", 1)
        texte = avant if avant.strip() else apres
    return " ".join(texte.split())


def _nom_court(auteur: str) -> str:
    mots = (auteur or "").split()
    if len(mots) >= 2:
        return f"{mots[0]} {mots[-1][0].upper()}."[:MAX_AUTEUR]
    return (mots[0] if mots else "Un client")[:MAX_AUTEUR]


def avis_utilisables(db: Session, client, deja: set = frozenset()) -> list:
    """Avis 4 et 5 etoiles avec un vrai commentaire, les 5 etoiles recents d'abord, jamais deux fois le meme."""
    lignes = db.query(models.AvisConnu).filter(models.AvisConnu.client_id == client.id, models.AvisConnu.supprime_le.is_(None)).all()
    retenus = []
    for a in lignes:
        texte = _texte_avis(a.commentaire)
        if (a.note or 0) >= 4 and len(texte) >= 40 and a.review_id not in deja:
            retenus.append({"review_id": a.review_id, "note": a.note, "texte": texte, "auteur": _nom_court(a.auteur), "date": a.date_avis or ""})
    retenus.sort(key=lambda a: (a["note"], a["date"]), reverse=True)
    return retenus[:NB_AVIS_PROPOSES]


def badge_avis(db: Session, client) -> tuple:
    """("4,9", 526) quand la note moyenne est de 4 ou plus sur au moins 5 avis, sinon ("", None)."""
    notes = [a.note for a in db.query(models.AvisConnu).filter(models.AvisConnu.client_id == client.id, models.AvisConnu.supprime_le.is_(None)).all() if a.note]
    if len(notes) < 5 or sum(notes) / len(notes) < 4:
        return "", None
    return str(round(sum(notes) / len(notes), 1)).replace(".", ","), len(notes)


def _comparable(texte: str) -> str:
    return unicodedata.normalize("NFC", texte or "").replace("’", "'").lower()


def extrait_exact(extrait: str, commentaire: str):
    """Le passage tel qu'il est ecrit dans l'avis (memes mots), ou None s'il n'y figure pas."""
    cherche = " ".join((extrait or "").split()).strip(" «»\"…")
    source = " ".join((commentaire or "").split())
    if len(cherche) < 8:
        return None
    position = _comparable(source).find(_comparable(cherche))
    return source[position:position + len(cherche)] if position >= 0 else None


def debut_avis(commentaire: str, maximum: int = 150) -> str:
    """Les premieres phrases de l'avis, quand l'IA n'a pas recopie un passage exact."""
    texte = " ".join((commentaire or "").split())
    if len(texte) <= maximum:
        return texte
    fin = max(texte.rfind(s, 20, maximum) for s in (". ", "! ", "? "))
    if fin > 0:
        return texte[:fin + 1]
    return texte[:maximum].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def _propre(texte, maximum: int) -> str:
    texte = _EMOJI.sub("", claude_generation._nettoyer_texte_genere(str(texte or "")))
    texte = " ".join(texte.replace(" !", ".").replace(" !", ".").replace("!", ".").split()).replace("..", ".")
    if len(texte) > maximum:
        texte = texte[:maximum + 1].rsplit(" ", 1)[0].rstrip(" ,;:.-")
    return texte


SCHEMA_STORIES = {"type": "object", "properties": {"stories": {"type": "array", "items": {"type": "object", "properties": {
    "numero": {"type": "integer"}, "surtitre": {"type": "string"}, "titre": {"type": "string"}, "texte": {"type": "string"},
    "numero_avis": {"type": "integer"}, "extrait": {"type": "string"}},
    "required": ["numero", "surtitre", "titre", "texte", "numero_avis", "extrait"], "additionalProperties": False}}},
    "required": ["stories"], "additionalProperties": False}


def rediger(nom: str, contexte: str, creneaux: list, avis: list, deja_traites: list, surtitres: dict) -> list:
    """
    Textes des stories. creneaux : [{"rubrique", "date" (datetime)}]. Renvoie un dictionnaire par creneau (meme ordre). Les citations d'avis sont toujours
    des passages exacts : ce que l'IA ecrit n'est garde que s'il figure dans l'avis.
    """
    liste = "\n".join(
        f"{k}. {date_lisible(c['date'])} {c['date'].year} - rubrique « {RUBRIQUES[c['rubrique']]} » (code {c['rubrique']})" for k, c in enumerate(creneaux, 1))
    lus = "\n".join(f"{k}. [{a['note']}/5] {a['texte'][:500]}" for k, a in enumerate(avis, 1)) or "(aucun)"
    habitudes = "; ".join(f"{RUBRIQUES[r]} = « {s} »" for r, s in surtitres.items() if r in RUBRIQUES) or "(à choisir)"
    prompt = (
        f"Tu es concepteur-rédacteur. Tu écris les textes des stories Instagram de l'entreprise « {nom} ». Chaque story est une image : très peu de mots, concrets.\n\n"
        f"INFORMATIONS SUR L'ENTREPRISE (seule source autorisée) :\n{(contexte or '(aucune information)')[:MAX_CONTEXTE]}\n\n"
        f"AVIS CLIENTS (numérotés) :\n{lus}\n\n"
        f"SUJETS DÉJÀ TRAITÉS (ne pas répéter) : {'; '.join(deja_traites[:40]) or '(aucun)'}\n"
        f"SURTITRES DÉJÀ UTILISÉS (à reprendre) : {habitudes}\n\n"
        f"STORIES À ÉCRIRE :\n{liste}\n\n"
        "Pour chaque story, renvoie son numéro et :\n"
        "- surtitre : 24 caractères au plus, le nom du rendez-vous adapté au métier (ex. « La destination », « Le savoir-faire »), le même pour toutes les stories d'une même rubrique ;\n"
        "- titre : 28 caractères au plus, sans point final ;\n"
        "- texte : une seule phrase de 80 caractères au plus ;\n"
        "- rubrique avis : numero_avis (un avis différent à chaque fois) et extrait = un passage recopié MOT POUR MOT de cet avis, de 40 à 150 caractères, "
        "compréhensible seul ; titre et texte vides ;\n"
        "- autres rubriques : numero_avis = 0 et extrait vide.\n\n"
        "RÈGLES :\n"
        "- N'invente rien : aucun prix, délai, horaire, chiffre, garantie, lieu ou service absent des informations. Info pratique inconnue = parle d'autre chose de vrai.\n"
        "- Un sujet différent à chaque story. Rien de hors saison par rapport à la date de publication.\n"
        "- Français simple. Aucun emoji, aucun point d'exclamation, pas de « Découvrez » ni « Boostez ».\n"
        "- Jamais « certifié », « agréé », « officiel », « label », « garanti », de superlatif ni de promesse absolue.\n"
        "- Aucun lien, sondage, « lien en bio » ou « swipe »."
    )
    reponse = claude_generation._json_claude(prompt, SCHEMA_STORIES, max_tokens=4000)
    interdits = sorted({m.group(0).lower() for s in reponse.get("stories", []) if isinstance(s, dict)
                        for champ in ("surtitre", "titre", "texte") for m in _MOTS_A_RISQUE.finditer(str(s.get(champ) or ""))})
    if interdits:
        reponse = claude_generation._json_claude(
            f"{prompt}\n\nATTENTION : une première version utilisait des mots interdits ({', '.join(interdits)}). N'en utilise aucun, ni leurs variantes.",
            SCHEMA_STORIES, max_tokens=4000)
    par_numero = {s.get("numero"): s for s in reponse.get("stories", []) if isinstance(s, dict)}
    resultat, pris = [], set()
    for k, creneau in enumerate(creneaux, 1):
        s = par_numero.get(k) or {}
        rubrique = creneau["rubrique"]
        surtitre = surtitres.get(rubrique) or _propre(s.get("surtitre"), MAX_SURTITRE) or SURTITRES[rubrique]
        surtitres.setdefault(rubrique, surtitre)
        story = {"rubrique": rubrique, "surtitre": surtitre, "titre": "", "texte": "", "auteur": "", "note": None, "review_id": ""}
        if rubrique == "avis":
            indice = s.get("numero_avis")
            choisi = avis[indice - 1] if isinstance(indice, int) and 0 < indice <= len(avis) and indice - 1 not in pris else None
            if choisi is None:
                indice = next((i + 1 for i in range(len(avis)) if i not in pris), None)
                choisi = avis[indice - 1] if indice else None
            if choisi is None:
                continue
            pris.add(indice - 1)
            passage = extrait_exact(s.get("extrait"), choisi["texte"])
            if not passage or len(passage) > MAX_CITATION:
                passage = debut_avis(choisi["texte"])
            story.update(texte=passage, auteur=choisi["auteur"], note=choisi["note"], review_id=choisi["review_id"])
        else:
            story.update(titre=_propre(s.get("titre"), MAX_TITRE).rstrip("."), texte=_propre(s.get("texte"), MAX_TEXTE))
            if not story["titre"]:
                continue
        story["date"] = creneau["date"]
        resultat.append(story)
    return resultat


# ------------------------------------------------------------------ photos

def photos_disponibles(db: Session, client, reglage=None, toutes: bool = False, soucis: list = None) -> list:
    """Vraies photos du client, les plus sures d'abord : ajoutees ici, recues par WhatsApp, fiche Google, puis images des derniers posts.
    toutes : pour le choix a la main, sans rien ecarter d'autre que les videos, le logo et la photo de profil (le choix automatique,
    lui, se limite aux photos recentes et assez grandes). soucis recoit ce qui n'a pas pu etre lu."""
    reglage = reglage or reglage_de(db, client.id)
    trouvees, vues = [], set()

    def ajouter(url, source, rang, miniature="", **plus):
        cle = photos_posts.cle_photo(url)
        if cle and cle not in vues and url.startswith("http") and not cle.endswith((".mp4", ".mov")):
            vues.add(cle)
            trouvees.append({"url": url, "miniature": miniature or url, "source": source, "date_publication": rang, **plus})

    for url in reversed(_liste_json(reglage.photos_json if reglage else "")):
        ajouter(url, "Ajoutée ici", "z3")
    for p in db.query(models.PhotoWhatsAppRecue).filter_by(client_id=client.id).order_by(models.PhotoWhatsAppRecue.id.desc()).limit(300 if toutes else 20):
        ajouter(p.image_url, "WhatsApp", "z2")
    prepare = photos_posts.preparer(db, client)
    if prepare:
        try:
            jeton = None
            for _ in range(10 if toutes else 2):
                page, jeton = google_business.lister_photos_page(prepare["identifiants"], prepare["account_id"], prepare["location_id"], jeton, 100)
                if toutes:
                    retenues = sorted((p for p in page if p.get("format") != "VIDEO" and p.get("categorie") not in photos_posts.CATEGORIES_EXCLUES),
                                      key=lambda p: p.get("date_publication") or "", reverse=True)
                else:
                    retenues = photos_posts.candidates(page, set())
                for p in retenues:
                    ajouter(p["url"], "Fiche Google", p.get("date_publication") or "1", p.get("miniature"), largeur=p.get("largeur"))
                if not jeton:
                    break
        except Exception as erreur:
            journal.info("Photos de la fiche illisibles pour %s : %s", client.nom, erreur)
            if soucis is not None:
                soucis.append("Les photos de la fiche Google n'ont pas pu être toutes lues : réessaie dans un instant.")
    elif soucis is not None:
        soucis.append("Fiche Google non reliée ou compte à reconnecter : ses photos ne sont pas proposées.")
    if toutes:        # importees pour la fiche mais pas encore en ligne chez Google (celles en ligne sont deja dans la liste ci-dessus)
        for p in db.query(models.PhotoFiche).filter(models.PhotoFiche.client_id == client.id, models.PhotoFiche.statut != "PUBLIE_LIVE").order_by(models.PhotoFiche.id.desc()).limit(300):
            ajouter(p.url_image or "", "Importée pour la fiche", "0")
    urls = []
    for post in db.query(models.Post).filter(models.Post.client_id == client.id, models.Post.statut != "SUPPRIME").order_by(models.Post.id.desc()).limit(300 if toutes else 40):
        urls.append(post.image_url or "")
    for post in db.query(models.PostInstagramProgramme).filter_by(client_id=client.id).order_by(models.PostInstagramProgramme.id.desc()).limit(150 if toutes else 20):
        urls += meta_publish.urls_depuis_champ(post.image_url) if post.image_url else []
    for url in urls:
        if url:
            ajouter(url, "Post publié", "0")
    return trouvees


def attribuer(photos: list, stories: list, deja: set) -> list:
    """Une photo par story (l'IA regarde les photos), sans reprendre celles des stories precedentes tant qu'il en reste."""
    if not photos:
        return [""] * len(stories)
    exclues = deja if len(photos_posts.candidates(photos, deja)) >= min(3, len(stories)) else set()
    sujets = [{"titre": s.get("titre") or s.get("surtitre"), "texte": s.get("texte")} for s in stories]
    choisies = photos_posts.attribuer_photos(sujets, photos, exclues, claude_generation.associer_photos_posts)
    reserve = [p for p in choisies if p] or photos
    return [(p or reserve[k % len(reserve)])["url"] for k, p in enumerate(choisies)]


# Format de l'image IA d'une story selon la place que son look laisse a la photo.
FORMATS_IMAGE_IA = {"magazine": "9:16", "affiche": "1:1", "epure": "4:5"}

# Visuels mis en page par la plateforme (diapos de carrousel, couvertures a titre, affiches, avis, stories deja faites) : leur texte est dans
# l'image, la story ecrirait par-dessus et le recadrage le couperait. Reconnus au nom du fichier ; l'IA ecarte ensuite ceux qu'il ne dit pas.
VISUELS_AVEC_TEXTE = re.compile(r"^(?:carrousel-(?!ia-|fond)|titre-|affiche-|avant-apres-|avis-|visuel-|story-(?!photo-))", re.I)


def visuel_avec_texte(url: str) -> bool:
    return bool(VISUELS_AVEC_TEXTE.match((url or "").split("?")[0].rsplit("/", 1)[-1]))


def attribuer_stories(photos: list, stories: list, deja: set) -> list:
    """Photo de chaque story, ou "" quand aucune ne va avec son sujet (decision du 08/12 : mieux vaut sans photo qu'a cote). L'IA regarde les
    photos et ecarte celles qui portent du texte ou un logo : la story ecrit son texte et pose le logo par-dessus."""
    propres = [p for p in photos if not visuel_avec_texte(p["url"])]
    exclues = deja if len(photos_posts.candidates(propres, deja)) >= min(3, len(stories)) else set()
    libres = photos_posts.candidates(propres, exclues)
    if not stories or not libres:
        return [""] * len(stories)
    with ThreadPoolExecutor(max_workers=8) as groupe:
        vignettes = list(groupe.map(photos_posts._vignette, libres))
    lisibles = [(p, v) for p, v in zip(libres, vignettes) if v]
    if not lisibles:
        return [""] * len(stories)
    sujets = [{"titre": s.get("titre") or s.get("surtitre"), "texte": s.get("texte")} for s in stories]
    choix = claude_generation.associer_photos_stories(sujets, [v for _, v in lisibles])
    return [lisibles[i][0]["url"] if 0 <= i < len(lisibles) else "" for i in (list(choix) + [-1] * len(stories))[:len(stories)]]


# ------------------------------------------------------------------ composition et videos

def _teintes(client, palette: str, couleur: str) -> dict:
    secondaires = _marque["couleurs_secondaires"](client)
    return visuel.couleurs(palette, couleur or _marque["couleur_marque"](client), secondaires[0] if secondaires else "")


def _logo(client, reglage):
    for url in ((reglage.logo_url if reglage else ""), client.logo_url, client.logo_google_url):
        image = _ouvrir(url or "")
        if image is not None:
            return image
    return None


def composer_pour(client, reglage, donnees: dict, photo_url: str, style=None, palette=None, couleur=None, exiger_photo=False):
    """La scene d'une story avec le look du client (ou celui demande pour un apercu)."""
    style = style or (reglage.style if reglage else "") or "magazine"
    palette = palette or (reglage.palette if reglage else "") or "marque"
    couleur = couleur if couleur is not None else (reglage.couleur if reglage else "")
    photo = _ouvrir(photo_url)
    if exiger_photo and photo_url and photo is None:
        raise ErreurStory("La photo de cette story ne se charge plus : choisis-en une autre.")
    return visuel.composer(donnees, style, _teintes(client, palette, couleur), photo, _logo(client, reglage), _marque["nom_affiche"](client))


def _supprimer_en_ligne(url: str) -> None:
    if url:
        try:
            ovh_upload.supprimer_fichier(url.rsplit("/", 1)[-1])
        except Exception:
            pass


def video_de(db: Session, story) -> str:
    """Adresse de la video a jour de cette story, ou ""."""
    ligne = db.query(VideoStory).filter_by(story_id=story.id).first()
    return ligne.url if ligne and ligne.url and ligne.source == story.image_url else ""


def _ligne_video(db: Session, story_id: int):
    ligne = db.query(VideoStory).filter_by(story_id=story_id).first()
    if ligne is None:
        ligne = VideoStory(story_id=story_id, essais=0)
        db.add(ligne)
    return ligne


def fabriquer_video(db: Session, story) -> str:
    """Fabrique et met en ligne la video de la story ; "" si la story a change pendant ce temps. Leve une erreur si c'est impossible."""
    client = db.get(models.Client, story.client_id)
    if not client or not story.image_url:
        raise ErreurStory("Story sans image ou client introuvable.")
    source = story.image_url
    scene = composer_pour(client, reglage_de(db, client.id), donnees_story(story), story.photo_url, exiger_photo=True)
    url = ovh_upload.envoyer_octets(visuel.en_video(scene), f"story-{client.id}-{story.id}-{secrets.token_hex(4)}.mp4")
    db.expire_all()
    actuelle = db.get(Story, story.id)
    if actuelle is None or actuelle.image_url != source:
        _supprimer_en_ligne(url)
        return ""
    ligne = _ligne_video(db, story.id)
    ancienne, ligne.url, ligne.source, ligne.essais, ligne.erreur = ligne.url, url, source, 0, ""
    db.commit()
    if ancienne != url:
        _supprimer_en_ligne(ancienne)
    return url


def preparer_videos(sessions) -> None:
    """Tache de fond : les videos manquantes des stories programmees ou en pause, une par une (reprend seule apres un redemarrage)."""
    if not _verrou_rendu.acquire(blocking=False):
        return
    try:
        db = sessions()
        try:
            attente = [s.id for s in db.query(Story).filter(Story.etat.in_((PROGRAMMEE, EN_PAUSE)), Story.image_url != "").order_by(Story.publier_le).all()]
            for story_id in attente:
                db.expire_all()
                story = db.get(Story, story_id)
                if story is None or story.etat not in (PROGRAMMEE, EN_PAUSE):
                    continue
                ligne = db.query(VideoStory).filter_by(story_id=story_id).first()
                if ligne and ligne.source == story.image_url and (ligne.url or (ligne.essais or 0) >= ESSAIS_MAX_VIDEO):
                    continue
                source = story.image_url
                try:
                    fabriquer_video(db, story)
                except Exception as erreur:
                    db.rollback()
                    journal.warning("Video de la story %s impossible : %s", story_id, erreur)
                    ligne = _ligne_video(db, story_id)
                    ligne.essais = (ligne.essais or 0) + 1 if ligne.source == source else 1
                    if ligne.source != source:
                        ancienne, ligne.url = ligne.url, ""
                        _supprimer_en_ligne(ancienne)
                    ligne.source, ligne.erreur = source, str(erreur)[:500]
                    db.commit()
        finally:
            db.close()
    finally:
        _verrou_rendu.release()


def effacer_story(db: Session, story) -> None:
    """Retire une story avec son image et sa video en ligne."""
    ligne = db.query(VideoStory).filter_by(story_id=story.id).first()
    if ligne:
        _supprimer_en_ligne(ligne.url)
        db.delete(ligne)
    _supprimer_en_ligne(story.image_url)
    db.delete(story)


def resume_client(db: Session, client_id: int) -> list:
    """Les stories pas encore publiees d'un client, pour sa fiche."""
    lignes = db.query(Story).filter(Story.client_id == client_id, Story.etat != PUBLIEE).order_by(Story.publier_le, Story.id).all()
    return [{"id": s.id, "quand": date_lisible(s.publier_le), "etat": NOMS_ETATS[s.etat], "code": s.etat, "titre": s.titre or s.texte, "image": s.image_url,
             "version": int(s.maj_le.timestamp()) if s.maj_le else 0, "risque": mots_a_risque(s)} for s in lignes]


# ------------------------------------------------------------------ publication

def stories_page_client(db: Session, client) -> list:
    """Ce que le client voit sur sa page de suivi : les stories programmees ou en pause, avec leur image."""
    lignes = (db.query(Story).filter(Story.client_id == client.id, Story.etat.in_((PROGRAMMEE, EN_PAUSE, EN_COURS)), Story.image_url != "")
              .order_by(Story.publier_le, Story.id).all())
    return [{"id": s.id, "image": s.image_url, "video": video_de(db, s), "quand": s.publier_le, "pause": s.etat == EN_PAUSE,
             "texte": " ".join(x for x in (s.titre, s.texte) if x)} for s in lignes]


def demander_modification(db: Session, client, story_id: int, message: str):
    """Demande du client : la story est mise en pause jusqu'a ce que Jonathan la reprogramme. None si elle n'est plus programmee."""
    story = db.get(Story, story_id)
    if not story or story.client_id != client.id or story.etat not in (PROGRAMMEE, EN_PAUSE):
        return None
    story.etat = EN_PAUSE
    story.demande = (f"{story.demande}\n{message}" if story.demande else message)[-2000:]
    story.maj_le = datetime.utcnow()
    return story


def publier_stories_dues(sessions) -> None:
    """Tache de fond : publie les stories programmees dont l'heure est arrivee (jamais les brouillons ni les stories en pause)."""
    db = sessions()
    try:
        limite = datetime.utcnow() - timedelta(minutes=MINUTES_PUBLICATION_BLOQUEE)
        for story in db.query(Story).filter(Story.etat == EN_COURS, Story.maj_le < limite).all():
            story.etat, story.erreur = ECHEC, "Publication interrompue : vérifie sur Instagram avant de la reprogrammer."
        db.commit()
        attente = datetime.utcnow() - timedelta(minutes=MINUTES_ENTRE_ESSAIS)
        dues = [s.id for s in db.query(Story).filter(Story.etat == PROGRAMMEE, Story.publier_le <= maintenant_local()).order_by(Story.publier_le).all()
                if not (_essais_deja_faits(s) and (s.maj_le or datetime.min) > attente)]            # un nouvel essai attend quelques minutes
        for story_id in dues:
            # reservation : une story en pause entre-temps, ou deja prise, n'est pas publiee
            pris = db.query(Story).filter(Story.id == story_id, Story.etat == PROGRAMMEE).update({"etat": EN_COURS, "maj_le": datetime.utcnow()}, synchronize_session=False)
            db.commit()
            if not pris:
                continue
            story = db.get(Story, story_id)
            db.refresh(story)
            client = db.get(models.Client, story.client_id)
            try:
                if not client or not instagram_pret(client):
                    raise ErreurStory("Instagram n'est pas connecté pour ce client.")
                if mots_a_risque(story):
                    raise ErreurStory(f"Mot à éviter dans le texte : « {mots_a_risque(story)[0]} ». Modifie la story puis reprogramme-la.")
                video = video_de(db, story)
                if not video:
                    with _verrou_rendu:
                        story = db.get(Story, story_id)
                        try:
                            video = video_de(db, story) or fabriquer_video(db, story)
                        except Exception as erreur:
                            journal.warning("Story %s publiee en image fixe : %s", story_id, erreur)
                    story, client = db.get(Story, story_id), db.get(models.Client, client.id)
                note = "" if video else "Publiée en image fixe : l'animation n'a pas pu être fabriquée."
                try:
                    instagram_publish.publier_story(client.token_instagram, client.instagram_id_meta, image_url=story.image_url, video_url=video)
                except instagram_publish.ConteneurRefuse as erreur:
                    if not video:
                        raise
                    journal.warning("Story %s : video refusee par Instagram, publiee en image fixe : %s", story_id, erreur)
                    instagram_publish.publier_story(client.token_instagram, client.instagram_id_meta, image_url=story.image_url)
                    note = "Publiée en image fixe : Instagram a refusé l'animation."
                story.etat, story.publie_le, story.erreur = PUBLIEE, datetime.utcnow(), note
            except Exception as erreur:
                faits = _essais_deja_faits(story)
                if story is not None and _telechargement_rate(erreur) and faits < MAX_NOUVEAUX_ESSAIS:
                    story.etat = PROGRAMMEE
                    story.erreur = f"{MARQUE_NOUVEL_ESSAI}{faits + 1}/{MAX_NOUVEAUX_ESSAIS} : Instagram n'a pas pu télécharger l'image, la story repartira dans quelques minutes."
                    journal.warning("Story %s : telechargement refuse par Instagram, nouvel essai %s/%s : %s", story_id, faits + 1, MAX_NOUVEAUX_ESSAIS, str(erreur)[:200])
                    story.maj_le = datetime.utcnow()
                    db.commit()
                    continue
                story.etat, story.erreur = ECHEC, str(erreur)[:1000]
                notifications.notifier("Story non publiée", f"{client.nom if client else story.client_id} : {str(erreur)[:140]}",
                                       url=f"https://web-production-bf59a.up.railway.app/studio-stories/{story.client_id}")
            story.maj_le = datetime.utcnow()
            db.commit()
    finally:
        db.close()


# ------------------------------------------------------------------ routes

def creer_routeur(templates, utilisateur_connecte, rediriger_si_non_connecte, contexte_ia, resoudre_clients, couleur_marque, couleurs_secondaires, nom_affiche, generer_image_ia=None) -> APIRouter:
    routeur = APIRouter(prefix="/studio-stories")
    _marque.update(couleur_marque=couleur_marque, couleurs_secondaires=couleurs_secondaires, nom_affiche=nom_affiche)

    def non_connecte():
        return JSONResponse({"erreur": "Session expirée : recharge la page."}, status_code=401)

    def refus(message: str, code: int = 400):
        return JSONResponse({"erreur": message}, status_code=code)

    def client_ou_erreur(request, db, client_id):
        if not utilisateur_connecte(request):
            return None, non_connecte()
        client = db.get(models.Client, client_id)
        return (client, None) if client else (None, refus("Client introuvable.", 404))

    def story_ou_erreur(request, db, story_id, modifiable=True):
        if not utilisateur_connecte(request):
            return None, None, non_connecte()
        story = db.get(Story, story_id)
        client = db.get(models.Client, story.client_id) if story else None
        if not story or not client:
            return None, None, refus("Story introuvable.", 404)
        if modifiable and story.etat in (EN_COURS, PUBLIEE):
            return None, None, refus("Cette story est déjà publiée (ou en cours de publication).")
        return story, client, None

    def rendre(client, reglage, donnees, photo_url, style=None, palette=None, couleur=None, largeur=None, exiger_photo=False) -> bytes:
        image = composer_pour(client, reglage, donnees, photo_url, style, palette, couleur, exiger_photo).image()
        return visuel.en_jpeg(image, largeur, 82 if largeur else 91)

    def video_apercu(scene) -> Response:
        try:
            with _apercus_simultanes:
                mp4 = visuel.en_video(scene, largeur=540)
        except Exception as e:
            journal.warning("Apercu anime impossible : %s", e)
            return refus("Aperçu animé impossible pour le moment.", 502)
        return Response(mp4, media_type="video/mp4", headers={"Cache-Control": "private, max-age=300"})

    def mettre_en_ligne(db, story, client, reglage):
        jpeg = rendre(client, reglage, donnees_story(story), story.photo_url, exiger_photo=True)
        url = ovh_upload.envoyer_octets(jpeg, f"story-{client.id}-{story.id}-{secrets.token_hex(4)}.jpg")
        ancienne, story.image_url = story.image_url, url
        if ancienne != url:
            _supprimer_en_ligne(ancienne)

    def stories_affichees(db, client_id):
        limite = maintenant_local() - timedelta(days=JOURS_PUBLIEES_AFFICHEES)
        return (db.query(Story).filter(Story.client_id == client_id).filter((Story.etat != PUBLIEE) | (Story.publier_le >= limite))
                .order_by(Story.publier_le, Story.id).all())

    @routeur.get("", response_class=HTMLResponse)
    def liste(request: Request, etiquette_id: int = None, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        espace, clients = resoudre_clients(db, etiquette_id)
        espaces = db.query(models.Etiquette).filter(models.Etiquette.isolee == True).order_by(models.Etiquette.nom).all()  # noqa: E712
        reglages = {r.client_id: r for r in db.query(ReglageStory).all()}
        compte = {}
        for s in db.query(Story).filter(Story.etat != PUBLIEE).all():
            compte.setdefault(s.client_id, {}).setdefault(s.etat, []).append(s)
        lignes = []
        for c in clients:
            r, etats = reglages.get(c.id), compte.get(c.id, {})
            programmees = sorted(etats.get(PROGRAMMEE, []), key=lambda s: s.publier_le)
            lignes.append({
                "client": c, "instagram": instagram_pret(c), "look": visuel.STYLES[r.style][0] if r and r.verrouille_le and r.style in visuel.STYLES else "",
                "programmees": len(programmees), "prochaine": date_lisible(programmees[0].publier_le) if programmees else "",
                "brouillons": len(etats.get(BROUILLON, [])), "pauses": len(etats.get(EN_PAUSE, [])), "echecs": len(etats.get(ECHEC, [])),
                "actif": bool(etats or (r and r.verrouille_le)),
            })
        lignes.sort(key=lambda l: (not (l["pauses"] or l["echecs"]), not l["actif"], l["client"].nom.lower()))
        return templates.TemplateResponse(request, "studio_stories.html", {"espace": espace, "espaces": espaces, "lignes": lignes})

    @routeur.get("/{client_id:int}", response_class=HTMLResponse)
    def page(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        client = db.get(models.Client, client_id)
        if not client:
            return HTMLResponse("Client introuvable.", status_code=404)
        reglage = reglage_de(db, client_id)
        textes_avis = {}
        stories = []
        for s in stories_affichees(db, client_id):
            if s.review_id:
                avis = db.query(models.AvisConnu).filter_by(client_id=client_id, review_id=s.review_id).first()
                textes_avis[s.id] = _texte_avis(avis.commentaire) if avis else ""
            stories.append(s)
        return templates.TemplateResponse(request, "studio_stories_client.html", {
            "client": client, "nom": nom_affiche(client), "reglage": reglage, "instagram": instagram_pret(client),
            "verrouille": bool(reglage and reglage.verrouille_le and reglage.style in visuel.STYLES),
            "exemples": bool(reglage and _liste_json(reglage.exemples_json)),
            "styles": visuel.STYLES, "palettes": {k: v[0] for k, v in visuel.PALETTES.items()},
            "couleur_actuelle": (reglage.couleur if reglage else "") or couleur_marque(client) or visuel.COULEUR_DEFAUT,
            "stories": stories, "textes_avis": textes_avis, "risques": {s.id: mots_a_risque(s) for s in stories},
            "videos": {s.id for s in stories if video_de(db, s)}, "nb_supprimables": sum(1 for s in stories if s.etat not in (PUBLIEE, EN_COURS)),
            "logo": (reglage.logo_url if reglage else "") or client.logo_url or client.logo_google_url or "", "logo_envoye": bool(reglage and reglage.logo_url),
            "photos_ajoutees": _liste_json(reglage.photos_json if reglage else ""), "etats": NOMS_ETATS, "rubriques": RUBRIQUES, "date_lisible": date_lisible,
            "version": lambda s: int(s.maj_le.timestamp()) if s.maj_le else 0,
            "a_programmer": sum(1 for s in stories if s.etat == BROUILLON),
            "sans_image": sum(1 for s in stories if s.etat == BROUILLON and not s.photo_url),
            "sans_vraies_photos": not (_liste_json(reglage.photos_json if reglage else "") or (client.account_id and client.location_id and client.compte_google_id)
                                       or db.query(models.PhotoWhatsAppRecue.id).filter_by(client_id=client_id).first()),
            "limites": {"surtitre": MAX_SURTITRE, "titre": MAX_TITRE, "texte": MAX_TEXTE, "citation": MAX_CITATION, "auteur": MAX_AUTEUR},
        })

    # ---------- le look

    def creneaux_exemple():
        demain = maintenant_local().replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(days=1)
        return [{"rubrique": r, "date": demain + timedelta(days=2 * k)} for k, r in enumerate(("vedette", "avis", "pratique"))]

    @routeur.post("/{client_id:int}/propositions")
    def propositions(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        """Trois stories d'exemple faites avec le contenu du client, pour comparer les looks."""
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        reglage = reglage_de(db, client_id, creer=True)
        avis = avis_utilisables(db, client)
        creneaux = creneaux_exemple()
        if not avis:
            creneaux[1]["rubrique"] = "conseil"
        try:
            exemples = rediger(nom_affiche(client), contexte_ia(client), creneaux, avis, [], {})
            if not exemples:
                raise ErreurStory("L'IA n'a rien proposé : réessaie.")
            photos = attribuer_stories(photos_disponibles(db, client, reglage), exemples, set())
        except Exception as e:
            journal.warning("Propositions de looks pour %s : %s", client.nom, e)
            return refus(f"Impossible de préparer les propositions : {e}", 502)
        note, nombre = badge_avis(db, client)
        for story, photo in zip(exemples, photos):
            story.pop("date", None)
            story.update(photo_url=photo, badge_note=note if story["rubrique"] == "avis" else "", badge_nb=nombre if story["rubrique"] == "avis" else None)
        reglage.exemples_json = json.dumps(exemples, ensure_ascii=False)
        db.commit()
        return {"ok": True, "nombre": len(exemples), "photos": bool(photos and photos[0])}

    def photo_exemple(exemple: dict) -> str:
        url = exemple.get("photo_url", "")
        return "" if visuel_avec_texte(url) else url

    @routeur.get("/{client_id:int}/apercu.jpg")
    def apercu(client_id: int, request: Request, style: str = "magazine", palette: str = "marque", couleur: str = "", n: int = 0,
               db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        reglage = reglage_de(db, client_id)
        exemples = _liste_json(reglage.exemples_json if reglage else "")
        if not 0 <= n < len(exemples) or style not in visuel.STYLES or palette not in visuel.PALETTES:
            return refus("Aperçu indisponible.", 404)
        couleur = couleur if re.fullmatch(r"#[0-9a-fA-F]{6}", couleur or "") else ""
        jpeg = rendre(client, reglage, exemples[n], photo_exemple(exemples[n]), style, palette, couleur, largeur=360)
        return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})

    @routeur.get("/{client_id:int}/apercu.mp4")
    def apercu_anime(client_id: int, request: Request, style: str = "magazine", palette: str = "marque", couleur: str = "", n: int = 0,
                     db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        reglage = reglage_de(db, client_id)
        exemples = _liste_json(reglage.exemples_json if reglage else "")
        if not 0 <= n < len(exemples) or style not in visuel.STYLES or palette not in visuel.PALETTES:
            return refus("Aperçu indisponible.", 404)
        couleur = couleur if re.fullmatch(r"#[0-9a-fA-F]{6}", couleur or "") else ""
        return video_apercu(composer_pour(client, reglage, exemples[n], photo_exemple(exemples[n]), style, palette, couleur))

    def refaire_les_images(db, client, reglage) -> int:
        """Apres un changement de look ou de logo : refait les images deja en ligne. Renvoie le nombre d'echecs."""
        echecs = 0
        for story in db.query(Story).filter(Story.client_id == client.id, Story.etat.in_((PROGRAMMEE, EN_PAUSE, ECHEC)), Story.image_url != "").all():
            try:
                mettre_en_ligne(db, story, client, reglage)
                story.maj_le = datetime.utcnow()
                db.commit()
            except Exception as e:
                echecs += 1
                journal.warning("Image de la story %s non refaite : %s", story.id, e)
        db.query(Story).filter(Story.client_id == client.id, Story.etat == BROUILLON).update({"maj_le": datetime.utcnow()}, synchronize_session=False)
        db.commit()
        return echecs

    @routeur.post("/{client_id:int}/look")
    def choisir_look(client_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        style, palette, couleur = str(corps.get("style")), str(corps.get("palette")), str(corps.get("couleur") or "")
        if style not in visuel.STYLES or palette not in visuel.PALETTES or (couleur and not re.fullmatch(r"#[0-9a-fA-F]{6}", couleur)):
            return refus("Look inconnu.")
        reglage = reglage_de(db, client_id, creer=True)
        reglage.style, reglage.palette, reglage.couleur, reglage.verrouille_le = style, palette, couleur, datetime.utcnow()
        db.commit()
        echecs = refaire_les_images(db, client, reglage)
        return {"ok": True, "echecs": echecs}

    @routeur.post("/{client_id:int}/deverrouiller")
    def deverrouiller(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        reglage = reglage_de(db, client_id, creer=True)
        reglage.verrouille_le = None
        db.commit()
        return {"ok": True}

    def envoyer_fichier(fichier: UploadFile, prefixe: str, garder_transparence: bool = False) -> str:
        octets = fichier.file.read(MAX_OCTETS_IMAGE + 1)
        if not octets or len(octets) > MAX_OCTETS_IMAGE:
            raise ErreurStory("Fichier vide ou trop lourd (25 Mo au plus).")
        try:
            image = Image.open(io.BytesIO(octets))
            image.load()
            image = ImageOps.exif_transpose(image)
        except Exception:
            raise ErreurStory("Image illisible : utilise un fichier JPG ou PNG.")
        tampon = io.BytesIO()
        if garder_transparence:
            image = image.convert("RGBA")
            image.thumbnail((1200, 1200))
            image.save(tampon, "PNG")
            extension = "png"
        else:
            image = image.convert("RGB")
            image.thumbnail((2400, 2400))
            image.save(tampon, "JPEG", quality=90)
            extension = "jpg"
        return ovh_upload.envoyer_octets(tampon.getvalue(), f"{prefixe}-{secrets.token_hex(8)}.{extension}")

    @routeur.post("/{client_id:int}/logo")
    def logo(client_id: int, request: Request, fichier: UploadFile = File(...), db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        try:
            url = envoyer_fichier(fichier, f"story-logo-{client_id}", garder_transparence=True)
        except Exception as e:
            return refus(str(e))
        reglage = reglage_de(db, client_id, creer=True)
        reglage.logo_url = url
        db.commit()
        refaire_les_images(db, client, reglage)
        return {"ok": True}

    @routeur.post("/{client_id:int}/photo")
    def ajouter_photo(client_id: int, request: Request, fichier: UploadFile = File(...), db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        try:
            url = envoyer_fichier(fichier, f"story-photo-{client_id}")
        except Exception as e:
            return refus(str(e))
        reglage = reglage_de(db, client_id, creer=True)
        reglage.photos_json = json.dumps((_liste_json(reglage.photos_json) + [url])[-MAX_PHOTOS_AJOUTEES:])
        db.commit()
        return {"ok": True, "url": url}

    @routeur.post("/{client_id:int}/logo/retirer")
    def retirer_logo(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        reglage = reglage_de(db, client_id)
        if not reglage or not reglage.logo_url:
            return refus("Aucun logo envoyé ici.")
        ancien, reglage.logo_url = reglage.logo_url, ""
        db.commit()
        refaire_les_images(db, client, reglage)
        _supprimer_en_ligne(ancien)
        return {"ok": True}

    @routeur.post("/{client_id:int}/photo/retirer")
    def retirer_photo(client_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        reglage = reglage_de(db, client_id)
        url = str(corps.get("url") or "")
        photos_ici = _liste_json(reglage.photos_json if reglage else "")
        if url not in photos_ici:
            return refus("Photo introuvable.", 404)
        reglage.photos_json = json.dumps([p for p in photos_ici if p != url])
        db.commit()
        if not db.query(Story).filter_by(client_id=client_id, photo_url=url).first():        # une story l'utilise encore : le fichier reste
            _supprimer_en_ligne(url)
        return {"ok": True}

    @routeur.post("/{client_id:int}/tout-supprimer")
    def tout_supprimer(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        lignes = db.query(Story).filter(Story.client_id == client_id, Story.etat.notin_((PUBLIEE, EN_COURS))).all()
        for story in lignes:
            effacer_story(db, story)
        db.commit()
        return {"ok": True, "nombre": len(lignes)}

    @routeur.get("/{client_id:int}/photos")
    def photos(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        soucis = []
        trouvees = photos_disponibles(db, client, toutes=True, soucis=soucis)
        return {"photos": [{k: p[k] for k in ("url", "miniature", "source")} for p in trouvees], "avertissement": " ".join(soucis)}

    # ---------- preparer les stories

    @routeur.post("/{client_id:int}/preparer")
    def preparer(client_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        reglage = reglage_de(db, client_id)
        if not reglage or not reglage.verrouille_le:
            return refus("Choisis d'abord le look de ce client.")
        try:
            semaines, par_semaine = int(corps.get("semaines", 2)), int(corps.get("par_semaine", 3))
            heure = datetime.strptime(str(corps.get("heure") or "12:00"), "%H:%M")
        except (TypeError, ValueError):
            return refus("Réglages invalides.")
        if semaines not in (1, 2, 4) or par_semaine not in JOURS_PUBLICATION:
            return refus("Réglages invalides.")

        existantes = db.query(Story).filter(Story.client_id == client_id).order_by(Story.publier_le).all()
        depart = maintenant_local().date() + timedelta(days=1)
        a_venir = [s.publier_le.date() for s in existantes if s.etat != PUBLIEE]
        if a_venir:
            depart = max(depart, max(a_venir) + timedelta(days=1))
        dates, jour = [], depart
        while len(dates) < semaines * par_semaine:
            if jour.weekday() in JOURS_PUBLICATION[par_semaine]:
                dates.append(datetime(jour.year, jour.month, jour.day, heure.hour, heure.minute))
            jour += timedelta(days=1)

        avis = avis_utilisables(db, client, {s.review_id for s in existantes if s.review_id})
        rang = len(existantes)
        creneaux = []
        for k, quand in enumerate(dates):
            rubrique = CYCLE[(rang + k) % len(CYCLE)]
            if rubrique == "avis" and sum(c["rubrique"] == "avis" for c in creneaux) >= len(avis):
                rubrique = "vedette"
            creneaux.append({"rubrique": rubrique, "date": quand})
        surtitres = {s.rubrique: s.surtitre for s in existantes if s.surtitre}
        if not surtitres:
            surtitres = {e["rubrique"]: e["surtitre"] for e in _liste_json(reglage.exemples_json) if e.get("surtitre")}
        deja = [s.titre for s in existantes[-40:] if s.titre]
        try:
            redigees = rediger(nom_affiche(client), contexte_ia(client), creneaux, avis, deja, surtitres)
            if not redigees:
                raise ErreurStory("L'IA n'a rien proposé : réessaie.")
            if corps.get("images") == "ia":            # creees ensuite depuis la page, une par une (jamais en tache de fond)
                photos = [""] * len(redigees)
            else:
                photos = attribuer_stories(photos_disponibles(db, client, reglage), redigees, {photos_posts.cle_photo(s.photo_url) for s in existantes[-30:] if s.photo_url})
        except Exception as e:
            journal.warning("Preparation des stories de %s : %s", client.nom, e)
            return refus(f"Impossible de préparer les stories : {e}", 502)
        note, nombre = badge_avis(db, client)
        nouvelles = []
        for story, photo in zip(redigees, photos):
            quand = story.pop("date")
            nouvelles.append(Story(client_id=client_id, publier_le=quand, photo_url=photo, etat=BROUILLON,
                                   badge_note=note if story["rubrique"] == "avis" else "", badge_nb=nombre if story["rubrique"] == "avis" else None, **story))
        db.add_all(nouvelles)
        db.commit()
        return {"ok": True, "nombre": len(redigees), "sans_photo": not any(photos), "ids": [s.id for s in nouvelles]}

    @routeur.post("/{client_id:int}/rechoisir-photos")
    def rechoisir_photos(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        """Refait le choix des photos des stories « a relire », sans toucher aux textes ni aux stories deja programmees."""
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        brouillons = db.query(Story).filter_by(client_id=client_id, etat=BROUILLON).order_by(Story.publier_le).all()
        if not brouillons:
            return refus("Aucune story à relire.")
        autres = db.query(Story).filter(Story.client_id == client_id, Story.etat != BROUILLON).order_by(Story.publier_le.desc()).limit(30)
        try:
            photos = attribuer_stories(photos_disponibles(db, client), [donnees_story(s) for s in brouillons],
                                       {photos_posts.cle_photo(s.photo_url) for s in autres if s.photo_url})
        except Exception as e:
            journal.warning("Choix des photos des stories de %s : %s", client.nom, e)
            return refus(f"Impossible de choisir les photos : {e}", 502)
        for story, photo in zip(brouillons, photos):
            story.photo_url, story.maj_le = photo, datetime.utcnow()
        db.commit()
        return {"ok": True, "nombre": len(brouillons), "sans_photo": sum(1 for p in photos if not p)}

    # ---------- une story

    @routeur.get("/story/{story_id:int}/image.jpg")
    def image(story_id: int, request: Request, db: Session = Depends(obtenir_session)):
        story, client, erreur = story_ou_erreur(request, db, story_id, modifiable=False)
        if erreur:
            return erreur
        jpeg = rendre(client, reglage_de(db, client.id), donnees_story(story), story.photo_url, largeur=540)
        return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})

    @routeur.get("/story/{story_id:int}/video.mp4")
    def video(story_id: int, request: Request, db: Session = Depends(obtenir_session)):
        story, client, erreur = story_ou_erreur(request, db, story_id, modifiable=False)
        if erreur:
            return erreur
        return video_apercu(composer_pour(client, reglage_de(db, client.id), donnees_story(story), story.photo_url))

    @routeur.post("/story/{story_id:int}")
    def modifier(story_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        story, client, erreur = story_ou_erreur(request, db, story_id)
        if erreur:
            return erreur
        champs = {}
        for cle, maximum in (("surtitre", MAX_SURTITRE), ("titre", MAX_TITRE), ("texte", MAX_CITATION if story.rubrique == "avis" else MAX_TEXTE), ("auteur", MAX_AUTEUR)):
            if cle in corps:
                valeur = " ".join(str(corps[cle] or "").split())
                if len(valeur) > maximum:
                    return refus(f"Trop long : {maximum} caractères au plus.")
                champs[cle] = valeur
        if story.rubrique == "avis" and story.review_id and champs.get("texte", story.texte) != story.texte:
            avis = db.query(models.AvisConnu).filter_by(client_id=client.id, review_id=story.review_id).first()
            commentaire = _texte_avis(avis.commentaire) if avis else ""
            passage = extrait_exact(champs["texte"], commentaire)
            if passage is None:
                return refus("La citation doit reprendre les mots exacts de l'avis (tu peux la raccourcir, pas la réécrire).")
        if story.rubrique != "avis" and "titre" in champs and not champs["titre"]:
            return refus("Le titre est vide.")
        if story.rubrique == "avis" and "texte" in champs and not champs["texte"]:
            return refus("La citation est vide.")
        if corps.get("photo_url"):
            url = str(corps["photo_url"])
            if not url.startswith("https://") and not url.startswith("http://"):
                return refus("Photo invalide.")
            champs["photo_url"] = url
        if corps.get("quand"):
            try:
                quand = datetime.strptime(str(corps["quand"])[:16], "%Y-%m-%dT%H:%M")
            except ValueError:
                return refus("Date invalide.")
            if story.etat == PROGRAMMEE and quand <= maintenant_local():
                return refus("Cette date est déjà passée.")
            champs["publier_le"] = quand
        for cle, valeur in champs.items():
            setattr(story, cle, valeur)
        if story.etat in (PROGRAMMEE, EN_PAUSE) and mots_a_risque(story):             # le client la voit : jamais de mot a eviter
            mot = mots_a_risque(story)[0]
            db.rollback()
            return refus(f"Mot à éviter : « {mot} ». Reformule le texte.")
        story.maj_le = datetime.utcnow()
        if story.etat in (PROGRAMMEE, EN_PAUSE) and set(champs) - {"publier_le"}:
            try:
                mettre_en_ligne(db, story, client, reglage_de(db, client.id))
            except Exception as e:
                db.rollback()
                return refus(f"Image non refaite, rien n'est changé : {e}", 502)
        db.commit()
        return {"ok": True}

    @routeur.post("/story/{story_id:int}/image-ia")
    async def image_ia(story_id: int, request: Request, corps: dict = Body(default={}), db: Session = Depends(obtenir_session)):
        """Image creee par l'IA pour cette story, jamais avec du texte ni un logo (la story les ecrit elle-meme) ; elle remplace la photo."""
        story, client, erreur = story_ou_erreur(request, db, story_id)
        if erreur:
            return erreur
        reglage = reglage_de(db, client.id)
        options = dict(corps.get("options")) if isinstance(corps.get("options"), dict) else {}
        options.pop("texte_fr", None)
        options["prudent"] = True                                 # l'image est controlee et refaite si elle montre du texte
        if corps.get("sans_personne"):
            options["distribution"] = claude_generation.AUCUNE_PERSONNE
        sujet = (f"Story à illustrer : {story.surtitre}. {story.titre}. {story.texte}\n\n"
                 f"L'entreprise : {nom_affiche(client)}. {' '.join((client.contenu_site or '').split())[:500]}")
        charge, code = await generer_image_ia(db, client, {**corps, "options": options}, sujet,
                                              FORMATS_IMAGE_IA.get(reglage.style if reglage else "", "1:1"), f"story-photo-ia-{client.id}")
        if code != 200:
            return JSONResponse(charge, status_code=code)
        db.refresh(story)
        if story.etat in (EN_COURS, PUBLIEE):
            return refus("Cette story vient d'être publiée : l'image n'est pas changée.")
        story.photo_url, story.maj_le = charge["url"], datetime.utcnow()
        if story.etat in (PROGRAMMEE, EN_PAUSE):                  # le client la voit : image en ligne refaite
            try:
                await run_in_threadpool(mettre_en_ligne, db, story, client, reglage)
            except Exception as e:
                db.rollback()
                return refus(f"Image non refaite, rien n'est changé : {e}", 502)
        db.commit()
        return {"ok": True, "avertissement": charge.get("avertissement", "")}

    def programmer_une(db, story, client, reglage):
        if not reglage or not reglage.verrouille_le:
            raise ErreurStory("Choisis d'abord le look de ce client.")
        if mots_a_risque(story):
            raise ErreurStory(f"Mot à éviter : « {mots_a_risque(story)[0]} ». Modifie le texte avant de programmer.")
        if story.publier_le <= maintenant_local():
            raise ErreurStory("La date est passée : choisis-en une nouvelle avant de programmer.")
        mettre_en_ligne(db, story, client, reglage)
        story.etat, story.demande, story.erreur, story.maj_le = PROGRAMMEE, "", "", datetime.utcnow()
        db.commit()

    @routeur.post("/story/{story_id:int}/programmer")
    def programmer(story_id: int, request: Request, db: Session = Depends(obtenir_session)):
        story, client, erreur = story_ou_erreur(request, db, story_id)
        if erreur:
            return erreur
        try:
            programmer_une(db, story, client, reglage_de(db, client.id))
        except Exception as e:
            db.rollback()
            return refus(str(e))
        return {"ok": True}

    @routeur.post("/{client_id:int}/programmer-tout")
    def programmer_tout(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        reglage = reglage_de(db, client_id)
        faites, echecs = 0, []
        for story in db.query(Story).filter_by(client_id=client_id, etat=BROUILLON).order_by(Story.publier_le).all():
            quand = date_lisible(story.publier_le)
            try:
                programmer_une(db, story, client, reglage)
                faites += 1
            except Exception as e:
                db.rollback()
                echecs.append(f"{quand} : {e}")
        return {"ok": not echecs, "nombre": faites, "echecs": echecs[:5]}

    @routeur.post("/story/{story_id:int}/verifier-instagram")
    def verifier_instagram(story_id: int, request: Request, db: Session = Depends(obtenir_session)):
        """Instagram examine l'animation sans rien publier ; sa reponse est affichee sur la story."""
        story, client, erreur = story_ou_erreur(request, db, story_id)
        if erreur:
            return erreur
        if not instagram_pret(client):
            return refus("Instagram n'est pas connecté pour ce client.")
        try:
            video = video_de(db, story)
            if not video:
                with _verrou_rendu:
                    video = video_de(db, story) or fabriquer_video(db, story)
            instagram_publish.verifier_video_story(client.token_instagram, client.instagram_id_meta, video)
            message = "Test : Instagram accepte l'animation. Rien n'a été publié."
        except Exception as e:
            db.rollback()
            message = f"Test : {e}"[:1000]
        story = db.get(Story, story_id)
        story.erreur = message
        db.commit()
        return {"ok": True, "message": message}

    @routeur.post("/story/{story_id:int}/pause")
    def pause(story_id: int, request: Request, db: Session = Depends(obtenir_session)):
        story, client, erreur = story_ou_erreur(request, db, story_id)
        if erreur:
            return erreur
        if story.etat != PROGRAMMEE:
            return refus("Seule une story programmée peut être mise en pause.")
        story.etat, story.maj_le = EN_PAUSE, datetime.utcnow()
        db.commit()
        return {"ok": True}

    @routeur.post("/story/{story_id:int}/supprimer")
    def supprimer(story_id: int, request: Request, db: Session = Depends(obtenir_session)):
        story, client, erreur = story_ou_erreur(request, db, story_id, modifiable=False)
        if erreur:
            return erreur
        if story.etat == EN_COURS:
            return refus("Publication en cours : réessaie dans une minute.")
        effacer_story(db, story)
        db.commit()
        return {"ok": True}

    return routeur
