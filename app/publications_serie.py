"""
Programmer une periode (demande de Jonathan, 03/12/2026) : un mois (ou plus, ou moins) de publications Instagram et Facebook prepare, relu et programme
sur une seule page, comme le Studio Stories.

L'IA ecrit les textes et attribue les photos ; ce sont des brouillons, visibles de Jonathan seul. « Programmer » cree les publications dans les files
Facebook et Instagram habituelles (PostMetaProgramme, PostInstagramProgramme) : le meme planificateur les publie et le client les voit sur sa page de
suivi. S'il demande une modification, la publication est mise en pause (etat EN_PAUSE, que le planificateur ignore) jusqu'a ce que Jonathan la reprogramme.
La page montre aussi les publications programmees depuis le composeur multi-reseaux, pour tout voir d'un coup.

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
from sqlalchemy.orm import Session

from . import affiche_visuel, claude_generation, meta_publish, models, ovh_upload, photos_posts, stories
from .database import Base, obtenir_session

journal = logging.getLogger("publications_serie")

BROUILLON, PROGRAMMEE, EN_PAUSE, PUBLIEE, ECHEC = "BROUILLON", "PROGRAMMEE", "EN_PAUSE", "PUBLIEE", "ECHEC"
NOMS_ETATS = {BROUILLON: "À relire", PROGRAMMEE: "Programmée", EN_PAUSE: "En pause", PUBLIEE: "Publiée", ECHEC: "Échec"}
RESEAUX = ("instagram", "facebook")
NOMS = {"instagram": "Instagram", "facebook": "Facebook"}
MODELES = {"instagram": models.PostInstagramProgramme, "facebook": models.PostMetaProgramme}
CHAMPS_ID = {"instagram": "instagram_id", "facebook": "facebook_id"}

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


def pret(client, reseau: str) -> bool:
    if reseau == "instagram":
        return bool(client.instagram_id_meta and client.token_instagram)
    return bool(client.page_id_meta and client.token_page_meta)


def liste_reseaux(pub) -> list:
    choisis = (pub.reseaux or "").split(",")
    return [r for r in RESEAUX if r in choisis]


def texte_pour(pub, reseau: str) -> str:
    return (pub.texte_facebook if reseau == "facebook" and pub.texte_facebook else pub.texte) or ""


def mots_a_risque(pub, affiche: dict = None) -> list:
    textes = [pub.texte, pub.texte_facebook] + (list(affiche["contenu"].values()) if affiche else [])
    return sorted({m.group(0).lower() for t in textes for m in stories._MOTS_A_RISQUE.finditer(t or "")})


def lignes_liees(db: Session, pub) -> dict:
    """{reseau: ligne de la file de publication} pour les reseaux ou la publication existe encore."""
    trouvees = {}
    for reseau in RESEAUX:
        identifiant = getattr(pub, CHAMPS_ID[reseau])
        ligne = db.get(MODELES[reseau], identifiant) if identifiant else None
        if ligne is not None and ligne.client_id == pub.client_id:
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
        premiere = lignes.get("instagram") or lignes["facebook"]
        pub.publier_le, pub.texte = premiere.publier_le, premiere.texte
        facebook = lignes.get("facebook")
        pub.texte_facebook = facebook.texte if facebook is not None and facebook.texte != pub.texte else ""
        images = meta_publish.urls_depuis_champ(premiere.image_url) if premiere.image_url else []
        pub.image_url = images[0] if images else ""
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


def heberger(db: Session, client, pub) -> str:
    octets = rendu(db, client, pub)
    return ovh_upload.envoyer_octets(octets, f"serie-{pub.client_id}-{pub.id}-{secrets.token_hex(4)}.jpg") if octets else ""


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
        raise ErreurSerie("Coche Instagram ou Facebook.")
    absents = [NOMS[r] for r in reseaux if not pret(client, r)]
    if absents:
        raise ErreurSerie(f"{' et '.join(absents)} : compte non connecté pour ce client. Connecte-le, ou décoche ce réseau.")
    if any(not texte_pour(pub, r).strip() for r in reseaux):
        raise ErreurSerie("Le texte est vide.")
    affiche = affiche_de(db, pub.id)
    if "instagram" in reseaux and not pub.photo_url and not affiche:
        raise ErreurSerie("Instagram a besoin d'une image : choisis-en une.")
    _verifier_date(pub.publier_le)
    mots = mots_a_risque(pub, affiche)
    if mots and not forcer:
        raise MotARisque(f"Mot à vérifier : « {' », « '.join(mots)} ».")
    pub.image_url = heberger(db, client, pub)
    for reseau in reseaux:
        ligne = MODELES[reseau](client_id=client.id, texte=texte_pour(pub, reseau), image_url=meta_publish.champ_depuis_urls([pub.image_url] if pub.image_url else []),
                                publier_le=pub.publier_le)
        db.add(ligne)
        db.flush()
        setattr(pub, CHAMPS_ID[reseau], ligne.id)
    pub.etat, pub.demande = PROGRAMMEE, ""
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
    pub = db.query(PublicationSerie).filter(PublicationSerie.client_id == client.id, getattr(PublicationSerie, CHAMPS_ID[reseau]) == post_id,
                                            PublicationSerie.etat != BROUILLON).first()
    if pub is None:
        return None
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
    return {(reseau, getattr(pub, CHAMPS_ID[reseau])) for pub in db.query(PublicationSerie).filter(PublicationSerie.client_id == client_id, PublicationSerie.etat != BROUILLON)
            for reseau in RESEAUX if getattr(pub, CHAMPS_ID[reseau])}


def modifier(db: Session, client, pub, champs: dict) -> None:
    """champs : texte, texte_facebook, publier_le (datetime), reseaux (liste), photo_url, format, affiche (ou None) ; seuls ceux presents changent."""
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
    for cle in ("texte", "texte_facebook", "publier_le", "photo_url"):
        if cle in champs:
            setattr(pub, cle, champs[cle])
    pub.reseaux = ",".join(r for r in RESEAUX if r in reseaux)
    if not lignes:
        db.commit()
        return
    if not reseaux:
        raise ErreurSerie("Garde au moins un réseau, ou supprime la publication.")
    if any(not texte_pour(pub, r).strip() for r in reseaux):
        raise ErreurSerie("Le texte est vide.")
    if pub.publier_le != ancienne_date and pub.etat == PROGRAMMEE:
        _verifier_date(pub.publier_le)
    ajoutes = [r for r in reseaux if r not in lignes]
    absents = [NOMS[r] for r in ajoutes if not pret(client, r)]
    if absents:
        raise ErreurSerie(f"{' et '.join(absents)} : compte non connecté pour ce client.")
    affiche = affiche_de(db, pub.id)
    nouvelle_image = bool(("photo_url" in champs and champs["photo_url"] != ancienne_photo) or affiche != ancienne_affiche
                          or ((pub.photo_url or affiche) and format_de(db, pub.id) != ancien_format))
    if nouvelle_image:
        pub.image_url = heberger(db, client, pub)
    if "instagram" in reseaux and not pub.image_url:
        raise ErreurSerie("Instagram a besoin d'une image : choisis-en une.")
    etat_lignes = "EN_PAUSE" if any(l.etat == "EN_PAUSE" for l in lignes.values()) else "EN_ATTENTE"
    for reseau, ligne in list(lignes.items()):
        if reseau not in reseaux:
            db.delete(ligne)
            setattr(pub, CHAMPS_ID[reseau], None)
            continue
        ligne.texte, ligne.publier_le = texte_pour(pub, reseau), pub.publier_le
        if nouvelle_image:
            ligne.image_url = meta_publish.champ_depuis_urls([pub.image_url] if pub.image_url else [])
    for reseau in ajoutes:
        ligne = MODELES[reseau](client_id=client.id, texte=texte_pour(pub, reseau), image_url=meta_publish.champ_depuis_urls([pub.image_url] if pub.image_url else []),
                                publier_le=pub.publier_le, etat=etat_lignes)
        db.add(ligne)
        db.flush()
        setattr(pub, CHAMPS_ID[reseau], ligne.id)
    db.commit()
    if nouvelle_image and ancienne_image:
        stories._supprimer_en_ligne(ancienne_image)


def supprimer(db: Session, pub) -> None:
    """Retire la publication ; ce qui est deja parti reste sur les reseaux et dans l'historique."""
    lignes = lignes_liees(db, pub) if pub.etat != BROUILLON else {}
    partie = any(l.etat == "PUBLIE" for l in lignes.values())
    for ligne in lignes.values():
        if ligne.etat != "PUBLIE":
            db.delete(ligne)
    image = pub.image_url
    db.query(FormatPublicationSerie).filter_by(publication_id=pub.id).delete()
    db.query(AffichePublicationSerie).filter_by(publication_id=pub.id).delete()
    db.delete(pub)
    db.commit()
    if image and not partie:
        stories._supprimer_en_ligne(image)


