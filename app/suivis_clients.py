"""Pages de suivi de mission partagées avec un client, sous /suivi-client/<slug>/ (23/12/2026, 1re = Karine, Jaëvi).

Une page = un dossier app/suivis_clients/<slug>/ (index.html et img/), généré depuis le dépôt racine
(ex. clients/jaevi/mettre_en_ligne_suivi.py). Sans compte et jamais indexée : c'est la partie aléatoire
du slug qui protège le lien. Lien à partager : https://pro.jonathanhauet.fr/suivi-client/<slug>/
"""
import re
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

DOSSIER = Path(__file__).parent / "suivis_clients"
SLUG_VALIDE = re.compile(r"^[a-z0-9-]{20,80}$")
IMAGE_VALIDE = re.compile(r"^[a-z0-9_-]{1,60}\.(jpg|png|webp)$")
TYPES_IMAGES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
ENTETES = {"X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer", "Cache-Control": "no-cache"}

routeur = APIRouter()


def page_de(slug: str):
    fichier = DOSSIER / slug / "index.html" if SLUG_VALIDE.match(slug or "") else None
    return fichier if fichier and fichier.is_file() else None


def introuvable() -> Response:
    return Response("Page introuvable", status_code=404, headers=ENTETES)


@routeur.get("/suivi-client/{slug}", include_in_schema=False)
def suivi_client_racine(slug: str):
    return RedirectResponse(f"/suivi-client/{slug}/", status_code=301) if page_de(slug) else introuvable()


@routeur.get("/suivi-client/{slug}/", include_in_schema=False)
def suivi_client_page(slug: str):
    fichier = page_de(slug)
    return HTMLResponse(fichier.read_text(encoding="utf-8"), headers=ENTETES) if fichier else introuvable()


@routeur.get("/suivi-client/{slug}/img/{nom}", include_in_schema=False)
def suivi_client_image(slug: str, nom: str):
    if not page_de(slug) or not IMAGE_VALIDE.match(nom):
        return introuvable()
    chemin = DOSSIER / slug / "img" / nom
    if not chemin.is_file():
        return introuvable()
    return FileResponse(chemin, media_type=TYPES_IMAGES[nom.rsplit(".", 1)[1]], headers=ENTETES)
