"""
Accords du francais quand un nom de ville remplace {ville} (demande de Jonathan, 04/12/2026) : « à Le Mans » -> « au Mans »,
« de Les Sables » -> « des Sables », « de Agen » -> « d'Agen », « d'{ville} » + Royan -> « de Royan ».

Les villes en « La » et « L' » n'ont rien a accorder. Devant un H, on laisse ce qui a ete ecrit (« de Houilles », « d'Hyères »).
"""

import re

VARIABLE = r"(?i:\{\s*ville\s*\})"
_VOYELLES = "aàâäeéèêëiîïoôöuûüùy"
# Mots qu'on ne trouve ni en espagnol ni en portugais (les seules autres langues qui ecrivent aussi « de {ville} »)
_FRANCAIS = re.compile(r"\b(vous|votre|nous|notre|chez|avec|pour|venez|rachat|près|une|dans|et|au|aux)\b|\bd['’]or\b", re.IGNORECASE)


def semble_francais(texte: str) -> bool:
    return bool(_FRANCAIS.search(texte or ""))


def placer_ville(texte: str, ville: str) -> str:
    """Remplace chaque {ville} du texte francais, en accordant la preposition qui precede."""
    if not texte or not ville:
        return re.sub(VARIABLE, lambda m: ville, texte or "")

    def accorder(prepositions: str, forme: str, nom: str) -> None:
        nonlocal texte

        def remplacer(trouve):
            majuscule = trouve.group(1)[0].isupper()
            return (forme[0].upper() + forme[1:] if majuscule else forme) + nom

        texte = re.sub(rf"(?<!\w)({prepositions})\s*{VARIABLE}", remplacer, texte)

    article = re.match(r"(?i)(le|les)\s+(.+)$", ville)
    if article:
        singulier, reste = article.group(1).lower() == "le", article.group(2)
        accorder(r"[Àà](?=\s)|A(?=\s)", "au " if singulier else "aux ", reste)
        accorder(r"[Dd]e(?=\s)|[Dd]['’]", "du " if singulier else "des ", reste)
    elif ville[0].lower() in _VOYELLES:
        accorder(r"[Dd]e(?=\s)", "d'", ville)
    elif ville[0].lower() != "h":
        accorder(r"[Dd]['’]", "de ", ville)
    return re.sub(VARIABLE, lambda m: ville, texte)
