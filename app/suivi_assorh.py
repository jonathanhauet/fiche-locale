"""
Suivi AssoRH : le journal de bord de Jonathan pour Franck Laduche (client AssoRH), jour par jour.

- Page publique sans mot de passe, accessible par son lien secret (/assorh/<jeton>) : Franck y lit le journal et peut laisser
  une remarque sous chaque journee, ou une remarque generale.
- API protegee par une cle (en-tete X-Cle) : c'est par la que Claude ecrit les journees et lit les remarques de Franck.

Ni le jeton ni la cle ne sont dans le code : seules leurs empreintes SHA-256 y figurent. Les valeurs sont gardees hors du depot
(Desktop/AssoRH/suivi/acces-suivi.txt).
"""

import hashlib
import hmac
import json
import os
import re
from collections import defaultdict
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text
from sqlalchemy.orm import Session

from . import frequentation_assorh
from .database import Base, obtenir_session

EMPREINTE_JETON = "497273561af644db159d759ef7ae2371e2b76961cf27ba299431acc43c4dede5"
EMPREINTE_CLE = "075defcf40c8f0ba3ba7c6d65088fe459882c1069119de861bee293be8725823"
EMPREINTE_CLE_DEMOS = "cb9375b13419087e57320ddb94d2a8d9cfc4bc67d4a8dcdf7b1b9635dadd2fa7"   # cle de l'etape « Call API » du workflow Softr DEMO #01

ENTETES = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
THEMES = ("Configuration", "Site", "Contenus", "Publicité", "Prospection", "Témoignages", "Resofit", "Organisation")
AUTEURS = ("Franck", "Jonathan")
TAILLE_REMARQUE = 3000
MAX_REMARQUES_PAR_HEURE = 30                   # garde-fou si le lien circulait : au-dela, les nouvelles remarques sont ignorees
MAX_ACTIONS = 8
FORMAT_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
JOURS_SEMAINE = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")

