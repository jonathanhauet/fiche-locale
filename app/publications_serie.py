"""
Programmer une periode (demande de Jonathan, 03/12/2026) : un mois (ou plus, ou moins) de publications Instagram, Facebook et LinkedIn prepare, relu et
programme sur une seule page, comme le Studio Stories. LinkedIn (04/12) a toujours son propre texte ; son compte est le profil relie au client.
Google (07/12/2026) : posts de la fiche du client, avec leur propre texte et leur bouton ; programmes, ils sont des posts Google ordinaires (models.Post),
vus ici a travers LigneGoogle pour se comporter comme les lignes des autres files.

L'IA ecrit les textes et attribue les photos ; ce sont des brouillons, visibles de Jonathan seul. « Programmer » cree les publications dans les files
habituelles (PostMetaProgramme, PostInstagramProgramme, PostLinkedInProgramme) : le meme planificateur les publie et le client les voit sur sa page de
suivi. S'il demande une modification, la publication est mise en pause (etat EN_PAUSE, que le planificateur ignore) jusqu'a ce que Jonathan la reprogramme.
La page montre aussi les publications programmees depuis le composeur multi-reseaux, pour tout voir d'un coup.

Rotation (09/12/2026, voir serie_rotation) : Jonathan coche les types de publication a faire alterner (conseil, service en affiche, avis client, carrousel...) ;
chaque date recoit un type, l'IA ecrit chaque texte selon son type, l'avis est un vrai avis de la fiche (jamais deux fois le meme), le carrousel est dessine
a part (route /post/{id}/carrousel) et ses images partent ensemble sur Instagram et Facebook (les autres reseaux recoivent la premiere).

« Affiche de marque » (04/12/2026) : au lieu de la photo seule, l'image peut etre mise en page comme une publicite (voir affiche_visuel) ; la photo,
s'il y en a une, en occupe le haut.
"""

import hashlib
import io
import json
import logging
import re
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from PIL import Image, ImageOps
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import Session, relationship

from . import affiche_visuel, claude_generation, linkedin_oauth, linkedin_pages, meta_publish, models, ovh_upload, photos_posts, serie_rotation as rot, stories
from .database import Base, obtenir_session
from .texte_google import LONGUEUR_MAX as MAX_GOOGLE, contient_contact, nettoyer_texte_google

journal = logging.getLogger("publications_serie")

BROUILLON, PROGRAMMEE, EN_PAUSE, PUBLIEE, ECHEC = "BROUILLON", "PROGRAMMEE", "EN_PAUSE", "PUBLIEE", "ECHEC"
NOMS_ETATS = {BROUILLON: "À relire", PROGRAMMEE: "Programmée", EN_PAUSE: "En pause", PUBLIEE: "Publiée", ECHEC: "Échec"}
RESEAUX = ("google", "instagram", "facebook", "linkedin", "linkedin_page")
LINKEDIN = linkedin_pages.RESEAUX_LINKEDIN
META = ("instagram", "facebook")
NOMS = {"google": "Google", "instagram": "Instagram", "facebook": "Facebook", "linkedin": "LinkedIn", "linkedin_page": "Page LinkedIn"}
MODELES = {"google": models.Post, "instagram": models.PostInstagramProgramme, "facebook": models.PostMetaProgramme, "linkedin": models.PostLinkedInProgramme,
           "linkedin_page": models.PostLinkedInProgramme}
CHAMPS_ID = {"google": "google_id", "instagram": "instagram_id", "facebook": "facebook_id", "linkedin": "linkedin_id", "linkedin_page": "linkedin_page_id"}
AJOUTABLES = ("google", "linkedin", "linkedin_page")      # reseaux a texte propre : l'IA l'ecrit quand on les ajoute a une publication
BOUTONS_GOOGLE = {"CALL": "Appeler", "LEARN_MORE": "En savoir plus", "BOOK": "Réserver", "ORDER": "Commander", "SHOP": "Acheter",
                  "SIGN_UP": "S'inscrire", "": "Aucun bouton"}
MAX_LINKEDIN = 3000
A_RELIRE = "A_RELIRE"      # note sur la ligne LinkedIn ajoutee a une publication deja programmee : en pause, cachee au client tant qu'elle n'est pas validee

MAX_PAR_APPEL = 6                       # publications redigees en une demande : le navigateur enchaine les demandes (aucune ne depasse le delai du serveur)
MAX_TEXTE = 2200                        # legende Instagram
MAX_CONTEXTE = 14000
RATIO_MIN, RATIO_MAX = 4 / 5, 1.91      # formats acceptes par le fil Instagram
# « » : la photo telle quelle (recadree seulement si le fil la refuse), image IA en carre
FORMATS = {"": "Automatique", "1:1": "Carré (1:1)", "4:5": "Portrait (4:5)", "4:3": "Paysage (4:3)", "16:9": "Paysage large (16:9)"}
JOURS_PUBLIEES_AFFICHEES = 15
CHAMPS_AFFICHE = ("surtitre", "titre", "titre_accent", "texte", "pastilles", "bouton", "site")
DESSINER_AFFICHE = None                 # (client, affiche, photo en octets, format) -> JPEG : fourni par main, qui connait la charte du client


class ErreurSerie(RuntimeError):
    pass


class MotARisque(ErreurSerie):
    pass


class LinkedinPublicationSerie(Base):
    """Texte et ligne LinkedIn d'une publication (table a part : create_all n'ajoute pas de colonne)."""

    __tablename__ = "linkedin_publications_serie"

    id = Column(Integer, primary_key=True)
    publication_id = Column(Integer, nullable=False, unique=True, index=True)
    texte = Column(Text, default="")
    linkedin_id = Column(Integer, nullable=True)      # ligne de posts_linkedin_programmes
    compte_id = Column(Integer, nullable=True)        # profil LinkedIn sur lequel elle est programmee


class PageLinkedinPublicationSerie(Base):
    """La meme chose pour la page entreprise LinkedIn : un client peut publier sur son profil ET sur sa page, chacun son texte."""

    __tablename__ = "pages_linkedin_publications_serie"

    id = Column(Integer, primary_key=True)
    publication_id = Column(Integer, nullable=False, unique=True, index=True)
    texte = Column(Text, default="")
    linkedin_id = Column(Integer, nullable=True)      # ligne de posts_linkedin_programmes
    compte_id = Column(Integer, nullable=True)        # page sur laquelle elle est programmee


class GooglePublicationSerie(Base):
    """Texte, bouton et post Google d'une publication (table a part : create_all n'ajoute pas de colonne)."""

    __tablename__ = "google_publications_serie"

    id = Column(Integer, primary_key=True)
    publication_id = Column(Integer, nullable=False, unique=True, index=True)
    texte = Column(Text, default="")
    post_id = Column(Integer, nullable=True)          # ligne de posts
    bouton = Column(String, default="CALL")
    url = Column(String, default="")


class PublicationSerie(Base):
    __tablename__ = "publications_serie"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, nullable=False, index=True)
    sujet = Column(String, default="")
    texte = Column(Text, default="")                  # Instagram, et Facebook si texte_facebook est vide
    texte_facebook = Column(Text, default="")
    photo_url = Column(String, default="")            # photo d'origine choisie
    image_url = Column(String, default="")            # copie cadree et hebergee, envoyee aux reseaux (vide tant que brouillon)
    reseaux = Column(String, default="")              # « instagram,facebook »
    publier_le = Column(DateTime, nullable=False)     # heure de Paris, sans fuseau
    etat = Column(String, default=BROUILLON, index=True)
    demande = Column(Text, default="")                # modification demandee par le client
    facebook_id = Column(Integer, nullable=True)      # ligne de posts_meta_programmes
    instagram_id = Column(Integer, nullable=True)     # ligne de posts_instagram_programmes
    cree_le = Column(DateTime, default=datetime.utcnow)
    linkedin = relationship(LinkedinPublicationSerie, uselist=False, cascade="all, delete-orphan", single_parent=True,
                            primaryjoin="PublicationSerie.id == foreign(LinkedinPublicationSerie.publication_id)")

    page_linkedin = relationship(PageLinkedinPublicationSerie, uselist=False, cascade="all, delete-orphan", single_parent=True,
                                 primaryjoin="PublicationSerie.id == foreign(PageLinkedinPublicationSerie.publication_id)")

    def _page_a_remplir(self, valeur):
        if self.page_linkedin is None and valeur:
            self.page_linkedin = PageLinkedinPublicationSerie(texte="")
        return self.page_linkedin

    @property
    def texte_linkedin_page(self) -> str:
        return (self.page_linkedin.texte or "") if self.page_linkedin else ""

    @texte_linkedin_page.setter
    def texte_linkedin_page(self, valeur):
        if self._page_a_remplir(valeur) is not None:
            self.page_linkedin.texte = valeur or ""

    @property
    def linkedin_page_id(self):
        return self.page_linkedin.linkedin_id if self.page_linkedin else None

    @linkedin_page_id.setter
    def linkedin_page_id(self, valeur):
        if self._page_a_remplir(valeur) is not None:
            self.page_linkedin.linkedin_id = valeur

    google = relationship(GooglePublicationSerie, uselist=False, cascade="all, delete-orphan", single_parent=True,
                          primaryjoin="PublicationSerie.id == foreign(GooglePublicationSerie.publication_id)")

    def _google_a_remplir(self, valeur):
        if self.google is None and valeur is not None:
            self.google = GooglePublicationSerie(texte="", bouton="CALL", url="")
        return self.google

    @property
    def texte_google(self) -> str:
        return (self.google.texte or "") if self.google else ""

    @texte_google.setter
    def texte_google(self, valeur):
        if self._google_a_remplir(valeur or None) is not None:
            self.google.texte = valeur or ""

    @property
    def google_id(self):
        return self.google.post_id if self.google else None

    @google_id.setter
    def google_id(self, valeur):
        if self._google_a_remplir(valeur) is not None:
            self.google.post_id = valeur

    @property
    def bouton_google(self) -> str:
        return "CALL" if not self.google or self.google.bouton is None else self.google.bouton

    @bouton_google.setter
    def bouton_google(self, valeur):
        if self._google_a_remplir(valeur) is not None:
            self.google.bouton = valeur

    @property
    def url_google(self) -> str:
        return (self.google.url or "") if self.google else ""

    @url_google.setter
    def url_google(self, valeur):
        if self._google_a_remplir(valeur) is not None:
            self.google.url = valeur or ""

    def _linkedin_a_remplir(self, valeur):
        if self.linkedin is None and valeur:
            self.linkedin = LinkedinPublicationSerie(texte="")
        return self.linkedin

    @property
    def texte_linkedin(self) -> str:
        return (self.linkedin.texte or "") if self.linkedin else ""

    @texte_linkedin.setter
    def texte_linkedin(self, valeur):
        if self._linkedin_a_remplir(valeur) is not None:
            self.linkedin.texte = valeur or ""

    @property
    def linkedin_id(self):
        return self.linkedin.linkedin_id if self.linkedin else None

    @linkedin_id.setter
    def linkedin_id(self, valeur):
        if self._linkedin_a_remplir(valeur) is not None:
            self.linkedin.linkedin_id = valeur


