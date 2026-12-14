"""
Lecture/ecriture des informations de base d'une fiche Google Business Profile
(nom, telephone, site web, adresse, horaires, description). Aucune donnee
stockee en local : Google reste la source de verite, comme pour les photos
deja presentes sur la fiche (voir google_business.lister_photos).
"""

import requests


class ErreurLectureFiche(RuntimeError):
    """
    RuntimeError enrichie du code HTTP renvoye par Google (voir
    obtenir_infos_fiche) - permet a l'appelant de distinguer un vrai signal
    (403/404 : acces refuse ou fiche introuvable) d'un incident transitoire
    (401 jeton pas encore rafraichi, 429 quota, 5xx cote Google) qui ne doit
    jamais etre interprete comme un changement reel de la fiche (voir
    planificateur.verifier_statut_validation_fiches).
    """

    def __init__(self, message: str, code_http: int = None):
        super().__init__(message)
        self.code_http = code_http


CHAMPS_LECTURE = (
    "title,phoneNumbers,websiteUri,storefrontAddress,regularHours,specialHours,"
    "profile,latlng,categories,serviceItems,serviceArea,openInfo,"
    "metadata.mapsUri,metadata.newReviewUri,metadata.hasVoiceOfMerchant"
)

LIBELLES_STATUT_OUVERTURE = {
    "OPEN": "Ouverte",
    "CLOSED_PERMANENTLY": "Fermée définitivement",
    "CLOSED_TEMPORARILY": "Fermée temporairement",
    "OPEN_FOR_BUSINESS_UNSPECIFIED": "Statut non renseigné",
}

JOURS_SEMAINE = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
LIBELLES_JOUR = {
    "MONDAY": "Lundi",
    "TUESDAY": "Mardi",
    "WEDNESDAY": "Mercredi",
    "THURSDAY": "Jeudi",
    "FRIDAY": "Vendredi",
    "SATURDAY": "Samedi",
    "SUNDAY": "Dimanche",
}
SLUG_PAR_JOUR = {
    "MONDAY": "lundi",
    "TUESDAY": "mardi",
    "WEDNESDAY": "mercredi",
    "THURSDAY": "jeudi",
    "FRIDAY": "vendredi",
    "SATURDAY": "samedi",
    "SUNDAY": "dimanche",
}


def obtenir_infos_fiche(identifiants, location_id: str) -> dict:
    url = f"https://mybusinessbusinessinformation.googleapis.com/v1/locations/{location_id}"
    reponse = requests.get(
        url,
        headers={"Authorization": f"Bearer {identifiants.token}"},
        params={"readMask": CHAMPS_LECTURE},
    )
    if reponse.status_code != 200:
        raise ErreurLectureFiche(
            f"Echec de la lecture de la fiche (code {reponse.status_code}) : {reponse.text}", reponse.status_code,
        )
    return reponse.json()


def obtenir_nom_affiche(identifiants, location_id: str) -> tuple:
    """
    Nom de l'etablissement tel que Google l'affiche : (nom, modifie_par_google). Google peut remplacer le nom saisi par le proprietaire (« title »
    de la fiche) par sa propre version ; l'API la donne dans « getGoogleUpdated » (diffMask contient alors « title »). Sans modification de Google,
    c'est le nom saisi. Renvoie ("", False) si Google ne repond pas.
    """
    url = f"https://mybusinessbusinessinformation.googleapis.com/v1/locations/{location_id}:getGoogleUpdated"
    reponse = requests.get(url, headers={"Authorization": f"Bearer {identifiants.token}"}, params={"readMask": "title"})
    if reponse.status_code != 200:
        raise ErreurLectureFiche(f"Lecture du nom affiche impossible (code {reponse.status_code}) : {reponse.text[:200]}", reponse.status_code)
    donnees = reponse.json()
    nom = ((donnees.get("location") or {}).get("title") or "").strip()
    modifie = "title" in [m.strip() for m in (donnees.get("diffMask") or "").split(",")]
    return nom, modifie