routeur = APIRouter()
_templates = Jinja2Templates(directory=os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates"))


class JourSuiviAssoRH(Base):
    """Une journee du journal : un resume et quelques actions (liste JSON de {theme, texte})."""

    __tablename__ = "suivi_assorh_jours"

    id = Column(Integer, primary_key=True)
    date = Column(String(10), unique=True, nullable=False)     # AAAA-MM-JJ
    resume = Column(Text, default="")
    actions_json = Column(Text, default="[]")
    maj_le = Column(DateTime, default=datetime.utcnow)


class RemarqueSuiviAssoRH(Base):
    """Remarque laissee sur la page (par Franck en general) : rattachee a une journee, ou generale si `jour` est vide."""

    __tablename__ = "suivi_assorh_remarques"

    id = Column(Integer, primary_key=True)
    jour = Column(String(10), default="")
    auteur = Column(String, default="Franck")
    texte = Column(Text, nullable=False)
    cree_le = Column(DateTime, default=datetime.utcnow)


class TacheSuiviAssoRH(Base):
    """Petite tache confiee a Franck (ajoutee par l'API a la demande de Jonathan) : Franck la coche sur la page quand c'est fait."""

    __tablename__ = "suivi_assorh_taches"

    id = Column(Integer, primary_key=True)
    jour = Column(String(10), default="")                      # journee a laquelle la demande a ete faite
    texte = Column(Text, nullable=False)
    faite = Column(Boolean, default=False)
    faite_le = Column(DateTime, nullable=True)
    cree_le = Column(DateTime, default=datetime.utcnow)


class AvisPubSuiviAssoRH(Base):
    """Onglet Publicités : l'avis de Franck sur une pub (« valide » ou « a-revoir »), une ligne par pub du catalogue."""
    __tablename__ = "suivi_assorh_avis_pubs"

    id = Column(Integer, primary_key=True)
    pub_id = Column(String, unique=True, nullable=False)
    avis = Column(String, default="")
    maj_le = Column(DateTime, default=datetime.utcnow)


class DemandePubSuiviAssoRH(Base):
    """Onglet Publicités : une demande de modification de Franck sur une pub (« changer tel mot »…), que Jonathan marque comme faite."""
    __tablename__ = "suivi_assorh_demandes_pubs"

    id = Column(Integer, primary_key=True)
    pub_id = Column(String, nullable=False, index=True)
    texte = Column(Text, nullable=False)
    faite = Column(Boolean, default=False)
    faite_le = Column(DateTime, nullable=True)
    cree_le = Column(DateTime, default=datetime.utcnow)


class DemandeReseauSuiviAssoRH(Base):
    """Onglet Réseaux sociaux : une modification suggérée par Franck sur une publication à venir (demande de Jonathan, 07/12/2026).
    cible = « reseau:id » d'une ligne de la publication (PostLinkedInProgramme, PostMetaProgramme ou PostInstagramProgramme)."""
    __tablename__ = "suivi_assorh_demandes_reseaux"

    id = Column(Integer, primary_key=True)
    cible = Column(String, nullable=False, index=True)
    quand = Column(String, default="")               # date de la publication, telle qu'affichée
    extrait = Column(String, default="")             # début du texte de la publication
    texte = Column(Text, nullable=False)
    pause = Column(Boolean, default=False)           # la publication a été mise en pause par la demande
    faite = Column(Boolean, default=False)
    faite_le = Column(DateTime, nullable=True)
    cree_le = Column(DateTime, default=datetime.utcnow)


class DemandeDemoAssoRH(Base):
    """Une demande de démo envoyée sur assorh.fr/demo, signalée par le workflow Softr « DEMO #01 » (étape Call API).
    Aucune donnée personnelle : ni nom, ni e-mail, ni téléphone, ni nom d'association. Seulement la date, la provenance (utm)
    et le secteur, pour compter les demandes sur la page de Franck (demande de Jonathan, 06/12/2026)."""
    __tablename__ = "suivi_assorh_demandes_demo"

    id = Column(Integer, primary_key=True)
    recu_le = Column(DateTime, default=datetime.utcnow, index=True)
    date_envoi = Column(String, default="")          # champ « date » envoyé par le formulaire (sert à ignorer un doublon)
    source = Column(String, default="")
    medium = Column(String, default="")
    campagne = Column(String, default="")
    secteur = Column(String, default="")
    test = Column(Boolean, default=False)            # demande d'essai (« test » dans le nom de l'association) : jamais comptée


# ---------- outils

def _correspond(valeur: str, empreinte: str) -> bool:
    return hmac.compare_digest(hashlib.sha256((valeur or "").encode()).hexdigest(), empreinte)


def _date_valide(valeur: str) -> bool:
    if not valeur or not FORMAT_DATE.fullmatch(valeur):
        return False
    try:
        date.fromisoformat(valeur)
    except ValueError:
        return False
    return True


def libelle_jour(iso: str) -> str:
    """« Mardi 10 novembre » (l'annee seulement si ce n'est pas l'annee en cours)."""
    d = date.fromisoformat(iso)
    texte = f"{JOURS_SEMAINE[d.weekday()]} {d.day}{'er' if d.day == 1 else ''} {MOIS[d.month - 1]}"
    if d.year != date.today().year:
        texte += f" {d.year}"
    return texte[0].upper() + texte[1:]


def libelle_moment(quand: datetime) -> str:
    """Heure de Paris approximative (UTC+1 l'hiver, UTC+2 l'ete) : suffisant pour dater une remarque."""
    ete = 3 < quand.month < 11
    local = quand + timedelta(hours=2 if ete else 1)
    return f"{local.day} {MOIS[local.month - 1]} à {local.hour}h{local.minute:02d}"


def _actions(jour: JourSuiviAssoRH) -> list:
    try:
        valeur = json.loads(jour.actions_json or "[]")
    except ValueError:
        return []
    return [a for a in valeur if isinstance(a, dict) and a.get("texte")]


def _remarque_json(r: RemarqueSuiviAssoRH) -> dict:
    return {"id": r.id, "jour": r.jour or "", "auteur": r.auteur, "texte": r.texte, "cree_le": r.cree_le.isoformat() if r.cree_le else ""}


def _tache_json(t: TacheSuiviAssoRH) -> dict:
    return {"id": t.id, "jour": t.jour or "", "texte": t.texte, "faite": bool(t.faite),
            "faite_le": t.faite_le.isoformat() if t.faite_le else "", "cree_le": t.cree_le.isoformat() if t.cree_le else ""}


def taches_pour_page(db: Session) -> list:
    """Taches a faire d'abord (les plus anciennes en premier), puis les 10 dernieres faites."""
    a_faire = db.query(TacheSuiviAssoRH).filter(TacheSuiviAssoRH.faite.isnot(True)).order_by(TacheSuiviAssoRH.cree_le, TacheSuiviAssoRH.id).all()
    faites = db.query(TacheSuiviAssoRH).filter(TacheSuiviAssoRH.faite.is_(True)).order_by(TacheSuiviAssoRH.faite_le.desc(), TacheSuiviAssoRH.id.desc()).limit(10).all()
    return [{
        "id": t.id, "texte": t.texte, "faite": bool(t.faite),
        "libelle": f"Demandé le {libelle_jour(t.jour).lower()}" if _date_valide(t.jour or "") else "",
        "faite_quand": libelle_moment(t.faite_le) if t.faite_le else "",
    } for t in a_faire + faites]


def _introuvable():
    return HTMLResponse("Page introuvable.", status_code=404, headers=ENTETES)


# ---------- page de Franck

@routeur.get("/assorh/{jeton}", response_class=HTMLResponse)
def page_suivi(jeton: str, request: Request, db: Session = Depends(obtenir_session)):
    """Journal jour par jour, du plus recent au plus ancien, avec les remarques sous chaque journee."""
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    remarques = defaultdict(list)
    for r in db.query(RemarqueSuiviAssoRH).order_by(RemarqueSuiviAssoRH.cree_le, RemarqueSuiviAssoRH.id).all():
        remarques[r.jour or ""].append({"auteur": r.auteur, "texte": r.texte, "quand": libelle_moment(r.cree_le) if r.cree_le else ""})
    jours = [{
        "date": j.date, "libelle": libelle_jour(j.date), "resume": j.resume or "", "actions": _actions(j), "remarques": remarques.get(j.date, []),
    } for j in db.query(JourSuiviAssoRH).order_by(JourSuiviAssoRH.date.desc()).all()]
    taches = taches_pour_page(db)
    return _templates.TemplateResponse(request, "suivi_assorh.html", {
        "jeton": jeton, "jours": jours, "generales": remarques.get("", []), "auteurs": AUTEURS,
        "maj": jours[0]["libelle"] if jours else "", "taches": taches, "nb_a_faire": sum(1 for t in taches if not t["faite"]),
    }, headers=ENTETES)


@routeur.get("/assorh/{jeton}/frequentation", response_class=HTMLResponse)
def page_frequentation(jeton: str, request: Request, db: Session = Depends(obtenir_session)):
    """Onglet « Fréquentation du site » : chiffres GA4 et Search Console gardés en base, relus en arrière-plan s'ils sont périmés."""
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    donnees, _ = frequentation_assorh.donnees_en_cache(db)
    relance = frequentation_assorh.relancer_si_perime(db)
    return _templates.TemplateResponse(request, "suivi_assorh_frequentation.html", {
        "jeton": jeton, "onglet": "frequentation", "v": frequentation_assorh.vue(donnees), "chargement": relance and not donnees,
        "demos": demandes_demo_pour_page(db),
    }, headers=ENTETES)


# ---------- onglet « Réseaux sociaux » : les publications LinkedIn / Facebook / Instagram programmees dans Fiche Locale pour AssoRH
# Lues en base a chaque ouverture : une publication programmee ensuite apparait sans rien faire (demande de Jonathan, 04/12/2026).
# La lecture est fournie par main.py (FOURNISSEUR_RESEAUX), ou se trouvent les files de publication, pour eviter un import circulaire.

FOURNISSEUR_RESEAUX = None
# Demande de modification de Franck sur une publication a venir : fonction (db, carte, texte) -> True si mise en pause, fournie par main.py.
FOURNISSEUR_DEMANDE_RESEAUX = None
MAX_DEMANDES_RESEAUX_PAR_HEURE = 20


def _reseaux(db: Session) -> dict:
    return FOURNISSEUR_RESEAUX(db) if FOURNISSEUR_RESEAUX else {"a_venir": [], "publiees": []}


@routeur.get("/assorh/{jeton}/reseaux", response_class=HTMLResponse)
def page_reseaux(jeton: str, request: Request, db: Session = Depends(obtenir_session)):
    """Onglet « Réseaux sociaux » : publications a venir (chacune avec les modifications suggerees par Franck), puis les dernieres publiees."""
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    donnees = _reseaux(db)
    demandes = defaultdict(list)
    for d in db.query(DemandeReseauSuiviAssoRH).order_by(DemandeReseauSuiviAssoRH.cree_le, DemandeReseauSuiviAssoRH.id).all():
        demandes[d.cible].append({"texte": d.texte, "faite": bool(d.faite), "quand": libelle_moment(d.cree_le) if d.cree_le else "",
                                  "faite_quand": libelle_moment(d.faite_le) if d.faite_le else ""})
    a_venir = [dict(c, demandes=[d for cible in c.get("cibles", []) for d in demandes.get(cible, [])]) for c in donnees["a_venir"]]
    return _templates.TemplateResponse(request, "suivi_assorh_reseaux.html", {
        "jeton": jeton, "onglet": "reseaux", "a_venir": a_venir, "publiees": donnees["publiees"],
    }, headers=ENTETES)


@routeur.post("/assorh/{jeton}/reseaux/demande")
def demander_modif_reseau(jeton: str, cible: str = Form(""), texte: str = Form(""), db: Session = Depends(obtenir_session)):
    """Franck suggere une modification d'une publication a venir : enregistree ici, puis pause et notification (main.py)."""
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    texte = (texte or "").strip()[:TAILLE_DEMANDE]
    carte = next((c for c in _reseaux(db)["a_venir"] if cible in c.get("cibles", [])), None)
    recentes = db.query(DemandeReseauSuiviAssoRH).filter(DemandeReseauSuiviAssoRH.cree_le >= datetime.utcnow() - timedelta(hours=1)).count()
    if texte and carte and recentes < MAX_DEMANDES_RESEAUX_PAR_HEURE:
        demande = DemandeReseauSuiviAssoRH(cible=carte["cible"], quand=carte.get("quand", ""), extrait=" ".join(carte.get("texte", "").split())[:160], texte=texte)
        db.add(demande)
        db.commit()
        if FOURNISSEUR_DEMANDE_RESEAUX:
            demande.pause = bool(FOURNISSEUR_DEMANDE_RESEAUX(db, carte, texte))
            db.commit()
    ancre = f"#post-{carte['cible'].replace(':', '-')}" if carte else ""
    return RedirectResponse(f"/assorh/{jeton}/reseaux{ancre}", status_code=303, headers=ENTETES)


# ---------- onglet « Publicités » : les pubs preparees pour Franck (fichiers exportes par AssoRH/pubs/exporter_pour_suivi.py)

DOSSIER_PUBS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assorh_pubs")
AVIS_PUBS = {"valide": "Validée", "a-revoir": "À revoir"}
TAILLE_DEMANDE = 2000
MAX_DEMANDES_PAR_HEURE = 30
_cache_catalogues = {}                          # chemin -> (mtime, contenu)


def _catalogue(dossier: str, vide: dict) -> dict:
    """Contenu de catalogue.json, relu seulement si le fichier a change."""
    chemin = os.path.join(dossier, "catalogue.json")
    try:
        mtime = os.path.getmtime(chemin)
    except OSError:
        return vide
    if _cache_catalogues.get(chemin, (None,))[0] != mtime:
        with open(chemin, encoding="utf-8") as f:
            _cache_catalogues[chemin] = (mtime, json.load(f))
    return _cache_catalogues[chemin][1]


def catalogue_pubs() -> dict:
    """Catalogue des pubs (series -> pubs -> formats)."""
    return _catalogue(DOSSIER_PUBS, {"series": []})


def _pubs(catalogue: dict) -> list:
    return [p for s in catalogue.get("series", []) for p in s.get("pubs", [])]


def _fichiers_pubs(catalogue: dict) -> set:
    """Seuls les fichiers cites par le catalogue sont servis."""
    fichiers = set()
    for p in _pubs(catalogue):
        for f in p.get("formats", []):
            fichiers.update(x for x in (f.get("fichier"), f.get("affiche"), f.get("pdf")) if x)
            fichiers.update(f.get("pages", []))
    return fichiers


def _demande_json(d: DemandePubSuiviAssoRH) -> dict:
    return {"id": d.id, "pub_id": d.pub_id, "texte": d.texte, "faite": bool(d.faite),
            "faite_le": d.faite_le.isoformat() if d.faite_le else "", "cree_le": d.cree_le.isoformat() if d.cree_le else ""}


def _avis_et_demandes(db: Session) -> tuple:
    """Avis et demandes de modification de Franck, ranges par identifiant (pubs et documents partagent les memes tables)."""
    avis = {a.pub_id: a.avis for a in db.query(AvisPubSuiviAssoRH).all()}
    demandes = defaultdict(list)
    for d in db.query(DemandePubSuiviAssoRH).order_by(DemandePubSuiviAssoRH.cree_le, DemandePubSuiviAssoRH.id).all():
        demandes[d.pub_id].append({"texte": d.texte, "faite": bool(d.faite), "quand": libelle_moment(d.cree_le) if d.cree_le else "",
                                   "faite_quand": libelle_moment(d.faite_le) if d.faite_le else ""})
    return avis, demandes


def _servir_fichier(dossier: str, chemin: str, autorises: set):
    """Un fichier cite par le catalogue, et rien d'autre (derriere le lien secret, comme la page)."""
    if chemin not in autorises:
        return _introuvable()
    complet = os.path.realpath(os.path.join(dossier, chemin))
    if not complet.startswith(os.path.realpath(dossier) + os.sep) or not os.path.isfile(complet):
        return _introuvable()
    entetes = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "private, max-age=86400", "Referrer-Policy": "no-referrer"}
    if complet.endswith(".html"):                # apercu d'une page : aucun script, pas d'acces au reste du site
        entetes["Content-Security-Policy"] = "sandbox allow-popups allow-popups-to-escape-sandbox"
    return FileResponse(complet, media_type=TYPES_FICHIERS.get(os.path.splitext(complet)[1]), headers=entetes)