class FormatPublicationSerie(Base):
    """Format choisi pour l'image d'une publication (table a part : create_all n'ajoute pas de colonne)."""

    __tablename__ = "formats_publications_serie"

    id = Column(Integer, primary_key=True)
    publication_id = Column(Integer, nullable=False, unique=True, index=True)
    format = Column(String, default="")


def format_de(db: Session, pub_id: int) -> str:
    ligne = db.query(FormatPublicationSerie).filter_by(publication_id=pub_id).first()
    return ligne.format if ligne and ligne.format in FORMATS else ""


def noter_format(db: Session, pub_id: int, valeur: str) -> None:
    ligne = db.query(FormatPublicationSerie).filter_by(publication_id=pub_id).first()
    if ligne is None:
        if not valeur:
            return
        ligne = FormatPublicationSerie(publication_id=pub_id)
        db.add(ligne)
    ligne.format = valeur
    db.flush()


class AffichePublicationSerie(Base):
    """Mise en page « affiche de marque » d'une publication : sa presence l'active."""

    __tablename__ = "affiches_publications_serie"

    id = Column(Integer, primary_key=True)
    publication_id = Column(Integer, nullable=False, unique=True, index=True)
    contenu = Column(Text, default="")                # JSON : surtitre, titre, titre_accent, texte, pastilles, bouton, site
    fond = Column(String, default="clair")


def affiche_de(db: Session, pub_id: int):
    """{"contenu": {...}, "fond": ...} ou None."""
    ligne = db.query(AffichePublicationSerie).filter_by(publication_id=pub_id).first()
    if ligne is None:
        return None
    try:
        contenu = json.loads(ligne.contenu or "{}")
    except ValueError:
        return None
    return {"contenu": {c: str(contenu.get(c) or "") for c in CHAMPS_AFFICHE}, "fond": ligne.fond if ligne.fond in affiche_visuel.FONDS else "clair"}


def noter_affiche(db: Session, pub_id: int, affiche) -> None:
    ligne = db.query(AffichePublicationSerie).filter_by(publication_id=pub_id).first()
    if not affiche:
        if ligne is not None:
            db.delete(ligne)
            db.flush()
        return
    if ligne is None:
        ligne = AffichePublicationSerie(publication_id=pub_id)
        db.add(ligne)
    ligne.contenu, ligne.fond = json.dumps(affiche["contenu"], ensure_ascii=False), affiche["fond"]
    db.flush()


class LigneGoogle:
    """
    Un post Google (models.Post) avec les memes champs que les lignes des files Facebook et Instagram. En pause : statut « EN_PAUSE »,
    que le planificateur ignore (il ne prend que « A_PUBLIER »). Retirer = statut « SUPPRIME », comme partout ailleurs pour un post Google.
    """

    STATUTS = {"EN_ATTENTE": "A_PUBLIER", "EN_PAUSE": "EN_PAUSE"}
    RETIRES = ("SUPPRIME", "IGNORE")

    def __init__(self, post):
        self.post = post

    id = property(lambda self: self.post.id)
    client_id = property(lambda self: self.post.client_id)
    video_url = couverture_url = None

    @property
    def etat(self) -> str:
        statut = self.post.statut or ""
        if statut == "A_PUBLIER":
            return "EN_ATTENTE"
        if statut in ("ECHEC_PUBLICATION", "PUBLIE_REJECTED"):
            return "ECHEC"
        return "PUBLIE" if statut.startswith("PUBLIE_") else "EN_PAUSE"          # EN_PAUSE, ou remis en brouillon ailleurs

    @etat.setter
    def etat(self, valeur):
        if self.post.statut == "PUBLIE_REJECTED":                # nouvel essai : Google creera un nouveau post
            self.post.id_post_google = ""
        self.post.statut = self.STATUTS[valeur]

    @property
    def publier_le(self) -> datetime:
        jour = self.post.date_prevue or (self.post.cree_le or datetime.utcnow()).date()
        try:
            heure = datetime.strptime(self.post.heure_prevue or "00:00", "%H:%M").time()
        except ValueError:
            heure = datetime.min.time()
        return datetime.combine(jour, heure)

    @publier_le.setter
    def publier_le(self, valeur):
        self.post.date_prevue, self.post.heure_prevue = valeur.date(), valeur.strftime("%H:%M")

    @property
    def texte(self) -> str:
        return self.post.texte or ""

    @texte.setter
    def texte(self, valeur):
        self.post.texte = valeur

    @property
    def image_url(self) -> str:
        return self.post.image_url or ""

    @image_url.setter
    def image_url(self, valeur):
        self.post.image_url = valeur

    @property
    def erreur(self):
        if self.post.statut == "PUBLIE_REJECTED":
            return "Rejeté par Google."
        return self.post.erreur_publication or ""

    @erreur.setter
    def erreur(self, valeur):
        self.post.erreur_publication = valeur or ""


def _retirer(db: Session, ligne) -> None:
    if isinstance(ligne, LigneGoogle):
        ligne.post.statut = "SUPPRIME"
    else:
        db.delete(ligne)


def _bouton_complet(pub) -> None:
    if "google" in liste_reseaux(pub) and pub.bouton_google not in ("", "CALL") and not pub.url_google:
        raise ErreurSerie("Indique l'adresse du bouton Google (ou choisis « Appeler »).")


def pret(client, reseau: str) -> bool:
    if reseau == "google":
        return bool(client.account_id and client.location_id)
    if reseau == "instagram":
        return bool(client.instagram_id_meta and client.token_instagram)
    if reseau in LINKEDIN:
        return bool(linkedin_pages.compte_id(client, reseau))
    return bool(client.page_id_meta and client.token_page_meta)


def liste_reseaux(pub) -> list:
    choisis = (pub.reseaux or "").split(",")
    return [r for r in RESEAUX if r in choisis]


def texte_pour(pub, reseau: str) -> str:
    if reseau == "google":
        return pub.texte_google
    if reseau in LINKEDIN:
        return getattr(pub, f"texte_{reseau}") or pub.texte or ""
    return (pub.texte_facebook if reseau == "facebook" and pub.texte_facebook else pub.texte) or ""


def _enumerer(noms: list) -> str:
    return " et ".join([", ".join(noms[:-1]), noms[-1]] if len(noms) > 1 else noms)


def mots_a_risque(pub, affiche: dict = None) -> list:
    reseaux = liste_reseaux(pub)
    textes = [pub.texte, pub.texte_facebook, pub.texte_linkedin if "linkedin" in reseaux else "", pub.texte_google if "google" in reseaux else "",
              pub.texte_linkedin_page if "linkedin_page" in reseaux else ""]
    textes += list(affiche["contenu"].values()) if affiche else []
    return sorted({m.group(0).lower() for t in textes for m in stories._MOTS_A_RISQUE.finditer(t or "")})


def _a_la_publication(pub, reseau: str, ligne) -> bool:
    if reseau in LINKEDIN:                                      # les posts LinkedIn appartiennent a un profil ou a une page, pas a un client
        suivi = pub.linkedin if reseau == "linkedin" else pub.page_linkedin
        return suivi is not None and ligne.compte_linkedin_id == suivi.compte_id
    return ligne.client_id == pub.client_id


def lignes_liees(db: Session, pub) -> dict:
    """{reseau: ligne de la file de publication} pour les reseaux ou la publication existe encore."""
    trouvees = {}
    for reseau in RESEAUX:
        identifiant = getattr(pub, CHAMPS_ID[reseau])
        ligne = db.get(MODELES[reseau], identifiant) if identifiant else None
        if reseau == "google" and ligne is not None:
            ligne = None if ligne.statut in LigneGoogle.RETIRES else LigneGoogle(ligne)
        if ligne is not None and _a_la_publication(pub, reseau, ligne):
            trouvees[reseau] = ligne
    return trouvees


def etat_affiche(pub, lignes: dict) -> str:
    if pub.etat == BROUILLON:
        return BROUILLON
    etats = {l.etat for l in lignes.values()}
    if "ECHEC" in etats:
        return ECHEC
    if "EN_PAUSE" in etats:
        return EN_PAUSE
    return PUBLIEE if etats == {"PUBLIE"} else PROGRAMMEE


def synchroniser(db: Session, pubs: list) -> list:
    """
    Les publications programmees peuvent aussi etre modifiees ou annulees ailleurs (fiche client, composeur) : la file de publication fait foi.
    Renvoie [(publication, lignes liees)] ; une publication annulee partout disparait.
    """
    resultat = []
    for pub in pubs:
        if pub.etat == BROUILLON:
            resultat.append((pub, {}))
            continue
        lignes = lignes_liees(db, pub)
        if not lignes:
            db.delete(pub)
            continue
        pub.reseaux = ",".join(r for r in RESEAUX if r in lignes)
        for reseau in RESEAUX:
            if reseau not in lignes:
                setattr(pub, CHAMPS_ID[reseau], None)
        meta, linkedin = lignes.get("instagram") or lignes.get("facebook"), lignes.get("linkedin") or lignes.get("linkedin_page")
        google = lignes.get("google")
        premiere = meta or linkedin or google
        pub.publier_le, pub.texte = premiere.publier_le, premiere.texte
        if google is not None:
            pub.texte_google = google.texte
        facebook = lignes.get("facebook")
        pub.texte_facebook = facebook.texte if facebook is not None and facebook.texte != pub.texte else ""
        for reseau in LINKEDIN:
            if reseau in lignes:
                setattr(pub, f"texte_{reseau}", lignes[reseau].texte)
        if meta is not None:
            images = meta_publish.urls_depuis_champ(meta.image_url) if meta.image_url else []
            pub.image_url = images[0] if images else ""
        elif google is not None:
            pub.image_url = google.image_url
        elif linkedin.image_donnees is None:                       # l'image LinkedIn est en octets : on garde notre copie hebergee tant qu'il y en a une
            pub.image_url = ""
        resultat.append((pub, lignes))
    db.commit()
    return resultat


