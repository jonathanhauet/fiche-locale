"""Propositions aux clients (18/12/2026, 1re = concours de Nico Serrurerie).

Le client ouvre un lien secret /proposition/<slug> (sans compte, jamais indexé), lit la proposition et
réagit partie par partie : « c'est bon pour moi », une remarque, les informations demandées, puis la
validation finale. Chaque réaction arrive à Jonathan en alerte ntfy et par e-mail ; il répond depuis
/propositions et sa réponse s'affiche sous la partie concernée, sur la page du client.

Les pages sont des fichiers HTML autonomes dans app/propositions/<slug>.html, leurs images dans app/propositions/<slug>/
(servies sous /proposition/<slug>/<fichier>). Le slug contient une partie
aléatoire : c'est lui qui protège le lien.
"""
import html
import logging
import os
import re
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import Session

from . import brevo_email, chat_site, liens_publics
from .database import Base, obtenir_session

journal = logging.getLogger("propositions")

DOSSIER = Path(__file__).parent / "propositions"
SLUG_VALIDE = re.compile(r"^[a-z0-9-]{20,80}$")
SECTION_VALIDE = re.compile(r"^[a-z0-9-]{1,60}$")
FICHIER_VALIDE = re.compile(r"^[a-z0-9_-]{1,60}\.(jpg|png|webp)$")
TYPES_IMAGES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
AVIS = {"ok": "C'est bon pour moi", "remarque": "Remarque", "infos": "Informations", "valide": "Proposition validée"}
AVIS_AVEC_TEXTE = {"remarque", "infos"}
MAX_TEXTE = 4000
ENTETES = {"X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer", "Cache-Control": "no-cache"}


class RemarqueProposition(Base):
    __tablename__ = "propositions_remarques"

    id = Column(Integer, primary_key=True)
    proposition = Column(String(80), index=True, nullable=False)   # slug de la page
    section = Column(String(60), default="")
    avis = Column(String(20), default="remarque")                  # ok, remarque, infos, valide, reponse (Jonathan)
    auteur = Column(String(10), default="client")                  # client ou jonathan
    nom = Column(String(80), default="")
    texte = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)
    lu_le = Column(DateTime, nullable=True)                         # vue par Jonathan


# --- Outils ---------------------------------------------------------------------------------------

def fichier_proposition(slug: str):
    if not slug or not SLUG_VALIDE.match(slug):
        return None
    fichier = DOSSIER / f"{slug}.html"
    return fichier if fichier.is_file() else None


def titre_proposition(fichier: Path) -> str:
    trouve = re.search(r"<title>(.*?)</title>", fichier.read_text(encoding="utf-8"), re.S)
    return html.unescape(trouve.group(1).strip()) if trouve else fichier.stem


def toutes_les_propositions() -> list:
    if not DOSSIER.is_dir():
        return []
    return sorted((f for f in DOSSIER.glob("*.html") if SLUG_VALIDE.match(f.stem)), key=lambda f: f.stat().st_mtime, reverse=True)


def remarque_en_dict(r: RemarqueProposition) -> dict:
    return {"id": r.id, "section": r.section, "avis": r.avis, "auteur": r.auteur, "nom": r.nom, "texte": r.texte,
            "quand": chat_site.jour_heure_fr(r.cree_le)}


def remarques_de(db: Session, slug: str) -> list:
    return (db.query(RemarqueProposition).filter(RemarqueProposition.proposition == slug)
            .order_by(RemarqueProposition.id).all())


def nettoyer(valeur, longueur: int) -> str:
    texte = str(valeur or "").replace("\r\n", "\n").replace("\x00", "").strip()
    return texte[:longueur]


