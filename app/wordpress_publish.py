"""
Publication d'articles de blog sur le WordPress d'un client, via l'API REST
officielle de WordPress (integree depuis la version 5.6, authentification par
"mot de passe d'application" : Utilisateurs > Profil cote WordPress, distinct
du vrai mot de passe et revocable a tout moment sans le changer).

Site WordPress auto-heberge uniquement (WordPress.com utilise un autre systeme
d'acces). Un plugin de securite ou un hebergeur peut bloquer l'API : voir les
messages d'erreur de tester_connexion.
"""

import html
import re
import time
import unicodedata
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

from . import seo_article, wordpress_style

MESSAGE_MOTS_DE_PASSE_DESACTIVES = (
    "Les mots de passe d'application sont désactivés sur ce site WordPress. Causes fréquentes : le site est configuré "
    "en http:// (Réglages > Général : les deux adresses doivent commencer par https://), il est derrière un proxy ou "
    "Cloudflare qui fait croire à WordPress qu'il n'est pas en HTTPS, ou un plugin de sécurité (ou l'hébergeur) "
    "désactive cette fonction."
)
DELAI_SECONDES = 60
DELAI_CONNEXION = 15          # un site qui n'ouvre meme pas la connexion en 15 s ne l'ouvrira pas : inutile d'attendre la minute entiere
FUSEAU_LOCAL = ZoneInfo("Europe/Brussels")


def normaliser_url(url: str) -> str:
    url = (url or "").strip()
    if url and not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url
    return url.rstrip("/")


def _adresse_ip_sortante() -> str:
    """Adresse IP publique de ce serveur, celle que voit l'hebergeur du site ('' si elle ne peut pas etre lue)."""
    try:
        adresse = requests.get("https://api.ipify.org", timeout=5).text.strip()
    except requests.RequestException:
        return ""
    return adresse if re.fullmatch(r"[0-9a-fA-F.:]{7,45}", adresse) else ""


def _message_sans_reponse(base: str) -> str:
    """Le site ne repond pas du tout a ce serveur : presque toujours un blocage d'adresse IP par l'hebergeur (cas LRob, 28/12/2026)."""
    ip = _adresse_ip_sortante()
    return (
        f"Le site ({base}) ne répond pas au serveur de Fiche Locale (délai dépassé). S'il s'ouvre normalement dans votre navigateur, "
        "son hébergeur bloque sans doute l'adresse IP de Fiche Locale : demandez-lui de l'autoriser"
        + (f" ({ip})." if ip else ".") + " Refaire la connexion ou changer le mot de passe n'y changera rien."
    )


def _appeler(methode: str, url_site: str, chemin: str, utilisateur: str, mot_de_passe: str, **kwargs):
    base = normaliser_url(url_site)
    # Beaucoup d'hebergeurs (nginx, pare-feu) refusent en 403 les requetes qui se presentent comme « python-requests » avant meme
    # WordPress : on s'identifie avec un User-Agent de navigateur, comme pour la lecture du style du site.
    en_tetes = {**wordpress_style.EN_TETES, **(kwargs.pop("headers", None) or {})}
    debut = time.monotonic()
    try:
        reponse = requests.request(
            methode, f"{base}/wp-json/wp/v2/{chemin}", auth=(utilisateur.strip(), mot_de_passe.strip()),
            timeout=(DELAI_CONNEXION, DELAI_SECONDES), headers=en_tetes, **kwargs,
        )
    except requests.RequestException as erreur:
        # Railway n'a pas d'IPv6 : apres le delai en IPv4, requests essaie l'IPv6 et remonte « Network is unreachable » au lieu d'un delai depasse.
        connexion_refusee_apres_attente = "Failed to establish a new connection" in str(erreur) and time.monotonic() - debut >= DELAI_CONNEXION - 1
        if isinstance(erreur, requests.ConnectTimeout) or connexion_refusee_apres_attente:
            raise RuntimeError(_message_sans_reponse(base)) from erreur
        raise RuntimeError(
            f"Impossible de joindre le site ({base}) : adresse incorrecte, site hors ligne ou certificat HTTPS invalide."
        ) from erreur
    if reponse.status_code == 401:
        try:
            code = (reponse.json() or {}).get("code", "")
        except ValueError:
            code = ""
        if code.startswith("application_passwords_disabled"):
            raise RuntimeError(MESSAGE_MOTS_DE_PASSE_DESACTIVES)
        raise RuntimeError("Identifiants refusés : vérifiez l'identifiant et le mot de passe d'application.")
    if reponse.status_code == 403:
        if "json" not in (reponse.headers.get("Content-Type") or "").lower():
            raise RuntimeError(
                "Le serveur du site (pare-feu de l'hébergeur ou plugin de sécurité) bloque la requête avant même WordPress "
                "(page 403 sans réponse de l'API). Demandez à l'hébergeur d'autoriser l'accès à /wp-json/ depuis l'extérieur."
            )
        raise RuntimeError(
            "Accès refusé par le site (droits insuffisants pour cet utilisateur, ou un plugin de sécurité bloque l'API)."
        )
    if reponse.status_code == 404:
        raise RuntimeError(
            "API WordPress introuvable à cette adresse : vérifiez l'URL du site, ou les permaliens (Réglages > Permaliens) "
            "et les plugins de sécurité qui masquent l'API."
        )
    return reponse