# ------------------------------------------------------------------ image

def cadrer(octets: bytes, format_voulu: str = "") -> bytes:
    """JPEG au format choisi, sinon dans les limites du fil (entre 4:5 et 1,91:1). Une photo trop haute est coupee surtout par le bas, pour garder les tetes."""
    mini, maxi = RATIO_MIN, RATIO_MAX
    if format_voulu:
        mini = maxi = int(format_voulu.split(":")[0]) / int(format_voulu.split(":")[1])
    try:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(octets))).convert("RGB")
    except Exception:
        raise ErreurSerie("Photo illisible : choisis-en une autre.")
    largeur, hauteur = image.size
    if largeur / hauteur < mini:
        voulue = int(largeur / mini)
        haut = int((hauteur - voulue) * 0.3)
        image = image.crop((0, haut, largeur, haut + voulue))
    elif largeur / hauteur > maxi:
        voulue = int(hauteur * maxi)
        gauche = (largeur - voulue) // 2
        image = image.crop((gauche, 0, gauche + voulue, hauteur))
    image.thumbnail((2048, 2048))
    tampon = io.BytesIO()
    image.save(tampon, "JPEG", quality=90)
    return tampon.getvalue()


def rendu(db: Session, client, pub) -> bytes:
    """L'image telle qu'elle partira : l'affiche de marque si elle est activee, sinon la photo cadree ; b"" sans l'une ni l'autre."""
    affiche, format_voulu, photo = affiche_de(db, pub.id), format_de(db, pub.id), b""
    if pub.photo_url:
        photo = stories._telecharger(pub.photo_url)
        if not photo:
            raise ErreurSerie("La photo ne se charge plus : choisis-en une autre.")
    if affiche:
        try:
            return DESSINER_AFFICHE(client, affiche, photo, "1:1" if format_voulu == "1:1" else "4:5")
        except Exception as e:
            journal.warning("Affiche de la publication %s : %s", pub.id, e)
            raise ErreurSerie("L'affiche n'a pas pu être dessinée : vérifie la photo.")
    return cadrer(photo, format_voulu) if photo else b""


def heberger(db: Session, client, pub) -> tuple:
    """(adresse publique, octets) de l'image qui partira ; ("", b"") sans image. LinkedIn recoit les octets, Facebook et Instagram l'adresse."""
    octets = rendu(db, client, pub)
    return (ovh_upload.envoyer_octets(octets, f"serie-{pub.client_id}-{pub.id}-{secrets.token_hex(4)}.jpg") if octets else ""), octets


def _nouvelle_ligne(db: Session, client, pub, reseau: str, octets: bytes, etat: str = "EN_ATTENTE"):
    """Ajoute la publication a la file de ce reseau."""
    if reseau == "google":
        post = models.Post(client_id=client.id, titre=pub.sujet or "", texte=texte_pour(pub, reseau), image_url=pub.image_url or "", type_post="STANDARD",
                           type_appel_action=pub.bouton_google, url_appel_action="" if pub.bouton_google in ("", "CALL") else pub.url_google,
                           statut=LigneGoogle.STATUTS[etat], date_prevue=pub.publier_le.date(), heure_prevue=pub.publier_le.strftime("%H:%M"))
        db.add(post)
        db.flush()
        pub.google_id = post.id
        return LigneGoogle(post)
    commun = {"texte": texte_pour(pub, reseau), "publier_le": pub.publier_le, "etat": etat}
    if reseau in LINKEDIN:
        ligne = models.PostLinkedInProgramme(compte_linkedin_id=linkedin_pages.compte_id(client, reseau), image_donnees=octets or None, **commun)
    else:
        images = rot.urls_carrousel(db, pub.id) or ([pub.image_url] if pub.image_url else [])
        ligne = MODELES[reseau](client_id=client.id, image_url=meta_publish.champ_depuis_urls(images), **commun)
    db.add(ligne)
    db.flush()
    setattr(pub, CHAMPS_ID[reseau], ligne.id)
    if reseau in LINKEDIN:
        (pub.linkedin if reseau == "linkedin" else pub.page_linkedin).compte_id = linkedin_pages.compte_id(client, reseau)
    return ligne


# ------------------------------------------------------------------ actions

def _verifier_date(quand: datetime):
    if quand <= stories.maintenant_local():
        raise ErreurSerie("La date est passée : choisis-en une nouvelle.")


def programmer(db: Session, client, pub, forcer: bool = False) -> None:
    lignes = {} if pub.etat == BROUILLON else lignes_liees(db, pub)
    if pub.etat != BROUILLON and not lignes:
        raise ErreurSerie("Cette publication a été annulée ailleurs : recharge la page.")
    if lignes:                                                       # reprise apres une pause ou un echec
        a_reprendre = [l for l in lignes.values() if l.etat in ("EN_PAUSE", "ECHEC")]
        if not a_reprendre:
            raise ErreurSerie("Cette publication est déjà programmée ou publiée.")
        _verifier_date(pub.publier_le)
        for ligne in a_reprendre:
            ligne.etat, ligne.erreur, ligne.publier_le = "EN_ATTENTE", None, pub.publier_le
        pub.etat, pub.demande = PROGRAMMEE, ""
        db.commit()
        return
    reseaux = liste_reseaux(pub)
    if not reseaux:
        raise ErreurSerie("Coche au moins un réseau.")
    absents = [NOMS[r] for r in reseaux if not pret(client, r)]
    if absents:
        raise ErreurSerie(f"{_enumerer(absents)} : compte non connecté pour ce client. Connecte-le, ou décoche ce réseau.")
    if any(not texte_pour(pub, r).strip() for r in reseaux):
        raise ErreurSerie("Le texte est vide.")
    _bouton_complet(pub)
    affiche = affiche_de(db, pub.id)
    if "instagram" in reseaux and not pub.photo_url and not affiche:
        raise ErreurSerie("Instagram a besoin d'une image : choisis-en une.")
    _verifier_date(pub.publier_le)
    mots = mots_a_risque(pub, affiche)
    if mots and not forcer:
        raise MotARisque(f"Mot à vérifier : « {' », « '.join(mots)} ».")
    pub.image_url, octets = heberger(db, client, pub)
    for reseau in reseaux:
        _nouvelle_ligne(db, client, pub, reseau, octets)
    pub.etat, pub.demande = PROGRAMMEE, ""
    rot.enregistrer_avis(db, client.id, pub.id)
    db.commit()


def mettre_en_pause(db: Session, pub) -> None:
    en_attente = [l for l in lignes_liees(db, pub).values() if l.etat == "EN_ATTENTE"]
    if not en_attente:
        raise ErreurSerie("Cette publication n'est pas programmée.")
    for ligne in en_attente:
        ligne.etat = "EN_PAUSE"
    pub.etat = EN_PAUSE
    db.commit()


def demander_modification(db: Session, client, reseau: str, post_id: int, message: str):
    """Demande du client sur sa page de suivi : la publication (les deux reseaux) est mise en pause. None si elle ne vient pas de cette page."""
    if reseau not in RESEAUX:
        return None
    if reseau == "linkedin":                                  # la page du client montre le profil et la page sous « LinkedIn »
        ce_post = (PublicationSerie.linkedin.has(LinkedinPublicationSerie.linkedin_id == post_id)
                   | PublicationSerie.page_linkedin.has(PageLinkedinPublicationSerie.linkedin_id == post_id))
    elif reseau == "google":
        ce_post = PublicationSerie.google.has(GooglePublicationSerie.post_id == post_id)
    else:
        ce_post = getattr(PublicationSerie, CHAMPS_ID[reseau]) == post_id
    pub = db.query(PublicationSerie).filter(PublicationSerie.client_id == client.id, ce_post, PublicationSerie.etat != BROUILLON).first()
    if pub is None:
        return None
    if reseau == "linkedin" and pub.linkedin_page_id == post_id:
        reseau = "linkedin_page"
    lignes = lignes_liees(db, pub)
    if reseau not in lignes or lignes[reseau].etat not in ("EN_ATTENTE", "EN_PAUSE"):
        return None
    for ligne in lignes.values():
        if ligne.etat == "EN_ATTENTE":
            ligne.etat = "EN_PAUSE"
    pub.etat, pub.demande = EN_PAUSE, message
    db.commit()
    return pub


def identifiants_suivis(db: Session, client_id: int) -> set:
    """{(reseau, identifiant)} des publications dont une demande du client declenche la pause."""
    suivis = {(reseau, getattr(pub, CHAMPS_ID[reseau])) for pub in db.query(PublicationSerie).filter(PublicationSerie.client_id == client_id, PublicationSerie.etat != BROUILLON)
              for reseau in RESEAUX if getattr(pub, CHAMPS_ID[reseau])}
    return suivis | {("linkedin", ident) for reseau, ident in suivis if reseau == "linkedin_page"}      # meme file de publication