def prevenir_jonathan(slug: str, titre: str, nom: str, section: str, avis: str, texte: str) -> None:
    url = f"{chat_site.URL_PLATEFORME}/propositions/{slug}"
    resume = AVIS.get(avis, avis) + (f" ({section})" if section else "")
    chat_site.publier_ntfy(f"{nom or 'Le client'} : {resume}", texte or AVIS.get(avis, ""), url, 5 if avis == "valide" else 4)
    destinataire = os.getenv("EMAIL_NOTIFICATION_LEADS", "")
    if not destinataire or not brevo_email.identifiants_configures():
        return
    try:
        corps = (f"<p><strong>{html.escape(nom or 'Le client')}</strong> a réagi à « {html.escape(titre)} » : "
                 f"{html.escape(resume)}.</p>")
        if texte:
            corps += ("<blockquote style='border-left:3px solid #1A73E8;margin:0;padding:8px 14px;white-space:pre-wrap'>"
                      f"{html.escape(texte)}</blockquote>")
        corps += f"<p><a href='{url}'>Voir et répondre dans Fiche Locale</a></p>"
        brevo_email.envoyer_email(destinataire, "Jonathan", f"Proposition : {nom or 'le client'} – {resume}", corps)
    except Exception:
        journal.exception("E-mail de réaction à une proposition non envoyé")


# --- Routes ---------------------------------------------------------------------------------------