def fiche_validee(infos: dict) -> bool:
    """
    "Voice of Merchant" Google : la fiche est verifiee et le controle en est
    confirme (modification des infos, reponse aux avis... pleinement
    fonctionnels).

    Constate sur une fiche reelle non validee : Google ne renvoie pas
    hasVoiceOfMerchant=false explicitement, il renvoie un objet metadata
    entierement VIDE (ni mapsUri, ni newReviewUri, ni hasVoiceOfMerchant) -
    c'est ce vide qui signale l'absence de controle confirme sur la fiche. Un
    metadata rempli mais sans la cle (cas non observe avec le readMask actuel)
    reste considere valide par defaut, pour ne pas risquer de fausse alerte.
    """
    metadata = (infos or {}).get("metadata") or {}
    if not metadata:
        return False
    return metadata.get("hasVoiceOfMerchant", True)


def mettre_a_jour_fiche(identifiants, location_id: str, donnees: dict, champs: list[str]) -> dict:
    """
    donnees : sous-ensemble du corps Location a envoyer (uniquement les champs modifies).
    champs : liste des noms de champs a inclure dans updateMask (doit correspondre aux cles de donnees).
    """
    url = f"https://mybusinessbusinessinformation.googleapis.com/v1/locations/{location_id}"
    reponse = requests.patch(
        url,
        headers={"Authorization": f"Bearer {identifiants.token}"},
        params={"updateMask": ",".join(champs)},
        json=donnees,
    )
    if reponse.status_code != 200:
        raise RuntimeError(f"Echec de la mise a jour de la fiche (code {reponse.status_code}) : {reponse.text}")
    return reponse.json()


def valeurs_protegees(infos: dict) -> dict:
    """
    Extrait les quelques champs surveilles par la protection de fiche (voir
    Client.protection_*_ref / planificateur.verifier_protection_fiches), a
    partir d'une reponse obtenir_infos_fiche.
    """
    categories = infos.get("categories") or {}
    primaire = categories.get("primaryCategory") or {}
    return {
        "titre": infos.get("title", ""),
        "telephone": (infos.get("phoneNumbers") or {}).get("primaryPhone", ""),
        "categorie_id": primaire.get("name", ""),
        "categorie_nom": primaire.get("displayName", ""),
        "statut_ouvert": (infos.get("openInfo") or {}).get("status", ""),
    }


def restaurer_champ_protege(
    identifiants, location_id: str, champ: str,
    valeur_reference: str, valeur_reference_secondaire: str = "",
) -> dict:
    """
    Remet un seul champ protege a sa valeur de reference. Relit d'abord l'etat
    actuel de la fiche pour ne modifier que le sous-champ concerne dans sa
    structure (ex. primaryPhone au sein de phoneNumbers) sans ecraser le reste
    (additionalPhones, additionalCategories...).
    """
    infos_actuelles = obtenir_infos_fiche(identifiants, location_id)

    if champ == "titre":
        return mettre_a_jour_fiche(identifiants, location_id, {"title": valeur_reference}, ["title"])

    if champ == "telephone":
        telephones = dict(infos_actuelles.get("phoneNumbers") or {})
        telephones["primaryPhone"] = valeur_reference
        return mettre_a_jour_fiche(identifiants, location_id, {"phoneNumbers": telephones}, ["phoneNumbers"])

    if champ == "categorie":
        categories = dict(infos_actuelles.get("categories") or {})
        categories["primaryCategory"] = {"name": valeur_reference, "displayName": valeur_reference_secondaire}
        return mettre_a_jour_fiche(identifiants, location_id, {"categories": categories}, ["categories"])

    if champ == "statut":
        info_ouverture = dict(infos_actuelles.get("openInfo") or {})
        info_ouverture["status"] = valeur_reference
        return mettre_a_jour_fiche(identifiants, location_id, {"openInfo": info_ouverture}, ["openInfo"])

    raise ValueError(f"Champ protege inconnu : {champ}")