def modifier(db: Session, client, pub, champs: dict) -> None:
    """
    champs : texte, texte_facebook, texte_linkedin, texte_linkedin_page, texte_google, bouton_google, url_google, publier_le (datetime), reseaux (liste), photo_url, format,
    affiche (ou None) ; seuls ceux presents changent. pause_ajouts : un reseau ajoute a une publication programmee l'est en pause (texte a relire avant qu'il parte).
    """
    lignes = {} if pub.etat == BROUILLON else lignes_liees(db, pub)
    if any(l.etat == "PUBLIE" for l in lignes.values()):
        raise ErreurSerie("Cette publication est déjà partie : elle ne se modifie plus ici.")
    reseaux = champs.get("reseaux", liste_reseaux(pub))
    ancienne_photo, ancienne_date, ancienne_image = pub.photo_url, pub.publier_le, pub.image_url
    ancien_format, ancienne_affiche = format_de(db, pub.id), affiche_de(db, pub.id)
    if "format" in champs:
        noter_format(db, pub.id, champs["format"])
    if "affiche" in champs:
        noter_affiche(db, pub.id, champs["affiche"])
    for cle in ("texte", "texte_facebook", "texte_linkedin", "texte_linkedin_page", "texte_google", "bouton_google", "url_google", "publier_le", "photo_url"):
        if cle in champs:
            setattr(pub, cle, champs[cle])
    pub.reseaux = ",".join(r for r in RESEAUX if r in reseaux)
    if champs.get("texte_linkedin") and not set(reseaux) & set(META):     # publication LinkedIn seule : son texte est celui de la publication
        pub.texte = champs["texte_linkedin"]
    if champs.get("texte_linkedin_page") and set(reseaux) == {"linkedin_page"}:
        pub.texte = champs["texte_linkedin_page"]
    if champs.get("texte_google") and set(reseaux) == {"google"}:        # idem pour une publication Google seule
        pub.texte = champs["texte_google"]
    anciennes_diapos = []
    if rot.urls_carrousel(db, pub.id) and (("photo_url" in champs and champs["photo_url"] != ancienne_photo) or affiche_de(db, pub.id) != ancienne_affiche):
        anciennes_diapos = rot.retirer_carrousel(db, pub.id)           # une autre image choisie : ce n'est plus un carrousel
    carrousel_garde = bool(rot.urls_carrousel(db, pub.id))
    if not lignes:
        db.commit()
        for adresse in anciennes_diapos:
            stories._supprimer_en_ligne(adresse)
        return
    if not reseaux:
        raise ErreurSerie("Garde au moins un réseau, ou supprime la publication.")
    if any(not texte_pour(pub, r).strip() for r in reseaux):
        raise ErreurSerie("Le texte est vide.")
    _bouton_complet(pub)
    if pub.publier_le != ancienne_date and pub.etat == PROGRAMMEE:
        _verifier_date(pub.publier_le)
    ajoutes = [r for r in reseaux if r not in lignes]
    absents = [NOMS[r] for r in ajoutes if not pret(client, r)]
    if absents:
        raise ErreurSerie(f"{_enumerer(absents)} : compte non connecté pour ce client.")
    affiche = affiche_de(db, pub.id)
    nouvelle_image = bool(("photo_url" in champs and champs["photo_url"] != ancienne_photo) or affiche != ancienne_affiche
                          or ((pub.photo_url or affiche) and not carrousel_garde and format_de(db, pub.id) != ancien_format))
    octets = b""
    if nouvelle_image:
        pub.image_url, octets = heberger(db, client, pub)
    elif set(ajoutes) & set(LINKEDIN) and pub.image_url:
        octets = stories._telecharger(pub.image_url)
        if not octets:
            raise ErreurSerie("L'image ne se charge plus : choisis-en une autre.")
    if "instagram" in reseaux and not pub.image_url:
        raise ErreurSerie("Instagram a besoin d'une image : choisis-en une.")
    etat_lignes = "EN_PAUSE" if any(l.etat == "EN_PAUSE" for l in lignes.values()) else "EN_ATTENTE"
    for reseau, ligne in list(lignes.items()):
        if reseau not in reseaux:
            _retirer(db, ligne)
            setattr(pub, CHAMPS_ID[reseau], None)
            continue
        ligne.texte, ligne.publier_le = texte_pour(pub, reseau), pub.publier_le
        if reseau == "google":
            ligne.post.type_appel_action = pub.bouton_google
            ligne.post.url_appel_action = "" if pub.bouton_google in ("", "CALL") else pub.url_google
            if nouvelle_image:
                ligne.image_url = pub.image_url
        elif nouvelle_image and reseau in LINKEDIN:
            ligne.image_donnees, ligne.document_donnees = octets or None, None
        elif nouvelle_image:
            ligne.image_url = meta_publish.champ_depuis_urls([pub.image_url] if pub.image_url else [])
    for reseau in ajoutes:
        ligne = _nouvelle_ligne(db, client, pub, reseau, octets, "EN_PAUSE" if champs.get("pause_ajouts") else etat_lignes)
        if champs.get("pause_ajouts"):
            ligne.erreur = A_RELIRE
    db.commit()
    if nouvelle_image and ancienne_image:
        stories._supprimer_en_ligne(ancienne_image)
    for adresse in anciennes_diapos:
        stories._supprimer_en_ligne(adresse)


def supprimer(db: Session, pub) -> None:
    """Retire la publication ; ce qui est deja parti reste sur les reseaux et dans l'historique."""
    lignes = lignes_liees(db, pub) if pub.etat != BROUILLON else {}
    partie = any(l.etat == "PUBLIE" for l in lignes.values())
    for ligne in lignes.values():
        if ligne.etat != "PUBLIE":
            _retirer(db, ligne)
    image = pub.image_url
    if partie:                                                       # deja parti : l'avis reste dans l'historique, les images restent en ligne
        db.query(rot.RubriquePublicationSerie).filter_by(publication_id=pub.id).delete()
        diapos = []
    else:
        diapos = rot.oublier(db, pub.client_id, pub.id)
    db.query(FormatPublicationSerie).filter_by(publication_id=pub.id).delete()
    db.query(AffichePublicationSerie).filter_by(publication_id=pub.id).delete()
    db.delete(pub)
    db.commit()
    if image and not partie:
        stories._supprimer_en_ligne(image)
    for adresse in diapos:
        stories._supprimer_en_ligne(adresse)


# ------------------------------------------------------------------ redaction

SCHEMA = {"type": "object", "properties": {"publications": {"type": "array", "items": {"type": "object", "properties": {
    "numero": {"type": "integer"}, "sujet": {"type": "string"}, "instagram": {"type": "string"}, "facebook": {"type": "string"}, "linkedin": {"type": "string"},
    "linkedin_page": {"type": "string"}, "google": {"type": "string"}}, "required": ["numero", "sujet", "instagram", "facebook", "linkedin", "linkedin_page", "google"], "additionalProperties": False}}}, "required": ["publications"],
    "additionalProperties": False}


def _propre(texte, maximum: int = MAX_TEXTE) -> str:
    return claude_generation._nettoyer_texte_genere(str(texte or "")).strip()[:maximum]


def rediger(nom: str, contexte: str, dates: list, consignes: str, deja_traites: list, hashtags: str, adapter: bool,
            reseaux: list = META, voix: dict = None, angles: list = None) -> list:
    """
    [{"sujet", "texte", "texte_facebook", "texte_linkedin", "texte_google", "date"}] dans l'ordre des dates. voix : « qui parle sur chaque reseau » (charte).
    angles : un type de publication (consigne) par date, pour la rotation ; "" = au choix de l'IA.
    """
    meta, linkedin, google = [r for r in META if r in reseaux], "linkedin" in reseaux, "google" in reseaux
    page_li = "linkedin_page" in reseaux
    bloc_voix = claude_generation.formater_bloc_voix_reseaux(voix, list(reseaux), nom)
    liste = "\n".join(f"{k}. {stories.date_lisible(d)} {d.year}" + (f" — TYPE DE PUBLICATION : {angles[k - 1]}" if angles and angles[k - 1] else "")
                      for k, d in enumerate(dates, 1))
    prompt = (
        f"Tu es community manager. Tu rédiges les publications {_enumerer([NOMS[r] for r in reseaux])} de l'entreprise « {nom} », chacune accompagnée d'une photo.\n\n"
        f"INFORMATIONS SUR L'ENTREPRISE (seule source autorisée) :\n{(contexte or '(aucune information)')[:MAX_CONTEXTE]}\n\n"
        + (f"CONSIGNES POUR CETTE PÉRIODE (prioritaires, les faits qu'elles donnent sont vrais) :\n{consignes}\n\n" if consignes else "")
        + f"SUJETS DÉJÀ TRAITÉS (ne pas répéter) : {'; '.join(deja_traites[:60]) or '(aucun)'}\n\n"
        + ("Quand un TYPE DE PUBLICATION est indiqué pour une date, le sujet, le ton et la forme de son texte le respectent.\n\n" if angles else "")
        + f"PUBLICATIONS À ÉCRIRE :\n{liste}\n\n"
        "Pour chaque publication, renvoie son numéro et :\n"
        "- sujet : 3 à 8 mots qui résument ce dont elle parle ;\n"
        + ("- instagram : la légende, 300 à 700 caractères, première ligne qui donne envie de lire, paragraphes courts séparés par une ligne vide, "
           "0 à 3 emojis, puis une dernière ligne de 5 à 10 hashtags précis ;\n" if meta else "- instagram : chaîne vide ;\n")
        + ("- facebook : le même message pour la Page Facebook, un peu plus conversationnel, SANS hashtag ;\n" if adapter else "- facebook : chaîne vide ;\n")
        + (f"- linkedin : le texte pour LinkedIn, écrit pour ce réseau (jamais une copie de la légende Instagram), même sujet : "
           f"600 à 1 300 caractères, la première ligne donne envie de lire la suite. {claude_generation.TONS_RESEAUX['linkedin']}\n\n" if linkedin
           else "- linkedin : chaîne vide.\n\n")
        + (f"- linkedin_page : le texte pour la PAGE ENTREPRISE LinkedIn (jamais une copie de la légende Instagram ni du texte « linkedin »), même sujet : "
           f"600 à 1 300 caractères. {claude_generation.TONS_RESEAUX['linkedin_page']}\n\n" if page_li else "- linkedin_page : chaîne vide.\n\n")
        + (f"- google : le post de la fiche Google, écrit pour ce réseau (jamais une copie de la légende Instagram), même sujet : 600 à 1 000 caractères, "
           "la première phrase nomme le service et la ville quand ils figurent dans les informations. "
           f"{claude_generation.TONS_RESEAUX['google']}\n\n" if google else "- google : chaîne vide.\n\n")
        + (f"{bloc_voix}\n" if bloc_voix else "")
        + (f"HASHTAGS DE LA MARQUE à toujours inclure sur {_enumerer([n for n, voulu in (('Instagram', meta), ('LinkedIn', linkedin), ('Page LinkedIn', page_li)) if voulu])} : {hashtags}\n\n"
           if hashtags and (meta or linkedin or page_li) else "")
        + "RÈGLES :\n"
        "- N'invente rien : aucun prix, date, horaire, chiffre, offre, lieu, service ou témoignage absent des informations et des consignes.\n"
        "- Un sujet différent à chaque publication. Rien de hors saison par rapport à sa date.\n"
        "- Même à la première personne : aucune anecdote, rencontre ou expérience vécue qui ne figure pas dans les informations.\n"
        "- Ne décris pas la photo (tu ne la vois pas) et ne cite aucun avis entre guillemets, sauf l'avis fourni dans le type d'une publication (mot pour mot).\n"
        "- Français simple et naturel. Pas de « Découvrez », « Boostez », « Plongez », ni tiret cadratin.\n"
        "- Jamais « certifié », « agréé », « officiel », « label », « garanti », de superlatif ni de promesse absolue.\n\n"
        + claude_generation.consigne_annees(min(dates).date())
    )
    jetons = (1200 + (1200 if linkedin else 0) + (1200 if page_li else 0) + (900 if google else 0)) * len(dates) + 600
    reponse = claude_generation._json_claude(prompt, SCHEMA, max_tokens=jetons)
    interdits = sorted({m.group(0).lower() for p in reponse.get("publications", []) for champ in RESEAUX
                        for m in stories._MOTS_A_RISQUE.finditer(str(p.get(champ) or ""))})
    if interdits:
        reponse = claude_generation._json_claude(
            f"{prompt}\n\nATTENTION : une première version utilisait des mots interdits ({', '.join(interdits)}). N'en utilise aucun, ni leurs variantes.",
            SCHEMA, max_tokens=jetons)
    par_numero = {p.get("numero"): p for p in reponse.get("publications", []) if isinstance(p, dict)}
    resultat = []
    for k, quand in enumerate(dates, 1):
        p = par_numero.get(k) or {}
        pour_linkedin = _propre(p.get("linkedin"), MAX_LINKEDIN) if linkedin else ""
        pour_google = nettoyer_texte_google(_propre(p.get("google"), MAX_GOOGLE)) if google else ""
        pour_page = _propre(p.get("linkedin_page"), MAX_LINKEDIN) if page_li else ""
        texte = _propre(p.get("instagram")) if meta else pour_linkedin or pour_page or pour_google
        if texte and (pour_google or not google):
            resultat.append({"sujet": _propre(p.get("sujet"))[:120], "texte": texte, "texte_facebook": _propre(p.get("facebook")) if adapter else "",
                             "texte_linkedin": pour_linkedin, "texte_linkedin_page": pour_page, "texte_google": pour_google, "date": quand})
    return resultat


