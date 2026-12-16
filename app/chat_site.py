"""
Chat en direct du site jonathanhauet.com (demande de Jonathan du 16/12/2026).

Le visiteur ecrit dans la bulle du site (source : site_jonathanhauet/chat_moderne.html, dans Divi >
Integration > body). Jonathan recoit une alerte ntfy sur son telephone, touche l'alerte et repond
depuis /chat/<id> : la reponse s'affiche en direct dans la bulle. Si le visiteur est parti et a
laisse son e-mail, les reponses qu'il n'a pas vues lui sont envoyees par e-mail (Brevo) au bout
d'une minute, avec un lien pour reprendre la conversation.

API publique (/api/chat/...) : appelee depuis jonathanhauet.com uniquement (en-tetes CORS), sans
cookie. Le visiteur est reconnu par un jeton secret garde dans son navigateur. Corps JSON envoyes
en text/plain pour eviter la requete preliminaire CORS. Limites anti-abus par adresse IP.
"""

import html
import json
import logging
import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from urllib.parse import quote

import requests
from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Session, relationship

from . import brevo_email
from .database import Base, obtenir_session

journal = logging.getLogger("chat_site")

ORIGINES = ("https://www.jonathanhauet.com", "https://jonathanhauet.com")
URL_PLATEFORME = os.getenv("URL_PLATEFORME", "https://web-production-bf59a.up.railway.app").rstrip("/")
EMAIL_REPONSE = "hello@jonathanhauet.fr"          # adresse de reponse des e-mails envoyes aux visiteurs
MAX_TEXTE = 2000
MAX_MESSAGES_CONVERSATION = 200
VISITEUR_PRESENT = timedelta(seconds=45)           # le widget interroge toutes les 3 s (20 s bulle fermee)
JONATHAN_DANS_LA_CONVERSATION = timedelta(seconds=30)
DELAI_EMAIL = timedelta(seconds=60)                # reponse non vue apres ce delai : envoyee par e-mail
EN_TRAIN_D_ECRIRE = timedelta(seconds=6)
CONSERVATION = timedelta(days=365)                 # politique de confidentialite : 12 mois apres le dernier message
EMAIL_VALIDE = re.compile(r"^[^@\s<>\"']{1,64}@[^@\s<>\"']{1,190}\.[A-Za-z]{2,24}$")

_jonathan_actif = {"le": 0.0}                      # derniere activite de Jonathan sur une page /chat (memoire du processus)


class ConversationChat(Base):
    __tablename__ = "chat_conversations"

    id = Column(Integer, primary_key=True)
    jeton = Column(String(64), unique=True, index=True, nullable=False)
    nom = Column(String(120), default="")
    email = Column(String(255), default="")
    page = Column(String(500), default="")          # page du site ou la conversation a commence
    titre_page = Column(String(200), default="")
    cree_le = Column(DateTime, default=datetime.utcnow)
    maj_le = Column(DateTime, default=datetime.utcnow)
    vu_visiteur_le = Column(DateTime, nullable=True)   # dernier passage du widget (bulle ouverte ou non)
    visiteur_ecrit_le = Column(DateTime, nullable=True)
    jonathan_ecrit_le = Column(DateTime, nullable=True)
    jonathan_vu_le = Column(DateTime, nullable=True)   # derniere fois que Jonathan avait la conversation ouverte
    archivee = Column(Boolean, default=False)

    messages = relationship("MessageChat", back_populates="conversation", cascade="all, delete-orphan", order_by="MessageChat.id")


class MessageChat(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("chat_conversations.id"), index=True, nullable=False)
    auteur = Column(String(10), nullable=False)        # "visiteur" ou "jonathan"
    texte = Column(Text, nullable=False)
    cree_le = Column(DateTime, default=datetime.utcnow)
    lu_le = Column(DateTime, nullable=True)            # vu par l'autre personne
    envoye_par_email_le = Column(DateTime, nullable=True)

    conversation = relationship("ConversationChat", back_populates="messages")


# --- Outils ---------------------------------------------------------------------------------------