def rechercher_categories(identifiants, terme: str, langue: str = "fr", region: str = "FR") -> list[dict]:
    """
    Recherche dans le vocabulaire ferme de categories Google (ce n'est pas du
    texte libre : chaque categorie a un identifiant stable du type
    "categories/gcid:locksmith"). Renvoie [{"name": ..., "displayName": ...}, ...].

    Syntaxe du parametre "filter" non documentee clairement par Google et
    verifiee empiriquement (appels reels) : "displayName=mot" SANS guillemets
    fait une recherche par sous-chaine (insensible a la casse) - avec
    guillemets, le filtre est silencieusement ignore (renvoie tout le
    catalogue, ~4000 entrees). Un espace dans la valeur non quotee provoque
    une erreur 400 : on ne garde donc que le premier mot du terme tape.
    """
    premier_mot = terme.strip().split()[0] if terme.strip() else ""
    if not premier_mot:
        return []
    url = "https://mybusinessbusinessinformation.googleapis.com/v1/categories"
    params = {
        "regionCode": region,
        "languageCode": langue,
        "view": "BASIC",
        "filter": f"displayName={premier_mot}",
    }
    reponse = requests.get(url, headers={"Authorization": f"Bearer {identifiants.token}"}, params=params)
    if reponse.status_code != 200:
        raise RuntimeError(f"Echec de la recherche de categories (code {reponse.status_code}) : {reponse.text}")
    return reponse.json().get("categories", [])


def coordonnees(infos: dict):
    """
    Renvoie (latitude, longitude) depuis les infos de la fiche, ou (None, None)
    si absentes. Le champ latlng de Google n'est renseigne que si des
    coordonnees ont ete definies manuellement (rare) : la plupart des fiches
    n'en ont pas, meme avec une adresse complete.
    """
    latlng = (infos or {}).get("latlng") or {}
    return latlng.get("latitude"), latlng.get("longitude")


def adresse_texte(infos: dict) -> str:
    """Construit une adresse lisible a partir de storefrontAddress, utilisable pour un geocodage (Nominatim)."""
    adresse = (infos or {}).get("storefrontAddress") or {}
    morceaux = list(adresse.get("addressLines") or [])
    for cle in ("locality", "postalCode", "administrativeArea", "regionCode"):
        valeur = adresse.get(cle)
        if valeur:
            morceaux.append(valeur)
    return ", ".join(morceaux)


def construire_periode_exceptionnelle(date_iso: str, ferme: bool, ouverture: str = "", fermeture: str = "") -> dict:
    """
    Construit un SpecialHourPeriod Google pour une seule date (ex. jour ferie,
    fermeture ponctuelle ou horaires reduits). date_iso : "AAAA-MM-JJ".
    """
    annee, mois, jour = (int(x) for x in date_iso.split("-"))
    periode = {"startDate": {"year": annee, "month": mois, "day": jour}, "closed": ferme}
    if not ferme and ouverture and fermeture:
        h_o, m_o = (int(x) for x in ouverture.split(":"))
        h_f, m_f = (int(x) for x in fermeture.split(":"))
        periode["openTime"] = {"hours": h_o, "minutes": m_o}
        periode["closeTime"] = {"hours": h_f, "minutes": m_f}
    return periode


def construire_periodes_exceptionnelles(date_iso: str, ferme: bool, creneaux: list = None) -> list[dict]:
    """
    Une ou plusieurs periodes Google pour une meme date : un creneau par plage d'ouverture
    (matin puis apres-midi pour une coupure de midi). creneaux : [(ouverture, fermeture), ...] au format "HH:MM".
    """
    if ferme or not creneaux:
        return [construire_periode_exceptionnelle(date_iso, True)]
    return [construire_periode_exceptionnelle(date_iso, False, ouverture, fermeture) for ouverture, fermeture in creneaux]


