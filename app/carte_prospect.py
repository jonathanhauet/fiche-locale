"""
« Juste la carte » (demande du 03/12/2026) : une image à envoyer à un prospect, sans lancer d'audit.

Jonathan choisit la fiche et une recherche : on interroge Google Maps depuis 9 points autour de
l'adresse (mêmes relevés que l'audit) et on compose une image avec la carte, la légende, le résumé
et ses coordonnées. Chaque relevé est gardé (historique) : l'image se refait à partir de lui, sans
nouvelle recherche payante.
"""

import base64
import io
import json
import logging
import os
import re
from datetime import date, datetime

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import Column, DateTime, Float, Integer, String, Text
from starlette.concurrency import run_in_threadpool

from . import audit_carte, audit_prospect
from .database import Base

journal = logging.getLogger(__name__)

RAYONS_KM = tuple(range(1, 26))          # 1 à 25 km, au kilomètre près (demande du 04/12/2026)
ENTETES = {"Cache-Control": "no-store"}
LARGEUR, HAUTEUR = 1080, 1420
TAILLE_CARTE = 920
ENCRE, GRIS, ACCENT, NUIT, AMBRE = "#111827", "#6b7280", "#2563eb", "#0f172a", "#f59e0b"
DOSSIER_POLICES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "polices")
NB_MAX_HISTORIQUE = 300


class CarteProspect(Base):
    """Historique des cartes : la demande et le relevé obtenu (les 9 recherches payées), pas l'image."""

    __tablename__ = "cartes_prospect"

    id = Column(Integer, primary_key=True)
    nom = Column(String, default="")
    adresse = Column(String, default="")
    place_id = Column(String, default="")
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    mot_cle = Column(String, default="")
    rayon_km = Column(Integer, default=2)
    releve_json = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)


def _police(taille: int, gras: bool = False):
    return ImageFont.truetype(os.path.join(DOSSIER_POLICES, "Poppins-Bold.ttf" if gras else "Poppins-Regular.ttf"), taille)


def _ajuster(draw, texte: str, police, largeur: float) -> str:
    """Texte raccourci avec « … » pour tenir sur une ligne."""
    if draw.textlength(texte, font=police) <= largeur:
        return texte
    while texte and draw.textlength(texte + "…", font=police) > largeur:
        texte = texte[:-1]
    return texte.rstrip() + "…"


def _centrer(draw, y: int, texte: str, taille: int, gras: bool = False, couleur: str = ENCRE):
    police = _police(taille, gras)
    texte = _ajuster(draw, texte, police, LARGEUR - 100)
    draw.text(((LARGEUR - draw.textlength(texte, font=police)) / 2, y), texte, font=police, fill=couleur)