def tester_connexion(url_site: str, utilisateur: str, mot_de_passe: str) -> str:
    """Renvoie le nom affiche de l'utilisateur connecte ; RuntimeError (message clair, en francais) sinon."""
    reponse = _appeler("GET", url_site, "users/me", utilisateur, mot_de_passe, params={"context": "edit"})
    if reponse.status_code != 200:
        raise RuntimeError(f"Réponse inattendue du site (code {reponse.status_code}).")
    try:
        donnees = reponse.json()
    except ValueError as erreur:
        raise RuntimeError("Le site n'a pas renvoyé une réponse WordPress valide (JSON attendu).") from erreur
    capacites = donnees.get("capabilities") or {}
    if capacites and not capacites.get("publish_posts") and not capacites.get("edit_posts"):
        raise RuntimeError("Cet utilisateur WordPress n'a pas le droit de créer des articles (rôle trop limité).")
    return donnees.get("name") or utilisateur


def _inline(texte: str) -> str:
    """Gras, italique et liens, sur du texte deja echappe en HTML."""
    texte = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", texte)
    texte = re.sub(r"(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?![*\w])", r"<em>\1</em>", texte)
    texte = re.sub(
        r"\[([^\]]+)\]\((https?://[^\s)]+|mailto:[^\s)]+)\)", r'<a href="\2">\1</a>', texte,
    )
    return texte


TITRE_MAX = 58  # au-dela, l'extension SEO du site le signale « trop long » une fois le nom du site ajoute dans l'onglet


def _couper_titre(titre: str) -> str:
    """Titre ramene a TITRE_MAX caracteres au plus, coupe entre deux mots (jamais en plein mot)."""
    if len(titre) <= TITRE_MAX:
        return titre
    return titre[:TITRE_MAX].rsplit(" ", 1)[0].rstrip(" ,;:-")


def decouper_titre(texte: str) -> tuple[str, str]:
    """
    Separe le titre du corps : la premiere ligne "# Titre" (markdown) devient le
    titre de l'article ; sinon, la premiere ligne non vide (tronquee) sert de titre
    et le corps reste entier.
    """
    lignes = (texte or "").strip().split("\n")
    for indice, ligne in enumerate(lignes):
        if not ligne.strip():
            continue
        if re.match(r"^#\s+\S", ligne):
            return re.sub(r"^#\s+", "", ligne).strip(), "\n".join(lignes[indice + 1:]).strip()
        return _couper_titre(ligne.strip()), "\n".join(lignes).strip()
    return "", ""


COULEUR_NEUTRE = "#555555"


def _slug(texte: str, deja: set) -> str:
    base = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:60] or "section"
    slug, numero = base, 2
    while slug in deja:
        slug, numero = f"{base}-{numero}", numero + 1
    deja.add(slug)
    return slug


