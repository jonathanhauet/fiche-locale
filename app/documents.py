"""
Extraction du texte des documents ajoutes a la base de connaissances d'un
client (PDF, Word .docx, page web HTML, texte brut), pour servir de contexte supplementaire
a l'IA en complement du champ libre Client.contenu_site.

Seul le texte extrait est conserve (voir models.DocumentConnaissance) : le
fichier d'origine n'est jamais stocke.
"""

import io
import re

import docx
import pypdf

from . import import_site

EXTENSIONS_ACCEPTEES = {"pdf", "docx", "html", "htm", "txt", "md"}
LIBELLE_FORMATS = "PDF, Word (.docx), page web (.html) ou texte (.txt, .md)"


def _decoder_texte(contenu_octets: bytes) -> str:
    """Texte d'un fichier : UTF-8 (avec ou sans BOM) ; a defaut l'encodage annonce par une page web (<meta charset>), sinon Windows-1252 (jamais d'echec)."""
    for bom, codage in ((b"\xef\xbb\xbf", "utf-8"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if contenu_octets.startswith(bom):
            return contenu_octets.decode(codage, errors="replace")
    try:
        return contenu_octets.decode("utf-8")
    except UnicodeDecodeError:
        pass
    annonce = re.search(rb"charset\s*=\s*[\"']?\s*([A-Za-z0-9_-]+)", contenu_octets[:4096])
    for codage in ([annonce.group(1).decode("ascii", errors="ignore")] if annonce else []) + ["cp1252"]:
        try:
            return contenu_octets.decode(codage)
        except (LookupError, UnicodeDecodeError):
            continue
    return contenu_octets.decode("latin-1", errors="replace")


def _extraire_html(contenu_octets: bytes) -> str:
    """
    Texte utile d'une page web enregistree (.html) : titre, description et corps de la page (titres precedes de #, listes de -), sans menus, pieds de page,
    scripts ni formulaires (meme lecture que l'import d'un site, voir import_site.lire_page).
    """
    page = import_site.lire_page(_decoder_texte(contenu_octets))
    morceaux = ([page["titre"]] if page["titre"] else []) + ([page["description"]] if page["description"] else []) + page["lignes"]
    texte = "\n".join(morceaux).strip()
    if len(texte) < 40:
        raise ValueError("Aucun texte lisible dans cette page web (page construite en JavaScript, ou fichier vide) : enregistrez-la en PDF, ou collez son texte dans un fichier .txt.")
    return texte


def _extraire_pdf(contenu_octets: bytes) -> str:
    try:
        lecteur = pypdf.PdfReader(io.BytesIO(contenu_octets))
    except Exception as erreur:
        raise ValueError(f"Impossible de lire ce PDF (fichier corrompu ou protege) : {erreur}") from erreur

    if lecteur.is_encrypted:
        raise ValueError("Ce PDF est protege par mot de passe : impossible d'en extraire le texte.")

    morceaux = [page.extract_text() or "" for page in lecteur.pages]
    texte = "\n".join(morceaux).strip()
    if not texte:
        raise ValueError(
            "Aucun texte trouve dans ce PDF (probablement un scan sans reconnaissance de texte / OCR)."
        )
    return texte


def _extraire_docx(contenu_octets: bytes) -> str:
    try:
        document = docx.Document(io.BytesIO(contenu_octets))
    except Exception as erreur:
        raise ValueError(f"Impossible de lire ce fichier Word (.docx) : {erreur}") from erreur

    morceaux = [paragraphe.text for paragraphe in document.paragraphs]
    for tableau in document.tables:
        for ligne in tableau.rows:
            for cellule in ligne.cells:
                morceaux.append(cellule.text)

    texte = "\n".join(m for m in morceaux if m.strip()).strip()
    if not texte:
        raise ValueError("Aucun texte trouve dans ce document Word.")
    return texte


def extraire_texte(nom_fichier: str, contenu_octets: bytes) -> str:
    """
    Renvoie le texte extrait d'un fichier PDF, Word (.docx), page web (.html, .htm) ou texte brut (.txt, .md).
    Leve ValueError avec un message clair si le format n'est pas pris en
    charge ou si l'extraction echoue.
    """
    extension = nom_fichier.rsplit(".", 1)[-1].lower() if "." in nom_fichier else ""

    if extension == "pdf":
        return _extraire_pdf(contenu_octets)
    if extension == "docx":
        return _extraire_docx(contenu_octets)
    if extension in ("html", "htm"):
        return _extraire_html(contenu_octets)
    if extension in ("txt", "md"):
        texte = _decoder_texte(contenu_octets).strip()
        if not texte:
            raise ValueError("Ce fichier texte est vide.")
        return texte
    if extension == "doc":
        raise ValueError(
            "Le format .doc (ancien Word) n'est pas pris en charge : "
            "reenregistrez le document au format .docx puis reessayez."
        )
    raise ValueError(
        f"Format de fichier non pris en charge (.{extension or '?'}) : {LIBELLE_FORMATS} uniquement."
    )