def dernier_ton(db: Session, client_id: int, avant: datetime) -> str:
    """Fond du dernier visuel dessine (affiche, avis, carrousel) de la serie avant cette date : la rotation reprend l'alternance apres lui."""
    for pub in db.query(PublicationSerie).filter(PublicationSerie.client_id == client_id, PublicationSerie.publier_le <= avant).order_by(PublicationSerie.publier_le.desc()).limit(30):
        affiche = affiche_de(db, pub.id)
        ton = (affiche or {}).get("fond") or rot.ton_de(db, pub.id)
        if ton in rot.TONS:
            return ton
    return ""


def photos_pour(db: Session, client, publications: list) -> list:
    """Une vraie photo par publication, sans reprendre celles des publications recentes tant qu'il en reste."""
    photos = [p for p in stories.photos_disponibles(db, client) if p["source"] != "Post publié"]
    deja = set(photos_posts.photos_recemment_utilisees(db, client.id))
    deja |= {photos_posts.cle_photo(p.photo_url) for p in db.query(PublicationSerie).filter_by(client_id=client.id).order_by(PublicationSerie.id.desc()).limit(40) if p.photo_url}
    return stories.attribuer(photos, [{"titre": p["sujet"], "texte": p["texte"][:200]} for p in publications], deja)


def lignes_en_file(db: Session, client, reseau: str):
    """Requete sur la file de publication de ce reseau pour ce client (LinkedIn : le profil relie au client)."""
    modele = MODELES[reseau]
    if reseau in LINKEDIN:
        return db.query(modele).filter(modele.compte_linkedin_id == (linkedin_pages.compte_id(client, reseau) or -1))
    if reseau == "google":
        return db.query(modele).filter(modele.client_id == client.id, modele.statut.notin_(LigneGoogle.RETIRES))
    return db.query(modele).filter(modele.client_id == client.id)


def _en_attente_ailleurs(db: Session, client, reseau: str) -> list:
    """Lignes de ce reseau pas encore parties (programmees, en pause, en echec)."""
    requete = lignes_en_file(db, client, reseau)
    if reseau != "google":
        return requete.filter(MODELES[reseau].etat.in_(("EN_ATTENTE", "EN_PAUSE", "ECHEC"))).all()
    recent = (stories.maintenant_local() - timedelta(days=JOURS_PUBLIEES_AFFICHEES)).date()     # les vieux echecs Google restent sur la fiche
    posts = requete.filter(models.Post.date_prevue.isnot(None),
                           (models.Post.statut.in_(("A_PUBLIER", "EN_PAUSE")))
                           | (models.Post.statut.in_(("ECHEC_PUBLICATION", "PUBLIE_REJECTED")) & (models.Post.date_prevue >= recent))).all()
    return [LigneGoogle(p) for p in posts]


def autres_programmees(db: Session, client, suivis: set) -> list:
    """Publications Google / Facebook / Instagram / LinkedIn en attente venant d'ailleurs (composeur, fiche client), regroupees quand c'est le meme contenu au meme moment."""
    groupes = {}
    # un profil LinkedIn peut servir a plusieurs clients : les publications preparees pour un autre ne s'affichent pas ici
    for reseau, table in (("linkedin", LinkedinPublicationSerie), ("linkedin_page", PageLinkedinPublicationSerie)):
        suivis = suivis | {(reseau, l.linkedin_id) for l in db.query(table).filter(table.compte_id == linkedin_pages.compte_id(client, reseau),
                                                                                  table.linkedin_id.isnot(None))}
    for reseau in RESEAUX:
        for ligne in _en_attente_ailleurs(db, client, reseau):
            if (reseau, ligne.id) in suivis:
                continue
            quand = ligne.publier_le.replace(second=0, microsecond=0)
            if reseau in LINKEDIN:                          # pas d'adresse d'image : rejoint le groupe du meme moment (meme envoi du composeur)
                images, video, couverture = [], bool(ligne.video_donnees), ""
                cle = next((c for c, g in groupes.items() if c[0] == quand and reseau not in g["ids"]), (quand, f"linkedin-{ligne.id}"))
            else:
                images = ([ligne.image_url] if reseau == "google" else meta_publish.urls_depuis_champ(ligne.image_url)) if ligne.image_url else []
                video, couverture = bool(ligne.video_url), ligne.couverture_url or ""
                cle = (quand, ligne.video_url or "|".join(images) or ligne.texte)
            groupe = groupes.setdefault(cle, {"publier_le": ligne.publier_le, "texte": ligne.texte or "", "image": images[0] if images else couverture,
                                              "video": video, "nb_images": len(images), "ids": {}, "etat": ligne.etat,
                                              "image_jointe": reseau in LINKEDIN and bool(ligne.image_donnees)})
            groupe["ids"][reseau] = ligne.id
    return sorted(groupes.values(), key=lambda g: g["publier_le"])


# ------------------------------------------------------------------ routes

