"""
Planning du mois montre au client sur sa page de suivi, avec « C'est valide » (demande du 29/12/2026). La validation est une information :
elle ne change rien a la publication (sans reponse, tout part aux dates prevues ; « Demander une modification » reste le moyen d'arreter un post).
On garde l'empreinte de chaque publication validee : ce qui est ajoute ou modifie ensuite est signale.
"""

import calendar
import hashlib
import json
from datetime import date, datetime

from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import Session

from .database import Base

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]


class ValidationPlanning(Base):
    __tablename__ = "validations_planning"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, index=True, nullable=False)
    mois = Column(String(7), nullable=False)              # AAAA-MM
    cree_le = Column(DateTime, default=datetime.utcnow, nullable=False)
    empreintes = Column(Text, default="[]", nullable=False)


def empreinte(type_: str, ident: int, quand: str, texte: str) -> str:
    """type_ : google, facebook, instagram, linkedin ou story ; quand : « AAAA-MM-JJ HH:MM »."""
    contenu = f"{quand}|{(texte or '').strip()}".encode("utf-8")
    return f"{type_}:{ident}:{hashlib.sha1(contenu).hexdigest()[:10]}"


def nom_mois(mois: str) -> str:
    return MOIS[int(mois[5:7]) - 1]


def de_mois(mois: str) -> str:
    """« de janvier », « d'avril »."""
    nom = nom_mois(mois)
    return f"d'{nom}" if nom[0] in "aoéi" else f"de {nom}"


def dernieres(db: Session, client_id: int) -> dict:
    """{mois: derniere validation}."""
    lignes = db.query(ValidationPlanning).filter_by(client_id=client_id).order_by(ValidationPlanning.id).all()
    return {v.mois: v for v in lignes}


def validees(db: Session) -> dict:
    """{client_id: empreintes des dernieres validations de chaque mois}."""
    par_mois = {}
    for v in db.query(ValidationPlanning).order_by(ValidationPlanning.id).all():
        par_mois[(v.client_id, v.mois)] = v.empreintes
    resultat = {}
    for (client_id, _), empreintes in par_mois.items():
        resultat.setdefault(client_id, set()).update(json.loads(empreintes or "[]"))
    return resultat


def etat(validation, empreintes: list) -> dict:
    """Ou en est un mois : {valide_le: « 29 décembre » ou "", changees: nombre de publications ajoutees ou modifiees depuis}."""
    if validation is None:
        return {"valide_le": "", "changees": 0}
    connues = set(json.loads(validation.empreintes or "[]"))
    jour = validation.cree_le
    return {"valide_le": f"{'1er' if jour.day == 1 else jour.day} {MOIS[jour.month - 1]}", "changees": sum(e not in connues for e in empreintes)}


def empreintes_de(elements: list) -> list:
    """Publications validables d'une liste d'elements : tout ce qui n'est pas en pause."""
    return [empreinte(e["code"], e["id"], f"{e['date']} {e['heure'] or '00:00'}", e["texte"]) for e in elements if not e["pause"]]


def planning(db: Session, client_id: int, elements: list) -> list:
    """
    Les mois a venir, pour la page du client. elements : [{code, id, date « AAAA-MM-JJ », heure, texte, lettre, nom_reseau, ancre, pause}].
    """
    validations = dernieres(db, client_id)
    par_mois = {}
    for e in elements:
        par_mois.setdefault(e["date"][:7], []).append(e)
    resultat = []
    for mois, du_mois in sorted(par_mois.items()):
        du_mois.sort(key=lambda e: (e["date"], e["heure"] or "00:00"))
        annee, numero = int(mois[:4]), int(mois[5:])
        semaines = [[{"jour": j, "elements": [e for e in du_mois if int(e["date"][8:]) == j]} for j in semaine]
                    for semaine in calendar.Calendar().monthdayscalendar(annee, numero)]
        aujourd_hui = date.today()
        if (annee, numero) == (aujourd_hui.year, aujourd_hui.month):          # mois en cours : les semaines passees et vides sont retirees
            semaines = [s for s in semaines if any(c["elements"] or (c["jour"] or 0) >= aujourd_hui.day for c in s)]
        a_valider = empreintes_de(du_mois)
        resultat.append({"mois": mois, "nom": nom_mois(mois), "de": de_mois(mois), "titre": f"{nom_mois(mois).capitalize()} {annee}",
                         "nb": len(du_mois), "en_pause": sum(bool(e["pause"]) for e in du_mois), "semaines": semaines,
                         "a_valider": len(a_valider), **etat(validations.get(mois), a_valider)})
    return resultat


def valider(db: Session, client_id: int, mois: str, elements: list) -> int:
    """Enregistre la validation du mois ; renvoie le nombre de publications validees (0 : rien a valider)."""
    empreintes = empreintes_de([e for e in elements if e["date"][:7] == mois])
    if empreintes:
        db.add(ValidationPlanning(client_id=client_id, mois=mois, empreintes=json.dumps(empreintes)))
        db.commit()
    return len(empreintes)