@routeur.get("/assorh/{jeton}/pubs", response_class=HTMLResponse)
def page_pubs(jeton: str, request: Request, db: Session = Depends(obtenir_session)):
    """Onglet « Publicités » : toutes les pubs, avec pour chacune l'avis de Franck et ses demandes de modification."""
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    catalogue = catalogue_pubs()
    avis, demandes = _avis_et_demandes(db)
    series = [dict(s, pubs=[dict(p, avis=avis.get(p["id"], ""), demandes=demandes.get(p["id"], [])) for p in s.get("pubs", [])])
              for s in catalogue.get("series", [])]
    toutes = [p for s in series for p in s["pubs"]]
    return _templates.TemplateResponse(request, "suivi_assorh_pubs.html", {
        "jeton": jeton, "onglet": "pubs", "series": series, "libelles_avis": AVIS_PUBS, "total": len(toutes),
        "nb_valides": sum(1 for p in toutes if p["avis"] == "valide"), "nb_a_revoir": sum(1 for p in toutes if p["avis"] == "a-revoir"),
        "nb_demandes": sum(1 for p in toutes for d in p["demandes"] if not d["faite"]),
    }, headers=ENTETES)


@routeur.get("/assorh/{jeton}/pubs/f/{chemin:path}")
def fichier_pub(jeton: str, chemin: str):
    """Image, video ou PDF d'une pub (derriere le lien secret, comme la page)."""
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    return _servir_fichier(DOSSIER_PUBS, chemin, _fichiers_pubs(catalogue_pubs()))


