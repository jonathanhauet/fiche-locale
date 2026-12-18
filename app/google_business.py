"""
Appels a l'API Google Business Profile utilises par la plateforme web.
Reprend la meme logique que les scripts en ligne de commande
(connexion_google.py, publication_google.py), sous forme de fonctions pures.
"""

import time
from datetime import datetime

import requests

from . import image_geotag, media_secours, ovh_upload


def _lister_tous_les_comptes(identifiants):
    """Suit la pagination pour renvoyer TOUS les comptes accessibles."""
    comptes = []
    page_token = None

    while True:
        params = {"pageSize": 20}
        if page_token:
            params["pageToken"] = page_token

        reponse = requests.get(
            "https://mybusinessaccountmanagement.googleapis.com/v1/accounts",
            headers={"Authorization": f"Bearer {identifiants.token}"},
            params=params,
        )
        reponse.raise_for_status()
        donnees = reponse.json()
        comptes.extend(donnees.get("accounts", []))

        page_token = donnees.get("nextPageToken")
        if not page_token:
            break

    return comptes


def _lister_toutes_les_fiches(identifiants, nom_compte_complet: str):
    """Suit la pagination pour renvoyer TOUTES les fiches d'un compte."""
    fiches = []
    page_token = None

    while True:
        params = {"readMask": "name,title", "pageSize": 100}
        if page_token:
            params["pageToken"] = page_token

        reponse = requests.get(
            f"https://mybusinessbusinessinformation.googleapis.com/v1/{nom_compte_complet}/locations",
            headers={"Authorization": f"Bearer {identifiants.token}"},
            params=params,
        )
        if reponse.status_code != 200:
            break
        donnees = reponse.json()
        fiches.extend(donnees.get("locations", []))

        page_token = donnees.get("nextPageToken")
        if not page_token:
            break

    return fiches


def lister_comptes_et_fiches(identifiants):
    """
    Renvoie une liste plate de fiches disponibles pour le compte Google connecte :
    [{"account_id": str, "location_id": str, "nom_compte": str, "nom_fiche": str}, ...]
    Suit la pagination des deux APIs (comptes et fiches) pour ne rien manquer.
    """
    resultats = []

    for compte in _lister_tous_les_comptes(identifiants):
        nom_compte_complet = compte["name"]  # format "accounts/123456789"
        account_id = nom_compte_complet.split("/")[-1]
        nom_compte_affiche = compte.get("accountName", "(compte sans nom)")

        for fiche in _lister_toutes_les_fiches(identifiants, nom_compte_complet):
            location_id = fiche["name"].split("/")[-1]
            resultats.append({
                "account_id": account_id,
                "location_id": location_id,
                "nom_compte": nom_compte_affiche,
                "nom_fiche": fiche.get("title", "(sans titre)"),
            })

    return resultats


def lister_fiches_multi_comptes(comptes_avec_identifiants) -> list[dict]:
    """
    comptes_avec_identifiants : liste de tuples (compte_google_id, libelle, identifiants).
    Agrege les fiches de tous les comptes Google connectes, chacune taguee avec le
    compte dont elle provient (necessaire pour savoir avec quel compte publier ensuite).
    """
    resultats = []
    for compte_google_id, libelle, identifiants in comptes_avec_identifiants:
        for fiche in lister_comptes_et_fiches(identifiants):
            fiche["compte_google_id"] = compte_google_id
            fiche["compte_libelle"] = libelle
            resultats.append(fiche)
    return resultats


def _photo_depuis_item(item: dict):
    url_photo = item.get("googleUrl")
    if not url_photo:
        return None
    return {
        "url": url_photo,
        # Une photo tres recemment ajoutee peut ne pas encore etre disponible a
        # l'URL pleine resolution (delai de traitement cote Google) ; la miniature
        # est generalement disponible plus vite et sert de repli a l'affichage.
        "miniature": item.get("thumbnailUrl", ""),
        "categorie": item.get("locationAssociation", {}).get("category", ""),
        # "accounts/{a}/locations/{l}/media/{m}" - identifiant complet requis
        # pour la suppression (voir supprimer_photo_fiche_google).
        "nom_media": item.get("name", ""),
        "date_publication": item.get("createTime", ""),
        "largeur": (item.get("dimensions") or {}).get("widthPixels"),
        "hauteur": (item.get("dimensions") or {}).get("heightPixels"),
        "description": item.get("description", ""),
        # « PHOTO » ou « VIDEO » (champ mediaFormat de l'API) : permet de filtrer la galerie.
        "format": "VIDEO" if str(item.get("mediaFormat", "")).upper() == "VIDEO" else "PHOTO",
    }