# ------------------------------------------------------------------ redaction

SCHEMA = {"type": "object", "properties": {"publications": {"type": "array", "items": {"type": "object", "properties": {
    "numero": {"type": "integer"}, "sujet": {"type": "string"}, "instagram": {"type": "string"}, "facebook": {"type": "string"}},
    "required": ["numero", "sujet", "instagram", "facebook"], "additionalProperties": False}}}, "required": ["publications"], "additionalProperties": False}


def _propre(texte) -> str:
    return claude_generation._nettoyer_texte_genere(str(texte or "")).strip()[:MAX_TEXTE]


def rediger(nom: str, contexte: str, dates: list, consignes: str, deja_traites: list, hashtags: str, adapter: bool) -> list:
    """[{"sujet", "texte", "texte_facebook", "date"}] dans l'ordre des dates."""
    liste = "\n".join(f"{k}. {stories.date_lisible(d)} {d.year}" for k, d in enumerate(dates, 1))
    prompt = (
        f"Tu es community manager. Tu rédiges les publications Instagram et Facebook de l'entreprise « {nom} », chacune accompagnée d'une photo.\n\n"
        f"INFORMATIONS SUR L'ENTREPRISE (seule source autorisée) :\n{(contexte or '(aucune information)')[:MAX_CONTEXTE]}\n\n"
        + (f"CONSIGNES POUR CETTE PÉRIODE (prioritaires, les faits qu'elles donnent sont vrais) :\n{consignes}\n\n" if consignes else "")
        + f"SUJETS DÉJÀ TRAITÉS (ne pas répéter) : {'; '.join(deja_traites[:60]) or '(aucun)'}\n\n"
        f"PUBLICATIONS À ÉCRIRE :\n{liste}\n\n"
        "Pour chaque publication, renvoie son numéro et :\n"
        "- sujet : 3 à 8 mots qui résument ce dont elle parle ;\n"
        "- instagram : la légende, 300 à 700 caractères, première ligne qui donne envie de lire, paragraphes courts séparés par une ligne vide, "
        "0 à 3 emojis, puis une dernière ligne de 5 à 10 hashtags précis ;\n"
        + ("- facebook : le même message pour la Page Facebook, un peu plus conversationnel, SANS hashtag.\n\n" if adapter else "- facebook : chaîne vide.\n\n")
        + (f"HASHTAGS DE LA MARQUE à toujours inclure sur Instagram : {hashtags}\n\n" if hashtags else "")
        + "RÈGLES :\n"
        "- N'invente rien : aucun prix, date, horaire, chiffre, offre, lieu, service ou témoignage absent des informations et des consignes.\n"
        "- Un sujet différent à chaque publication. Rien de hors saison par rapport à sa date.\n"
        "- Ne décris pas la photo (tu ne la vois pas) et ne cite aucun avis entre guillemets.\n"
        "- Français simple et naturel. Pas de « Découvrez », « Boostez », « Plongez », ni tiret cadratin.\n"
        "- Jamais « certifié », « agréé », « officiel », « label », « garanti », de superlatif ni de promesse absolue.\n\n"
        + claude_generation.consigne_annees(min(dates).date())
    )
    jetons = 1200 * len(dates) + 600
    reponse = claude_generation._json_claude(prompt, SCHEMA, max_tokens=jetons)
    interdits = sorted({m.group(0).lower() for p in reponse.get("publications", []) for champ in ("instagram", "facebook")
                        for m in stories._MOTS_A_RISQUE.finditer(str(p.get(champ) or ""))})
    if interdits:
        reponse = claude_generation._json_claude(
            f"{prompt}\n\nATTENTION : une première version utilisait des mots interdits ({', '.join(interdits)}). N'en utilise aucun, ni leurs variantes.",
            SCHEMA, max_tokens=jetons)
    par_numero = {p.get("numero"): p for p in reponse.get("publications", []) if isinstance(p, dict)}
    resultat = []
    for k, quand in enumerate(dates, 1):
        p = par_numero.get(k) or {}
        texte = _propre(p.get("instagram"))
        if texte:
            resultat.append({"sujet": _propre(p.get("sujet"))[:120], "texte": texte, "texte_facebook": _propre(p.get("facebook")) if adapter else "", "date": quand})
    return resultat