# ---------- onglet « Documents » : page creche et documents a offrir (fichiers exportes par AssoRH/aimants/exporter_pour_suivi.py)

DOSSIER_DOCUMENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assorh_documents")
AVIS_DOCUMENTS = {"valide": "Validé", "a-revoir": "À revoir"}
TYPES_FICHIERS = {".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".webp": "image/webp",
                  ".pdf": "application/pdf", ".html": "text/html"}


def catalogue_documents() -> dict:
    return _catalogue(DOSSIER_DOCUMENTS, {"version": "", "page": None, "documents": []})


def _documents(catalogue: dict) -> list:
    """La page a relire puis les documents : tout ce que Franck peut valider dans cet onglet."""
    return ([catalogue["page"]] if catalogue.get("page") else []) + catalogue.get("documents", [])


def _fichiers_documents(catalogue: dict) -> set:
    fichiers = set()
    for d in _documents(catalogue):
        fichiers.update(x for x in (d.get("apercu"), d.get("pdf"), d.get("excel")) if x)
        fichiers.update(d.get("pages", []))
        fichiers.update(v["fichier"] for v in d.get("visuels", []))
    return fichiers


def _retour_avis(jeton: str, pub_id: str) -> RedirectResponse:
    """Retour a l'onglet d'ou vient l'avis ou la demande."""
    onglet = "documents" if pub_id in {d["id"] for d in _documents(catalogue_documents())} else "pubs"
    return RedirectResponse(f"/assorh/{jeton}/{onglet}#pub-{pub_id}", status_code=303, headers=ENTETES)