def lister_photos_page(identifiants, account_id: str, location_id: str, page_token: str = None, taille: int = 24):
    """
    UNE page de photos de la fiche (affichage progressif, « afficher plus ») : (photos, jeton de la page suivante ou None).
    Leve RuntimeError si Google refuse la lecture.
    """
    url = f"https://mybusiness.googleapis.com/v4/accounts/{account_id}/locations/{location_id}/media"
    params = {"pageSize": taille}
    if page_token:
        params["pageToken"] = page_token
    reponse = requests.get(url, headers={"Authorization": f"Bearer {identifiants.token}"}, params=params, timeout=20)
    if reponse.status_code != 200:
        raise RuntimeError(f"Lecture des photos impossible (code {reponse.status_code}).")
    donnees = reponse.json()
    photos = [photo for photo in (_photo_depuis_item(i) for i in donnees.get("mediaItems", [])) if photo]
    return photos, donnees.get("nextPageToken") or None


def lister_photos(identifiants, account_id: str, location_id: str, strict: bool = False):
    """
    Renvoie TOUTES les photos deja presentes sur une fiche (suit nextPageToken - une fiche active peut largement
    depasser une seule page) :
    [{"url": str, "miniature": str, "categorie": str, "nom_media": str, "date_publication": str}, ...]
    strict : leve RuntimeError si Google refuse une page, au lieu de renvoyer une liste incomplete (qui ferait croire que des photos manquent).
    """
    url = f"https://mybusiness.googleapis.com/v4/accounts/{account_id}/locations/{location_id}/media"
    resultats = []
    page_token = None

    while True:
        params = {"pageSize": 100}
        if page_token:
            params["pageToken"] = page_token

        reponse = requests.get(url, headers={"Authorization": f"Bearer {identifiants.token}"}, params=params)
        if reponse.status_code != 200:
            if strict:
                raise RuntimeError(f"Lecture des photos impossible (code {reponse.status_code}).")
            break
        donnees = reponse.json()

        for item in donnees.get("mediaItems", []):
            photo = _photo_depuis_item(item)
            if photo:
                resultats.append(photo)

        page_token = donnees.get("nextPageToken")
        if not page_token:
            break

    return resultats


def trouver_logo_fiche(identifiants, account_id: str, location_id: str, pages_max: int = 8) -> str:
    """
    Adresse du logo de la fiche : la photo de categorie « LOGO », sinon la photo de profil (« PROFILE »). Chaine vide si la
    fiche n'en a pas. Leve RuntimeError si Google refuse la lecture (l'appelant decide quoi faire).
    """
    profil = ""
    jeton = None
    for _ in range(pages_max):
        photos, jeton = lister_photos_page(identifiants, account_id, location_id, jeton, 100)
        for photo in photos:
            if photo["categorie"] == "LOGO":
                return photo["url"]
            if photo["categorie"] == "PROFILE" and not profil:
                profil = photo["url"]
        if not jeton:
            break
    return profil


def supprimer_photo_fiche_google(identifiants, nom_media: str) -> None:
    """
    Supprime definitivement une photo de la fiche Google (pas seulement du
    suivi local - contrairement a la suppression d'un brouillon en attente,
    ceci retire la photo de la fiche publique). nom_media : valeur "nom_media"
    renvoyee par lister_photos ("accounts/.../locations/.../media/...").
    """
    url = f"https://mybusiness.googleapis.com/v4/{nom_media}"
    reponse = requests.delete(url, headers={"Authorization": f"Bearer {identifiants.token}"})
    if reponse.status_code not in (200, 204):
        raise RuntimeError(f"Echec de la suppression (code {reponse.status_code}) : {reponse.text}")


