"""Maquettes de sites clients, servies en aperçu sous /maquettes/<nom>/.

Chaque maquette est un site statique (dossier app/maquettes/<nom>/, généré depuis le
dépôt racine : sites_clients/<nom>/construire.py). Page publique sans connexion, mais
jamais indexée (en-tête X-Robots-Tag) ; un bandeau « maquette » est ajouté aux pages
HTML au moment de les servir, pour que les fichiers restent prêts pour la mise en ligne.
"""
import mimetypes
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

DOSSIER = Path(__file__).parent / "maquettes"
ENTETES = {"X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"}

BANDEAU = (
    '<div style="background:#1b1713;color:#f6f0e7;font:600 13px/1.4 system-ui,sans-serif;'
    'text-align:center;padding:9px 16px;border-bottom:1px solid #3a3129">'
    "Maquette de votre futur site, proposée par Jonathan Hauët · aperçu non référencé</div>"
)

routeur = APIRouter()


def _cible(nom: str, chemin: str):
    """Fichier demandé, ou None s'il sort du dossier de la maquette ou n'existe pas."""
    base = (DOSSIER / nom).resolve()
    if not nom or nom.startswith((".", "_")) or not base.is_dir() or base.parent != DOSSIER.resolve():
        return None, None
    cible = (base / chemin).resolve()
    if base != cible and base not in cible.parents:
        return None, None
    return base, cible


def _html(fichier: Path, statut: int = 200, base_href: str = "") -> HTMLResponse:
    texte = fichier.read_text(encoding="utf-8")
    if base_href:
        texte = texte.replace("<head>", f'<head>\n<base href="{base_href}">', 1)
    texte = texte.replace("<body>", "<body>\n" + BANDEAU, 1)
    return HTMLResponse(texte, status_code=statut, headers={**ENTETES, "Cache-Control": "no-cache"})


@routeur.get("/maquettes/{nom}", include_in_schema=False)
def maquette_racine(nom: str):
    return RedirectResponse(f"/maquettes/{nom}/", status_code=301)


@routeur.get("/maquettes/{nom}/{chemin:path}", include_in_schema=False)
def maquette_fichier(nom: str, chemin: str = ""):
    base, cible = _cible(nom, chemin)
    if base is None:
        return Response("Maquette introuvable", status_code=404, headers=ENTETES)
    if cible.is_dir():
        if chemin and not chemin.endswith("/"):
            return RedirectResponse(f"/maquettes/{nom}/{chemin}/", status_code=301)
        cible = cible / "index.html"
    if not cible.is_file():
        page_404 = base / "404" / "index.html"
        if page_404.is_file():
            return _html(page_404, 404, base_href=f"/maquettes/{nom}/404/")
        return Response("Page introuvable", status_code=404, headers=ENTETES)
    if cible.suffix == ".html":
        return _html(cible)
    type_mime = mimetypes.guess_type(cible.name)[0] or "application/octet-stream"
    if cible.suffix == ".woff2":
        type_mime = "font/woff2"
    elif cible.suffix == ".webp":
        type_mime = "image/webp"
    return FileResponse(cible, media_type=type_mime, headers={**ENTETES, "Cache-Control": "public, max-age=86400"})