def _titres_a_valider() -> dict:
    return {p["id"]: p.get("titre", "") for p in _pubs(catalogue_pubs()) + _documents(catalogue_documents())}


@routeur.get("/assorh/{jeton}/documents", response_class=HTMLResponse)
def page_documents(jeton: str, request: Request, db: Session = Depends(obtenir_session)):
    """Onglet « Documents » (demande de Jonathan, 27/12/2026) : apercu de la page creche et documents a offrir, a valider par Franck."""
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    catalogue = catalogue_documents()
    avis, demandes = _avis_et_demandes(db)
    tous = [dict(d, avis=avis.get(d["id"], ""), demandes=demandes.get(d["id"], [])) for d in _documents(catalogue)]
    return _templates.TemplateResponse(request, "suivi_assorh_documents.html", {
        "jeton": jeton, "onglet": "documents", "version": catalogue.get("version", ""), "libelles_avis": AVIS_DOCUMENTS,
        "page_site": next((d for d in tous if d.get("apercu")), None), "documents": [d for d in tous if not d.get("apercu")],
    }, headers=ENTETES)


@routeur.get("/assorh/{jeton}/documents/f/{chemin:path}")
def fichier_document(jeton: str, chemin: str):
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    return _servir_fichier(DOSSIER_DOCUMENTS, chemin, _fichiers_documents(catalogue_documents()))


@routeur.post("/assorh/{jeton}/pubs/avis")
def donner_avis_pub(jeton: str, pub_id: str = Form(""), avis: str = Form(""), db: Session = Depends(obtenir_session)):
    """Franck valide une pub, la met « à revoir », ou retire son choix (avis vide)."""
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    if pub_id in _titres_a_valider():
        ligne = db.query(AvisPubSuiviAssoRH).filter_by(pub_id=pub_id).first()
        if avis in AVIS_PUBS:
            if not ligne:
                ligne = AvisPubSuiviAssoRH(pub_id=pub_id)
                db.add(ligne)
            ligne.avis, ligne.maj_le = avis, datetime.utcnow()
        elif ligne:
            db.delete(ligne)
        db.commit()
    return _retour_avis(jeton, pub_id)


@routeur.post("/assorh/{jeton}/pubs/demande")
def demander_modif_pub(jeton: str, pub_id: str = Form(""), texte: str = Form(""), db: Session = Depends(obtenir_session)):
    """Franck demande une modification sur une pub (« remplacer tel mot par… »)."""
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    texte = (texte or "").strip()[:TAILLE_DEMANDE]
    recentes = db.query(DemandePubSuiviAssoRH).filter(DemandePubSuiviAssoRH.cree_le >= datetime.utcnow() - timedelta(hours=1)).count()
    if texte and pub_id in _titres_a_valider() and recentes < MAX_DEMANDES_PAR_HEURE:
        db.add(DemandePubSuiviAssoRH(pub_id=pub_id, texte=texte))
        db.commit()
    return _retour_avis(jeton, pub_id)


@routeur.post("/assorh/{jeton}/tache/{tache_id}")
def cocher_tache(jeton: str, tache_id: int, db: Session = Depends(obtenir_session)):
    """Franck coche (ou decoche) une tache."""
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    tache = db.get(TacheSuiviAssoRH, tache_id)
    if tache:
        tache.faite = not tache.faite
        tache.faite_le = datetime.utcnow() if tache.faite else None
        db.commit()
    return RedirectResponse(f"/assorh/{jeton}#a-faire", status_code=303, headers=ENTETES)


@routeur.post("/assorh/{jeton}/remarque")
def ajouter_remarque(jeton: str, texte: str = Form(""), jour: str = Form(""), auteur: str = Form("Franck"), db: Session = Depends(obtenir_session)):
    if not _correspond(jeton, EMPREINTE_JETON):
        return _introuvable()
    texte = (texte or "").strip()[:TAILLE_REMARQUE]
    jour = jour if _date_valide(jour) else ""
    auteur = auteur if auteur in AUTEURS else "Franck"
    recentes = db.query(RemarqueSuiviAssoRH).filter(RemarqueSuiviAssoRH.cree_le >= datetime.utcnow() - timedelta(hours=1)).count()
    if texte and recentes < MAX_REMARQUES_PAR_HEURE:
        db.add(RemarqueSuiviAssoRH(jour=jour, auteur=auteur, texte=texte))
        db.commit()
    ancre = f"#jour-{jour}" if jour else "#remarques"
    return RedirectResponse(f"/assorh/{jeton}{ancre}", status_code=303, headers=ENTETES)


# ---------- API (Claude)

def _cle_valide(request: Request) -> bool:
    return _correspond(request.headers.get("x-cle", ""), EMPREINTE_CLE)


def _refus():
    return JSONResponse({"erreur": "introuvable"}, status_code=404, headers=ENTETES)


@routeur.get("/api/assorh/journal")
def api_journal(request: Request, db: Session = Depends(obtenir_session)):
    """Tout le journal et toutes les remarques (pour relire ce que Franck a ecrit)."""
    if not _cle_valide(request):
        return _refus()
    jours = [{"date": j.date, "resume": j.resume or "", "actions": _actions(j)} for j in db.query(JourSuiviAssoRH).order_by(JourSuiviAssoRH.date.desc()).all()]
    remarques = [_remarque_json(r) for r in db.query(RemarqueSuiviAssoRH).order_by(RemarqueSuiviAssoRH.cree_le, RemarqueSuiviAssoRH.id).all()]
    taches = [_tache_json(t) for t in db.query(TacheSuiviAssoRH).order_by(TacheSuiviAssoRH.cree_le, TacheSuiviAssoRH.id).all()]
    return JSONResponse({"jours": jours, "remarques": remarques, "taches": taches}, headers=ENTETES)


