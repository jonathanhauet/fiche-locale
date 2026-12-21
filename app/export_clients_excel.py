"""
Export Excel des clients avec les donnees disponibles gratuitement via les
API Google Business Profile deja utilisees dans la plateforme (fiche, avis,
photos, posts, liens de rendez-vous) - volontairement AUCUNE donnee payante
(positions/DataForSEO).

Pour plusieurs dizaines de fiches, la lecture chez Google prend plusieurs minutes : elle se fait en parallele et en tache de fond
(voir lancer / etat_tache / fichier_tache), la page interroge l'avancement puis telecharge le fichier une fois pret. Une requete
HTTP unique depasserait le delai de l'hebergeur (« upstream error »).
"""

import re
import threading
import time
import unicodedata
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import requests
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from . import google_business, google_location, google_oauth, google_place_actions, google_reviews, suivi_goldunion

ENTETES = [
    "Nom", "Nom affiché sur Google", "Nom saisi dans la fiche Google", "Nom différent du gestionnaire", "Prénom", "Email", "Compte Google", "Étiquettes",
    "Téléphone", "Site web", "Adresse", "Catégorie principale",
    "Statut d'ouverture", "Fermetures programmées", "Complétude infos (hors photos)", "Complétude infos + photos", "Éléments manquants (estimation)", "Note moyenne", "Nombre d'avis",
    "Photos sur la fiche", "Posts publiés (plateforme)",
    "Lien RDV / réservation présent", "Lien RDV / réservation", "Lien fiche Google", "Erreur",
]
COLONNE_NOM_GOOGLE = ENTETES.index("Nom affiché sur Google")
COLONNE_NOM_SAISI = ENTETES.index("Nom saisi dans la fiche Google")
COLONNE_NOM_DIFFERENT = ENTETES.index("Nom différent du gestionnaire")
COLONNE_TELEPHONE = ENTETES.index("Téléphone")
COLONNE_SITE = ENTETES.index("Site web")
COLONNE_ADRESSE = ENTETES.index("Adresse")
COLONNE_CATEGORIE = ENTETES.index("Catégorie principale")
COLONNE_OUVERTURE = ENTETES.index("Statut d'ouverture")
COLONNE_LIEN_FICHE = ENTETES.index("Lien fiche Google")
COLONNE_FERMETURES = ENTETES.index("Fermetures programmées")
COLONNE_COMPLETUDE_INFOS = ENTETES.index("Complétude infos (hors photos)")
COLONNE_COMPLETUDE_TOTALE = ENTETES.index("Complétude infos + photos")
COLONNE_MANQUANTS = ENTETES.index("Éléments manquants (estimation)")
COLONNE_NOTE = ENTETES.index("Note moyenne")
COLONNE_NB_AVIS = ENTETES.index("Nombre d'avis")
COLONNE_PHOTOS = ENTETES.index("Photos sur la fiche")
COLONNE_RDV_PRESENT = ENTETES.index("Lien RDV / réservation présent")
COLONNE_RDV_LIEN = ENTETES.index("Lien RDV / réservation")
# Liens d'action de la fiche Google qui servent a prendre un rendez-vous ou a reserver (les autres, comme commander, ne comptent pas ici).
TYPES_RDV = ("APPOINTMENT", "ONLINE_APPOINTMENT", "DINING_RESERVATION")
NB_LECTURES_PARALLELES = 6
DUREE_CONSERVATION = 2 * 3600
# Google limite le nombre de lectures par minute : au-dela il refuse (code 429) et les cases resteraient vides.
ATTENTES_REPRISE = (5, 15, 35, 65)          # secondes avant chaque nouvel essai (les dernieres depassent la minute du quota)
LECTURES_FICHE_PAR_MINUTE = 240             # lectures d'informations de fiche (nom, adresse...) en 60 secondes au plus
ERREUR_PASSAGERE = re.compile(r"code (429|5\d\d)")
NON_LU = "Non lu (voir colonne Erreur)"
_verrou_rythme, _lectures_recentes = threading.Lock(), deque()


