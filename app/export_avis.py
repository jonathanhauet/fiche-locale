"""
Export Excel de tous les avis d'une fiche Google (demande de Jonathan, 11/12/2026) : une ligne par avis, du plus recent au plus ancien, avec l'auteur,
la note, la date, le commentaire et la reponse du proprietaire. Lecture seule : le fichier est fait a la demande depuis la fiche Google
(google_reviews.lister_avis_complet_client), rien n'est modifie ni publie.
"""

import re
import unicodedata
from datetime import date, datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

ENTETES = ["Client", "Auteur", "Note", "Date", "Commentaire", "Réponse du propriétaire"]
LARGEURS = [28, 24, 7, 12, 90, 70]


def date_lisible(brut: str) -> str:
    """« 2026-12-01T10:00:00Z » -> « 01/12/2026 » (la date de Google, sans conversion de fuseau)."""
    try:
        return datetime.strptime(str(brut or "")[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return ""


def nom_fichier(nom_client: str, aujourd_hui: date = None) -> str:
    base = unicodedata.normalize("NFKD", nom_client or "client").encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "-", base).strip("-").lower() or "client"
    return f"avis-{base[:60]}-{(aujourd_hui or date.today()).strftime('%Y-%m-%d')}.xlsx"


def _texte(feuille, ligne: int, colonne: int, valeur):
    """Ecrit un texte tel quel : un avis qui commence par « = » ne doit jamais devenir une formule."""
    cellule = feuille.cell(row=ligne, column=colonne, value=valeur)
    if cellule.data_type == "f":
        cellule.data_type = "s"
    return cellule


def generer(nom_client: str, avis: list) -> bytes:
    """avis : dicts de google_reviews.lister_avis_complet_client (client_nom, auteur, note, commentaire, date_avis, reponse)."""
    classeur = Workbook()
    feuille = classeur.active
    feuille.title = "Avis"
    for colonne, entete in enumerate(ENTETES, 1):
        cellule = feuille.cell(row=1, column=colonne, value=entete)
        cellule.font = Font(bold=True)
        feuille.column_dimensions[get_column_letter(colonne)].width = LARGEURS[colonne - 1]
    ordre = sorted(avis, key=lambda a: a.get("date_avis") or "", reverse=True)
    for rang, a in enumerate(ordre, 2):
        _texte(feuille, rang, 1, a.get("client_nom") or nom_client)
        _texte(feuille, rang, 2, a.get("auteur") or "Anonyme")
        feuille.cell(row=rang, column=3, value=int(a.get("note") or 0) or None)
        _texte(feuille, rang, 4, date_lisible(a.get("date_avis")))
        _texte(feuille, rang, 5, (a.get("commentaire") or "").strip())
        _texte(feuille, rang, 6, (a.get("reponse") or "").strip())
        for colonne in (5, 6):
            feuille.cell(row=rang, column=colonne).alignment = Alignment(wrap_text=True, vertical="top")
    feuille.freeze_panes = "A2"
    feuille.auto_filter.ref = f"A1:{get_column_letter(len(ENTETES))}{max(len(ordre) + 1, 2)}"
    sortie = BytesIO()
    classeur.save(sortie)
    return sortie.getvalue()