def creer_routeur(templates, utilisateur_connecte, rediriger_si_non_connecte) -> APIRouter:
    routeur = APIRouter()

    # Page et API du client (publiques, lien secret) ---------------------------------------------

    @routeur.get("/proposition/{slug}", include_in_schema=False)
    def page_client(slug: str):
        fichier = fichier_proposition(slug)
        if not fichier:
            return Response("Proposition introuvable", status_code=404, headers=ENTETES)
        return HTMLResponse(fichier.read_text(encoding="utf-8"), headers=ENTETES)

    @routeur.get("/proposition/{slug}/{nom_fichier}", include_in_schema=False)
    def image_client(slug: str, nom_fichier: str):
        """Images de la proposition (visuels, simulations), rangées dans app/propositions/<slug>/."""
        chemin = DOSSIER / slug / nom_fichier
        if not fichier_proposition(slug) or not FICHIER_VALIDE.match(nom_fichier) or not chemin.is_file():
            return Response("Fichier introuvable", status_code=404, headers=ENTETES)
        type_mime = TYPES_IMAGES[nom_fichier.rsplit(".", 1)[1]]
        return FileResponse(chemin, media_type=type_mime, headers={**ENTETES, "Cache-Control": "public, max-age=3600"})

    @routeur.get("/api/proposition/{slug}/remarques", include_in_schema=False)
    def lire(slug: str, db: Session = Depends(obtenir_session)):
        if not fichier_proposition(slug):
            return JSONResponse({"erreur": "Proposition introuvable."}, status_code=404, headers=ENTETES)
        return JSONResponse({"remarques": [remarque_en_dict(r) for r in remarques_de(db, slug)]}, headers=ENTETES)

    @routeur.post("/api/proposition/{slug}/remarques", include_in_schema=False)
    async def ecrire(slug: str, request: Request, taches: BackgroundTasks, db: Session = Depends(obtenir_session)):
        fichier = fichier_proposition(slug)
        if not fichier:
            return JSONResponse({"erreur": "Proposition introuvable."}, status_code=404, headers=ENTETES)
        if chat_site.limite_depassee(f"proposition:{chat_site.adresse_ip(request)}", 40, 600):
            return JSONResponse({"erreur": "Trop d'envois d'un coup : réessayez dans quelques minutes."}, status_code=429, headers=ENTETES)
        donnees = await chat_site.lire_corps(request)
        if donnees.get("site_web"):  # piège à robots
            return JSONResponse({"remarques": []}, headers=ENTETES)
        avis = str(donnees.get("avis", ""))
        section = str(donnees.get("section", ""))
        texte = nettoyer(donnees.get("texte"), MAX_TEXTE)
        nom = nettoyer(donnees.get("nom"), 80)
        if avis not in AVIS or not SECTION_VALIDE.match(section):
            return JSONResponse({"erreur": "Envoi incomplet."}, status_code=400, headers=ENTETES)
        if avis in AVIS_AVEC_TEXTE and not texte:
            return JSONResponse({"erreur": "Écrivez votre remarque avant d'envoyer."}, status_code=400, headers=ENTETES)
        if db.query(RemarqueProposition).filter(RemarqueProposition.proposition == slug).count() >= 500:
            return JSONResponse({"erreur": "Trop de messages sur cette page : écrivez directement à Jonathan."}, status_code=400, headers=ENTETES)
        db.add(RemarqueProposition(proposition=slug, section=section, avis=avis, auteur="client", nom=nom, texte=texte))
        db.commit()
        taches.add_task(prevenir_jonathan, slug, titre_proposition(fichier), nom, section, avis, texte)
        return JSONResponse({"remarques": [remarque_en_dict(r) for r in remarques_de(db, slug)]}, headers=ENTETES)

    # Pages de Jonathan (connecté) ---------------------------------------------------------------

    @routeur.get("/propositions", response_class=HTMLResponse)
    def liste(request: Request, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        lignes = []
        for fichier in toutes_les_propositions():
            remarques = remarques_de(db, fichier.stem)
            clients = [r for r in remarques if r.auteur == "client"]
            lignes.append({"slug": fichier.stem, "titre": titre_proposition(fichier), "nombre": len(clients),
                           "non_lues": sum(1 for r in clients if not r.lu_le),
                           "validee": any(r.avis == "valide" for r in clients),
                           "derniere": chat_site.jour_heure_fr(remarques[-1].cree_le) if remarques else ""})
        return templates.TemplateResponse(request, "propositions_liste.html", {"propositions": lignes})

    @routeur.get("/propositions/{slug}", response_class=HTMLResponse)
    def detail(slug: str, request: Request, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        fichier = fichier_proposition(slug)
        if not fichier:
            return RedirectResponse("/propositions", status_code=303)
        remarques = remarques_de(db, slug)
        sections = {}
        for r in remarques:
            sections.setdefault(r.section, []).append({**remarque_en_dict(r), "nouvelle": r.auteur == "client" and not r.lu_le,
                                                       "libelle": AVIS.get(r.avis, "Réponse")})
        maintenant = datetime.utcnow()
        for r in remarques:
            if r.auteur == "client" and not r.lu_le:
                r.lu_le = maintenant
        db.commit()
        return templates.TemplateResponse(request, "propositions_detail.html", {
            "slug": slug, "titre": titre_proposition(fichier), "sections": sections,
            "lien": (liens_publics.adresse_partage() or chat_site.URL_PLATEFORME) + f"/proposition/{slug}"})

    @routeur.post("/propositions/{slug}/repondre")
    def repondre(slug: str, request: Request, section: str = Form(""), texte: str = Form(""), db: Session = Depends(obtenir_session)):
        if not utilisateur_connecte(request):
            return RedirectResponse("/login", status_code=303)
        texte = nettoyer(texte, MAX_TEXTE)
        if fichier_proposition(slug) and SECTION_VALIDE.match(section or "") and texte:
            db.add(RemarqueProposition(proposition=slug, section=section, avis="reponse", auteur="jonathan", nom="Jonathan", texte=texte,
                                       lu_le=datetime.utcnow()))
            db.commit()
        return RedirectResponse(f"/propositions/{slug}#s-{section}", status_code=303)

    @routeur.post("/propositions/{slug}/supprimer/{remarque_id}")
    def supprimer(slug: str, remarque_id: int, request: Request, db: Session = Depends(obtenir_session)):
        if not utilisateur_connecte(request):
            return RedirectResponse("/login", status_code=303)
        remarque = db.get(RemarqueProposition, remarque_id)
        if remarque and remarque.proposition == slug:
            db.delete(remarque)
            db.commit()
        return RedirectResponse(f"/propositions/{slug}", status_code=303)

    return routeur