NB_JOURS_MAX_PLAGE = 62


def jours_de_la_plage(date_debut: str, date_fin: str = "") -> list[str]:
    """Dates "AAAA-MM-JJ" du debut a la fin incluse (la seule date de debut si pas de fin). ValueError si la plage est invalide."""
    from datetime import date as _date, timedelta as _timedelta
    debut = _date.fromisoformat(date_debut)
    fin = _date.fromisoformat(date_fin) if date_fin else debut
    if fin < debut:
        raise ValueError("La date de fin doit être le même jour ou après la date de début.")
    nb = (fin - debut).days + 1
    if nb > NB_JOURS_MAX_PLAGE:
        raise ValueError(f"Plage trop longue ({nb} jours) : {NB_JOURS_MAX_PLAGE} jours au plus.")
    return [(debut + _timedelta(days=i)).isoformat() for i in range(nb)]


def fusionner_horaires_exceptionnels(special_hours_actuelles: dict, nouvelle_periode) -> list[dict]:
    """
    L'API Google remplace l'integralite de specialHours.specialHourPeriods a
    chaque ecriture (pas de fusion cote serveur) : il faut donc reconstruire
    nous-memes la liste complete. On retire une eventuelle periode deja
    definie pour la meme date (ecrasement volontaire, ex. mise a jour d'un
    jour ferie deja programme) et on garde toutes les autres dates telles quelles.
    """
    nouvelles = nouvelle_periode if isinstance(nouvelle_periode, list) else [nouvelle_periode]     # un creneau (dict) ou plusieurs (liste)
    dates_cibles = [p["startDate"] for p in nouvelles]                                          # une ou plusieurs dates (plage de jours)
    conservees = [
        p for p in (special_hours_actuelles or {}).get("specialHourPeriods", [])
        if p.get("startDate") not in dates_cibles
    ]
    conservees.extend(nouvelles)
    return conservees


CRITERES_COMPLETUDE = [
    ("telephone", "Téléphone"),
    ("site_web", "Site web"),
    ("description", "Description"),
    ("horaires", "Horaires"),
    ("categorie_secondaire", "Catégorie secondaire"),
]


def score_completude(infos: dict) -> dict:
    """
    Score simple base uniquement sur la lecture deja faite via
    obtenir_infos_fiche (aucun appel API supplementaire, donc utilisable sur
    beaucoup de fiches sans ralentir). Les photos ne sont volontairement pas
    incluses ici (necessiterait un appel media a part par fiche) - elles
    restent visibles individuellement sur la page de chaque client.
    """
    infos = infos or {}
    presents = {
        "telephone": bool((infos.get("phoneNumbers") or {}).get("primaryPhone")),
        "site_web": bool(infos.get("websiteUri")),
        "description": bool((infos.get("profile") or {}).get("description")),
        "horaires": bool((infos.get("regularHours") or {}).get("periods")),
        "categorie_secondaire": bool((infos.get("categories") or {}).get("additionalCategories")),
    }
    manquants = [libelle for cle, libelle in CRITERES_COMPLETUDE if not presents[cle]]
    return {
        "score": len(CRITERES_COMPLETUDE) - len(manquants),
        "total": len(CRITERES_COMPLETUDE),
        "manquants": manquants,
    }


# Photos que Google recommande d'ajouter dans son propre "Complétez la fiche"
# (categorie de la photo, voir google_business.CATEGORIES_PHOTO) : estimation
# a partir des photos deja presentes sur la fiche, pas le verdict de Google
# lui-meme (son score "Efficacite de la fiche" et sa liste d'actions ne sont
# exposes par aucune API). Non applicable a toutes les activites (une
# entreprise sans local n'a pas de "vitrine"), d'ou l'usage en information
# dans l'export, pas dans score_completude.
CRITERES_PHOTOS = [
    ("EXTERIOR", "Photo de vitrine"),
    ("INTERIOR", "Photos de l'intérieur"),
    ("LOGO", "Logo"),
    ("COVER", "Photo de couverture"),
]