def composer_image(nom: str, releve: dict, jour: date = None) -> bytes:
    """Image PNG prête à envoyer. Lève une exception si le fond de carte est injoignable."""
    carte = Image.open(io.BytesIO(audit_carte.generer_image_carte(releve["points"], tous_les_numeros=True))).convert("RGB")
    # l'entreprise est au centre de la grille : on la nomme sur la carte, au-dessus du rond central
    dessin = ImageDraw.Draw(carte)
    police = _police(20, True)
    etiquette = _ajuster(dessin, nom, police, 330)
    largeur = dessin.textlength(etiquette, font=police)
    cx, cy = carte.width / 2, carte.height / 2 - 56
    dessin.rounded_rectangle((cx - largeur / 2 - 12, cy - 18, cx + largeur / 2 + 12, cy + 18), radius=10, fill="white", outline=ENCRE, width=2)
    dessin.text((cx, cy), etiquette, font=police, fill=ENCRE, anchor="mm")

    image = Image.new("RGB", (LARGEUR, HAUTEUR), "white")
    draw = ImageDraw.Draw(image)
    _centrer(draw, 36, "Où vous voit-on sur Google Maps ?", 48, True)
    _centrer(draw, 108, nom, 34, True, ACCENT)
    _centrer(draw, 160, f"Recherche « {releve['mot_cle']} » · {(jour or date.today()).strftime('%d/%m/%Y')}", 28, False, GRIS)
    _centrer(draw, 208, "Chaque rond : une personne qui cherche depuis cet endroit. Le chiffre : votre place.", 23)
    image.paste(carte.resize((TAILLE_CARTE, TAILLE_CARTE), Image.LANCZOS), ((LARGEUR - TAILLE_CARTE) // 2, 256))

    police = _police(24)
    legende = ((audit_carte.COULEUR_BON, "1re à 3e place"), (audit_carte.COULEUR_ATTENTION, "4e à 10e"), (audit_carte.COULEUR_DANGER, "après la 10e"), (audit_carte.COULEUR_ABSENT, "vous n'apparaissez pas"))
    x = (LARGEUR - sum(30 + draw.textlength(t, font=police) for _, t in legende) - 34 * (len(legende) - 1)) / 2
    for couleur, texte in legende:
        draw.ellipse((x, 1199, x + 20, 1219), fill=couleur)
        draw.text((x + 30, 1192), texte, font=police, fill=ENCRE)
        x += 30 + draw.textlength(texte, font=police) + 34

    resume = releve["resume"]
    if resume["points_trouves"]:
        bilan = f"Visible sur {resume['pourcentage_couverture']} % de la zone · position moyenne {str(resume['position_moyenne']).replace('.', ',')}"
    else:
        bilan = "Vous n'apparaissez à aucun des points testés."
    _centrer(draw, 1238, bilan, 30, True)
    noms = [c["nom"] for c in (releve.get("concurrents") or [])[:3]]
    if noms:
        _centrer(draw, 1276, "Les mieux placés autour de vous", 20, False, GRIS)
        place = (LARGEUR - 100 - 40 * (len(noms) - 1)) / len(noms)                      # chaque nom a sa part de la ligne
        _centrer(draw, 1302, "  ·  ".join(_ajuster(draw, n, _police(20), place) for n in noms), 20)

    draw.rectangle((0, HAUTEUR - 84, LARGEUR, HAUTEUR), fill=NUIT)
    _centrer(draw, HAUTEUR - 74, "Jonathan Hauët · référencement local", 24, True, "white")
    _centrer(draw, HAUTEUR - 42, "hello@jonathanhauet.fr · www.jonathanhauet.com", 21, False, AMBRE)

    tampon = io.BytesIO()
    image.save(tampon, format="PNG", optimize=True)
    return tampon.getvalue()


def lire_demande(corps) -> dict:
    """La fiche choisie revient du navigateur : on contrôle tout avant de lancer des requêtes payantes."""
    if not isinstance(corps, dict):
        raise ValueError("Demande invalide.")
    nom = str(corps.get("titre") or "").strip()[:150]
    mot = " ".join(str(corps.get("mot_cle") or "").split())
    if not nom:
        raise ValueError("Choisis d'abord la fiche de l'entreprise.")
    if not 2 <= len(mot) <= 80:
        raise ValueError("Écris la recherche à tester (par exemple « serrurier toulouse »).")
    try:
        latitude, longitude = float(corps.get("latitude")), float(corps.get("longitude"))
        rayon = int(corps.get("rayon_km") or 2)
    except (TypeError, ValueError):
        raise ValueError("Cette fiche n'a pas d'adresse localisable : choisis-en une autre.")
    if not (-85 <= latitude <= 85 and -180 <= longitude <= 180):
        raise ValueError("Cette fiche n'a pas d'adresse localisable : choisis-en une autre.")
    return {"nom": nom, "adresse": str(corps.get("adresse") or "").strip()[:300], "place_id": str(corps.get("place_id") or "")[:200], "mot_cle": mot, "latitude": latitude, "longitude": longitude, "rayon_km": rayon if rayon in RAYONS_KM else 2}


def nom_fichier(nom: str, mot_cle: str) -> str:
    return f"carte-{re.sub(r'[^a-z0-9]+', '-', f'{nom} {mot_cle}'.lower()).strip('-')[:60] or 'prospect'}.png"


def ligne_historique(carte: CarteProspect, date_lisible) -> dict:
    """Une carte de l'historique, telle que la page l'affiche (et de quoi refaire la même recherche)."""
    try:
        resume = json.loads(carte.releve_json)["resume"]
    except (ValueError, KeyError, TypeError):
        resume = {}
    if resume.get("points_trouves"):
        bilan = f"visible sur {resume['pourcentage_couverture']} % de la zone, position moyenne {str(resume['position_moyenne']).replace('.', ',')}"
    else:
        bilan = "n'apparaît à aucun des points testés"
    return {"id": carte.id, "date": date_lisible(carte.cree_le, "%d/%m/%Y %H:%M"), "titre": carte.nom, "adresse": carte.adresse or "", "place_id": carte.place_id or "",
            "latitude": carte.latitude, "longitude": carte.longitude, "mot_cle": carte.mot_cle, "rayon_km": carte.rayon_km, "bilan": bilan, "fichier": nom_fichier(carte.nom, carte.mot_cle)}


def creer_carte(demande: dict, session_factory, date_lisible) -> dict:
    releve = audit_prospect.grille_positions_prospect(demande["nom"], demande["mot_cle"], demande["latitude"], demande["longitude"], taille_grille=3, rayon_km=demande["rayon_km"], place_id=demande["place_id"])
    # enregistré avant de dessiner : si le fond de carte tombe en panne, les recherches payées ne sont pas perdues
    db = session_factory()
    try:
        carte = CarteProspect(**{c: demande[c] for c in ("nom", "adresse", "place_id", "latitude", "longitude", "mot_cle", "rayon_km")}, releve_json=json.dumps(releve, ensure_ascii=False), cree_le=datetime.utcnow())
        db.add(carte)
        db.commit()
        db.refresh(carte)
        ligne = ligne_historique(carte, date_lisible)
    finally:
        db.close()
    try:
        octets = composer_image(demande["nom"], releve)
    except Exception:
        journal.exception("Carte prospect : image non composée")
        raise RuntimeError("Le fond de carte est injoignable pour le moment. Les positions sont gardées dans l'historique : recharge la page et clique « Voir l'image » dans quelques minutes, sans payer à nouveau.")
    return {"image": "data:image/png;base64," + base64.b64encode(octets).decode(), "fichier": ligne["fichier"], "ligne": ligne}


def creer_routeur(templates, utilisateur_connecte, rediriger_si_non_connecte, session_factory) -> APIRouter:
    routeur = APIRouter()

    def date_lisible(valeur, format_date):
        return templates.env.filters["heure_locale"](valeur, format_date)

    @routeur.get("/carte-prospect", response_class=HTMLResponse)
    def page(request: Request, nom: str = "", ville: str = ""):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        db = session_factory()
        try:
            cartes = db.query(CarteProspect).order_by(CarteProspect.id.desc()).limit(NB_MAX_HISTORIQUE).all()
            historique = [ligne_historique(c, date_lisible) for c in cartes]
        finally:
            db.close()
        return templates.TemplateResponse(request, "carte_prospect.html", {"nom": nom[:120], "ville": ville[:80], "rayons": RAYONS_KM, "historique": historique}, headers=ENTETES)

    @routeur.get("/carte-prospect/{carte_id}/image.png")
    def image(carte_id: int, request: Request):
        if not utilisateur_connecte(request):
            return JSONResponse({"erreur": "Session expirée : reconnecte-toi."}, status_code=401, headers=ENTETES)
        db = session_factory()
        try:
            carte = db.get(CarteProspect, carte_id)
            if not carte:
                return JSONResponse({"erreur": "Carte introuvable."}, status_code=404, headers=ENTETES)
            nom, releve, jour = carte.nom, json.loads(carte.releve_json), carte.cree_le.date()
        finally:
            db.close()
        try:
            octets = composer_image(nom, releve, jour)
        except Exception:
            journal.exception("Carte prospect : image non recomposée")
            return JSONResponse({"erreur": "Le fond de carte est injoignable pour le moment : réessaie dans quelques minutes."}, status_code=502, headers=ENTETES)
        return Response(octets, media_type="image/png", headers=ENTETES)

    @routeur.post("/carte-prospect/creer")
    async def creer(request: Request):
        if not utilisateur_connecte(request):
            return JSONResponse({"erreur": "Session expirée : reconnecte-toi."}, status_code=401, headers=ENTETES)
        try:
            demande = lire_demande(await request.json())
            return JSONResponse(await run_in_threadpool(creer_carte, demande, session_factory, date_lisible), headers=ENTETES)
        except (ValueError, RuntimeError) as erreur:
            return JSONResponse({"erreur": str(erreur)[:300]}, status_code=400, headers=ENTETES)
        except Exception:
            journal.exception("Carte prospect : erreur imprévue")
            return JSONResponse({"erreur": "La création a échoué : réessaie."}, status_code=500, headers=ENTETES)

    return routeur