_appels = defaultdict(deque)


def limite_depassee(cle: str, maximum: int, fenetre_s: int) -> bool:
    """Compte les appels recents pour cette cle (adresse IP + action) : True au-dela du maximum."""
    maintenant = time.monotonic()
    file = _appels[cle]
    while file and maintenant - file[0] > fenetre_s:
        file.popleft()
    if len(file) >= maximum:
        return True
    file.append(maintenant)
    if len(_appels) > 20000:  # memoire bornee
        _appels.clear()
    return False


def nettoyer_texte(valeur, longueur: int = MAX_TEXTE) -> str:
    texte = str(valeur or "").replace("\r\n", "\n").replace("\r", "\n")
    texte = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", texte)
    texte = re.sub(r"\n{4,}", "\n\n\n", texte).strip()
    return texte[:longueur]


def nettoyer_ligne(valeur, longueur: int) -> str:
    return re.sub(r"\s+", " ", nettoyer_texte(valeur, longueur * 2)).strip()[:longueur]


def email_ou_vide(valeur) -> str:
    email = nettoyer_ligne(valeur, 255)
    return email if EMAIL_VALIDE.match(email) else ""


def page_du_site(valeur) -> str:
    """Adresse de la page d'origine, seulement si elle est sur jonathanhauet.com (servira de lien dans l'e-mail)."""
    page = nettoyer_ligne(valeur, 500).split("#", 1)[0]
    if any(page == o or page.startswith(o + "/") for o in ORIGINES) and not any(c in page for c in "<>\"'\\ "):
        return page
    return ""


