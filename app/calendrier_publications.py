"""
Calendrier des publications (/calendrier, demande de Jonathan du 29/12/2026, apres la comparaison avec OneUp) : sur un mois, tout ce qui est
programme, a relire, en pause, en echec ou publie, tous clients et tous reseaux (Google, Facebook, Instagram, LinkedIn, stories). Lecture en base
seulement. Changer une date (glisser-deposer ou champ) modifie les memes lignes que les pages habituelles : rien n'est publie ni envoye d'ici.
"""

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session, defer

from . import linkedin_pages, meta_publish, models, publications_serie as serie, stories
from .database import obtenir_session

JOURS_MAX = 62                  # une vue couvre au plus 6 semaines
MAX_DEPLACEMENTS = 2000
LOT_GROUPE = 4                  # a partir de 4 fiches, un envoi « Posts en masse » fait une seule carte

PROGRAMMEE, BROUILLON, PAUSE, ECHEC, PUBLIEE, EN_COURS = "programmee", "brouillon", "pause", "echec", "publiee", "en_cours"
ETATS_FILE = {"EN_ATTENTE": PROGRAMMEE, "EN_PAUSE": PAUSE, "ECHEC": ECHEC, "PUBLIE": PUBLIEE}
ETATS_STORY = {stories.BROUILLON: BROUILLON, stories.PROGRAMMEE: PROGRAMMEE, stories.EN_PAUSE: PAUSE, stories.EN_COURS: EN_COURS,
               stories.PUBLIEE: PUBLIEE, stories.ECHEC: ECHEC}
DEPLACABLES = (PROGRAMMEE, BROUILLON, PAUSE, ECHEC)
FILES = {"facebook": models.PostMetaProgramme, "instagram": models.PostInstagramProgramme, "linkedin": models.PostLinkedInProgramme}
ORDRE = ("google", "facebook", "instagram", "linkedin", "linkedin_page", "story")


class Refus(RuntimeError):
    pass


def etat_google(statut: str) -> str:
    """Etat affiche d'un post Google ; vide pour un post retire."""
    if statut in ("ECHEC_PUBLICATION", "PUBLIE_REJECTED"):
        return ECHEC
    if (statut or "").startswith("PUBLIE_"):
        return PUBLIEE
    return {"BROUILLON": BROUILLON, "A_PUBLIER": PROGRAMMEE, "EN_PAUSE": PAUSE}.get(statut, "")


def _moment_google(post) -> datetime:
    try:
        heure = datetime.strptime(post.heure_prevue or "00:00", "%H:%M").time()
    except ValueError:
        heure = datetime.min.time()
    return datetime.combine(post.date_prevue, heure)


def _suivis(db: Session) -> dict:
    """{(reseau, id de la ligne en file): publication de « Programmer une periode »}."""
    pubs = {p.id: p for p in db.query(serie.PublicationSerie).all()}
    trouves = {}
    for p in pubs.values():
        if p.facebook_id:
            trouves[("facebook", p.facebook_id)] = p
        if p.instagram_id:
            trouves[("instagram", p.instagram_id)] = p
    for reseau, table, champ in (("linkedin", serie.LinkedinPublicationSerie, "linkedin_id"), ("linkedin_page", serie.PageLinkedinPublicationSerie, "linkedin_id"),
                                 ("google", serie.GooglePublicationSerie, "post_id")):
        for ligne in db.query(table).filter(getattr(table, champ).isnot(None)).all():
            if ligne.publication_id in pubs:
                trouves[("linkedin" if reseau == "linkedin_page" else reseau, getattr(ligne, champ))] = pubs[ligne.publication_id]
    return trouves


