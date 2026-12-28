"""
Page d'accueil de la plateforme (demande de Jonathan, 28/12/2026) : « la possibilite de faire une demande ecrite, genre ecris-moi x publications sur
Facebook pour tel client entre telle et telle date, et que s'il a besoin de complements il me le demande », plus un resume de ce qui attend.

La demande ecrite ne publie rien et ne redige rien elle-meme : l'IA la traduit en « lots » (client, reseaux, dates, consignes) ou pose ses questions ;
apres le clic de Jonathan, le navigateur fait preparer les brouillons par « Programmer une periode » (/studio-posts), ou il les relit et les programme.
L'IA ne choisit pas les dates une a une : elle donne la periode et le nombre, c'est le code qui les repartit (voir repartir_dates).

Le resume ne lit que la base (aucun appel a Google ou Meta) : il s'affiche tout de suite.
"""

import json
import logging
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from . import chat_site, claude_generation, linkedin_pages, models, publications_serie as serie, stories
from .database import obtenir_session

journal = logging.getLogger("tableau_bord")

MAX_PAR_LOT = 30                 # publications d'un client dans une demande
MAX_TOTAL = 60
MAX_MESSAGES = 12                # tours de conversation relus par l'IA
MAX_CONTEXTE_CLIENT = 5000
JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
# visuels qu'on peut faire alterner d'une date a l'autre (demande du 28/12/2026) : les styles d'illustration sont ceux des options de l'image IA
STYLES_DESSIN = {ident: libelle for ident, libelle, _ in claude_generation.OPTIONS_VISUEL["illustration"]}
NOMS_VISUELS = {"photo": "photo du client", "ia": "photo créée par l'IA", "affiche": "affiche de marque", "carrousel": "carrousel", "aucune": "sans image",
                **STYLES_DESSIN}

_TEXTE, _ENTIER = {"type": "string"}, {"type": "integer"}


def _objet(champs: dict) -> dict:
    return {"type": "object", "properties": champs, "required": list(champs), "additionalProperties": False}


SCHEMA = _objet({
    "type": {"type": "string", "enum": ["question", "plan", "refus"]},
    "message": _TEXTE,
    "clients": {"type": "array", "items": _ENTIER},
    "lots": {"type": "array", "items": _objet({
        "client_id": _ENTIER,
        "reseaux": {"type": "array", "items": {"type": "string", "enum": list(serie.RESEAUX)}},
        "date_debut": _TEXTE, "date_fin": _TEXTE, "nombre": _ENTIER,
        "jours": {"type": "array", "items": _ENTIER},
        "heure": _TEXTE,
        "dates_precises": {"type": "array", "items": _TEXTE},
        "consignes": _TEXTE,
        "visuels": {"type": "array", "items": {"type": "string", "enum": list(NOMS_VISUELS)}},
        "sans_personne": {"type": "boolean"},
        "adapter": {"type": "boolean"},
        "bouton_google": {"type": "string", "enum": list(serie.BOUTONS_GOOGLE)},
        "url_google": _TEXTE,
    })},
})


# ------------------------------------------------------------------ demande ecrite

def _clients(db: Session) -> list:
    return db.query(models.Client).order_by(models.Client.nom).all()


def _ligne_client(client) -> str:
    relies = [serie.NOMS[r] for r in serie.RESEAUX if serie.pret(client, r)]
    espace = next((e.nom for e in client.etiquettes if e.isolee), "")
    return f"{client.id} | {client.nom}{f' (groupe {espace})' if espace else ''} | {', '.join(relies) or 'aucun réseau relié'}"