def adresse_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def entetes_cors(request: Request) -> dict:
    entetes = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "Vary": "Origin"}
    origine = request.headers.get("origin", "")
    if origine in ORIGINES:
        entetes.update({"Access-Control-Allow-Origin": origine, "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                        "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Max-Age": "600"})
    return entetes


def reponse(request: Request, donnees: dict, statut: int = 200) -> JSONResponse:
    return JSONResponse(donnees, status_code=statut, headers=entetes_cors(request))


async def lire_corps(request: Request) -> dict:
    brut = await request.body()
    if len(brut) > 20000:
        return {}
    try:
        donnees = json.loads(brut.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return {}
    return donnees if isinstance(donnees, dict) else {}


def heure_fr(dt: datetime) -> str:
    """Heure de Paris (hh:mm) d'une date UTC."""
    try:
        from zoneinfo import ZoneInfo
        from datetime import timezone
        return dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Europe/Paris")).strftime("%H:%M")
    except Exception:
        return dt.strftime("%H:%M")


def jour_heure_fr(dt: datetime) -> str:
    try:
        from zoneinfo import ZoneInfo
        from datetime import timezone
        local = dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Europe/Paris"))
    except Exception:
        local = dt
    return local.strftime("%d/%m à %H:%M")


def message_en_dict(m: MessageChat) -> dict:
    return {"id": m.id, "auteur": m.auteur, "texte": m.texte, "heure": heure_fr(m.cree_le), "lu": bool(m.lu_le)}


def recent(dt, delai: timedelta) -> bool:
    return bool(dt) and datetime.utcnow() - dt < delai


def jonathan_en_ligne() -> bool:
    return time.time() - _jonathan_actif["le"] < 120


def publier_ntfy(titre: str, message: str, url: str, priorite: int = 4) -> None:
    """Alerte sur le telephone de Jonathan (ntfy, publication JSON : accents et emoji passent sans souci)."""
    topic = os.getenv("NTFY_TOPIC")
    if not topic:
        return
    try:
        requests.post("https://ntfy.sh/", json={"topic": topic, "title": titre[:120], "message": message[:900], "click": url,
                                                 "priority": priorite, "tags": ["speech_balloon"],
                                                 "actions": [{"action": "view", "label": "Répondre", "url": url, "clear": True}]}, timeout=10)
    except Exception:
        journal.exception("Alerte ntfy du chat non envoyee")


def prevenir_jonathan_par_email(conv_id: int, nom: str, page: str, texte: str) -> None:
    destinataire = os.getenv("EMAIL_NOTIFICATION_LEADS", "")
    if not destinataire or not brevo_email.identifiants_configures():
        return
    try:
        brevo_email.envoyer_email(destinataire, "Jonathan", f"Nouveau message sur le chat du site : {nom or 'visiteur'}",
                                  f"<p><strong>{html.escape(nom or 'Un visiteur')}</strong> écrit depuis {html.escape(page or 'le site')} :</p>"
                                  f"<blockquote style='border-left:3px solid #1A73E8;margin:0;padding:8px 14px;white-space:pre-wrap'>{html.escape(texte)}</blockquote>"
                                  f"<p><a href='{URL_PLATEFORME}/chat/{conv_id}'>Répondre dans Fiche Locale</a></p>")
    except Exception:
        journal.exception("E-mail de nouveau chat non envoye")


# --- Taches de fond (planificateur, toutes les minutes) ---------------------------------------------

def envoyer_emails_en_attente(fabrique_session, envoyer=None) -> int:
    """
    Reponses de Jonathan que le visiteur n'a pas vues depuis DELAI_EMAIL, alors qu'il a laisse son e-mail et
    qu'il n'est plus sur le site : un seul e-mail regroupe ces reponses. Purge aussi les conversations de plus de 12 mois.
    """
    envoyer = envoyer or brevo_email.envoyer_email
    envoyes = 0
    db = fabrique_session()
    try:
        limite = datetime.utcnow() - DELAI_EMAIL
        conversations = (db.query(ConversationChat).join(MessageChat)
                         .filter(MessageChat.auteur == "jonathan", MessageChat.lu_le.is_(None), MessageChat.envoye_par_email_le.is_(None),
                                 MessageChat.cree_le < limite, ConversationChat.email != "").distinct().all())
        for conv in conversations:
            if recent(conv.vu_visiteur_le, VISITEUR_PRESENT):
                continue  # il est encore sur le site : il verra la reponse dans la bulle
            a_envoyer = [m for m in conv.messages if m.auteur == "jonathan" and not m.lu_le and not m.envoye_par_email_le and m.cree_le < limite]
            if not a_envoyer:
                continue
            if envoyer is brevo_email.envoyer_email and not brevo_email.identifiants_configures():
                break
            lien = (conv.page or ORIGINES[0] + "/") + ("&" if "?" in (conv.page or "") else "?") + "jhc=" + quote(conv.jeton)
            blocs = "".join(f"<div style='background:#F1F5FD;border-radius:14px;padding:12px 16px;margin:0 0 10px;white-space:pre-wrap;color:#0E1A2B'>{html.escape(m.texte)}</div>" for m in a_envoyer)
            dernier_visiteur = next((m for m in reversed(conv.messages) if m.auteur == "visiteur"), None)
            rappel = (f"<p style='color:#5B6B82;font-size:14px'>Votre message : « {html.escape(dernier_visiteur.texte[:300])} »</p>" if dernier_visiteur else "")
            contenu = (
                "<div style='font-family:Manrope,Segoe UI,Arial,sans-serif;max-width:560px;margin:auto;color:#0E1A2B'>"
                f"<p>Bonjour{(' ' + html.escape(conv.nom)) if conv.nom else ''},</p>"
                "<p>Vous m'avez écrit sur le chat de jonathanhauet.com. Voici ma réponse :</p>"
                f"{blocs}{rappel}"
                f"<p style='margin:22px 0'><a href='{html.escape(lien)}' style='background:#1A73E8;color:#fff;text-decoration:none;padding:12px 20px;border-radius:999px;font-weight:700;display:inline-block'>Continuer la conversation</a></p>"
                "<p>Vous pouvez aussi répondre directement à cet e-mail.</p><p>Jonathan Hauët</p></div>"
            )
            try:
                envoyer(conv.email, conv.nom or "", "Jonathan Hauët vous a répondu", contenu, repondre_a=EMAIL_REPONSE)
            except Exception:
                journal.exception("E-mail de reponse du chat non envoye (conversation %s)", conv.id)
                continue
            maintenant = datetime.utcnow()
            for m in a_envoyer:
                m.envoye_par_email_le = maintenant
            db.commit()
            envoyes += 1
        vieilles = db.query(ConversationChat).filter(ConversationChat.maj_le < datetime.utcnow() - CONSERVATION).all()
        for conv in vieilles:
            db.delete(conv)
        if vieilles:
            db.commit()
    finally:
        db.close()
    return envoyes


# --- Routes ---------------------------------------------------------------------------------------

def creer_routeur(templates, utilisateur_connecte, rediriger_si_non_connecte) -> APIRouter:
    routeur = APIRouter()

    # API publique du widget -------------------------------------------------------------------------

    @routeur.options("/api/chat/{reste:path}")
    def preliminaire(request: Request, reste: str = ""):
        return Response(status_code=204, headers=entetes_cors(request))

    @routeur.get("/api/chat/etat")
    def etat(request: Request):
        return reponse(request, {"en_ligne": jonathan_en_ligne()})

    def conversation_du_jeton(db: Session, jeton: str):
        if not jeton or len(jeton) > 64:
            return None
        return db.query(ConversationChat).filter(ConversationChat.jeton == jeton).first()

    @routeur.post("/api/chat/conversations")
    async def demarrer(request: Request, taches: BackgroundTasks, db: Session = Depends(obtenir_session)):
        corps = await lire_corps(request)
        ip = adresse_ip(request)
        texte = nettoyer_texte(corps.get("message"))
        if (corps.get("site_web") or "").strip():                       # piege a robots : on fait comme si
            return reponse(request, {"jeton": secrets.token_urlsafe(24), "messages": [], "en_ligne": False})
        if not texte:
            return reponse(request, {"erreur": "Écrivez votre message."}, 400)
        if limite_depassee("conv:" + ip, 4, 600) or limite_depassee("conv:tous", 60, 3600):
            return reponse(request, {"erreur": "Trop de messages envoyés : réessayez dans quelques minutes, ou passez par la page Contact."}, 429)
        conv = ConversationChat(jeton=secrets.token_urlsafe(24), nom=nettoyer_ligne(corps.get("nom"), 120), email=email_ou_vide(corps.get("email")),
                                page=page_du_site(corps.get("page")), titre_page=nettoyer_ligne(corps.get("titre"), 200), vu_visiteur_le=datetime.utcnow())
        conv.messages.append(MessageChat(auteur="visiteur", texte=texte))
        db.add(conv)
        db.commit()
        url = f"{URL_PLATEFORME}/chat/{conv.id}"
        taches.add_task(publier_ntfy, f"Chat du site : {conv.nom or 'nouveau visiteur'}", texte, url, 4)
        taches.add_task(prevenir_jonathan_par_email, conv.id, conv.nom, conv.titre_page or conv.page, texte)
        return reponse(request, {"jeton": conv.jeton, "messages": [message_en_dict(m) for m in conv.messages], "en_ligne": jonathan_en_ligne()})

    @routeur.get("/api/chat/c/{jeton}")
    def flux_visiteur(jeton: str, request: Request, depuis: int = 0, ouvert: int = 0, db: Session = Depends(obtenir_session)):
        if limite_depassee("flux:" + adresse_ip(request), 120, 60):
            return reponse(request, {"erreur": "Trop de requêtes."}, 429)
        conv = conversation_du_jeton(db, jeton)
        if not conv:
            return reponse(request, {"erreur": "Conversation introuvable."}, 404)
        maintenant = datetime.utcnow()
        conv.vu_visiteur_le = maintenant
        if ouvert:
            for m in conv.messages:
                if m.auteur == "jonathan" and not m.lu_le:
                    m.lu_le = maintenant
        db.commit()
        nouveaux = [message_en_dict(m) for m in conv.messages if m.id > depuis]
        vus = [m.id for m in conv.messages if m.auteur == "visiteur" and m.lu_le]
        non_lus = sum(1 for m in conv.messages if m.auteur == "jonathan" and not m.lu_le)
        return reponse(request, {"messages": nouveaux, "ecrit": recent(conv.jonathan_ecrit_le, EN_TRAIN_D_ECRIRE), "vu_jusqua": max(vus) if vus else 0,
                                 "non_lus": non_lus, "email": bool(conv.email), "en_ligne": jonathan_en_ligne()})

    @routeur.post("/api/chat/c/{jeton}/messages")
    async def ecrire_visiteur(jeton: str, request: Request, taches: BackgroundTasks, db: Session = Depends(obtenir_session)):
        corps = await lire_corps(request)
        conv = conversation_du_jeton(db, jeton)
        if not conv:
            return reponse(request, {"erreur": "Conversation introuvable."}, 404)
        texte = nettoyer_texte(corps.get("texte"))
        if not texte:
            return reponse(request, {"erreur": "Message vide."}, 400)
        if limite_depassee("msg:" + adresse_ip(request), 20, 300) or len(conv.messages) >= MAX_MESSAGES_CONVERSATION:
            return reponse(request, {"erreur": "Trop de messages envoyés : patientez un peu."}, 429)
        maintenant = datetime.utcnow()
        message = MessageChat(auteur="visiteur", texte=texte, cree_le=maintenant)
        conv.messages.append(message)
        conv.maj_le = conv.vu_visiteur_le = maintenant
        conv.visiteur_ecrit_le = None
        conv.archivee = False
        db.commit()
        if not recent(conv.jonathan_vu_le, JONATHAN_DANS_LA_CONVERSATION):
            taches.add_task(publier_ntfy, f"Chat : {conv.nom or 'visiteur'}", texte, f"{URL_PLATEFORME}/chat/{conv.id}", 4)
        return reponse(request, {"message": message_en_dict(message)})

    @routeur.post("/api/chat/c/{jeton}/coordonnees")
    async def coordonnees(jeton: str, request: Request, db: Session = Depends(obtenir_session)):
        corps = await lire_corps(request)
        conv = conversation_du_jeton(db, jeton)
        if not conv:
            return reponse(request, {"erreur": "Conversation introuvable."}, 404)
        email = email_ou_vide(corps.get("email"))
        if not email:
            return reponse(request, {"erreur": "Cette adresse e-mail ne semble pas valide."}, 400)
        conv.email = email
        nom = nettoyer_ligne(corps.get("nom"), 120)
        if nom:
            conv.nom = nom
        db.commit()
        return reponse(request, {"ok": True})

    @routeur.post("/api/chat/c/{jeton}/ecrit")
    def visiteur_ecrit(jeton: str, request: Request, db: Session = Depends(obtenir_session)):
        conv = conversation_du_jeton(db, jeton)
        if not conv:
            return reponse(request, {"erreur": "Conversation introuvable."}, 404)
        conv.visiteur_ecrit_le = conv.vu_visiteur_le = datetime.utcnow()
        db.commit()
        return reponse(request, {"ok": True})

    # Pages de Jonathan (connecte) --------------------------------------------------------------------

    def resume(conv: ConversationChat) -> dict:
        dernier = conv.messages[-1] if conv.messages else None
        return {"id": conv.id, "nom": conv.nom or "Visiteur", "email": conv.email, "titre_page": conv.titre_page, "page": conv.page,
                "dernier": (dernier.texte[:140] if dernier else ""), "dernier_auteur": dernier.auteur if dernier else "",
                "quand": jour_heure_fr(conv.maj_le), "non_lus": sum(1 for m in conv.messages if m.auteur == "visiteur" and not m.lu_le),
                "present": recent(conv.vu_visiteur_le, VISITEUR_PRESENT), "archivee": bool(conv.archivee)}

    @routeur.get("/chat", response_class=HTMLResponse)
    def liste(request: Request, archives: int = 0, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        _jonathan_actif["le"] = time.time()
        conversations = (db.query(ConversationChat).filter(ConversationChat.archivee.is_(bool(archives)))
                         .order_by(ConversationChat.maj_le.desc()).limit(200).all())
        return templates.TemplateResponse(request, "chat_liste.html", {"conversations": [resume(c) for c in conversations], "archives": bool(archives)})

    @routeur.get("/chat/{conv_id}", response_class=HTMLResponse)
    def page_conversation(conv_id: int, request: Request, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        conv = db.get(ConversationChat, conv_id)
        if not conv:
            return RedirectResponse("/chat", status_code=303)
        return templates.TemplateResponse(request, "chat_conversation.html", {"conv": resume(conv)})

    def conv_ou_refus(request: Request, db: Session, conv_id: int):
        if not utilisateur_connecte(request):
            return None, JSONResponse({"erreur": "Session expirée : reconnectez-vous."}, status_code=401)
        conv = db.get(ConversationChat, conv_id)
        if not conv:
            return None, JSONResponse({"erreur": "Conversation introuvable."}, status_code=404)
        return conv, None

    @routeur.get("/chat/{conv_id}/flux")
    def flux_jonathan(conv_id: int, request: Request, depuis: int = 0, db: Session = Depends(obtenir_session)):
        conv, refus = conv_ou_refus(request, db, conv_id)
        if refus:
            return refus
        maintenant = datetime.utcnow()
        _jonathan_actif["le"] = time.time()
        conv.jonathan_vu_le = maintenant
        for m in conv.messages:
            if m.auteur == "visiteur" and not m.lu_le:
                m.lu_le = maintenant
        db.commit()
        vus = [m.id for m in conv.messages if m.auteur == "jonathan" and m.lu_le]
        envoyes_email = [m.id for m in conv.messages if m.auteur == "jonathan" and m.envoye_par_email_le]
        return JSONResponse({"messages": [message_en_dict(m) for m in conv.messages if m.id > depuis], "vu_jusqua": max(vus) if vus else 0,
                             "par_email": envoyes_email, "ecrit": recent(conv.visiteur_ecrit_le, EN_TRAIN_D_ECRIRE),
                             "present": recent(conv.vu_visiteur_le, VISITEUR_PRESENT), "email": conv.email, "nom": conv.nom or "Visiteur"},
                            headers={"Cache-Control": "no-store"})

    @routeur.post("/chat/{conv_id}/repondre")
    async def repondre(conv_id: int, request: Request, db: Session = Depends(obtenir_session)):
        conv, refus = conv_ou_refus(request, db, conv_id)
        if refus:
            return refus
        corps = await lire_corps(request)
        texte = nettoyer_texte(corps.get("texte"), 4000)
        if not texte:
            return JSONResponse({"erreur": "Message vide."}, status_code=400)
        maintenant = datetime.utcnow()
        message = MessageChat(auteur="jonathan", texte=texte, cree_le=maintenant)
        conv.messages.append(message)
        conv.maj_le = conv.jonathan_vu_le = maintenant
        conv.jonathan_ecrit_le = None
        db.commit()
        return JSONResponse({"message": message_en_dict(message)})

    @routeur.post("/chat/{conv_id}/ecrit")
    def jonathan_ecrit(conv_id: int, request: Request, db: Session = Depends(obtenir_session)):
        conv, refus = conv_ou_refus(request, db, conv_id)
        if refus:
            return refus
        conv.jonathan_ecrit_le = conv.jonathan_vu_le = datetime.utcnow()
        db.commit()
        return JSONResponse({"ok": True})

    @routeur.post("/chat/{conv_id}/archiver")
    async def archiver(conv_id: int, request: Request, db: Session = Depends(obtenir_session)):
        conv, refus = conv_ou_refus(request, db, conv_id)
        if refus:
            return refus
        corps = await lire_corps(request)
        conv.archivee = bool(corps.get("archivee", True))
        db.commit()
        return JSONResponse({"ok": True})

    @routeur.post("/chat/{conv_id}/supprimer")
    def supprimer(conv_id: int, request: Request, db: Session = Depends(obtenir_session)):
        conv, refus = conv_ou_refus(request, db, conv_id)
        if refus:
            return refus
        db.delete(conv)
        db.commit()
        return JSONResponse({"ok": True})

    return routeur