def _attendre_son_tour() -> None:
    """Laisse passer les lectures sans attendre tant que la limite par minute n'est pas atteinte (un petit export n'est pas ralenti)."""
    while True:
        with _verrou_rythme:
            maintenant = time.monotonic()
            while _lectures_recentes and maintenant - _lectures_recentes[0] >= 60:
                _lectures_recentes.popleft()
            if len(_lectures_recentes) < LECTURES_FICHE_PAR_MINUTE:
                _lectures_recentes.append(maintenant)
                return
            attente = 60 - (maintenant - _lectures_recentes[0])
        time.sleep(attente)


def _lire(appel, *arguments, rythme: bool = False, **options):
    """Appelle Google ; un refus passager (quota 429, panne 5xx, reseau) est retente apres une attente."""
    for attente in (*ATTENTES_REPRISE, None):
        if rythme:
            _attendre_son_tour()
        try:
            return appel(*arguments, **options)
        except Exception as erreur:
            passagere = isinstance(erreur, (requests.ConnectionError, requests.Timeout)) or ERREUR_PASSAGERE.search(str(erreur))
            if attente is None or not passagere:
                raise
            time.sleep(attente)


def _forme_comparable(nom: str) -> str:
    """Nom sans accents, majuscules, ponctuation ni espaces multiples (pour dire si deux noms sont les memes)."""
    sans_accents = "".join(c for c in unicodedata.normalize("NFKD", nom or "") if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents.lower()).split())


def _adresse_lisible(infos: dict) -> str:
    adresse = infos.get("storefrontAddress") or {}
    lignes = ", ".join(adresse.get("addressLines") or [])
    reste = " ".join(p for p in [adresse.get("postalCode", ""), adresse.get("locality", "")] if p)
    return ", ".join(p for p in [lignes, reste] if p)


def preparer(db, clients: list) -> list:
    """
    Travaux a executer (donnees simples, sans objet de base de donnees : ils sont lus ensuite en parallele) : pour chaque client la
    ligne de depart, et les identifiants Google a utiliser (lus ici, dans la session de base de donnees).
    """
    identifiants_par_compte = {}
    travaux = []
    for client in clients:
        nb_posts = sum(1 for p in client.posts if p.statut == "PUBLIE_LIVE")
        ligne = [""] * len(ENTETES)
        for colonne, valeur in (("Nom", client.nom), ("Prénom", client.prenom), ("Email", client.email),
                                ("Compte Google", client.compte_google.libelle if client.compte_google else ""), ("Étiquettes", ", ".join(e.nom for e in client.etiquettes))):
            ligne[ENTETES.index(colonne)] = valeur
        ligne[ENTETES.index("Posts publiés (plateforme)")] = nb_posts
        identifiants, lire = None, bool(client.account_id and client.location_id)
        if lire:
            if client.compte_google_id not in identifiants_par_compte:
                identifiants_par_compte[client.compte_google_id] = google_oauth.obtenir_identifiants(db, client.compte_google_id)
            identifiants = identifiants_par_compte[client.compte_google_id]
            if not identifiants:
                ligne[-1] = "Compte Google non valide"
        travaux.append({"ligne": ligne, "identifiants": identifiants, "account_id": client.account_id, "location_id": client.location_id,
                        "lire": lire and bool(identifiants), "fermetures": None, "ville": ""})
    return travaux