def lire(db: Session, debut: date, fin: date) -> list:
    """Une entree par ligne de publication entre ces deux jours (inclus)."""
    clients = {c.id: c for c in db.query(models.Client).all()}
    suivis = _suivis(db)
    depart, limite = datetime.combine(debut, datetime.min.time()), datetime.combine(fin + timedelta(days=1), datetime.min.time())
    entrees = []

    def ajouter(type_, identifiant, client_id, quand, etat, reseau, texte, image="", lien="", video=False, lot="", nom=""):
        if not etat:
            return
        entrees.append({"type": type_, "id": identifiant, "client_id": client_id, "nom": nom or (clients[client_id].nom if client_id in clients else "Sans client"),
                        "quand": quand, "etat": etat, "reseau": reseau, "texte": (texte or "").strip(), "image": image or "", "lien": lien, "video": video, "lot": lot})

    for p in db.query(models.Post).filter(models.Post.date_prevue >= debut, models.Post.date_prevue <= fin).all():
        ajouter("google", p.id, p.client_id, _moment_google(p), etat_google(p.statut), "google", p.texte, p.image_url, f"/posts/{p.id}", lot=p.lot_id or "")

    for reseau in ("facebook", "instagram"):
        modele = FILES[reseau]
        for p in db.query(modele).filter(modele.publier_le >= depart, modele.publier_le < limite).all():
            etat = ETATS_FILE.get(p.etat, EN_COURS)
            suivi = suivis.get((reseau, p.id))
            if suivi is not None:
                lien = f"/studio-posts/{p.client_id}"
            else:
                lien = f"/clients/{p.client_id}" if etat in (PUBLIEE, EN_COURS) else f"/publication-multi/{reseau}/{p.id}/modifier"
            images = meta_publish.urls_depuis_champ(p.image_url) if p.image_url else []
            ajouter(reseau, p.id, p.client_id, p.publier_le, etat, reseau, p.texte, (images or [p.couverture_url or ""])[0], lien, bool(p.video_url))

    modele = models.PostLinkedInProgramme
    du_compte = {}
    for c in clients.values():
        for compte in linkedin_pages.comptes_du_client(c):
            du_compte.setdefault(compte, []).append(c.id)
    requete = db.query(modele).options(defer(modele.image_donnees), defer(modele.video_donnees), defer(modele.document_donnees))   # jamais les fichiers
    for p in requete.filter(modele.publier_le >= depart, modele.publier_le < limite).all():
        etat = ETATS_FILE.get(p.etat, EN_COURS)
        suivi, relies = suivis.get(("linkedin", p.id)), du_compte.get(p.compte_linkedin_id, [])
        client_id = suivi.client_id if suivi is not None else (relies[0] if len(relies) == 1 else None)
        nom = "" if client_id else f"LinkedIn : {p.compte.libelle if p.compte else 'compte retiré'}"
        if suivi is not None:
            lien = f"/studio-posts/{suivi.client_id}"
        else:
            lien = "" if etat in (PUBLIEE, EN_COURS) else f"/publication-multi/linkedin/{p.id}/modifier"
        ajouter("linkedin", p.id, client_id, p.publier_le, etat, "linkedin_page" if linkedin_pages.est_page(p.compte) else "linkedin", p.texte, "", lien, nom=nom)

    for s in db.query(stories.Story).filter(stories.Story.publier_le >= depart, stories.Story.publier_le < limite).all():
        ajouter("story", s.id, s.client_id, s.publier_le, ETATS_STORY.get(s.etat, ""), "story", s.titre or s.texte, s.image_url, f"/studio-stories/{s.client_id}")

    for pub in db.query(serie.PublicationSerie).filter(serie.PublicationSerie.etat == serie.BROUILLON, serie.PublicationSerie.publier_le >= depart,
                                                       serie.PublicationSerie.publier_le < limite).all():
        for reseau in serie.liste_reseaux(pub):
            ajouter("serie", pub.id, pub.client_id, pub.publier_le, BROUILLON, reseau, serie.texte_pour(pub, reseau), pub.image_url or pub.photo_url,
                    f"/studio-posts/{pub.client_id}")
    return entrees


