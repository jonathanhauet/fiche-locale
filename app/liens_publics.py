"""
Adresse des liens que Jonathan partage (demande du 21/12/2026 : afficher jonathanhauet au lieu de web-production-….up.railway.app).

Variable Railway URL_PARTAGE (https://pro.jonathanhauet.fr, choix de Jonathan du 21/12/2026 : adresse neutre) : tous les liens a copier (page client, audit, video, suivi, rapport,
proposition...) utilisent cette adresse. Sans elle, rien ne change : l'adresse est celle de la page ouverte. Les anciens liens Railway
marchent toujours. L'administration reste sur l'adresse Railway, car les connexions Google, Meta, LinkedIn... y sont declarees : sur
l'adresse de partage, l'accueil renvoie vers jonathanhauet.com et la page de connexion vers l'adresse Railway.

Connexions externes (incident du 28/12/2026) : ouverte sur une autre adresse de Jonathan (fichelocale.jonathanhauet.com), la plateforme envoyait une adresse de
retour inconnue (« The redirect_uri does not match the registered value » chez LinkedIn). Tout « .../connecter » ouvert hors de l'adresse Railway y est renvoye.
"""
import os
from urllib.parse import urlsplit

from starlette.responses import RedirectResponse

SITE = "https://www.jonathanhauet.com/"
DOMAINES_DE_JONATHAN = (".jonathanhauet.com", ".jonathanhauet.fr")


def adresse_partage() -> str:
    valeur = (os.getenv("URL_PARTAGE") or "").strip().rstrip("/")
    return valeur if valeur.startswith("https://") and urlsplit(valeur).hostname else ""


def adresse_plateforme() -> str:
    return (os.getenv("URL_PLATEFORME") or "https://web-production-bf59a.up.railway.app").rstrip("/")


def lien(request, chemin: str) -> str:
    """Lien complet a partager vers une page publique ; chemin commence par /."""
    base = adresse_partage()
    if not base:
        protocole = request.headers.get("x-forwarded-proto") or request.url.scheme
        base = f"{protocole}://{request.headers.get('host') or request.url.netloc}"
    return base + chemin


class AdressePartage:
    """
    Sur l'adresse de partage : l'accueil mene au site de Jonathan, la connexion a l'adresse de la plateforme.
    Sur toute adresse de Jonathan autre que celle de la plateforme : brancher un compte externe se fait a l'adresse de la plateforme.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            base, plateforme, chemin = adresse_partage(), adresse_plateforme(), scope["path"]
            hote = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"host"), "").split(":")[0].lower()
            autre_adresse = hote != urlsplit(plateforme).hostname and hote.endswith(DOMAINES_DE_JONATHAN)
            if autre_adresse and scope["method"] == "GET" and chemin.endswith("/connecter"):
                suite = scope.get("query_string", b"").decode("latin-1")
                return await RedirectResponse(plateforme + chemin + (f"?{suite}" if suite else ""), status_code=303)(scope, receive, send)
            if base and base != plateforme and hote == urlsplit(base).hostname:
                if chemin == "/":
                    return await RedirectResponse(SITE, status_code=302)(scope, receive, send)
                if chemin == "/connexion" or chemin.startswith("/connexion/"):
                    return await RedirectResponse(adresse_plateforme() + "/connexion", status_code=303)(scope, receive, send)
        await self.app(scope, receive, send)