def _teinte(couleur: str, part: float = 0.92) -> str:
    """Couleur melangee a du blanc (fond d'encadre : meme teinte que l'accent, tres claire)."""
    canaux = [int(couleur[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(c + (255 - c) * part):02x}" for c in canaux)


def _texte_sur(couleur: str) -> str:
    """Blanc ou noir, selon le meilleur contraste sur cette couleur de fond (bouton)."""
    lum = wordpress_style.luminance(couleur)
    return "#ffffff" if (1.05 / (lum + 0.05)) >= ((lum + 0.05) / 0.05) else "#111111"


def markdown_vers_html(texte: str, couleur: str = "") -> str:
    """
    Conversion volontairement minimale, sans dependance : titres ##/###, listes,
    gras, italique, liens, paragraphes, plus trois blocs mis en forme -
    encadre ("> texte"), bouton ("[[Texte|https://...]]" seul sur sa ligne) et
    sommaire automatique (a partir de 4 sous-titres "##"). Les blocs utilisent la
    couleur d'accent du site (voir wordpress_style) et ne fixent JAMAIS de
    police : ils heritent de celle du theme. Styles en ligne (pas de plugin
    ni de feuille de style a installer) ; un site qui les filtre garde le texte
    intact, sans la mise en forme. Tout le reste est echappe.
    """
    couleur = wordpress_style.normaliser_couleur(couleur) or COULEUR_NEUTRE
    fond, texte_bouton = _teinte(couleur), _texte_sur(couleur)
    blocs, paragraphe, liste, citation = [], [], [], []
    type_liste = None
    titres_h2, slugs, premier_h2 = [], set(), None

    def vider_paragraphe():
        if paragraphe:
            blocs.append("<p>" + _inline(html.escape(" ".join(paragraphe))) + "</p>")
            paragraphe.clear()

    def vider_liste():
        nonlocal type_liste
        if liste:
            items = "".join(f"<li>{_inline(html.escape(i))}</li>" for i in liste)
            blocs.append(f"<{type_liste}>{items}</{type_liste}>")
            liste.clear()
        type_liste = None

    def vider_citation():
        if citation:
            paragraphes, courant = [], []
            for ligne in citation + [""]:
                if ligne:
                    courant.append(ligne)
                elif courant:
                    paragraphes.append(" ".join(courant))
                    courant = []
            contenu = "".join(f'<p style="margin:0 0 .5em;">{_inline(html.escape(p))}</p>' for p in paragraphes)
            blocs.append(
                f'<div class="fl-encadre" style="border-left:4px solid {couleur};background:{fond};'
                f'padding:1em 1.25em;margin:1.5em 0;border-radius:4px;">{contenu}</div>'
            )
            citation.clear()

    for ligne in (texte or "").split("\n"):
        brute = ligne.strip()
        titre = re.match(r"^(#{2,4})\s+(.+)$", brute)
        puce = re.match(r"^[-*]\s+(.+)$", brute)
        numero = re.match(r"^\d+[.)]\s+(.+)$", brute)
        bouton = re.match(r"^\[\[(.+?)\|(https?://[^\]\s]+)\]\]$", brute)
        cite = re.match(r"^>\s?(.*)$", brute)
        if cite:
            vider_paragraphe()
            vider_liste()
            citation.append(cite.group(1).strip())
            continue
        vider_citation()
        if not brute:
            vider_paragraphe()
            vider_liste()
        elif titre:
            vider_paragraphe()
            vider_liste()
            niveau = len(titre.group(1))
            attribut = ""
            if niveau == 2:
                slug = _slug(titre.group(2), slugs)
                titres_h2.append((slug, titre.group(2)))
                attribut = f' id="{slug}"'
                if premier_h2 is None:
                    premier_h2 = len(blocs)
            blocs.append(f"<h{niveau}{attribut}>{_inline(html.escape(titre.group(2)))}</h{niveau}>")
        elif bouton:
            vider_paragraphe()
            vider_liste()
            blocs.append(
                f'<p class="fl-cta" style="margin:1.75em 0;"><a href="{html.escape(bouton.group(2), quote=True)}" '
                f'style="display:inline-block;background:{couleur};color:{texte_bouton};padding:.8em 1.6em;'
                f'border-radius:6px;text-decoration:none;font-weight:600;">{html.escape(bouton.group(1).strip())}</a></p>'
            )
        elif puce or numero:
            vider_paragraphe()
            genre = "ul" if puce else "ol"
            if type_liste and type_liste != genre:
                vider_liste()
            type_liste = genre
            liste.append((puce or numero).group(1))
        else:
            vider_liste()
            paragraphe.append(brute)
    vider_paragraphe()
    vider_liste()
    vider_citation()

    if len(titres_h2) >= 4 and premier_h2 is not None:
        entrees = "".join(f'<li><a href="#{slug}">{html.escape(nom)}</a></li>' for slug, nom in titres_h2)
        blocs.insert(
            premier_h2,
            f'<nav class="fl-sommaire" style="border:1px solid #e5e7eb;border-left:4px solid {couleur};'
            f'padding:1em 1.25em;margin:1.5em 0;border-radius:4px;"><strong>Sommaire</strong>'
            f'<ol style="margin:.5em 0 0 1.2em;">{entrees}</ol></nav>',
        )
    faq = seo_article.json_ld_faq(seo_article.faq_depuis_markdown(texte))        # donnees structurees de la section « Questions frequentes »
    return '<div class="fl-article">\n' + "\n".join(blocs) + "\n</div>" + ("\n" + faq if faq else "")


TEXTE_BOUTON_NEUTRE = "Prendre contact"  # repli : convient aussi bien a un "je" qu'a un "nous"
MOTIF_LIGNE_BOUTON = re.compile(r"^\[\[(.+?)\|(\S+?)\]\]$")


def nettoyer_texte_bouton(texte: str) -> str:
    """Texte de bouton sur une seule ligne, sans les caracteres de la syntaxe [[texte|lien]]."""
    return " ".join(re.sub(r"[\[\]|]", "", texte or "").split())[:40].strip()


def assurer_bouton(article: str, lien: str, texte_impose: str = "") -> str:
    """
    Garantit UN bouton d'appel a l'action final vers `lien`. Un texte impose (reglage
    du client) remplace celui de l'IA ; sinon on garde le texte choisi par l'IA
    s'il pointe bien vers ce lien, avec un repli neutre. Toute autre ligne
    [[...|...]] (lien invente par l'IA) est supprimee : jamais de lien non voulu.
    """
    if not lien:
        return article
    texte_ia = ""
    lignes = []
    for ligne in (article or "").rstrip().split("\n"):
        m = MOTIF_LIGNE_BOUTON.match(ligne.strip())
        if not m:
            lignes.append(ligne)
        elif m.group(2) == lien and not texte_ia:
            texte_ia = nettoyer_texte_bouton(m.group(1))
    texte = nettoyer_texte_bouton(texte_impose) or texte_ia or TEXTE_BOUTON_NEUTRE
    return "\n".join(lignes).rstrip() + f"\n\n[[{texte}|{lien}]]"


def extrait_depuis_corps(texte: str, longueur: int = 158, minimum: int = 120) -> str:
    """
    Resume automatique (champ « extrait » de WordPress, repris comme description par les extensions SEO) : phrases
    completes prises dans les premiers paragraphes, entre `minimum` et `longueur` caracteres - une description trop courte
    est signalee par ces extensions, trop longue elle est tronquee par Google.
    """
    paragraphes = []
    for bloc in re.split(r"\n\s*\n", (texte or "").strip()):
        bloc = bloc.strip()
        if not bloc or re.match(r"^(#{1,4}\s|[-*>]\s?|\d+[.)]\s|\[\[)", bloc):
            continue
        paragraphes.append(re.sub(r"\*\*?|\[([^\]]+)\]\([^)]*\)", r"\1", " ".join(bloc.split())))
        if len(paragraphes) == 3:
            break
    clair = " ".join(paragraphes)
    if len(clair) <= longueur:
        return clair
    retenu = ""
    for phrase in re.split(r"(?<=[.!?])\s+", clair):
        candidat = f"{retenu} {phrase}".strip()
        if len(candidat) > longueur:
            break
        retenu = candidat
        if len(retenu) >= minimum:
            return retenu
    coupe = clair[:longueur]
    return coupe.rsplit(" ", 1)[0].rstrip(",;:") + "…"


def envoyer_image(url_site: str, utilisateur: str, mot_de_passe: str, octets: bytes, nom_fichier: str = "article.jpg", alt_text: str = "") -> int:
    """Televerse l'image dans la mediatheque WordPress (avec son texte alternatif) et renvoie son identifiant (image mise en avant)."""
    reponse = _appeler(
        "POST", url_site, "media", utilisateur, mot_de_passe, data=octets,
        headers={"Content-Disposition": f'attachment; filename="{nom_fichier}"', "Content-Type": "image/jpeg"},
    )
    if reponse.status_code not in (200, 201):
        raise RuntimeError(f"Échec de l'envoi de l'image sur WordPress (code {reponse.status_code}) : {reponse.text[:300]}")
    identifiant = reponse.json()["id"]
    if alt_text:
        try:      # le texte alternatif est un plus : son echec ne doit pas empecher la publication
            _appeler("POST", url_site, f"media/{identifiant}", utilisateur, mot_de_passe, json={"alt_text": alt_text, "title": alt_text[:100]})
        except RuntimeError:
            pass
    return identifiant


def creer_article(
    url_site: str, utilisateur: str, mot_de_passe: str, titre: str, contenu_html: str,
    publier_le: datetime = None, image_id: int = None, extrait: str = "", meta: dict = None, categories: list = None,
) -> dict:
    """
    Cree l'article : publie tout de suite, ou programme (statut "future", gere par
    WordPress lui-meme) si publier_le (heure locale de Bruxelles, naive) est donne.
    Renvoie {"id", "lien", "statut"}.
    """
    corps = {"title": titre, "content": contenu_html, "status": "publish"}
    if publier_le:
        corps["status"] = "future"
        corps["date_gmt"] = (
            publier_le.replace(tzinfo=FUSEAU_LOCAL).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        )
    if image_id:
        corps["featured_media"] = image_id
    if extrait:
        corps["excerpt"] = extrait
    if meta:
        corps["meta"] = meta          # description et mot-cle SEO (Yoast / Rank Math), seulement si le site les expose (voir seo_article.meta_seo)
    if categories:
        corps["categories"] = [int(c) for c in categories]       # categories EXISTANTES du site (voir lister_categories) ; jamais de creation
    reponse = _appeler("POST", url_site, "posts", utilisateur, mot_de_passe, json=corps)
    if meta and reponse.status_code == 400:
        corps.pop("meta")             # le site refuse ces champs : on publie sans eux plutot que d'echouer
        reponse = _appeler("POST", url_site, "posts", utilisateur, mot_de_passe, json=corps)
    if categories and reponse.status_code == 400:
        corps.pop("categories")       # categorie supprimee ou inconnue : l'article est publie dans la categorie par defaut du site
        reponse = _appeler("POST", url_site, "posts", utilisateur, mot_de_passe, json=corps)
    if reponse.status_code not in (200, 201):
        raise RuntimeError(f"Échec de la création de l'article (code {reponse.status_code}) : {reponse.text[:300]}")
    donnees = reponse.json()
    return {"id": donnees.get("id"), "lien": donnees.get("link", ""), "statut": donnees.get("status", "")}


def lire_etat_article(url_site: str, utilisateur: str, mot_de_passe: str, wp_id: int) -> dict:
    """{"statut": "publish"/"future"/"draft"/..., "date_gmt": datetime naive UTC} d'un article (None si introuvable)."""
    reponse = _appeler("GET", url_site, f"posts/{int(wp_id)}", utilisateur, mot_de_passe, params={"context": "edit", "_fields": "status,date_gmt"})
    if reponse.status_code == 404:
        return None
    if reponse.status_code != 200:
        raise RuntimeError(f"Lecture de l'article impossible (code {reponse.status_code}) : {reponse.text[:200]}")
    donnees = reponse.json()
    try:
        date_gmt = datetime.strptime((donnees.get("date_gmt") or "")[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        date_gmt = None
    return {"statut": donnees.get("status", ""), "date_gmt": date_gmt}


def publier_article_maintenant(url_site: str, utilisateur: str, mot_de_passe: str, wp_id: int) -> None:
    """Passe un article programme en « publie » (sa date, deja passee, est conservee)."""
    reponse = _appeler("POST", url_site, f"posts/{int(wp_id)}", utilisateur, mot_de_passe, json={"status": "publish"})
    if reponse.status_code not in (200, 201):
        raise RuntimeError(f"Publication de l'article impossible (code {reponse.status_code}) : {reponse.text[:200]}")


_CACHE_CATEGORIES = {}
DUREE_CACHE_CATEGORIES = 600


def lister_categories(url_site: str, utilisateur: str, mot_de_passe: str, forcer: bool = False) -> list:
    """
    Categories des articles du site : [{"id", "nom", "nombre", "parent", "defaut"}], les plus utilisees d'abord (« defaut » : la categorie
    « Non classe » que WordPress attribue sans choix). Gardees en memoire 10 minutes ; leve RuntimeError si le site refuse la lecture.
    """
    import html
    import time as _temps
    cle = normaliser_url(url_site)
    en_cache = _CACHE_CATEGORIES.get(cle)
    if en_cache and not forcer and _temps.time() - en_cache[0] < DUREE_CACHE_CATEGORIES:
        return en_cache[1]
    brutes = []
    for page in (1, 2, 3):
        reponse = _appeler("GET", url_site, "categories", utilisateur, mot_de_passe,
                           params={"per_page": 100, "page": page, "orderby": "count", "order": "desc", "hide_empty": "false", "_fields": "id,name,slug,count,parent"})
        if reponse.status_code == 400 and page > 1:       # au-dela de la derniere page, WordPress repond 400
            break
        if reponse.status_code != 200:
            raise RuntimeError(f"Lecture des catégories impossible (code {reponse.status_code}).")
        lot = reponse.json()
        brutes += lot if isinstance(lot, list) else []
        if not isinstance(lot, list) or len(lot) < 100:
            break
    categories = [{"id": int(c["id"]), "nom": html.unescape(str(c.get("name", ""))).strip(), "nombre": int(c.get("count") or 0), "parent": int(c.get("parent") or 0),
                   "defaut": str(c.get("slug", "")) in ("uncategorized", "non-classe", "sans-categorie")} for c in brutes if c.get("id") and str(c.get("name", "")).strip()]
    _CACHE_CATEGORIES[cle] = (_temps.time(), categories)
    return categories


_CACHE_ARTICLES = {}


def lister_articles(url_site: str, utilisateur: str, mot_de_passe: str, forcer: bool = False) -> list:
    """
    Articles PUBLIES du site, les plus recents d'abord : [{"id", "titre", "lien", "date", "categories": [identifiants]}] (300 au plus). Gardes en memoire
    10 minutes ; leve RuntimeError si le site refuse la lecture.
    """
    import html
    import time as _temps
    cle = normaliser_url(url_site)
    en_cache = _CACHE_ARTICLES.get(cle)
    if en_cache and not forcer and _temps.time() - en_cache[0] < DUREE_CACHE_CATEGORIES:
        return en_cache[1]
    brutes = []
    for page in (1, 2, 3):
        reponse = _appeler("GET", url_site, "posts", utilisateur, mot_de_passe,
                           params={"per_page": 100, "page": page, "status": "publish", "orderby": "date", "order": "desc", "_fields": "id,title,link,date,categories"})
        if reponse.status_code == 400 and page > 1:
            break
        if reponse.status_code != 200:
            raise RuntimeError(f"Lecture des articles impossible (code {reponse.status_code}).")
        lot = reponse.json()
        brutes += lot if isinstance(lot, list) else []
        if not isinstance(lot, list) or len(lot) < 100:
            break
    articles = []
    for a in brutes:
        titre = html.unescape(str((a.get("title") or {}).get("rendered", "") if isinstance(a.get("title"), dict) else a.get("title", ""))).strip()
        if a.get("id") and titre:
            articles.append({"id": int(a["id"]), "titre": titre, "lien": a.get("link", ""), "date": str(a.get("date", ""))[:10],
                             "categories": [int(c) for c in (a.get("categories") or []) if str(c).isdigit()]})
    _CACHE_ARTICLES[cle] = (_temps.time(), articles)
    return articles