def media_existe(identifiants, nom_media: str, attentes=(1.0, 3.0)):
    """
    Controle apres une suppression : True si Google renvoie encore le media (il est toujours sur la fiche), False s'il est introuvable (vraiment supprime),
    None si la verification est impossible. Google met parfois un instant a oublier un media : on relit apres chaque attente avant de conclure.
    """
    resultat = None
    for attente in attentes:
        time.sleep(attente)
        try:
            reponse = requests.get(f"https://mybusiness.googleapis.com/v4/{nom_media}", headers={"Authorization": f"Bearer {identifiants.token}"}, timeout=15)
        except Exception:
            return None
        if reponse.status_code == 404:
            return False
        resultat = True if reponse.status_code == 200 else None
        if resultat is None:
            return None
    return resultat


def lister_posts(identifiants, account_id: str, location_id: str):
    """Renvoie les posts actuellement presents sur la fiche (live ou encore programmes)."""
    url = f"https://mybusiness.googleapis.com/v4/accounts/{account_id}/locations/{location_id}/localPosts"
    resultats = []
    page_token = None

    while True:
        params = {"pageSize": 100}
        if page_token:
            params["pageToken"] = page_token

        reponse = requests.get(url, headers={"Authorization": f"Bearer {identifiants.token}"}, params=params)
        if reponse.status_code != 200:
            break
        donnees = reponse.json()

        for item in donnees.get("localPosts", []):
            media = item.get("media") or []
            # scheduledTime (date de publication reellement prevue/effective)
            # est bien plus fiable que createTime : un outil tiers (ex. Localo)
            # peut soumettre plusieurs posts a Google en quelques minutes tout
            # en les programmant a des dates differentes - createTime ne
            # refleterait alors que l'instant de soumission groupee, pas les
            # vraies dates de publication etalees dans le temps.
            date_pertinente = item.get("scheduledTime") or item.get("createTime", "")
            try:
                date_affichee = datetime.fromisoformat(date_pertinente.replace("Z", "+00:00")).strftime("%d/%m/%Y %H:%M")
            except ValueError:
                date_affichee = date_pertinente
            resultats.append({
                "texte": item.get("summary", ""),
                "etat": item.get("state", ""),
                "date_creation": date_affichee,
                "date_creation_brute": date_pertinente,
                "id_post_google": item.get("name", ""),
                "url_image": media[0].get("googleUrl") if media else "",
                "url_recherche": item.get("searchUrl", ""),
            })

        page_token = donnees.get("nextPageToken")
        if not page_token:
            break

    return resultats


CATEGORIES_PHOTO = [
    "ADDITIONAL", "COVER", "PROFILE", "LOGO", "EXTERIOR", "INTERIOR",
    "PRODUCT", "AT_WORK", "FOOD_AND_DRINK", "MENU", "TEAMS",
]

# Categories envoyees telles quelles a l'API Google (valeurs figees cote Google) ;
# seul le libelle affiche a l'utilisateur est traduit.
LIBELLES_CATEGORIE_PHOTO = {
    "ADDITIONAL": "Autre",
    "COVER": "Couverture",
    "PROFILE": "Photo de profil",
    "LOGO": "Logo",
    "EXTERIOR": "Extérieur",
    "INTERIOR": "Intérieur",
    "PRODUCT": "Produit",
    "AT_WORK": "Au travail",
    "FOOD_AND_DRINK": "Nourriture et boissons",
    "MENU": "Menu",
    "TEAMS": "Équipe",
}


def ajouter_photo(
    identifiants, account_id: str, location_id: str, url_source: str,
    categorie: str = "ADDITIONAL", legende: str = "",
):
    """
    Publie une photo deja hebergee publiquement (url_source) sur la fiche Google.
    Categorie parmi CATEGORIES_PHOTO (Google l'utilise pour classer la photo sur la fiche).
    La legende (description) n'est modifiable qu'a la creation cote Google, jamais
    apres, et est ignoree pour la categorie COVER.
    """
    return ajouter_media(identifiants, account_id, location_id, url_source, "PHOTO", categorie, legende)