def _prompt(clients: list, messages: list, contextes: str, maintenant: datetime) -> str:
    echange = "\n".join(f"{'JONATHAN' if m['role'] == 'jonathan' else 'TOI'} : {m['texte']}" for m in messages)
    return (
        "Tu es l'assistant de la plateforme de Jonathan, qui gère la communication locale de ses clients. Il t'écrit une demande de publications ; "
        "tu la traduis en lots que la plateforme préparera en brouillons (rien n'est publié sans lui).\n\n"
        f"Aujourd'hui : {JOURS[maintenant.weekday()]} {maintenant:%Y-%m-%d}, {maintenant:%H:%M}.\n\n"
        "CLIENTS (identifiant | nom | réseaux reliés) :\n" + "\n".join(_ligne_client(c) for c in clients) + "\n\n"
        + (f"CE QUE LA PLATEFORME SAIT DU OU DES CLIENTS CONCERNÉS :\n{contextes}\n\n" if contextes else "")
        + f"ÉCHANGE (le dernier message est celui à traiter) :\n{echange}\n\n"
        "RÉPONDS :\n"
        "- type « question » s'il manque une information indispensable : le client (ou deux clients possibles), le nombre de publications (ou le rythme), "
        "la période, les réseaux, ou un fait que ses publications doivent annoncer (une offre sans son contenu, un événement sans sa date, un horaire non précisé). "
        "Pose toutes les questions d'un coup, courtes, en tutoyant Jonathan. Ne demande JAMAIS ce qui est facultatif : le sujet (tu peux le déduire du métier), "
        "l'heure, les images, le bouton. Ne repose pas une question à laquelle il a déjà répondu (« comme tu veux » est une réponse).\n"
        "- Si un réseau demandé n'est pas relié à ce client, ce n'est pas un refus : pose une question qui le dit et propose les réseaux reliés, ou de préparer "
        "quand même des brouillons (qu'il ne pourra pas programmer tant que le réseau n'est pas relié ; impossible pour Google). S'il confirme, fais le plan.\n"
        "- type « plan » quand tout y est : « message » résume en une phrase ce qui va être préparé.\n"
        "- type « refus » si ce n'est pas une demande de publications Google, Facebook, Instagram ou LinkedIn : dis en une phrase ce que tu sais faire ici "
        "(pour un article de blog, une réponse à un avis, une vidéo ou les posts de tout un groupe d'agences, renvoie vers la page concernée de la plateforme).\n"
        "- « clients » : les identifiants des clients dont parle la demande (même pour une question).\n\n"
        "RÈGLES DES LOTS (vides si type n'est pas « plan ») :\n"
        "- LinkedIn : « linkedin » est le profil personnel, « linkedin_page » la page entreprise. « Sur LinkedIn » sans précision = celui qui est relié ; "
        "si les deux le sont, demande lequel (profil, page ou les deux).\n"
        "- Un lot par client. Un second lot pour le même client seulement si les réseaux n'ont pas les mêmes jours ou heures.\n"
        "- client_id : pris dans la liste. S'il existe plusieurs fiches au même nom, celle qui a les réseaux demandés.\n"
        "- date_debut et date_fin : AAAA-MM-JJ, les bornes incluses de la période. « En janvier » = du 1er au 31 janvier à venir. "
        "nombre : le total sur la période (« 2 par semaine pendant 5 semaines » = 10).\n"
        "- jours : les jours de la semaine demandés (0 = lundi ... 6 = dimanche), liste vide sinon. heure : HH:MM si demandée, sinon chaîne vide.\n"
        "- dates_precises : seulement si Jonathan cite des dates une à une (AAAA-MM-JJ) ; la période et le nombre sont alors ignorés.\n"
        "- consignes : en français, tout ce qu'il a dit sur le contenu (sujets, faits, ton, choses à éviter), sans les dates, les réseaux ni le genre d'images. "
        "N'ajoute aucun fait de toi-même. Vide s'il n'a rien précisé.\n"
        "- visuels : les genres d'images à faire alterner d'une publication à l'autre, dans l'ordre où il les cite (une seule valeur s'il n'en veut qu'un). "
        "Par défaut [\"photo\"]. Valeurs : " + " ; ".join(f"{cle} = {nom}" for cle, nom in NOMS_VISUELS.items()) + ". « Photo par IA » = ia ; « BD » sans précision = bd ; "
        "« création(s) visuelle(s) », « visuel comme une pub » = affiche, un genre à part entière : « alterne les créations visuelles, le style BD et des photos par IA » "
        "donne les trois [\"affiche\", \"bd\", \"ia\"] ; n'oublie aucun genre cité ; « varie les visuels » sans dire lesquels = [\"photo\", \"ia\", \"bd\", \"affiche\"] ; "
        "carrousel et dessins seulement s'il les demande (ou dans ce cas-là). Ne pose pas de question sur les images.\n"
        "- sans_personne : true s'il ne veut personne sur les images créées. adapter : true s'il veut un texte différent sur Facebook et Instagram.\n"
        "- bouton_google : « CALL » par défaut ; url_google vide sauf s'il donne l'adresse d'un bouton."
    )