def photos_manquantes(photos: list[dict]) -> list[str]:
    categories = {photo.get("categorie") for photo in photos or []}
    return [libelle for cle, libelle in CRITERES_PHOTOS if cle not in categories]


def types_service_categories(
    identifiants, categorie_ids: list[str], langue: str = "fr", region: str = "FR"
) -> dict[str, list[dict]]:
    """
    Vocabulaire ferme des types de service standard Google pour une ou
    plusieurs categories (format "categories/gcid:xxx"). Renvoie
    {categorie_id: [{"id": serviceTypeId, "libelle": displayName}, ...]}.
    Necessite view=FULL (categories.batchGet en view=BASIC, utilise ailleurs
    pour la recherche de categorie, ne renvoie pas serviceTypes).

    Constate empiriquement : cet endpoint renvoie parfois, de facon
    intermittente (meme requete, meme categorie), une entree serviceTypes
    vide ({} sans serviceTypeId ni displayName) a la place du vrai contenu -
    ces entrees inexploitables sont filtrees plutot que remontees telles
    quelles (un type de service sans nom ni id n'a aucun sens cote UI).
    """
    categorie_ids = [c for c in categorie_ids if c]
    if not categorie_ids:
        return {}
    url = "https://mybusinessbusinessinformation.googleapis.com/v1/categories:batchGet"
    params = [("names", cid) for cid in categorie_ids]
    params += [("languageCode", langue), ("regionCode", region), ("view", "FULL")]
    reponse = requests.get(url, headers={"Authorization": f"Bearer {identifiants.token}"}, params=params)
    if reponse.status_code != 200:
        raise RuntimeError(f"Echec de la lecture des types de service (code {reponse.status_code}) : {reponse.text}")
    resultat = {}
    for categorie in reponse.json().get("categories", []):
        resultat[categorie.get("name", "")] = [
            {"id": t.get("serviceTypeId", ""), "libelle": t.get("displayName", "")}
            for t in categorie.get("serviceTypes", [])
            if t.get("serviceTypeId") and t.get("displayName")
        ]
    return resultat


def libelles_types_service(
    identifiants, categorie_ids: list[str], langue: str = "fr", region: str = "FR"
) -> dict[str, str]:
    """{serviceTypeId: displayName} a plat, toutes categories donnees confondues - pour etiqueter les structuredServiceItem deja presents sur une fiche (voir etiquette_service)."""
    par_categorie = types_service_categories(identifiants, categorie_ids, langue, region)
    plat = {}
    for types in par_categorie.values():
        for t in types:
            plat[t["id"]] = t["libelle"]
    return plat


def etiquette_service(item: dict, libelles_types: dict = None) -> str:
    """
    Libelle lisible pour un ServiceItem. Deux formes possibles cote Google :
    freeFormServiceItem (service redige librement par l'etablissement) ou
    structuredServiceItem (type standard du vocabulaire ferme de Google,
    identifie seulement par un serviceTypeId sans libelle humain dans la
    reponse de lecture de la fiche - libelles_types (voir
    libelles_types_service) permet de le retrouver ; a defaut, l'id technique
    brut est affiche).
    """
    freeform = item.get("freeFormServiceItem")
    if freeform:
        return (freeform.get("label") or {}).get("displayName", "(sans nom)")
    structure = item.get("structuredServiceItem")
    if structure:
        service_type_id = structure.get("serviceTypeId", "?")
        if libelles_types and service_type_id in libelles_types:
            return libelles_types[service_type_id]
        return f"Type standard Google : {service_type_id}"
    return "(service)"


def description_service(item: dict) -> str:
    freeform = item.get("freeFormServiceItem")
    if freeform:
        return (freeform.get("label") or {}).get("description", "")
    structure = item.get("structuredServiceItem")
    if structure:
        return structure.get("description", "")
    return ""