def _lire_google(travail: dict) -> list:
    """Complete la ligne d'un client avec ce que dit Google (fiche, liens de rendez-vous, avis, photos). Ne leve jamais d'exception."""
    ligne, identifiants = travail["ligne"], travail["identifiants"]
    if not travail["lire"]:
        return ligne
    erreurs = []
    # None = pas pu etre verifie (erreur de lecture) : on n'affirme alors jamais qu'un element manque.
    manquants_champs = None
    manquants_photos = None
    total_infos = score_infos = None
    try:
        infos = _lire(google_location.obtenir_infos_fiche, identifiants, travail["location_id"], rythme=True)
        completude = google_location.score_completude(infos)
        manquants_champs = completude["manquants"]
        categorie_principale = ((infos.get("categories") or {}).get("primaryCategory") or {}).get("displayName", "")
        statut_ouverture = (infos.get("openInfo") or {}).get("status", "")
        ligne[COLONNE_NOM_SAISI] = infos.get("title", "")          # nom saisi dans la fiche par le proprietaire
        ligne[COLONNE_NOM_GOOGLE] = ligne[COLONNE_NOM_SAISI]
        ligne[COLONNE_TELEPHONE] = (infos.get("phoneNumbers") or {}).get("primaryPhone", "")
        ligne[COLONNE_SITE] = infos.get("websiteUri", "")
        ligne[COLONNE_ADRESSE] = _adresse_lisible(infos)
        ligne[COLONNE_CATEGORIE] = categorie_principale
        ligne[COLONNE_OUVERTURE] = google_location.LIBELLES_STATUT_OUVERTURE.get(statut_ouverture, statut_ouverture)
        ligne[COLONNE_COMPLETUDE_INFOS] = f"{completude['score']}/{completude['total']}"
        total_infos, score_infos = completude["total"], completude["score"]
        ligne[COLONNE_LIEN_FICHE] = (infos.get("metadata") or {}).get("mapsUri", "")
        travail["ville"] = (infos.get("storefrontAddress") or {}).get("locality", "")
        travail["fermetures"] = suivi_goldunion.conges_prevus(infos.get("specialHours"))
        ligne[COLONNE_FERMETURES] = " ; ".join(suivi_goldunion.periode_en_clair(c) for c in travail["fermetures"]) or "Aucune"
    except Exception as erreur:
        erreurs.append(f"Fiche : {erreur}")

    try:
        nom_affiche, _ = _lire(google_location.obtenir_nom_affiche, identifiants, travail["location_id"], rythme=True)
        if nom_affiche:
            ligne[COLONNE_NOM_GOOGLE] = nom_affiche
    except Exception as erreur:
        erreurs.append(f"Nom affiché : {erreur}")
    if ligne[COLONNE_NOM_GOOGLE]:
        ligne[COLONNE_NOM_DIFFERENT] = "Non" if _forme_comparable(ligne[COLONNE_NOM_GOOGLE]) == _forme_comparable(ligne[0]) else "Oui"

    try:
        liens_rdv = [l.get("uri", "") for l in _lire(google_place_actions.lister_liens, identifiants, travail["location_id"])
                     if l.get("placeActionType") in TYPES_RDV and l.get("uri")]
        ligne[COLONNE_RDV_PRESENT] = "Oui" if liens_rdv else "Non"
        ligne[COLONNE_RDV_LIEN] = " ; ".join(liens_rdv)
    except Exception as erreur:
        ligne[COLONNE_RDV_PRESENT] = "Non vérifié"
        erreurs.append(f"Liens RDV : {erreur}")

    try:
        resume_avis = _lire(google_reviews.resume_rapide, identifiants, travail["account_id"], travail["location_id"])
        ligne[COLONNE_NOTE] = resume_avis["note_moyenne"] if resume_avis["note_moyenne"] is not None else ""
        ligne[COLONNE_NB_AVIS] = resume_avis["total_avis"]
    except Exception as erreur:
        erreurs.append(f"Avis : {erreur}")

    try:
        photos = _lire(google_business.lister_photos, identifiants, travail["account_id"], travail["location_id"], strict=True)
        ligne[COLONNE_PHOTOS] = len(photos)
        manquants_photos = google_location.photos_manquantes(photos)
    except Exception as erreur:
        erreurs.append(f"Photos : {erreur}")

    if manquants_champs is not None or manquants_photos is not None:
        manquants = (manquants_champs or []) + (manquants_photos or [])
        ligne[COLONNE_MANQUANTS] = ", ".join(manquants) if manquants else "Aucun"
    if score_infos is not None and manquants_photos is not None:
        # Note globale : les champs de la fiche + les photos que Google recommande (vitrine, intérieur, logo, couverture).
        total = total_infos + len(google_location.CRITERES_PHOTOS)
        ligne[COLONNE_COMPLETUDE_TOTALE] = f"{total - len(manquants_champs or []) - len(manquants_photos)}/{total}"

    # une case vide ne doit pas faire croire que la fiche n'a pas de nom : on dit que Google n'a pas pu etre lu
    if erreurs:
        for colonne, source in ((COLONNE_NOM_SAISI, "Fiche :"), (COLONNE_NOM_GOOGLE, "Nom affiché :")):
            if not ligne[colonne] and any(e.startswith(source) for e in erreurs):
                ligne[colonne] = NON_LU
    ligne[-1] = " ; ".join(erreurs)
    return ligne