@routeur.get("/api/assorh/frequentation")
def api_frequentation(request: Request, db: Session = Depends(obtenir_session)):
    """Derniers chiffres gardés (avec le détail des erreurs éventuelles, que la page de Franck n'affiche pas)."""
    if not _cle_valide(request):
        return _refus()
    donnees, maj_le = frequentation_assorh.donnees_en_cache(db)
    return JSONResponse({"maj_le": maj_le.isoformat() if maj_le else "", "donnees": donnees}, headers=ENTETES)


@routeur.get("/api/assorh/pubs")
def api_pubs(request: Request, db: Session = Depends(obtenir_session)):
    """Avis de Franck et demandes de modification, pour chaque pub et chaque document (avec son titre)."""
    if not _cle_valide(request):
        return _refus()
    titres = _titres_a_valider()
    avis = {a.pub_id: {"avis": a.avis, "maj_le": a.maj_le.isoformat() if a.maj_le else ""} for a in db.query(AvisPubSuiviAssoRH).all()}
    demandes = [dict(_demande_json(d), titre=titres.get(d.pub_id, ""))
                for d in db.query(DemandePubSuiviAssoRH).order_by(DemandePubSuiviAssoRH.cree_le, DemandePubSuiviAssoRH.id).all()]
    pubs = [{"id": i, "titre": t, **avis.get(i, {"avis": "", "maj_le": ""})} for i, t in titres.items()]
    return JSONResponse({"pubs": pubs, "demandes": demandes}, headers=ENTETES)