def cartes(db: Session, debut: date, fin: date, qui: str = "", reseau: str = "") -> list:
    """
    Les entrees rassemblees en cartes : un client au meme moment = une carte (ses reseaux) ; les agences d'un groupe isole = une carte par jour ;
    un envoi « Posts en masse » = une carte. qui : « c:<client> » ou « g:<groupe> » ; reseau : montre les cartes qui le contiennent.
    """
    isoles = {}
    for e in db.query(models.Etiquette).filter(models.Etiquette.isolee == True).all():          # noqa: E712
        for c in e.clients:
            isoles[c.id] = e
    entrees = lire(db, debut, fin)
    if qui.startswith("c:"):
        entrees = [x for x in entrees if str(x["client_id"]) == qui[2:]]
    elif qui.startswith("g:"):
        entrees = [x for x in entrees if x["client_id"] in isoles and str(isoles[x["client_id"]].id) == qui[2:]]

    lots = {}
    for x in entrees:
        if x["lot"] and x["client_id"] not in isoles:
            lots.setdefault((x["lot"], x["quand"].date(), x["etat"]), set()).add(x["client_id"])

    groupes = {}
    for x in entrees:
        jour = x["quand"].date()
        if x["type"] == "story":
            cle = ("story", x["id"])
        elif x["client_id"] in isoles:
            cle = ("groupe", isoles[x["client_id"]].id, jour, x["etat"])
        elif len(lots.get((x["lot"], jour, x["etat"]), ())) >= LOT_GROUPE:
            cle = ("lot", x["lot"], jour, x["etat"])
        elif x["type"] == "serie":
            cle = ("serie", x["id"])
        else:
            cle = ("client", x["client_id"] or x["nom"], x["quand"].replace(second=0, microsecond=0), x["etat"])
        groupes.setdefault(cle, []).append(x)

    resultat = []
    for cle, lignes in groupes.items():
        lignes.sort(key=lambda x: (x["quand"], ORDRE.index(x["reseau"])))
        premiere = lignes[0]
        fiches = {x["client_id"] for x in lignes}
        titre = premiere["nom"]
        lien = premiere["lien"]
        if cle[0] == "groupe":
            etiquette = isoles[premiere["client_id"]]
            titre, lien = f"{etiquette.nom} ({len(fiches)} agence{'s' if len(fiches) > 1 else ''})", f"/?etiquette_id={etiquette.id}"
            if len(fiches) == 1:
                titre, lien = f"{etiquette.nom} : {premiere['nom']}", premiere["lien"]
        elif cle[0] == "lot":
            titre, lien = f"Envoi groupé ({len(fiches)} fiches)", f"/posts/lot/{premiere['lot']}"
        reseaux = [r for r in ORDRE if any(x["reseau"] == r for x in lignes)]
        if reseau and reseau not in reseaux:
            continue
        details, vus = [], set()
        for x in lignes:
            marque = (x["reseau"], x["texte"])
            if marque not in vus and len(details) < 6:
                vus.add(marque)
                details.append({"reseau": x["reseau"], "texte": x["texte"], "lien": x["lien"], "image": x["image"], "video": x["video"]})
        elements = list({(x["type"], x["id"]): {"type": x["type"], "id": x["id"], "quand": x["quand"].strftime("%Y-%m-%dT%H:%M")} for x in lignes}.values())
        deplacable = premiere["etat"] in DEPLACABLES and not (cle[0] == "story" and premiere["etat"] == ECHEC)
        resultat.append({
            "cle": "|".join(str(c) for c in cle), "date": premiere["quand"].strftime("%Y-%m-%d"), "heure": premiere["quand"].strftime("%H:%M"),
            "titre": titre, "fiches": len(fiches), "reseaux": reseaux, "etat": premiere["etat"], "lien": lien, "deplacable": deplacable,
            "elements": elements, "details": details,
        })
    resultat.sort(key=lambda c: (c["date"], c["heure"], c["titre"].lower()))
    return resultat