def prix_service(item: dict) -> str:
    prix = item.get("price")
    if not prix:
        return ""
    devise = prix.get("currencyCode", "EUR")
    unites = prix.get("units", "0")
    return f"{unites} €" if devise == "EUR" else f"{unites} {devise}"


def construire_service_libre(categorie_id: str, nom: str, description: str, prix_euros: str) -> dict:
    """Construit un ServiceItem freeFormServiceItem (seul type creable ici, voir etiquette_service)."""
    label = {"displayName": nom.strip()}
    if description.strip():
        label["description"] = description.strip()
    item = {"freeFormServiceItem": {"category": categorie_id, "label": label}}
    prix_euros = prix_euros.strip()
    if prix_euros:
        item["price"] = {"currencyCode": "EUR", "units": str(int(float(prix_euros))), "nanos": 0}
    return item


def horaires_par_jour(regular_hours: dict):
    """
    Regroupe les periodes Google par jour, editables individuellement dans le
    formulaire (plusieurs periodes par jour = coupures, ex. fermeture le midi).

    Seules les periodes contenues dans une seule journee (openDay == closeDay)
    sont editables ici. Les jours ayant au moins une periode qui deborde sur
    un autre jour (ex. ouvert jusqu'a 2h du matin) sont laisses de cote dans
    jours_verrouilles : impossible de les representer sans gerer un changement
    de jour, donc on les laisse en lecture seule (a modifier depuis l'app Google).

    Cas 24h/24 : Google le represente avec openTime=00:00 et closeTime a
    hours=24 le meme jour (cf. doc officielle TimePeriod). Un <input type="time">
    HTML ne peut pas contenir "24:00" (max 23:59), d'ou un champ signale a part
    plutot que forme dans une chaine "HH:MM".

    Renvoie (horaires, jours_verrouilles) :
    - horaires : {jour: {"vingt_quatre_heures": bool, "periodes": [{"ouverture": "HH:MM", "fermeture": "HH:MM"}, ...]}}
      (periodes vide si vingt_quatre_heures ; jour absent = ferme)
    - jours_verrouilles : set des jours a horaires "a cheval sur minuit", non editables ici
    """
    periodes_par_jour = {}
    jours_verrouilles = set()
    for periode in (regular_hours or {}).get("periods", []):
        jour_ouverture = periode.get("openDay")
        jour_fermeture = periode.get("closeDay")
        if jour_ouverture != jour_fermeture:
            jours_verrouilles.add(jour_ouverture)
            jours_verrouilles.add(jour_fermeture)
            continue
        periodes_par_jour.setdefault(jour_ouverture, []).append(periode)

    horaires = {}
    for jour, periodes in periodes_par_jour.items():
        if jour in jours_verrouilles:
            continue
        premiere = periodes[0]
        vingt_quatre_heures = (
            len(periodes) == 1
            and premiere.get("openTime", {}).get("hours", 0) == 0
            and premiere.get("openTime", {}).get("minutes", 0) == 0
            and premiere.get("closeTime", {}).get("hours") == 24
        )
        if vingt_quatre_heures:
            horaires[jour] = {"vingt_quatre_heures": True, "periodes": []}
            continue
        periodes_triees = sorted(
            periodes,
            key=lambda p: (p.get("openTime", {}).get("hours", 0), p.get("openTime", {}).get("minutes", 0)),
        )
        horaires[jour] = {
            "vingt_quatre_heures": False,
            "periodes": [
                {
                    "ouverture": f"{p.get('openTime', {}).get('hours', 0):02d}:{p.get('openTime', {}).get('minutes', 0):02d}",
                    "fermeture": f"{p.get('closeTime', {}).get('hours', 0):02d}:{p.get('closeTime', {}).get('minutes', 0):02d}",
                }
                for p in periodes_triees
            ],
        }
    return horaires, jours_verrouilles