def construire_classeur(lignes: list, fermetures: list = None) -> bytes:
    classeur = Workbook()
    feuille = classeur.active
    feuille.title = "Clients"
    feuille.append(ENTETES)
    for cellule in feuille[1]:
        cellule.font = Font(bold=True)
    for ligne in lignes:
        feuille.append(ligne)
    for indice, entete in enumerate(ENTETES, start=1):
        feuille.column_dimensions[get_column_letter(indice)].width = 60 if indice == COLONNE_FERMETURES + 1 else max(14, len(entete) + 2)
    feuille.freeze_panes = "A2"
    feuille.auto_filter.ref = f"A1:{get_column_letter(len(ENTETES))}{max(2, len(lignes) + 1)}"
    if fermetures:
        suivi_goldunion.feuille_fermetures(classeur, fermetures)
    tampon = BytesIO()
    classeur.save(tampon)
    return tampon.getvalue()


def executer(travaux: list, progression=None) -> bytes:
    """Lit Google pour tous les travaux (en parallele, ordre conserve) et renvoie le classeur Excel."""
    faits, verrou = [0], threading.Lock()

    def un_travail(travail):
        ligne = _lire_google(travail)
        with verrou:
            faits[0] += 1
            if progression:
                progression(faits[0], len(travaux))
        return ligne

    with ThreadPoolExecutor(max_workers=NB_LECTURES_PARALLELES) as pool:
        lignes = list(pool.map(un_travail, travaux))
    return construire_classeur(lignes, [(t["ligne"][0], t["ville"], t["fermetures"]) for t in travaux])


def generer_export(db, clients: list) -> bytes:
    """Export complet en une fois (sans suivi d'avancement)."""
    return executer(preparer(db, clients))


# --------------------------------------------------------------------------- export en tache de fond

TACHES: dict = {}


def lancer(db, clients: list, nom_fichier: str) -> str:
    """Prepare les travaux (identifiants lus dans la session de base de donnees), puis lit Google en tache de fond. Renvoie l'identifiant."""
    limite = time.time() - DUREE_CONSERVATION
    for identifiant in [i for i, t in TACHES.items() if t["cree"] < limite]:
        TACHES.pop(identifiant, None)
    travaux = preparer(db, clients)
    identifiant = uuid.uuid4().hex
    tache = {"etat": "en_cours", "faits": 0, "total": len(travaux), "erreur": "", "octets": b"", "nom_fichier": nom_fichier, "cree": time.time()}
    TACHES[identifiant] = tache

    def suivi(faits, total):
        tache["faits"] = faits

    def travail():
        try:
            tache["octets"] = executer(travaux, suivi)
            tache["etat"] = "termine"
        except Exception as erreur:
            tache["etat"], tache["erreur"] = "erreur", str(erreur)[:300] or erreur.__class__.__name__

    threading.Thread(target=travail, daemon=True).start()
    return identifiant


def etat_tache(identifiant: str):
    tache = TACHES.get(identifiant)
    return {k: tache[k] for k in ("etat", "faits", "total", "erreur")} if tache else None


def fichier_tache(identifiant: str):
    """(octets, nom de fichier) d'un export termine, sinon None."""
    tache = TACHES.get(identifiant)
    return (tache["octets"], tache["nom_fichier"]) if tache and tache["etat"] == "termine" else None