def photos_pour(db: Session, client, publications: list) -> list:
    """Une vraie photo par publication, sans reprendre celles des publications recentes tant qu'il en reste."""
    photos = [p for p in stories.photos_disponibles(db, client) if p["source"] != "Post publié"]
    deja = set(photos_posts.photos_recemment_utilisees(db, client.id))
    deja |= {photos_posts.cle_photo(p.photo_url) for p in db.query(PublicationSerie).filter_by(client_id=client.id).order_by(PublicationSerie.id.desc()).limit(40) if p.photo_url}
    return stories.attribuer(photos, [{"titre": p["sujet"], "texte": p["texte"][:200]} for p in publications], deja)


def autres_programmees(db: Session, client, suivis: set) -> list:
    """Publications Facebook / Instagram en attente venant d'ailleurs (composeur, fiche client), regroupees quand c'est le meme contenu au meme moment."""
    groupes = {}
    for reseau in RESEAUX:
        for ligne in db.query(MODELES[reseau]).filter(MODELES[reseau].client_id == client.id, MODELES[reseau].etat.in_(("EN_ATTENTE", "EN_PAUSE", "ECHEC"))):
            if (reseau, ligne.id) in suivis:
                continue
            images = meta_publish.urls_depuis_champ(ligne.image_url) if ligne.image_url else []
            cle = (ligne.publier_le.replace(second=0, microsecond=0), ligne.video_url or "|".join(images) or ligne.texte)
            groupe = groupes.setdefault(cle, {"publier_le": ligne.publier_le, "texte": ligne.texte or "", "image": images[0] if images else (ligne.couverture_url or ""),
                                              "video": bool(ligne.video_url), "nb_images": len(images), "ids": {}, "etat": ligne.etat})
            groupe["ids"][reseau] = ligne.id
    return sorted(groupes.values(), key=lambda g: g["publier_le"])