def deplacer(db: Session, elements: list, maintenant: datetime = None) -> dict:
    """
    elements : [{type, id, quand « AAAA-MM-JJTHH:MM »}]. Tout ou rien. Un brouillon reste un brouillon, une publication en pause reste en pause ;
    une publication en echec repart dans la file a la nouvelle date. Renvoie les anciennes dates (pour annuler).
    """
    maintenant = maintenant or stories.maintenant_local()
    if not 1 <= len(elements) <= MAX_DEPLACEMENTS:
        raise Refus("Aucune publication à déplacer.")
    suivis, avant, relancees, publications = _suivis(db), [], 0, {}
    for element in elements:
        try:
            type_, identifiant = str(element["type"]), int(element["id"])
            nouveau = datetime.strptime(str(element["quand"])[:16], "%Y-%m-%dT%H:%M")
        except (KeyError, TypeError, ValueError):
            raise Refus("Date invalide.")
        if nouveau <= maintenant:
            raise Refus("Cette date est déjà passée.")
        if type_ == "google":
            ligne = db.get(models.Post, identifiant)
            etat = etat_google(ligne.statut) if ligne and ligne.date_prevue else ""
            ancien = _moment_google(ligne) if etat else None
        elif type_ in FILES:
            modele = FILES[type_]
            requete = db.query(modele).filter(modele.id == identifiant)
            if type_ == "linkedin":
                requete = requete.options(defer(modele.image_donnees), defer(modele.video_donnees), defer(modele.document_donnees))
            ligne = requete.first()
            etat, ancien = (ETATS_FILE.get(ligne.etat, EN_COURS), ligne.publier_le) if ligne else ("", None)
        elif type_ == "story":
            ligne = db.get(stories.Story, identifiant)
            etat, ancien = (ETATS_STORY.get(ligne.etat, ""), ligne.publier_le) if ligne else ("", None)
            if etat == ECHEC:
                raise Refus("Une story en échec se reprogramme depuis le studio des stories.")
        elif type_ == "serie":
            ligne = db.get(serie.PublicationSerie, identifiant)
            etat, ancien = (BROUILLON, ligne.publier_le) if ligne and ligne.etat == serie.BROUILLON else ("", None)
        else:
            raise Refus("Publication inconnue.")
        if not etat:
            raise Refus("Publication introuvable : recharge la page.")
        if etat not in DEPLACABLES:
            raise Refus("Cette publication est déjà partie, ou en train de partir.")
        if etat == PROGRAMMEE and ancien <= maintenant + timedelta(minutes=1):
            raise Refus("Cette publication est en train de partir : recharge la page dans une minute.")
        avant.append({"type": type_, "id": identifiant, "quand": ancien.strftime("%Y-%m-%dT%H:%M")})
        if type_ == "google":
            ligne.date_prevue, ligne.heure_prevue = nouveau.date(), nouveau.strftime("%H:%M")
            if etat == ECHEC:
                vue = serie.LigneGoogle(ligne)
                vue.etat, vue.erreur = "EN_ATTENTE", ""
        else:
            ligne.publier_le = nouveau
            if type_ in FILES and etat == ECHEC:
                ligne.etat, ligne.erreur = "EN_ATTENTE", None
            if type_ == "story":
                ligne.maj_le = datetime.utcnow()
        relancees += etat == ECHEC
        suivi = suivis.get((type_, identifiant))
        if suivi is not None:                            # la page « Programmer une periode » doit montrer la meme date
            publications[suivi.id] = (suivi, min(nouveau, publications.get(suivi.id, (None, nouveau))[1]))
    for pub, quand in publications.values():
        pub.publier_le = quand
    db.commit()
    return {"ok": True, "n": len(avant), "relancees": relancees, "avant": [] if relancees else avant}


def creer_routeur(templates, utilisateur_connecte, rediriger_si_non_connecte) -> APIRouter:
    routeur = APIRouter(prefix="/calendrier")

    @routeur.get("", response_class=HTMLResponse)
    def page(request: Request, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        groupes = db.query(models.Etiquette).filter(models.Etiquette.isolee == True).order_by(models.Etiquette.nom).all()          # noqa: E712
        isoles = {c.id for e in groupes for c in e.clients}
        clients = [c for c in db.query(models.Client).order_by(models.Client.nom).all() if c.id not in isoles]
        return templates.TemplateResponse(request, "calendrier.html", {"page_actuelle": "calendrier", "clients": clients, "groupes": groupes})

    @routeur.get("/donnees")
    def donnees(request: Request, debut: str = "", fin: str = "", qui: str = "", reseau: str = "", db: Session = Depends(obtenir_session)):
        if not utilisateur_connecte(request):
            return JSONResponse({"erreur": "Session expirée : recharge la page."}, status_code=401)
        try:
            d, f = date.fromisoformat(debut), date.fromisoformat(fin)
        except ValueError:
            return JSONResponse({"erreur": "Dates invalides."}, status_code=400)
        if not 0 <= (f - d).days <= JOURS_MAX:
            return JSONResponse({"erreur": "Période trop longue."}, status_code=400)
        maintenant = stories.maintenant_local()
        return {"cartes": cartes(db, d, f, qui, reseau), "aujourd_hui": maintenant.strftime("%Y-%m-%d")}

    @routeur.post("/deplacer")
    def changer(request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        if not utilisateur_connecte(request):
            return JSONResponse({"erreur": "Session expirée : recharge la page."}, status_code=401)
        elements = corps.get("elements")
        try:
            return deplacer(db, [e for e in elements if isinstance(e, dict)] if isinstance(elements, list) else [])
        except Refus as erreur:
            db.rollback()
            return JSONResponse({"erreur": str(erreur)}, status_code=400)

    return routeur