# Google telecharge lui-meme le fichier depuis son adresse publique (chez OVH) et echoue parfois (« Fetching image failed », code 1000) alors que le fichier est en ligne
# (incident du 18/12/2026 : 1 photo sur 51). On reessaie apres ces pauses (en secondes), puis une derniere fois depuis une copie hebergee par la plateforme (media_secours.py).
ATTENTES_RECUPERATION_GOOGLE = (8, 25)


def _recuperation_ratee(reponse) -> bool:
    """Google n'a pas pu telecharger le media a l'adresse donnee (erreur passagere), par opposition a un refus definitif (format, droits, fiche)."""
    texte = reponse.text.lower()
    return reponse.status_code == 400 and "fetching" in texte and "failed" in texte


def ajouter_media(
    identifiants, account_id: str, location_id: str, url_source: str,
    format_media: str = "PHOTO", categorie: str = "ADDITIONAL", legende: str = "",
):
    """
    Publie directement une photo ou une video deja hebergee publiquement (url_source) sur la fiche Google.
    format_media : « PHOTO » ou « VIDEO ». Une video reste dans la categorie ADDITIONAL ; Google impose ses propres limites
    (duree courte, poids, definition) et refuse le fichier sinon : l'erreur est renvoyee telle quelle.
    """
    format_media = "VIDEO" if str(format_media).upper() == "VIDEO" else "PHOTO"
    corps = {
        "mediaFormat": format_media,
        "locationAssociation": {"category": "ADDITIONAL" if format_media == "VIDEO" else categorie},
        "sourceUrl": url_source,
    }
    if legende.strip():
        corps["description"] = legende.strip()

    url = f"https://mybusiness.googleapis.com/v4/accounts/{account_id}/locations/{location_id}/media"
    entetes = {"Authorization": f"Bearer {identifiants.token}"}
    reponse = requests.post(url, headers=entetes, json=corps)
    for pause in ATTENTES_RECUPERATION_GOOGLE:
        if reponse.status_code in (200, 201) or not _recuperation_ratee(reponse):
            break
        time.sleep(pause)
        reponse = requests.post(url, headers=entetes, json=corps)
    if reponse.status_code not in (200, 201) and _recuperation_ratee(reponse):
        try:
            copie = media_secours.copier(url_source)
        except Exception:
            copie = None
        if copie:
            reponse_secours = requests.post(url, headers=entetes, json={**corps, "sourceUrl": copie})
            if reponse_secours.status_code in (200, 201):
                reponse = reponse_secours
    if reponse.status_code not in (200, 201):
        quoi = "de la vidéo" if format_media == "VIDEO" else "de la photo"
        raise RuntimeError(f"Echec de l'ajout {quoi} (code {reponse.status_code}) : {reponse.text}")
    return reponse.json()


def publier_photo_fiche(db, identifiants, photo) -> str:
    """
    Envoie une photo en attente (models.PhotoFiche) sur la fiche Google, et met a
    jour son statut (PUBLIE_LIVE ou ECHEC_PUBLICATION). Meme logique que
    google_publish.publier_et_verifier pour les posts.
    """
    try:
        if photo.latitude is not None and photo.longitude is not None:
            octets_originaux = requests.get(photo.url_image, timeout=30).content
            octets_geotagges = image_geotag.ajouter_geotag(octets_originaux, photo.latitude, photo.longitude)
            nom_fichier = f"geotag_{photo.id}_{int(time.time())}.jpg"
            photo.url_image = ovh_upload.envoyer_octets(octets_geotagges, nom_fichier)
            db.commit()

        reponse = ajouter_photo(
            identifiants, photo.client.account_id, photo.client.location_id,
            photo.url_image, photo.categorie, photo.legende,
        )
    except Exception:
        photo.statut = "ECHEC_PUBLICATION"
        db.commit()
        raise

    photo.statut = "PUBLIE_LIVE"
    photo.id_media_google = reponse.get("name", "")
    db.commit()
    return photo.statut