# ------------------------------------------------------------------ routes

def creer_routeur(templates, utilisateur_connecte, rediriger_si_non_connecte, contexte_ia, resoudre_clients, nom_affiche, generer_image_ia,
                  dessiner_affiche, rediger_affiche) -> APIRouter:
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
        compte, dernieres = {}, {}
        for reseau in RESEAUX:
            for ligne in db.query(MODELES[reseau]).filter(MODELES[reseau].etat == "EN_ATTENTE"):
                compte[ligne.client_id] = compte.get(ligne.client_id, 0) + 1
                dernieres[ligne.client_id] = max(ligne.publier_le, dernieres.get(ligne.client_id, ligne.publier_le))
        etats = {}
        for pub in db.query(PublicationSerie).filter(PublicationSerie.etat.in_((BROUILLON, EN_PAUSE))):
            etats.setdefault(pub.client_id, []).append(pub.etat)
        lignes = [{
            "client": c, "reseaux": [NOMS[r] for r in RESEAUX if pret(c, r)], "programmees": compte.get(c.id, 0),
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
            cartes.append({
                "autre": False, "pub": pub, "etat": etat, "publier_le": pub.publier_le, "reseaux": liste_reseaux(pub), "mots": mots_a_risque(pub, affiche),
                "affiche": affiche,
                "erreur": " ".join(f"{NOMS[r]} : {l.erreur}" for r, l in lignes.items() if l.etat == "ECHEC" and l.erreur),
                "format": format_de(db, pub.id),
                "version": hashlib.md5(f"{pub.image_url or pub.photo_url or ''}{format_de(db, pub.id)}{affiche}".encode()).hexdigest()[:10],
            })
        autres = [{"autre": True, **g} for g in autres_programmees(db, client, identifiants_suivis(db, client_id))]
        cartes = sorted(cartes + autres, key=lambda c: c["publier_le"])
        a_venir = [c["publier_le"] for c in cartes if c["publier_le"] > stories.maintenant_local()]
        depart = max([stories.maintenant_local().date()] + [d.date() for d in a_venir]) + timedelta(days=1)
        return templates.TemplateResponse(request, "studio_posts_client.html", {
            "client": client, "nom": nom_affiche(client), "cartes": cartes, "connectes": {r: pret(client, r) for r in RESEAUX},
            "depart": depart.isoformat(), "jusquau": stories.date_lisible(max(a_venir)) if a_venir else "",
            "a_programmer": sum(1 for c in cartes if not c["autre"] and c["etat"] == BROUILLON),
            "nb_serie": sum(1 for c in cartes if not c["autre"] and c["etat"] != PUBLIEE),
            "noms": NOMS, "formats": FORMATS, "etats": NOMS_ETATS, "fonds": affiche_visuel.FONDS, "date_lisible": stories.date_lisible, "max_par_appel": MAX_PAR_APPEL, "max_texte": MAX_TEXTE,
        })

    @routeur.post("/{client_id:int}/preparer")
    def preparer(client_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        client, erreur = client_ou_erreur(request, db, client_id)
        if erreur:
            return erreur
        try:
            dates = sorted(datetime.strptime(str(d)[:16], "%Y-%m-%dT%H:%M") for d in corps.get("dates") or [])
        except ValueError:
            return refus("Dates invalides.")
        reseaux = [r for r in RESEAUX if r in (corps.get("reseaux") or [])]
        images = str(corps.get("images") or "photos")
        if not dates or len(dates) > MAX_PAR_APPEL or images not in ("photos", "ia", "aucune"):
            return refus("Réglages invalides.")
        if not reseaux:
            return refus("Coche Instagram ou Facebook.")
        if dates[0] <= stories.maintenant_local():
            return refus("La période commence dans le passé : change la date de départ.")
        adapter = bool(corps.get("adapter")) and len(reseaux) == 2
        deja = [p.sujet for p in db.query(PublicationSerie).filter_by(client_id=client_id).order_by(PublicationSerie.id.desc()).limit(60) if p.sujet]
        for modele in MODELES.values():
            deja += [" ".join((l.texte or "").split())[:80] for l in db.query(modele).filter(modele.client_id == client_id).order_by(modele.id.desc()).limit(12)]
        try:
            redigees = rediger(nom_affiche(client), contexte_ia(client), dates, str(corps.get("consignes") or "").strip()[:2000], deja,
                               (client.hashtags_fixes or "").strip(), adapter)
            if not redigees:
                raise ErreurSerie("L'IA n'a rien proposé : réessaie.")
            photos = photos_pour(db, client, redigees) if images == "photos" else [""] * len(redigees)
        except Exception as e:
            journal.warning("Preparation des publications de %s : %s", client.nom, e)
            return refus(f"Impossible de préparer les publications : {e}", 502)
        nouvelles = [PublicationSerie(client_id=client_id, sujet=p["sujet"], texte=p["texte"], texte_facebook=p["texte_facebook"], photo_url=photo,
                                      reseaux=",".join(reseaux), publier_le=p["date"], etat=BROUILLON) for p, photo in zip(redigees, photos)]
        db.add_all(nouvelles)
        db.flush()
        format_voulu = str(corps.get("format") or "")
        for pub in nouvelles:
            noter_format(db, pub.id, format_voulu if format_voulu in FORMATS else "")
        db.commit()
        return {"ok": True, "ids": [p.id for p in nouvelles], "sans_photo": sum(1 for p in nouvelles if not p.photo_url)}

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
        for cle in ("texte", "texte_facebook"):
            if cle in corps:
                valeur = str(corps[cle] or "").replace("\r\n", "\n").strip()
                if len(valeur) > MAX_TEXTE:
                    return refus(f"Trop long : {MAX_TEXTE} caractères au plus.")
                champs[cle] = valeur
        if corps.get("quand"):
            try:
                champs["publier_le"] = datetime.strptime(str(corps["quand"])[:16], "%Y-%m-%dT%H:%M")
            except ValueError:
                return refus("Date invalide.")
        if "reseaux" in corps:
            champs["reseaux"] = [r for r in RESEAUX if r in (corps["reseaux"] or [])]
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
        lignes = [db.get(MODELES[r], int(i)) for r, i in ids.items() if r in MODELES and str(i).isdigit()]
        lignes = [l for l in lignes if l is not None and l.client_id == client_id and l.etat != "PUBLIE"]
        if not lignes:
            return refus("Publication introuvable ou déjà partie.", 404)
        for ligne in lignes:
            db.delete(ligne)
        db.commit()
        return {"ok": True}

    return routeur