def creer_routeur(templates, utilisateur_connecte, rediriger_si_non_connecte, contexte_ia, resoudre_clients, nom_affiche, generer_image_ia,
                  dessiner_affiche, rediger_affiche, outils_rotation=None) -> APIRouter:
    """outils_rotation : lister_avis(db, client), dessiner_avis(client, avis, fond) -> JPEG, rediger_carrousel(client, texte, date) -> slides, dessiner_carrousel(client, slides, fond) -> [JPEG]."""
    global DESSINER_AFFICHE
    DESSINER_AFFICHE = dessiner_affiche
    routeur = APIRouter(prefix="/studio-posts")

    def refus(message: str, code: int = 400, **plus):
        return JSONResponse({"erreur": message, **plus}, status_code=code)

    def client_ou_erreur(request, db, client_id):
        if not utilisateur_connecte(request):
            return None, refus("Session expirée : recharge la page.", 401)
        client = db.get(models.Client, client_id)
        return (client, None) if client else (None, refus("Client introuvable.", 404))

    def pub_ou_erreur(request, db, pub_id):
        if not utilisateur_connecte(request):
            return None, None, refus("Session expirée : recharge la page.", 401)
        pub = db.get(PublicationSerie, pub_id)
        client = db.get(models.Client, pub.client_id) if pub else None
        if not pub or not client:
            return None, None, refus("Publication introuvable.", 404)
        if pub.etat != BROUILLON and not synchroniser(db, [pub]):          # date ou texte changes ailleurs : on part de ce qui est programme
            return None, None, refus("Cette publication a été annulée ailleurs : recharge la page.", 404)
        return pub, client, None

    def lancer(db, action):
        """Execute une action et traduit ses refus ; rien n'est garde en cas d'echec."""
        try:
            action()
        except MotARisque as e:
            db.rollback()
            return refus(str(e), mot=True)
        except Exception as e:
            db.rollback()
            if not isinstance(e, ErreurSerie):
                journal.warning("Publications en serie : %s", e)
            return refus(str(e))
        return {"ok": True}

    @routeur.get("", response_class=HTMLResponse)
    def liste(request: Request, etiquette_id: int = None, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        espace, clients = resoudre_clients(db, etiquette_id)
        espaces = db.query(models.Etiquette).filter(models.Etiquette.isolee == True).order_by(models.Etiquette.nom).all()  # noqa: E712
        compte, dernieres, par_profil = {}, {}, {}
        for c in db.query(models.Client):
            for compte_lie in linkedin_pages.comptes_du_client(c):
                par_profil.setdefault(compte_lie, []).append(c.id)
        for reseau in RESEAUX:
            if reseau == "linkedin_page":
                continue                                     # meme file que « linkedin » : deja comptee
            if reseau == "google":
                en_attente = [LigneGoogle(p) for p in db.query(models.Post).filter(models.Post.statut == "A_PUBLIER",
                                                                                  models.Post.date_prevue >= stories.maintenant_local().date())]
            else:
                en_attente = db.query(MODELES[reseau]).filter(MODELES[reseau].etat == "EN_ATTENTE")
            for ligne in en_attente:
                if reseau == "linkedin":                     # un profil partage entre plusieurs clients : on ne sait pas lequel compter
                    ids = par_profil.get(ligne.compte_linkedin_id, [])
                    ids = ids if len(ids) == 1 else []
                else:
                    ids = [ligne.client_id]
                for i in ids:
                    compte[i] = compte.get(i, 0) + 1
                    dernieres[i] = max(ligne.publier_le, dernieres.get(i, ligne.publier_le))
        etats = {}
        for pub in db.query(PublicationSerie).filter(PublicationSerie.etat.in_((BROUILLON, EN_PAUSE))):
            etats.setdefault(pub.client_id, []).append(pub.etat)
        lignes = [{
            "client": c, "reseaux": _enumerer([NOMS[r] for r in RESEAUX if pret(c, r)]), "programmees": compte.get(c.id, 0),
            "jusquau": stories.date_lisible(dernieres[c.id]) if c.id in dernieres else "",
            "brouillons": etats.get(c.id, []).count(BROUILLON), "pauses": etats.get(c.id, []).count(EN_PAUSE),
        } for c in clients]
        lignes.sort(key=lambda l: (not l["pauses"], not (l["programmees"] or l["brouillons"]), not l["reseaux"], l["client"].nom.lower()))
        return templates.TemplateResponse(request, "studio_posts.html", {"espace": espace, "espaces": espaces, "lignes": lignes})

    @routeur.get("/{client_id:int}", response_class=HTMLResponse)
    def page(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        client = db.get(models.Client, client_id)
        if not client:
            return HTMLResponse("Client introuvable.", status_code=404)
        limite = stories.maintenant_local() - timedelta(days=JOURS_PUBLIEES_AFFICHEES)
        toutes = db.query(PublicationSerie).filter_by(client_id=client_id).order_by(PublicationSerie.publier_le, PublicationSerie.id).all()
        cartes = []
        for pub, lignes in synchroniser(db, toutes):
            etat = etat_affiche(pub, lignes)
            if etat == PUBLIEE and pub.publier_le < limite:
                continue
            affiche = affiche_de(db, pub.id)
            sa_rubrique = rot.rubrique_de(db, pub.id)
            en_pause = [l for l in lignes.values() if l.etat in ("EN_PAUSE", "ECHEC")]
            peut = {r: etat != PUBLIEE and r not in liste_reseaux(pub) and pub.publier_le > stories.maintenant_local() for r in AJOUTABLES}
            cartes.append({
                "a_valider": bool(en_pause) and all(l.etat == "EN_PAUSE" and l.erreur == A_RELIRE for l in en_pause),
                "a_valider_noms": _enumerer([NOMS[r] for r, l in lignes.items() if l.etat == "EN_PAUSE" and l.erreur == A_RELIRE] or ["LinkedIn"]),
                "peut_linkedin": peut["linkedin"], "peut_linkedin_page": peut["linkedin_page"], "peut_google": peut["google"],
                "contact_google": "google" in liste_reseaux(pub) and contient_contact(pub.texte_google),
                "autre": False, "pub": pub, "etat": etat, "publier_le": pub.publier_le, "reseaux": liste_reseaux(pub), "mots": mots_a_risque(pub, affiche),
                "affiche": affiche, "rubrique": sa_rubrique["rubrique"] if sa_rubrique else "", "rubrique_titre": rot.titre(sa_rubrique["rubrique"]) if sa_rubrique else "",
                "nb_diapos": len(rot.urls_carrousel(db, pub.id)),
                "rubrique_fond": rot.NOMS_TONS.get((affiche or {}).get("fond") or rot.ton_de(db, pub.id), "") if sa_rubrique else "",
                "rubrique_ton": ((affiche or {}).get("fond") or rot.ton_de(db, pub.id)) if sa_rubrique else "",
                "rubrique_a_ton": bool(sa_rubrique and rot.a_un_ton(sa_rubrique["rubrique"])),
                "erreur": " ".join(f"{NOMS[r]} : {l.erreur}" for r, l in lignes.items() if l.etat == "ECHEC" and l.erreur),
                "format": format_de(db, pub.id),
                "version": hashlib.md5(f"{pub.image_url or pub.photo_url or ''}{format_de(db, pub.id)}{affiche}".encode()).hexdigest()[:10],
            })
        autres = [{"autre": True, **g} for g in autres_programmees(db, client, identifiants_suivis(db, client_id))]
        cartes = sorted(cartes + autres, key=lambda c: c["publier_le"])
        # les posts Google programmes ailleurs ne decalent pas la nouvelle periode des autres reseaux : on les signale a part
        a_venir = [c["publier_le"] for c in cartes if c["publier_le"] > stories.maintenant_local() and not (c["autre"] and set(c["ids"]) == {"google"})]
        google_prevus = [l.publier_le for l in _en_attente_ailleurs(db, client, "google") if l.etat == "EN_ATTENTE" and l.publier_le > stories.maintenant_local()]
        # un compte LinkedIn par case (profil, page) ; alerte seulement quand ca compte : connexion qui finit sous 15 jours, ou publication prevue apres
        linkedin_relies, alertes_linkedin = {}, []
        for reseau in LINKEDIN:
            identifiant = linkedin_pages.compte_id(client, reseau)
            compte = db.get(models.CompteLinkedIn, identifiant) if identifiant else None
            if not compte:
                continue
            expire = linkedin_oauth.echeance(compte)
            linkedin_relies[reseau] = {"nom": compte.libelle, "expire": expire.strftime("%d/%m/%Y") if expire else ""}
            prevues = [c["publier_le"] for c in cartes if reseau in (c["ids"] if c["autre"] else c["reseaux"]) and c.get("etat") != PUBLIEE]
            if expire and (expire <= stories.maintenant_local() + timedelta(days=15) or any(d > expire for d in prevues)):
                alertes_linkedin.append({**linkedin_relies[reseau], "expiree": expire <= stories.maintenant_local()})
        depart = max([stories.maintenant_local().date()] + [d.date() for d in a_venir]) + timedelta(days=1)
        return templates.TemplateResponse(request, "studio_posts_client.html", {
            "client": client, "nom": nom_affiche(client), "cartes": cartes, "connectes": {r: pret(client, r) for r in RESEAUX},
            "depart": depart.isoformat(), "jusquau": stories.date_lisible(max(a_venir)) if a_venir else "",
            "a_programmer": sum(1 for c in cartes if not c["autre"] and c["etat"] == BROUILLON),
            "sans_linkedin": sum(1 for c in cartes if not c["autre"] and c["peut_linkedin"]),
            "sans_google": sum(1 for c in cartes if not c["autre"] and c["peut_google"]),
            "google_sur_programmees": any(not c["autre"] and c["peut_google"] and c["etat"] != BROUILLON for c in cartes),
            "google_nb": len(google_prevus), "google_jusquau": stories.date_lisible(max(google_prevus)) if google_prevus else "",
            "google_couvert": bool(google_prevus) and max(google_prevus).date() >= depart,
            "boutons_google": BOUTONS_GOOGLE, "max_google": MAX_GOOGLE,
            "sans_linkedin_page": sum(1 for c in cartes if not c["autre"] and c["peut_linkedin_page"]),
            "linkedin_sur_programmees": any(not c["autre"] and c["peut_linkedin"] and c["etat"] != BROUILLON for c in cartes),
            "linkedin_page_sur_programmees": any(not c["autre"] and c["peut_linkedin_page"] and c["etat"] != BROUILLON for c in cartes),
            "linkedin_relies": linkedin_relies, "alertes_linkedin": alertes_linkedin, "max_linkedin": MAX_LINKEDIN,
            "nb_serie": sum(1 for c in cartes if not c["autre"] and c["etat"] != PUBLIEE),
            "rubriques": rot.RUBRIQUES, "rotation_possible": outils_rotation is not None,
            "noms": NOMS, "formats": FORMATS, "etats": NOMS_ETATS, "fonds": affiche_visuel.FONDS, "date_lisible": stories.date_lisible, "max_par_appel": MAX_PAR_APPEL, "max_texte": MAX_TEXTE,
        })

    @routeur.post("/{client_id:int}/preparer")
    def preparer(client_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        try:
            brutes = [datetime.strptime(str(d)[:16], "%Y-%m-%dT%H:%M") for d in corps.get("dates") or []]
        except ValueError:
            return refus("Dates invalides.")
        demandees = corps.get("rubriques")
        if demandees is not None and (outils_rotation is None or not isinstance(demandees, list) or len(demandees) != len(brutes) or any(r not in rot.PAR_CLE for r in demandees)):
            return refus("Rotation invalide : recharge la page.")
        ordre = sorted(range(len(brutes)), key=lambda i: brutes[i])
        dates = [brutes[i] for i in ordre]
        rubriques = [demandees[i] for i in ordre] if demandees is not None else None
        reseaux = [r for r in RESEAUX if r in (corps.get("reseaux") or [])]
        images = str(corps.get("images") or "photos")
        if not dates or len(dates) > MAX_PAR_APPEL or images not in ("photos", "ia", "aucune"):
            return refus("Réglages invalides.")
        if not reseaux:
            return refus("Coche au moins un réseau.")
        if dates[0] <= stories.maintenant_local():
            return refus("La période commence dans le passé : change la date de départ.")
        adapter = bool(corps.get("adapter")) and "instagram" in reseaux and "facebook" in reseaux
        bouton = str(corps.get("bouton_google", "CALL"))
        url = str(corps.get("url_google") or "").strip()
        if "google" in reseaux:
            if not pret(client, "google"):
                return refus("Aucune fiche Google n'est reliée à ce client : décoche Google.")
            if bouton not in BOUTONS_GOOGLE or (url and not url.startswith(("https://", "http://"))):
                return refus("Bouton Google invalide : l'adresse doit commencer par https://")
            if bouton not in ("", "CALL") and not url:
                return refus("Indique l'adresse du bouton Google (ou choisis « Appeler »).")
        deja = [p.sujet for p in db.query(PublicationSerie).filter_by(client_id=client_id).order_by(PublicationSerie.id.desc()).limit(60) if p.sujet]
        for reseau in RESEAUX:
            deja += [" ".join((l.texte or "").split())[:80] for l in lignes_en_file(db, client, reseau).order_by(MODELES[reseau].id.desc()).limit(12)]
        avis_choisis, remplaces = {}, 0
        if rubriques and "avis" in rubriques:                # les avis les plus recents encore libres, un par date « avis » (jamais deux fois le meme)
            try:
                libres = rot.choisir_avis(db, client.id, outils_rotation.lister_avis(db, client), rubriques.count("avis"))
            except Exception as e:
                journal.warning("Avis de %s : %s", client.nom, e)
                return refus(f"Impossible de lire les avis de la fiche Google : {e}", 502)
            for i, r in enumerate(rubriques):
                if r == "avis":
                    if libres:
                        avis_choisis[i] = libres.pop(0)
                    else:                                    # plus d'avis libre : cette date prend un autre type coche
                        rubriques[i], remplaces = rot.repli(rubriques), remplaces + 1
        tons = rot.repartir_tons(rubriques, dernier_ton(db, client.id, dates[0])) if rubriques else []
        angles = [rot.angle(r, avis_choisis.get(i)) for i, r in enumerate(rubriques)] if rubriques else None
        try:
            redigees = rediger(nom_affiche(client), contexte_ia(client), dates, str(corps.get("consignes") or "").strip()[:2000], deja,
                               (client.hashtags_fixes or "").strip(), adapter, reseaux, linkedin_pages.voix_du_client(db, client), angles)
            if not redigees:
                raise ErreurSerie("L'IA n'a rien proposé : réessaie.")
            rangs = {d: i for i, d in enumerate(dates)}
            rangs = [rangs[p["date"]] for p in redigees]     # rang de chaque publication redigee parmi les dates demandees
            if rubriques:
                photos = [""] * len(redigees)
                a_photo = [k for k, i in enumerate(rangs) if rot.genre(rubriques[i]) == rot.PHOTO]
                if images == "photos" and a_photo:
                    for k, photo in zip(a_photo, photos_pour(db, client, [redigees[k] for k in a_photo])):
                        photos[k] = photo
                for k, i in enumerate(rangs):                # le visuel d'un avis est dessine tout de suite (aux couleurs et polices de la charte)
                    if rubriques[i] == "avis":
                        photos[k] = ovh_upload.envoyer_octets(outils_rotation.dessiner_avis(client, avis_choisis[i], tons[i]), f"serie-avis-{client.id}-{secrets.token_hex(5)}.jpg")
            else:
                photos = photos_pour(db, client, redigees) if images == "photos" else [""] * len(redigees)
        except Exception as e:
            journal.warning("Preparation des publications de %s : %s", client.nom, e)
            return refus(f"Impossible de préparer les publications : {e}", 502)
        nouvelles = [PublicationSerie(client_id=client_id, sujet=p["sujet"], texte=p["texte"], texte_facebook=p["texte_facebook"],
                                      texte_linkedin=p["texte_linkedin"], texte_linkedin_page=p["texte_linkedin_page"], texte_google=p["texte_google"], photo_url=photo,
                                      reseaux=",".join(reseaux), publier_le=p["date"], etat=BROUILLON) for p, photo in zip(redigees, photos)]
        if "google" in reseaux:
            for pub in nouvelles:
                pub.bouton_google, pub.url_google = bouton, url
        db.add_all(nouvelles)
        db.flush()
        format_voulu = str(corps.get("format") or "")
        for k, pub in enumerate(nouvelles):                  # le format choisi ne vaut que pour les photos : affiches, avis et carrousels ont le leur
            photo_seule = not rubriques or rot.genre(rubriques[rangs[k]]) == rot.PHOTO
            noter_format(db, pub.id, format_voulu if photo_seule and format_voulu in FORMATS else "")
        details = []
        if rubriques:
            for k, pub in enumerate(nouvelles):
                i, donnees = rangs[k], ({"ton": tons[rangs[k]]} if tons[rangs[k]] else {})
                if rubriques[i] == "avis":
                    a = avis_choisis[i]
                    donnees.update({"review_id": a["review_id"], "auteur": a["auteur"], "note": a["note"], "texte": a["texte"], "client_id": client.id})
                rot.noter_rubrique(db, pub.id, rubriques[i], donnees)
                details.append({"id": pub.id, "rubrique": rubriques[i], "genre": rot.genre(rubriques[i]), "ton": tons[i]})
        db.commit()
        return {"ok": True, "ids": [p.id for p in nouvelles], "sans_photo": sum(1 for p in nouvelles if not p.photo_url), "rubriques": details, "remplaces": remplaces}

    @routeur.get("/{client_id:int}/avis-disponibles")
    def avis_disponibles(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        """Nombre d'avis de la fiche Google encore libres pour la rotation (4 et 5 etoiles avec commentaire, jamais mis en avant)."""
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        if outils_rotation is None or not (client.account_id and client.location_id and client.compte_google_id):
            return {"nombre": 0, "raison": "Les avis viennent de la fiche Google du client : aucune fiche n'est reliée."}
        try:
            libres = rot.choisir_avis(db, client.id, outils_rotation.lister_avis(db, client), 100000)
        except Exception as e:
            journal.warning("Avis disponibles de %s : %s", client.nom, e)
            return {"nombre": 0, "raison": "Les avis n'ont pas pu être lus pour le moment."}
        return {"nombre": len(libres)}

    @routeur.post("/post/{pub_id:int}/fond")
    def route_fond(pub_id: int, request: Request, corps: dict = Body(default={}), db: Session = Depends(obtenir_session)):
        """Change le fond (clair ou couleur de la marque) d'un visuel dessine de la rotation : affiche, avis ou carrousel. Le texte ne change pas."""
        pub, client, erreur = pub_ou_erreur(request, db, pub_id)
        if erreur:
            return erreur
        fond = corps.get("fond")
        if fond not in rot.TONS:
            return refus("Fond inconnu.")
        if pub.etat != BROUILLON:
            return refus("Le fond se change sur une publication à relire, pas sur une publication déjà programmée.")
        sa_rubrique = rot.rubrique_de(db, pub.id)
        if not sa_rubrique or not rot.a_un_ton(sa_rubrique["rubrique"]):
            return refus("Cette publication est une photo : elle n'a pas de fond.")
        cle, donnees = sa_rubrique["rubrique"], dict(sa_rubrique["donnees"])
        affiche = affiche_de(db, pub.id)
        anciennes = []
        try:
            if affiche:
                reponse = lancer(db, lambda: modifier(db, client, pub, {"affiche": {"contenu": affiche["contenu"], "fond": fond}}))
                if not isinstance(reponse, dict):
                    return reponse
            elif cle == "avis" and outils_rotation is not None and "/serie-avis-" in (pub.photo_url or ""):
                octets = outils_rotation.dessiner_avis(client, {"review_id": donnees.get("review_id"), "auteur": donnees.get("auteur") or "", "note": donnees.get("note") or 5,
                                                              "texte": donnees.get("texte") or ""}, fond)
                anciennes = [pub.photo_url]
                pub.photo_url = ovh_upload.envoyer_octets(octets, f"serie-avis-{client.id}-{secrets.token_hex(5)}.jpg")
            elif cle == "avis" and pub.photo_url:
                return refus("Tu as choisi une autre image pour cet avis : change-la avec « Changer la photo ».")
            elif cle == "carrousel" and rot.urls_carrousel(db, pub.id):
                if outils_rotation is None or not isinstance(donnees.get("slides"), dict):
                    return refus("Les diapositives de ce carrousel n'ont pas été gardées : utilise « Refaire le carrousel ».")
                images = outils_rotation.dessiner_carrousel(client, donnees["slides"], fond)
                lot = secrets.token_hex(4)
                urls = [ovh_upload.envoyer_octets(octets, f"serie-carrousel-{client.id}-{pub.id}-{lot}-{k}.jpg") for k, octets in enumerate(images[:10], 1)]
                anciennes = rot.urls_carrousel(db, pub.id)
                pub.photo_url, donnees["urls"] = urls[0], urls
        except Exception as e:
            journal.warning("Fond de la publication %s : %s", pub.id, e)
            return refus(f"Le fond n'a pas pu être changé : {str(e)[:200]}", 502)
        donnees["ton"] = fond
        rot.noter_rubrique(db, pub.id, cle, donnees)
        db.commit()
        for adresse in anciennes:
            stories._supprimer_en_ligne(adresse)
        return {"ok": True, "fond": fond}

    @routeur.post("/post/{pub_id:int}/carrousel")
    def route_carrousel(pub_id: int, request: Request, db: Session = Depends(obtenir_session)):
        """Cree (ou refait) le carrousel d'une publication a relire : l'IA ecrit les diapositives d'apres son texte, elles sont dessinees aux couleurs de la charte."""
        pub, client, erreur = pub_ou_erreur(request, db, pub_id)
        if erreur:
            return erreur
        if outils_rotation is None:
            return refus("Les carrousels ne sont pas disponibles ici.")
        if pub.etat != BROUILLON:
            return refus("Le carrousel se crée sur une publication à relire, pas sur une publication déjà programmée.")
        if not (pub.texte or pub.sujet or "").strip():
            return refus("Écris d'abord le texte de la publication.")
        try:
            slides = outils_rotation.rediger_carrousel(client, f"{pub.sujet or ''}. {pub.texte or ''}".strip(" ."), pub.publier_le)
            ton = rot.ton_de(db, pub.id) or rot.repartir_tons(["carrousel"], dernier_ton(db, client.id, pub.publier_le))[0]      # le fond prevu, sinon l'inverse du visuel d'avant
            images = outils_rotation.dessiner_carrousel(client, slides, ton)
            if len(images) < 2:
                raise ErreurSerie("Le carrousel a besoin d'au moins deux images.")
            lot = secrets.token_hex(4)
            urls = [ovh_upload.envoyer_octets(octets, f"serie-carrousel-{client.id}-{pub.id}-{lot}-{k}.jpg") for k, octets in enumerate(images[:10], 1)]
        except Exception as e:
            journal.warning("Carrousel de la publication %s : %s", pub.id, e)
            return refus(f"Le carrousel n'a pas pu être créé : {str(e)[:200]}", 502)
        anciennes = rot.urls_carrousel(db, pub.id)
        pub.photo_url = urls[0]
        rot.noter_rubrique(db, pub.id, "carrousel", {"urls": urls, "ton": ton, "slides": slides})          # les diapositives sont gardees : changer le fond ne repasse pas par l'IA
        db.commit()
        for adresse in anciennes:
            stories._supprimer_en_ligne(adresse)
        return {"ok": True, "images": len(urls)}

    @routeur.get("/post/{pub_id:int}/image.jpg")
    def image(pub_id: int, request: Request, db: Session = Depends(obtenir_session)):
        """La photo telle qu'elle partira (cadrage compris)."""
        pub, client, erreur = pub_ou_erreur(request, db, pub_id)
        if erreur:
            return erreur
        try:
            if affiche_de(db, pub.id):                       # l'affiche deja hebergee, sinon dessinee a la demande
                octets = stories._telecharger(pub.image_url) if pub.image_url else rendu(db, client, pub)
            else:
                octets = stories._telecharger(pub.image_url or pub.photo_url)
                octets = cadrer(octets, format_de(db, pub.id)) if octets else b""
            if not octets:
                return refus("Image indisponible.", 404)
            apercu = Image.open(io.BytesIO(octets))
        except ErreurSerie as e:
            return refus(str(e), 404)
        apercu.thumbnail((640, 640))
        tampon = io.BytesIO()
        apercu.save(tampon, "JPEG", quality=82)
        return Response(tampon.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})

    @routeur.post("/post/{pub_id:int}")
    def enregistrer(pub_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        pub, client, erreur = pub_ou_erreur(request, db, pub_id)
        if erreur:
            return erreur
        champs = {}
        for cle, maximum in (("texte", MAX_TEXTE), ("texte_facebook", MAX_TEXTE), ("texte_linkedin", MAX_LINKEDIN), ("texte_linkedin_page", MAX_LINKEDIN), ("texte_google", MAX_GOOGLE)):
            if cle in corps:
                valeur = str(corps[cle] or "").replace("\r\n", "\n").strip()
                if len(valeur) > maximum:
                    return refus(f"Trop long : {maximum} caractères au plus.")
                champs[cle] = valeur
        if corps.get("quand"):
            try:
                champs["publier_le"] = datetime.strptime(str(corps["quand"])[:16], "%Y-%m-%dT%H:%M")
            except ValueError:
                return refus("Date invalide.")
        if "reseaux" in corps:
            champs["reseaux"] = [r for r in RESEAUX if r in (corps["reseaux"] or [])]
        if "bouton_google" in corps:
            if corps["bouton_google"] not in BOUTONS_GOOGLE:
                return refus("Bouton inconnu.")
            champs["bouton_google"] = corps["bouton_google"]
        if "url_google" in corps:
            url = str(corps["url_google"] or "").strip()
            if url and not url.startswith(("https://", "http://")):
                return refus("L'adresse du bouton doit commencer par https://")
            champs["url_google"] = url
        if "format" in corps:
            if corps["format"] not in FORMATS:
                return refus("Format inconnu.")
            champs["format"] = corps["format"]
        if corps.get("photo_url"):
            url = str(corps["photo_url"])
            if not url.startswith(("https://", "http://")):
                return refus("Photo invalide.")
            champs["photo_url"] = url
        reponse = lancer(db, lambda: modifier(db, client, pub, champs))
        return {"ok": True, "mots": mots_a_risque(pub, affiche_de(db, pub.id))} if isinstance(reponse, dict) else reponse

    def ajouter_reseau(reseau: str, pub_id: int, request: Request, corps: dict, db: Session):
        """Ajoute le reseau a la publication avec un texte ecrit pour lui (ou le reecrit). Sur une publication programmee, il arrive en pause."""
        pub, client, erreur = pub_ou_erreur(request, db, pub_id)
        if erreur:
            return erreur
        nom = NOMS[reseau]
        if not pret(client, reseau):
            return refus(f"{nom} n'est pas connecté pour ce client : connecte-le depuis sa fiche.")
        if not (pub.texte or "").strip():
            return refus("Écris d'abord le texte de la publication.")
        maximum = MAX_GOOGLE if reseau == "google" else MAX_LINKEDIN
        texte = getattr(pub, f"texte_{reseau}")
        if corps.get("rediger") or not texte:
            try:
                texte = claude_generation.adapter_post_multi_reseaux(
                    pub.texte, [reseau], contexte_ia(client), client.hashtags_fixes or "", voix_reseaux=linkedin_pages.voix_du_client(db, client),
                    nom_entreprise=nom_affiche(client), date_publication=pub.publier_le.date())[reseau].strip()[:maximum]
                if reseau == "google":
                    texte = nettoyer_texte_google(texte)
            except Exception as e:
                journal.warning("Texte %s de la publication %s : %s", nom, pub.id, e)
                return refus(f"L'IA n'a pas pu écrire le texte {nom} : {str(e)[:200]}", 502)
        nouveau = reseau not in liste_reseaux(pub)
        en_pause = nouveau and pub.etat != BROUILLON
        champs = {f"texte_{reseau}": texte, **({"reseaux": liste_reseaux(pub) + [reseau], "pause_ajouts": True} if nouveau else {})}
        if reseau == "google" and nouveau:
            champs.update(bouton_google=pub.bouton_google, url_google=pub.url_google)
        reponse = lancer(db, lambda: modifier(db, client, pub, champs))
        if not isinstance(reponse, dict):
            return reponse
        return {"ok": True, "texte": getattr(pub, f"texte_{reseau}"), "en_pause": en_pause, "mots": mots_a_risque(pub, affiche_de(db, pub.id))}

    @routeur.post("/post/{pub_id:int}/linkedin")
    def route_linkedin(pub_id: int, request: Request, corps: dict = Body(default={}), db: Session = Depends(obtenir_session)):
        return ajouter_reseau("linkedin", pub_id, request, corps, db)

    @routeur.post("/post/{pub_id:int}/linkedin_page")
    def route_linkedin_page(pub_id: int, request: Request, corps: dict = Body(default={}), db: Session = Depends(obtenir_session)):
        return ajouter_reseau("linkedin_page", pub_id, request, corps, db)

    @routeur.post("/post/{pub_id:int}/google")
    def route_google(pub_id: int, request: Request, corps: dict = Body(default={}), db: Session = Depends(obtenir_session)):
        return ajouter_reseau("google", pub_id, request, corps, db)

    @routeur.post("/post/{pub_id:int}/affiche")
    def route_affiche(pub_id: int, request: Request, corps: dict = Body(default={}), db: Session = Depends(obtenir_session)):
        """Active, modifie ou retire l'affiche de marque. Sans contenu (ou avec « rediger »), l'IA l'ecrit d'apres le texte de la publication."""
        pub, client, erreur = pub_ou_erreur(request, db, pub_id)
        if erreur:
            return erreur
        champs = {"affiche": None}
        if not corps.get("retirer"):
            actuelle = affiche_de(db, pub.id)
            fond = corps.get("fond") if corps.get("fond") in affiche_visuel.FONDS else (actuelle["fond"] if actuelle else "clair")
            contenu = corps.get("contenu") if isinstance(corps.get("contenu"), dict) and not corps.get("rediger") else None
            if contenu is None and (corps.get("rediger") or not actuelle):
                if not (pub.texte or "").strip():
                    return refus("Écris d'abord le texte de la publication.")
                try:
                    contenu = rediger_affiche(client, pub.texte)
                except Exception as e:
                    journal.warning("Redaction de l'affiche %s : %s", pub.id, e)
                    return refus(f"L'IA n'a pas pu écrire l'affiche : {str(e)[:200]}", 502)
            elif contenu is None:
                contenu = actuelle["contenu"]
            contenu = {c: " ".join(str(contenu.get(c) or "").split())[:260] for c in CHAMPS_AFFICHE}
            if not (contenu["titre"] or contenu["titre_accent"]):
                return refus("L'affiche a besoin d'un titre.")
            champs["affiche"] = {"contenu": contenu, "fond": fond}
            if format_de(db, pub.id) not in ("", "1:1", "4:5"):        # une affiche est en portrait ou en carre
                champs["format"] = ""
        reponse = lancer(db, lambda: modifier(db, client, pub, champs))
        if not isinstance(reponse, dict):
            return reponse
        affiche = affiche_de(db, pub.id)
        return {"ok": True, "affiche": affiche, "format": format_de(db, pub.id), "image": bool(affiche or pub.photo_url or pub.image_url),
                "mots": mots_a_risque(pub, affiche)}

    @routeur.post("/post/{pub_id:int}/programmer")
    def route_programmer(pub_id: int, request: Request, corps: dict = Body(default={}), db: Session = Depends(obtenir_session)):
        pub, client, erreur = pub_ou_erreur(request, db, pub_id)
        if erreur:
            return erreur
        return lancer(db, lambda: programmer(db, client, pub, bool(corps.get("forcer"))))

    @routeur.post("/post/{pub_id:int}/pause")
    def route_pause(pub_id: int, request: Request, db: Session = Depends(obtenir_session)):
        pub, client, erreur = pub_ou_erreur(request, db, pub_id)
        if erreur:
            return erreur
        return lancer(db, lambda: mettre_en_pause(db, pub))

    @routeur.post("/post/{pub_id:int}/supprimer")
    def route_supprimer(pub_id: int, request: Request, db: Session = Depends(obtenir_session)):
        pub, client, erreur = pub_ou_erreur(request, db, pub_id)
        if erreur:
            return erreur
        return lancer(db, lambda: supprimer(db, pub))

    @routeur.post("/post/{pub_id:int}/image-ia")
    async def image_ia(pub_id: int, request: Request, corps: dict = Body(default={}), db: Session = Depends(obtenir_session)):
        pub, client, erreur = pub_ou_erreur(request, db, pub_id)
        if erreur:
            return erreur
        recu = dict(corps)
        if recu.get("sans_personne"):                       # la case de l'etape 1
            recu["options"] = {**(recu.get("options") or {}), "distribution": claude_generation.AUCUNE_PERSONNE}
        choisi = recu.get("format") if recu.get("format") in FORMATS else ""
        en_affiche = affiche_de(db, pub.id) is not None
        format_image = "16:9" if en_affiche else choisi or format_de(db, pub.id) or "1:1"      # dans l'affiche, la photo est un bandeau large
        charge, code = await generer_image_ia(db, client, recu, pub.texte, format_image, "serie-ia")
        if code != 200:
            return JSONResponse(charge, status_code=code)
        champs = {"photo_url": charge["url"], **({"format": choisi} if choisi and (not en_affiche or choisi in ("1:1", "4:5")) else {})}
        reponse = lancer(db, lambda: modifier(db, client, pub, champs))
        if not isinstance(reponse, dict):
            return reponse
        return {"ok": True, "avertissement": charge.get("avertissement", ""), "format": format_de(db, pub.id)}

    @routeur.post("/{client_id:int}/tout-supprimer")
    def tout_supprimer(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
        """Les publications de cette page qui ne sont pas parties. Celles venant du composeur ne sont pas touchees."""
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        nombre = 0
        for pub, lignes in synchroniser(db, db.query(PublicationSerie).filter_by(client_id=client_id).all()):
            if etat_affiche(pub, lignes) != PUBLIEE:
                supprimer(db, pub)
                nombre += 1
        return {"ok": True, "nombre": nombre}

    @routeur.post("/{client_id:int}/autre/supprimer")
    def supprimer_autre(client_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        ids = corps.get("ids") if isinstance(corps.get("ids"), dict) else {}
        lignes = [(r, lignes_en_file(db, client, r).filter(MODELES[r].id == int(i)).first()) for r, i in ids.items() if r in MODELES and str(i).isdigit()]
        lignes = [LigneGoogle(l) if r == "google" else l for r, l in lignes if l is not None]
        lignes = [l for l in lignes if l.etat != "PUBLIE"]
        if not lignes:
            return refus("Publication introuvable ou déjà partie.", 404)
        for ligne in lignes:
            _retirer(db, ligne)
        db.commit()
        return {"ok": True}

    return routeur
