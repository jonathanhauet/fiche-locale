"""
Recherche de lieux (villes, adresses) : geotag des photos, position d'une fiche, adresses des agences.

Trois services gratuits et sans cle, dans l'ordre : Nominatim (OpenStreetMap), puis Photon (OpenStreetMap, monde entier),
puis la Base Adresse Nationale (France seulement). Nominatim refuse parfois les serveurs d'hebergement : la recherche ne
renvoyait alors plus rien, sans le dire (constate le 29/12/2026 sur Railway, « Aucun resultat » pour Merignac).
"""

import requests

URL_RECHERCHE = "https://nominatim.openstreetmap.org/search"
URL_PHOTON = "https://photon.komoot.io/api/"
URL_BAN = "https://data.geopf.fr/geocodage/search"
EN_TETE = {"User-Agent": "FicheLocale-PlateformeWeb/1.0"}   # nom generique : aucune donnee personnelle envoyee a ces services
SCORE_BAN_MINI = 0.5          # en dessous, la Base Adresse Nationale propose n'importe quelle rue francaise (adresse etrangere)


def _lire(url: str, params: dict):
    reponse = requests.get(url, params=params, headers=EN_TETE, timeout=8)
    if reponse.status_code != 200:
        raise RuntimeError(f"code {reponse.status_code}")
    return reponse.json()


def _nominatim(recherche: str) -> list[dict]:
    donnees = _lire(URL_RECHERCHE, {"q": recherche, "format": "json", "limit": 5, "accept-language": "fr"})
    return [{"nom": d["display_name"], "latitude": float(d["lat"]), "longitude": float(d["lon"])} for d in donnees]


def _photon(recherche: str) -> list[dict]:
    resultats = []
    for element in _lire(URL_PHOTON, {"q": recherche, "limit": 5, "lang": "fr"}).get("features", []):
        p, (longitude, latitude) = element["properties"], element["geometry"]["coordinates"][:2]
        rue = " ".join(x for x in (p.get("housenumber"), p.get("street")) if x)
        morceaux = []
        for x in (p.get("name"), rue, p.get("postcode"), p.get("city"), p.get("county"), p.get("state"), p.get("country")):
            if x and x not in morceaux:
                morceaux.append(x)
        resultats.append({"nom": ", ".join(morceaux), "latitude": float(latitude), "longitude": float(longitude)})
    return resultats


def _ban(recherche: str) -> list[dict]:
    resultats = []
    for element in _lire(URL_BAN, {"q": recherche, "limit": 5}).get("features", []):
        p, (longitude, latitude) = element["properties"], element["geometry"]["coordinates"][:2]
        if (p.get("score") or 0) < SCORE_BAN_MINI:
            continue
        morceaux = [p.get("label", "")]
        if p.get("postcode") and p["postcode"] not in morceaux[0]:
            morceaux.append(p["postcode"])
        morceaux += [p.get("context", ""), "France"]
        resultats.append({"nom": ", ".join(x for x in morceaux if x), "latitude": float(latitude), "longitude": float(longitude)})
    return resultats


def rechercher_lieu(recherche: str) -> list[dict]:
    """Renvoie jusqu'a 5 lieux correspondants : [{"nom": str, "latitude": float, "longitude": float}, ...]"""
    if not recherche.strip():
        return []

    for service in (_nominatim, _photon, _ban):
        try:
            resultats = service(recherche)
        except Exception as erreur:       # service en panne, refuse ou reponse illisible : le suivant prend le relais
            print(f"Recherche de lieu : {service.__name__[1:]} indisponible ({str(erreur)[:80]})")
            continue
        if resultats:
            return resultats[:5]
    return []