def _date(texte: str):
    try:
        return datetime.strptime(str(texte)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def repartir_dates(debut: date, fin: date, nombre: int, jours: list, heure: str, precises: list, maintenant: datetime):
    """(dates « AAAA-MM-JJTHH:MM » triees et a venir, ce qui ne va pas ou "")."""
    try:
        h = datetime.strptime(heure, "%H:%M").time()
    except ValueError:
        return [], f"heure illisible ({heure})"

    def a_venir(jour):
        return datetime.combine(jour, h) > maintenant

    if precises:
        jours_cites = sorted({d for d in (_date(p) for p in precises) if d and a_venir(d)})
        if not jours_cites:
            return [], "les dates citées sont déjà passées"
    else:
        if not debut or not fin or fin < debut or (fin - debut).days > 366:
            return [], "la période n'est pas claire"
        voulus = {j for j in (jours or []) if 0 <= j <= 6}
        tous = [debut + timedelta(days=i) for i in range((fin - debut).days + 1)]
        candidats = [d for d in tous if a_venir(d) and (not voulus or d.weekday() in voulus)]
        if not voulus:                                   # sans jour demande : en semaine tant que ca suffit
            semaine = [d for d in candidats if d.weekday() < 5]
            if nombre <= len(semaine):
                candidats = semaine
        if nombre < 1:
            return [], "il manque le nombre de publications"
        if not candidats:
            return [], "la période est déjà passée"
        if nombre > len(candidats):
            return [], f"{nombre} publications demandées pour {len(candidats)} jour(s) possible(s) : au plus une par jour"
        jours_cites = [candidats[int((k + 0.5) * len(candidats) / nombre)] for k in range(nombre)]
    return [f"{d.isoformat()}T{h:%H:%M}" for d in jours_cites], ""


def _deja_prevues(db: Session, client, reseaux: list, debut: str, fin: str) -> list:
    """Alertes de doublon : publications deja en attente sur ces reseaux pendant la periode."""
    alertes = []
    for reseau in reseaux:
        lignes = serie._en_attente_ailleurs(db, client, reseau)
        n = sum(1 for l in lignes if l.etat == "EN_ATTENTE" and debut[:10] <= l.publier_le.date().isoformat() <= fin[:10])
        if n:
            alertes.append(f"{n} publication{'s' if n > 1 else ''} {serie.NOMS[reseau]} déjà programmée{'s' if n > 1 else ''} sur cette période.")
    return alertes


def construire_plan(db: Session, lots: list, clients: dict, maintenant: datetime, nom_affiche):
    """(lots verifies et prets a preparer, problemes en francais)."""
    plan, problemes = [], []
    for lot in lots:
        client = clients.get(lot.get("client_id"))
        if not client:
            problemes.append("Je ne trouve pas le client. Écris son nom comme dans la liste des clients.")
            continue
        nom = nom_affiche(client)
        reseaux = [r for r in serie.RESEAUX if r in (lot.get("reseaux") or [])]
        if not reseaux:
            problemes.append(f"{client.nom} : sur quels réseaux ?")
            continue
        if "google" in reseaux and not serie.pret(client, "google"):
            problemes.append(f"{client.nom} : aucune fiche Google n'est reliée. Relie-la, ou demande sans Google.")
            continue
        seul_google = reseaux == ["google"]
        dates, souci = repartir_dates(_date(lot.get("date_debut")), _date(lot.get("date_fin")), int(lot.get("nombre") or 0), lot.get("jours") or [],
                                      str(lot.get("heure") or "").strip() or ("08:30" if seul_google else "18:00"), lot.get("dates_precises") or [], maintenant)
        if souci:
            problemes.append(f"{client.nom} : {souci}.")
            continue
        if len(dates) > MAX_PAR_LOT:
            problemes.append(f"{client.nom} : {len(dates)} publications, c'est trop d'un coup ({MAX_PAR_LOT} au plus). Coupe la période en deux.")
            continue
        bouton, url = lot.get("bouton_google") or "", str(lot.get("url_google") or "").strip()
        if bouton not in serie.BOUTONS_GOOGLE or (bouton not in ("", "CALL") and not url.startswith(("https://", "http://"))):
            bouton, url = "CALL", ""
        alertes = [f"{serie.NOMS[r]} n'est pas relié à ce client : les brouillons seront prêts mais ne pourront pas être programmés sur ce réseau."
                   for r in reseaux if r != "google" and not serie.pret(client, r)]
        alertes += _deja_prevues(db, client, reseaux, dates[0], dates[-1])
        choisis = [v for v in (lot.get("visuels") or []) if v in NOMS_VISUELS] or ["photo"]
        visuels = [choisis[k % len(choisis)] for k in range(len(dates))]                  # un par date, en boucle, dans l'ordre demande
        uniques = list(dict.fromkeys(visuels))
        if "carrousel" in uniques and {"google", "linkedin", "linkedin_page"} & set(reseaux):
            alertes.append("Carrousel : sur Google et LinkedIn, seule la première image partira.")
        plan.append({
            "client_id": client.id, "client": nom, "reseaux": reseaux, "reseaux_noms": serie._enumerer([serie.NOMS[r] for r in reseaux]),
            "dates": dates, "dates_lisibles": [stories.date_lisible(datetime.fromisoformat(d)) for d in dates],
            "consignes": str(lot.get("consignes") or "").strip()[:2000], "visuels": visuels, "visuels_noms": [NOMS_VISUELS[v] for v in visuels],
            "images_nom": NOMS_VISUELS[uniques[0]] if len(uniques) == 1 else "en alternance, " + " → ".join(NOMS_VISUELS[v] for v in uniques),
            "sans_personne": bool(lot.get("sans_personne")),
            "adapter": bool(lot.get("adapter")), "bouton_google": bouton, "url_google": url if bouton not in ("", "CALL") else "", "alertes": alertes,
        })
    if sum(len(l["dates"]) for l in plan) > MAX_TOTAL:
        problemes.append(f"Plus de {MAX_TOTAL} publications d'un coup : fais deux demandes.")
    return plan, problemes


def traiter_demande(db: Session, messages: list, contexte_ia, nom_affiche, maintenant: datetime = None) -> dict:
    """{"type": "question" | "plan" | "refus", "message": str, "plan": [...]}."""
    maintenant = maintenant or stories.maintenant_local()
    clients = _clients(db)
    par_id = {c.id: c for c in clients}
    reponse = claude_generation._json_claude(_prompt(clients, messages, "", maintenant), SCHEMA, max_tokens=3000)
    cites = [i for i in dict.fromkeys(list(reponse.get("clients") or []) + [l.get("client_id") for l in reponse.get("lots") or []]) if i in par_id][:3]
    if cites and reponse.get("type") != "refus":         # second passage avec ce qu'on sait du client : questions utiles, bonne fiche
        contextes = "\n\n".join(f"=== {par_id[i].nom} (identifiant {i}) ===\n{contexte_ia(par_id[i])[:MAX_CONTEXTE_CLIENT]}" for i in cites)
        reponse = claude_generation._json_claude(_prompt(clients, messages, contextes, maintenant), SCHEMA, max_tokens=3000)
    genre, message = reponse.get("type"), str(reponse.get("message") or "").strip()
    if genre != "plan":
        return {"type": genre if genre in ("question", "refus") else "question", "message": message or "Peux-tu préciser ta demande ?", "plan": []}
    plan, problemes = construire_plan(db, reponse.get("lots") or [], par_id, maintenant, nom_affiche)
    if problemes or not plan:
        return {"type": "question", "message": " ".join(problemes) or "Peux-tu préciser le client, le nombre, la période et les réseaux ?", "plan": []}
    return {"type": "plan", "message": message, "plan": plan}


# ------------------------------------------------------------------ resume

def _jour(d: date) -> str:
    return f"{stories.JOURS[d.weekday()]} {'1er' if d.day == 1 else d.day} {stories.MOIS[d.month - 1]}"


def _pluriel(n: int, mot: str, mots: str = "") -> str:
    return f"{n} {mot if n == 1 else (mots or mot + 's')}"


def resume(db: Session, maintenant: datetime = None) -> dict:
    """Ce qui attend Jonathan, lu dans la base seulement."""
    maintenant = maintenant or stories.maintenant_local()
    aujourd_hui = maintenant.date()
    clients = {c.id: c for c in _clients(db)}
    isoles = {c.id: e for c in clients.values() for e in c.etiquettes if e.isolee}       # agences d'un groupe : une seule ligne par groupe
    nom = lambda i: clients[i].nom
    files = {"facebook": models.PostMetaProgramme, "instagram": models.PostInstagramProgramme}
    a_regler, brouillons = [], {}

    echecs, refus = {}, set()
    for i, statut in db.query(models.Post.client_id, models.Post.statut).filter(models.Post.statut.in_(("ECHEC_PUBLICATION", "PUBLIE_REJECTED")),
                                                                               models.Post.date_prevue >= aujourd_hui - timedelta(days=14)):
        echecs.setdefault(i, []).append("Google")
        if statut == "PUBLIE_REJECTED":
            refus.add(i)
    for reseau, modele in files.items():
        for (i,) in db.query(modele.client_id).filter(modele.etat == "ECHEC", modele.publier_le >= maintenant - timedelta(days=14)):
            echecs.setdefault(i, []).append(serie.NOMS[reseau])
    profils = {}                                          # LinkedIn : le profil, seulement s'il ne sert qu'a un client
    for c in clients.values():
        for compte in linkedin_pages.comptes_du_client(c):
            profils.setdefault(compte, []).append(c.id)
    profils = {compte: ids[0] for compte, ids in profils.items() if len(ids) == 1}
    modele_li = models.PostLinkedInProgramme
    for (compte,) in db.query(modele_li.compte_linkedin_id).filter(modele_li.etat == "ECHEC", modele_li.publier_le >= maintenant - timedelta(days=14)):
        if compte in profils:
            echecs.setdefault(profils[compte], []).append("LinkedIn")
    groupes = {}
    for i, reseaux in sorted(((i, r) for i, r in echecs.items() if i in clients), key=lambda e: nom(e[0]).lower()):
        if i in isoles:
            groupes.setdefault(isoles[i].nom, []).append((i, len(reseaux)))
            continue
        a_regler.append({"icone": "⚠️", "lien": f"/clients/{i}", "texte": f"{nom(i)} : {_pluriel(len(reseaux), 'publication')} en échec ({', '.join(sorted(set(reseaux)))})"})
    for groupe, agences in sorted(groupes.items()):
        filtre = "refuses" if all(i in refus for i, _ in agences) else "echecs"
        a_regler.append({"icone": "⚠️", "lien": f"/historique?filtre={filtre}",
                         "texte": f"{groupe} : {_pluriel(sum(n for _, n in agences), 'publication')} en échec sur {_pluriel(len(agences), 'agence')}"})

    alertes = sum(db.query(m).filter(m.traite_le.is_(None)).count() for m in (models.AlerteProtectionFiche, models.AlerteStatutFiche))
    if alertes:
        a_regler.append({"icone": "🔔", "lien": "/alertes", "texte": f"{_pluriel(alertes, 'alerte')} sur les fiches Google à regarder"})
    for demande in db.query(models.DemandeClient).filter(models.DemandeClient.statut == "NOUVELLE").order_by(models.DemandeClient.cree_le.desc()).limit(10):
        if demande.client_id in clients:
            a_regler.append({"icone": "🙋", "lien": f"/clients/{demande.client_id}",
                             "texte": f"{nom(demande.client_id)} : {'demande de modification' if demande.type == 'modification' else 'demande de renseignement'}"})
    for i, n in sorted(_compter(p.client_id for p in db.query(serie.PublicationSerie).filter(serie.PublicationSerie.etat == serie.EN_PAUSE)).items()):
        if i in clients:
            a_regler.append({"icone": "⏸️", "lien": f"/studio-posts/{i}", "texte": f"{nom(i)} : {_pluriel(n, 'publication')} en pause"})
    chats = (db.query(chat_site.MessageChat.conversation_id).join(chat_site.ConversationChat, chat_site.ConversationChat.id == chat_site.MessageChat.conversation_id)
             .filter(chat_site.MessageChat.auteur == "visiteur", chat_site.MessageChat.lu_le.is_(None), chat_site.ConversationChat.archivee == False)  # noqa: E712
             .distinct().count())
    if chats:
        a_regler.append({"icone": "💬", "lien": "/chat", "texte": f"{_pluriel(chats, 'conversation')} du site avec un message non lu"})
    leads = db.query(models.LeadAudit).filter(models.LeadAudit.audite_le.is_(None), models.LeadAudit.cree_le >= datetime.utcnow() - timedelta(days=14)).count()
    if leads:
        a_regler.append({"icone": "📇", "lien": "/leads", "texte": f"{_pluriel(leads, 'demande')} d'audit à traiter (14 derniers jours)"})

    recent = datetime.utcnow() - timedelta(days=30)
    for (i, prevu, cree) in db.query(models.Post.client_id, models.Post.date_prevue, models.Post.cree_le).filter(models.Post.statut == "BROUILLON"):
        if (prevu and prevu >= aujourd_hui) or (not prevu and cree and cree >= recent):
            brouillons.setdefault((i, f"/clients/{i}"), []).append(prevu)
    for pub in db.query(serie.PublicationSerie).filter(serie.PublicationSerie.etat == serie.BROUILLON, serie.PublicationSerie.publier_le > maintenant):
        brouillons.setdefault((pub.client_id, f"/studio-posts/{pub.client_id}"), []).append(pub.publier_le.date())
    a_relire, par_groupe = [], {}
    for (i, lien), dates in brouillons.items():
        if i in isoles:
            par_groupe.setdefault(isoles[i], []).extend(dates)
            continue
        if i in clients:
            prochaine = min((d for d in dates if d), default=None)
            a_relire.append({"lien": lien, "nom": nom(i), "n": len(dates), "prochaine": prochaine,
                             "texte": f"{_pluriel(len(dates), 'brouillon')}" + (f", le 1er pour le {_jour(prochaine)}" if prochaine else "")})
    for groupe, dates in par_groupe.items():
        prochaine = min((d for d in dates if d), default=None)
        a_relire.append({"lien": f"/?etiquette_id={groupe.id}", "nom": groupe.nom, "n": len(dates), "prochaine": prochaine,
                         "texte": _pluriel(len(dates), "brouillon") + " (toutes les agences)"})
    a_relire.sort(key=lambda b: (b["prochaine"] or date.max, b["nom"].lower()))

    # prochains jours, et clients qui publiaient et n'auront bientot plus rien
    lignes = [(i, datetime.combine(d, datetime.min.time()).replace(hour=12), "Google", s == "A_PUBLIER") for i, d, s in
              db.query(models.Post.client_id, models.Post.date_prevue, models.Post.statut)
              .filter(models.Post.statut.in_(("A_PUBLIER", "PUBLIE_LIVE")), models.Post.date_prevue >= aujourd_hui - timedelta(days=30))]
    for reseau, modele in files.items():
        lignes += [(i, quand, serie.NOMS[reseau], etat == "EN_ATTENTE") for i, quand, etat in
                   db.query(modele.client_id, modele.publier_le, modele.etat)
                   .filter(modele.etat.in_(("EN_ATTENTE", "PUBLIE")), modele.publier_le >= maintenant - timedelta(days=30))]
    lignes += [(profils[compte], quand, "LinkedIn", etat == "EN_ATTENTE") for compte, quand, etat in
               db.query(modele_li.compte_linkedin_id, modele_li.publier_le, modele_li.etat)
               .filter(modele_li.etat.in_(("EN_ATTENTE", "PUBLIE")), modele_li.publier_le >= maintenant - timedelta(days=30)) if compte in profils]
    semaine = _compter(r for _, quand, r, attente in lignes if attente and quand.date() <= aujourd_hui + timedelta(days=7) and quand.date() >= aujourd_hui)
    dernieres = {}
    for i, quand, _, _ in lignes:
        dernieres[i] = max(quand.date(), dernieres.get(i, quand.date()))
    a_sec = sorted(({"id": i, "nom": nom(i), "jour": d, "le": _jour(d), "passe": d < aujourd_hui}
                    for i, d in dernieres.items() if i in clients and i not in isoles and d <= aujourd_hui + timedelta(days=7)),
                   key=lambda c: (c["jour"], c["nom"].lower()))
    return {"a_regler": a_regler, "a_relire": a_relire, "a_sec": a_sec, "semaine": semaine, "total_semaine": sum(semaine.values())}


def _compter(valeurs) -> dict:
    compte = {}
    for v in valeurs:
        compte[v] = compte.get(v, 0) + 1
    return compte


# ------------------------------------------------------------------ routes

def creer_routeur(templates, utilisateur_connecte, rediriger_si_non_connecte, contexte_ia, nom_affiche) -> APIRouter:
    routeur = APIRouter(prefix="/accueil")

    @routeur.get("", response_class=HTMLResponse)
    def page(request: Request, db: Session = Depends(obtenir_session)):
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection
        maintenant = stories.maintenant_local()
        return templates.TemplateResponse(request, "tableau_bord.html", {
            "resume": resume(db, maintenant), "aujourd_hui": _jour(maintenant.date()),
            "max_par_appel": serie.MAX_PAR_APPEL,
        })

    @routeur.post("/demande")
    def demande(request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
        if not utilisateur_connecte(request):
            return JSONResponse({"erreur": "Session expirée : recharge la page."}, status_code=401)
        messages = [{"role": "jonathan" if m.get("role") == "jonathan" else "ia", "texte": str(m.get("texte") or "").strip()[:3000]}
                    for m in (corps.get("messages") or []) if isinstance(m, dict)]
        messages = [m for m in messages if m["texte"]][-MAX_MESSAGES:]
        if not messages or messages[-1]["role"] != "jonathan":
            return JSONResponse({"erreur": "Écris ta demande."}, status_code=400)
        try:
            return traiter_demande(db, messages, contexte_ia, nom_affiche)
        except Exception as e:
            journal.warning("Demande ecrite : %s", e)
            return JSONResponse({"erreur": f"L'IA n'a pas répondu : {e}"}, status_code=502)

    return routeur