@routeur.post("/api/assorh/pubs/demandes/{demande_id}")
async def api_marquer_demande(demande_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Jonathan marque une demande de modification comme faite : {"faite": true} (false pour la rouvrir)."""
    if not _cle_valide(request):
        return _refus()
    try:
        corps = await request.json()
    except ValueError:
        corps = {}
    demande = db.get(DemandePubSuiviAssoRH, demande_id)
    if not demande:
        return JSONResponse({"erreur": "demande introuvable"}, status_code=404, headers=ENTETES)
    demande.faite = bool((corps or {}).get("faite", True)) if isinstance(corps, dict) else True
    demande.faite_le = datetime.utcnow() if demande.faite else None
    db.commit()
    return JSONResponse({"ok": True, "demande": _demande_json(demande)}, headers=ENTETES)


def _demande_reseau_json(d: DemandeReseauSuiviAssoRH) -> dict:
    return {"id": d.id, "cible": d.cible, "quand": d.quand, "extrait": d.extrait, "texte": d.texte, "pause": bool(d.pause), "faite": bool(d.faite),
            "faite_le": d.faite_le.isoformat() if d.faite_le else "", "cree_le": d.cree_le.isoformat() if d.cree_le else ""}


@routeur.get("/api/assorh/reseaux/demandes")
def api_demandes_reseaux(request: Request, db: Session = Depends(obtenir_session)):
    """Modifications suggérées par Franck sur les publications à venir."""
    if not _cle_valide(request):
        return _refus()
    demandes = db.query(DemandeReseauSuiviAssoRH).order_by(DemandeReseauSuiviAssoRH.cree_le, DemandeReseauSuiviAssoRH.id).all()
    return JSONResponse({"demandes": [_demande_reseau_json(d) for d in demandes]}, headers=ENTETES)


@routeur.post("/api/assorh/reseaux/demandes/{demande_id}")
async def api_marquer_demande_reseau(demande_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Jonathan marque une modification suggérée comme faite : {"faite": true} (false pour la rouvrir)."""
    if not _cle_valide(request):
        return _refus()
    try:
        corps = await request.json()
    except ValueError:
        corps = {}
    demande = db.get(DemandeReseauSuiviAssoRH, demande_id)
    if not demande:
        return JSONResponse({"erreur": "demande introuvable"}, status_code=404, headers=ENTETES)
    demande.faite = bool(corps.get("faite", True)) if isinstance(corps, dict) else True
    demande.faite_le = datetime.utcnow() if demande.faite else None
    db.commit()
    return JSONResponse({"ok": True, "demande": _demande_reseau_json(demande)}, headers=ENTETES)


# ---------- demandes de démo : signalées par Softr, comptées sur l'onglet « Fréquentation du site »

MAX_DEMOS_PAR_HEURE = 60
TEST_ASSOCIATION = re.compile(r"\btest", re.IGNORECASE)
ORIGINES = (
    (("linkedin", "lnkd"), "LinkedIn"),
    (("facebook", "instagram", "meta", "fb", "ig"), "Facebook / Instagram"),
    (("google", "adwords", "gads"), "Google"),
    (("brevo", "newsletter", "email", "e-mail", "mail"), "E-mail"),
)
PAYANT = ("cpc", "ppc", "paid", "paid_social", "paidsocial", "ads", "ad", "pub", "sponsored")


def _texte_court(valeur, taille: int = 120) -> str:
    return re.sub(r"\s+", " ", str(valeur or "")).strip()[:taille]


def _utm_de_la_page(page: str) -> dict:
    from urllib.parse import parse_qs, urlsplit
    try:
        requete = parse_qs(urlsplit(page or "").query)
    except ValueError:
        return {}
    return {cle: (requete.get(cle) or [""])[0] for cle in ("utm_source", "utm_medium", "utm_campaign")}


def origine_demande(source: str, medium: str) -> str:
    """Libellé lisible par Franck : « LinkedIn (pub) », « Google », « Sans lien de suivi »…"""
    src, med = (source or "").strip().lower(), (medium or "").strip().lower()
    if not src:
        return "Sans lien de suivi"
    morceaux = set(re.split(r"[^a-z0-9]+", src))
    nom = next((libelle for mots, libelle in ORIGINES if any(m in morceaux or (len(m) > 3 and m in src) for m in mots)), src[:40].capitalize())
    return f"{nom} (pub)" if med in PAYANT or med.startswith("paid") else nom


@routeur.post("/api/assorh/demandes-demo")
async def api_recevoir_demande_demo(request: Request, db: Session = Depends(obtenir_session)):
    """Appelée par le workflow Softr DEMO #01 à chaque demande. En-tête X-Cle-Demos. Corps JSON (ou formulaire) :
    date, secteur, utm_source, utm_medium, utm_campaign, page (adresse complète, dont on lit les utm s'ils manquent),
    association (sert uniquement à repérer une demande d'essai, jamais gardée). Tout autre champ est ignoré."""
    if not _correspond(request.headers.get("x-cle-demos", ""), EMPREINTE_CLE_DEMOS):
        return _refus()
    try:
        corps = await request.json()
    except ValueError:
        try:
            corps = dict(await request.form())
        except Exception:
            corps = {}
    if not isinstance(corps, dict):
        corps = {}
    une_heure = datetime.utcnow() - timedelta(hours=1)
    if db.query(DemandeDemoAssoRH).filter(DemandeDemoAssoRH.recu_le >= une_heure).count() >= MAX_DEMOS_PAR_HEURE:
        return JSONResponse({"ok": False, "erreur": "trop de demandes"}, status_code=429, headers=ENTETES)
    utm = _utm_de_la_page(str(corps.get("page") or ""))
    champ = lambda cle: _texte_court(corps.get(cle) or utm.get(cle))
    date_envoi = _texte_court(corps.get("date"), 40)
    source, medium, campagne = champ("utm_source"), champ("utm_medium"), champ("utm_campaign")
    if date_envoi and db.query(DemandeDemoAssoRH).filter_by(date_envoi=date_envoi, source=source).first():
        return JSONResponse({"ok": True, "doublon": True}, headers=ENTETES)
    demande = DemandeDemoAssoRH(date_envoi=date_envoi, source=source, medium=medium, campagne=campagne,
                                secteur=_texte_court(corps.get("secteur"), 60),
                                test=bool(TEST_ASSOCIATION.search(str(corps.get("association") or ""))))
    db.add(demande)
    db.commit()
    return JSONResponse({"ok": True, "id": demande.id, "test": demande.test}, headers=ENTETES)


@routeur.get("/api/assorh/demandes-demo")
def api_lister_demandes_demo(request: Request, db: Session = Depends(obtenir_session)):
    """Pour Jonathan (X-Cle) : toutes les demandes reçues, essais compris."""
    if not _cle_valide(request):
        return _refus()
    return JSONResponse({"demandes": [{"id": d.id, "recu_le": d.recu_le.isoformat() if d.recu_le else "", "date": d.date_envoi,
                                       "source": d.source, "medium": d.medium, "campagne": d.campagne, "secteur": d.secteur,
                                       "origine": origine_demande(d.source, d.medium), "test": d.test}
                                      for d in db.query(DemandeDemoAssoRH).order_by(DemandeDemoAssoRH.recu_le.desc()).all()]}, headers=ENTETES)


@routeur.post("/api/assorh/demandes-demo/{demande_id}")
async def api_marquer_demande_demo(demande_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Pour Jonathan (X-Cle) : {"test": true} écarte une demande d'essai du compteur (false pour la remettre)."""
    if not _cle_valide(request):
        return _refus()
    try:
        corps = await request.json()
    except ValueError:
        corps = {}
    demande = db.get(DemandeDemoAssoRH, demande_id)
    if not demande:
        return JSONResponse({"erreur": "demande introuvable"}, status_code=404, headers=ENTETES)
    demande.test = bool(corps.get("test", True)) if isinstance(corps, dict) else True
    db.commit()
    return JSONResponse({"ok": True, "test": demande.test}, headers=ENTETES)


def demandes_demo_pour_page(db: Session, maintenant: datetime = None) -> dict:
    """Bloc « Demandes de démo » de l'onglet Fréquentation : 28 derniers jours, 28 d'avant, total, provenance, secteurs."""
    maintenant = maintenant or datetime.utcnow()
    debut, debut_prec = maintenant - timedelta(days=28), maintenant - timedelta(days=56)
    toutes = db.query(DemandeDemoAssoRH).filter(DemandeDemoAssoRH.test.is_(False)).order_by(DemandeDemoAssoRH.recu_le).all()
    recentes = [d for d in toutes if d.recu_le and d.recu_le >= debut]
    precedentes = [d for d in toutes if d.recu_le and debut_prec <= d.recu_le < debut]

    def repartition(liste, nommer):
        compte = defaultdict(int)
        for d in liste:
            compte[nommer(d)] += 1
        maxi = max(compte.values(), default=0) or 1
        return [{"nom": nom, "valeur": n, "largeur": max(2, round(100 * n / maxi))}
                for nom, n in sorted(compte.items(), key=lambda x: (-x[1], x[0]))]

    paris = lambda quand: (quand + timedelta(hours=1)).date().isoformat()          # heure d'hiver : suffit pour un jour
    derniere = toutes[-1].recu_le if toutes else None
    return {
        "nb": len(recentes), "nb_prec": len(precedentes), "total": len(toutes),
        "evo": frequentation_assorh.evolution(len(recentes), len(precedentes)) if precedentes or recentes else None,
        "derniere": libelle_jour(paris(derniere)) if derniere else "",
        "origines": repartition(recentes, lambda d: origine_demande(d.source, d.medium)),
        "secteurs": repartition([d for d in recentes if d.secteur], lambda d: d.secteur.capitalize()),
    }


@routeur.post("/api/assorh/frequentation/rafraichir")
def api_rafraichir_frequentation(request: Request, db: Session = Depends(obtenir_session)):
    """Relit tout de suite Google Analytics et la Search Console."""
    if not _cle_valide(request):
        return _refus()
    return JSONResponse(frequentation_assorh.rafraichir(db), headers=ENTETES)


@routeur.post("/api/assorh/taches")
async def api_ajouter_tache(request: Request, db: Session = Depends(obtenir_session)):
    """Tache pour Franck : {"texte": "...", "jour": "AAAA-MM-JJ"} (jour de la demande, aujourd'hui par defaut)."""
    if not _cle_valide(request):
        return _refus()
    try:
        corps = await request.json()
    except ValueError:
        return JSONResponse({"erreur": "corps JSON attendu"}, status_code=400)
    texte = str((corps or {}).get("texte") or "").strip()[:600] if isinstance(corps, dict) else ""
    if not texte:
        return JSONResponse({"erreur": "texte vide"}, status_code=400)
    jour = corps.get("jour") if _date_valide(corps.get("jour") or "") else date.today().isoformat()
    tache = TacheSuiviAssoRH(jour=jour, texte=texte)
    db.add(tache)
    db.commit()
    return JSONResponse({"ok": True, "tache": _tache_json(tache)}, headers=ENTETES)


@routeur.delete("/api/assorh/taches/{tache_id}")
def api_supprimer_tache(tache_id: int, request: Request, db: Session = Depends(obtenir_session)):
    if not _cle_valide(request):
        return _refus()
    nb = db.query(TacheSuiviAssoRH).filter_by(id=tache_id).delete()
    db.commit()
    return JSONResponse({"ok": True, "supprimes": nb}, headers=ENTETES)


@routeur.put("/api/assorh/jours/{date_jour}")
async def api_ecrire_jour(date_jour: str, request: Request, db: Session = Depends(obtenir_session)):
    """Cree ou remplace la journee : {"resume": "...", "actions": [{"theme": "...", "texte": "..."}]}."""
    if not _cle_valide(request):
        return _refus()
    if not _date_valide(date_jour):
        return JSONResponse({"erreur": "date attendue au format AAAA-MM-JJ"}, status_code=400)
    try:
        corps = await request.json()
    except ValueError:
        return JSONResponse({"erreur": "corps JSON attendu"}, status_code=400)
    if not isinstance(corps, dict):
        return JSONResponse({"erreur": "corps JSON attendu"}, status_code=400)
    actions = []
    for a in (corps.get("actions") or [])[:MAX_ACTIONS]:
        if isinstance(a, dict) and str(a.get("texte") or "").strip():
            theme = a.get("theme") if a.get("theme") in THEMES else "Organisation"
            actions.append({"theme": theme, "texte": str(a["texte"]).strip()[:600]})
    jour = db.query(JourSuiviAssoRH).filter_by(date=date_jour).first() or JourSuiviAssoRH(date=date_jour)
    jour.resume = str(corps.get("resume") or "").strip()[:1200]
    jour.actions_json = json.dumps(actions, ensure_ascii=False)
    jour.maj_le = datetime.utcnow()
    db.add(jour)
    db.commit()
    return JSONResponse({"ok": True, "date": date_jour, "actions": len(actions)}, headers=ENTETES)


@routeur.delete("/api/assorh/jours/{date_jour}")
def api_supprimer_jour(date_jour: str, request: Request, db: Session = Depends(obtenir_session)):
    if not _cle_valide(request):
        return _refus()
    nb = db.query(JourSuiviAssoRH).filter_by(date=date_jour).delete()
    db.commit()
    return JSONResponse({"ok": True, "supprimes": nb}, headers=ENTETES)


@routeur.post("/api/assorh/remarques")
async def api_ajouter_remarque(request: Request, db: Session = Depends(obtenir_session)):
    """Reponse de Jonathan sur la page : {"texte": "...", "jour": "AAAA-MM-JJ" ou "", "auteur": "Jonathan"}."""
    if not _cle_valide(request):
        return _refus()
    try:
        corps = await request.json()
    except ValueError:
        return JSONResponse({"erreur": "corps JSON attendu"}, status_code=400)
    texte = str((corps or {}).get("texte") or "").strip()[:TAILLE_REMARQUE] if isinstance(corps, dict) else ""
    if not texte:
        return JSONResponse({"erreur": "texte vide"}, status_code=400)
    jour = corps.get("jour") if _date_valide(corps.get("jour") or "") else ""
    auteur = corps.get("auteur") if corps.get("auteur") in AUTEURS else "Jonathan"
    remarque = RemarqueSuiviAssoRH(jour=jour, auteur=auteur, texte=texte)
    db.add(remarque)
    db.commit()
    return JSONResponse({"ok": True, "remarque": _remarque_json(remarque)}, headers=ENTETES)
