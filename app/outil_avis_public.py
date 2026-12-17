"""
QR code d'avis Google pour l'outil gratuit de jonathanhauet.com (page /lien-avis-google/, demande de Jonathan du 17/12/2026 :
« seulement si ça ne me coûte rien »). Le visiteur colle le lien d'avis donné par Google ; aucune API payante n'est appelée :
on fabrique seulement l'image (QR code seul en PNG ou SVG, ou affiche PNG de qr_avis.py). Seuls les liens https Google sont acceptes.
"""

import io
import time
from collections import defaultdict, deque

import qrcode
import qrcode.image.svg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from . import qr_avis

ORIGINES = ("https://www.jonathanhauet.com", "https://jonathanhauet.com")
_appels = defaultdict(deque)


def trop_d_appels(ip: str, maximum: int = 60, fenetre_s: int = 60) -> bool:
    maintenant = time.monotonic()
    file = _appels[ip]
    while file and maintenant - file[0] > fenetre_s:
        file.popleft()
    if len(file) >= maximum:
        return True
    file.append(maintenant)
    if len(_appels) > 20000:
        _appels.clear()
    return False


def entetes(request: Request, nom_fichier: str = "", telecharger: bool = False) -> dict:
    h = {"Cache-Control": "public, max-age=86400", "X-Robots-Tag": "noindex"}
    origine = request.headers.get("origin", "")
    if origine in ORIGINES:
        h["Access-Control-Allow-Origin"] = origine
        h["Vary"] = "Origin"
    if telecharger and nom_fichier:
        h["Content-Disposition"] = f'attachment; filename="{nom_fichier}"'
    return h


def qr_png(lien: str) -> bytes:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=2)
    qr.add_data(lien)
    qr.make(fit=True)
    qr.box_size = max(1, 1000 // (qr.modules_count + 2 * qr.border))          # environ 1 000 px, modules de taille entiere (impression nette)
    tampon = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").get_image().convert("RGB").save(tampon, format="PNG")
    return tampon.getvalue()


def qr_svg(lien: str) -> bytes:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=2, image_factory=qrcode.image.svg.SvgPathFillImage)
    qr.add_data(lien)
    qr.make(fit=True)
    tampon = io.BytesIO()
    qr.make_image().save(tampon)
    return tampon.getvalue()


routeur = APIRouter()


@routeur.get("/api/avis-google/qr")
def qr_code_avis(request: Request, lien: str = "", format: str = "png", dl: int = 0):
    if trop_d_appels(request.client.host if request.client else "?"):
        return JSONResponse({"erreur": "Trop de demandes, réessayez dans une minute."}, status_code=429, headers=entetes(request))
    lien = qr_avis.lien_valide(lien)
    if not lien:
        return JSONResponse({"erreur": "Collez un lien d'avis Google (il commence par https)."}, status_code=400, headers=entetes(request))
    if format == "svg":
        return Response(qr_svg(lien), media_type="image/svg+xml", headers=entetes(request, "qr-code-avis-google.svg", bool(dl)))
    return Response(qr_png(lien), media_type="image/png", headers=entetes(request, "qr-code-avis-google.png", bool(dl)))


@routeur.get("/api/avis-google/affiche")
def affiche_avis(request: Request, lien: str = "", nom: str = "", dl: int = 0):
    if trop_d_appels(request.client.host if request.client else "?"):
        return JSONResponse({"erreur": "Trop de demandes, réessayez dans une minute."}, status_code=429, headers=entetes(request))
    try:
        png = qr_avis.affiche_png(lien, nom[:60])
    except ValueError:
        return JSONResponse({"erreur": "Collez un lien d'avis Google (il commence par https)."}, status_code=400, headers=entetes(request))
    return Response(png, media_type="image/png", headers=entetes(request, qr_avis.nom_fichier(nom), bool(dl)))
