"""
Modeles de la base de donnees. Remplacent progressivement les fichiers
texte utilises par les scripts en ligne de commande (clients/*.txt,
identifiants_fiches.json, posts_generes/*.txt, logs/journal_publications.csv).
"""

from datetime import datetime

from sqlalchemy import (
    Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Table, Text, UniqueConstraint,
)
from sqlalchemy.orm import relationship

from .database import Base

client_etiquettes = Table(
    "client_etiquettes",
    Base.metadata,
    Column("client_id", Integer, ForeignKey("clients.id"), primary_key=True),
    Column("etiquette_id", Integer, ForeignKey("etiquettes.id"), primary_key=True),
)


class Utilisateur(Base):
    __tablename__ = "utilisateurs"

    id = Column(Integer, primary_key=True)
    identifiant = Column(String, unique=True, nullable=False)
    mot_de_passe_hash = Column(String, nullable=False)
    # Cle secrete TOTP (double authentification) - vide tant que l'utilisateur
    # n'a pas termine la configuration (voir deux_facteurs.py).
    totp_secret = Column(String, nullable=True)

    codes_recuperation = relationship(
        "CodeRecuperation2FA", back_populates="utilisateur", cascade="all, delete-orphan"
    )


class CodeRecuperation2FA(Base):
    """
    Code de secours a usage unique permettant de se connecter sans code TOTP
    (telephone perdu/casse). Genere par lot au moment de l'activation de la
    2FA ou d'une regeneration manuelle (voir /parametres/securite).
    """

    __tablename__ = "codes_recuperation_2fa"

    id = Column(Integer, primary_key=True)
    utilisateur_id = Column(Integer, ForeignKey("utilisateurs.id"), nullable=False)
    code_hash = Column(String, nullable=False)
    utilise = Column(Boolean, default=False)
    cree_le = Column(DateTime, default=datetime.utcnow)

    utilisateur = relationship("Utilisateur", back_populates="codes_recuperation")


class Client(Base):
    __tablename__ = "clients"

    id = Column(Integer, primary_key=True)
    nom = Column(String, nullable=False)
    contenu_site = Column(Text, default="")
    # Lien secret de la page publique « publications a venir » (voir /p/{token}) : vide = page desactivee.
    token_page_client = Column(String, default="")
    lien_avis_google = Column(String, default="")  # lien « Laisser un avis » de la fiche Google (QR code de la page de suivi)
    # Option « visibilite dans les reponses des IA » vendue au client : activee a la main par Jonathan quand le client la prend
    # (affichee « Actif » ou grisee sur la page publique ci-dessus). Independante des questions suivies.
    option_ia_active = Column(Boolean, default=False)
    # Questions d'exemple affichees dans le telephone WhatsApp de la page publique : generees a partir du site du client
    # (JSON : liste de 4 questions), renouvelees toutes les deux semaines.
    exemple_questions = Column(Text, default="")
    exemple_questions_maj_le = Column(DateTime, nullable=True)
    # Logo lu sur la fiche Google (photo « Logo » ou, a defaut, « Profil »), garde en memoire pour la page publique ci-dessus.
    logo_google_url = Column(String, default="")
    logo_google_maj_le = Column(DateTime, nullable=True)
    # Adresse du site web du client (pour le controle technique GEO et pour reperer les sources qui sont son propre site).
    site_web = Column(String, default="")
    account_id = Column(String, default="")
    location_id = Column(String, default="")
    compte_google_id = Column(Integer, ForeignKey("comptes_google.id"), nullable=True)
    consignes_avis = Column(Text, default="")
    # Email et prenom du client (contact personnel, distinct de son nom
    # d'entreprise), utilises pour l'envoi du recap mensuel (voir recap_mensuel.py).
    email = Column(String, default="")
    prenom = Column(String, default="")
    # Permet de desactiver l'envoi automatique du recap mensuel pour ce client
    # sans effacer son email (voir page /recaps).
    recap_actif = Column(Boolean, default=True)
    # Coordonnees de la fiche, mises en cache depuis Google (voir google_location.py)
    # pour centrer la grille de la carte de positions.
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    # Zone geographique ciblee pour la generation de posts IA (voir
    # claude_generation.py) - distincte de latitude/longitude ci-dessus (adresse
    # reelle de la fiche) : une commune de reference choisie librement, avec un
    # rayon, pour que l'IA ne cite pas de localites trop eloignees dans les
    # posts. Optionnel - si desactive, la generation se base uniquement sur le
    # contenu de la fiche/site comme avant.
    localisation_active = Column(Boolean, default=False)
    localisation_ville = Column(String, default="")
    localisation_latitude = Column(Float, nullable=True)
    localisation_longitude = Column(Float, nullable=True)
    localisation_rayon_km = Column(Integer, default=15)
    # Protection de la fiche (voir google_location.valeurs_protegees et
    # planificateur.verifier_protection_fiches) : instantane de reference des
    # champs les plus sensibles aux modifications non sollicitees (nom,
    # telephone, categorie principale, statut ouvert/ferme), capture au moment
    # de l'activation. Compare quotidiennement au reel pour detecter un
    # changement non voulu (Google autorise n'importe qui a suggerer une
    # modification sur une fiche).
    protection_fiche_active = Column(Boolean, default=False)
    protection_titre_ref = Column(String, default="")
    protection_telephone_ref = Column(String, default="")
    protection_categorie_id_ref = Column(String, default="")
    protection_categorie_nom_ref = Column(String, default="")
    protection_statut_ref = Column(String, default="")
    protection_reference_maj_le = Column(DateTime, nullable=True)
    # Dernier statut de validation Google connu ("valide", "non_valide",
    # "inaccessible") - voir AlerteStatutFiche et
    # planificateur.verifier_statut_validation_fiches. NULL tant que la
    # fiche n'a jamais ete verifiee par cette tache (evite une fausse alerte
    # au premier passage apres l'ajout d'une fiche ou ce deploiement).
    dernier_statut_validation = Column(String, nullable=True)
    # Page Facebook (et compte Instagram lie, optionnel) associes a ce client
    # - voir meta_oauth.py. token_page_meta est le token de la Page elle-meme
    # (distinct du token systeme du compte Meta connecte), necessaire pour
    # publier/lire sur cette Page precisement.
    compte_meta_id = Column(Integer, ForeignKey("comptes_meta.id"), nullable=True)
    page_id_meta = Column(String, default="")
    page_nom_meta = Column(String, default="")
    token_page_meta = Column(String, default="")
    instagram_id_meta = Column(String, default="")
    instagram_nom_meta = Column(String, default="")
    # Compte Instagram lie - flux de connexion separe (voir instagram_oauth.py) :
    # token distinct du token de Page Facebook ci-dessus, car "Business Login
    # for Instagram" n'a rien a voir avec "Facebook Login for Business".
    compte_instagram_id = Column(Integer, ForeignKey("comptes_instagram.id"), nullable=True)
    token_instagram = Column(Text, default="")
    # LinkedIn : un profil personnel (linkedin_oauth.py) ET/OU une page entreprise (linkedin_pages.py), deux cases
    # separees (28/12/2026). Les deux pointent vers comptes_linkedin et partagent la meme file de publication.
    compte_linkedin_id = Column(Integer, ForeignKey("comptes_linkedin.id"), nullable=True)          # profil
    compte_linkedin_page_id = Column(Integer, ForeignKey("comptes_linkedin.id"), nullable=True)     # page
    # Chaine YouTube liee (voir youtube_oauth.py) - compte Google distinct de celui de la fiche Business Profile,
    # multi-comptes comme CompteGoogle : chaque client peut avoir sa propre chaine.
    compte_youtube_id = Column(Integer, ForeignKey("comptes_youtube.id"), nullable=True)
    # Numero WhatsApp (format international, ex "33612345678") pour le mode
    # rapide vocal par WhatsApp - voir whatsapp_business.py. Optionnel, non
    # lie a une connexion OAuth (pas de "compte" a proprement parler cote
    # WhatsApp, juste un numero de destinataire).
    numero_whatsapp = Column(String, default="")
    # Jours d'envoi des questions hebdomadaires WhatsApp, cle "jour ISO" (0 =
    # lundi ... 6 = dimanche) separes par des virgules, ex "0,2,4" pour
    # lundi/mercredi/vendredi. Vide = pas d'envoi automatique.
    whatsapp_jours = Column(String, default="")
    # A cocher manuellement une fois que CE client (pas Jonathan) a donne son
    # accord pour recevoir les messages WhatsApp automatiques - obligatoire
    # avant tout envoi cote Meta (regles anti-spam sur les messages business
    # a l'initiative de l'entreprise) : sans opt-in confirme, le numero
    # WhatsApp business de l'agence risque d'etre signale/restreint. Non
    # coche par defaut, y compris pour la propre fiche de Jonathan.
    whatsapp_opt_in_confirme = Column(Boolean, default=False)
    # Message d'explication (tuto) envoye avant les premieres questions : date d'envoi, identifiant du message chez Meta
    # et dernier statut connu (sent, delivered, read, failed) - voir planificateur.envoyer_tuto_whatsapp_pour_client.
    whatsapp_tuto_envoye_le = Column(DateTime, nullable=True)
    whatsapp_tuto_message_id = Column(String, default="")
    whatsapp_tuto_statut = Column(String, default="")
    # Hashtags "de marque" propres a ce client, toujours inclus en plus des
    # hashtags contextuels generes par l'IA lors de l'adaptation multi-reseaux
    # (voir claude_generation.adapter_post_multi_reseaux) - uniquement pour
    # les reseaux qui utilisent des hashtags (Instagram, LinkedIn).
    hashtags_fixes = Column(String, default="")
    # Portrait de la facon de parler/penser du client, deduit de ses reponses
    # vocales (voir claude_generation.analyser_voix_client) : injecte dans
    # tous les prompts de redaction (voir main._contexte_ia_client) pour que
    # les textes generes sonnent comme lui a l'ecrit.
    profil_voix = Column(Text, default="")
    # Style d'ecriture impose pour les textes generes (voir claude_generation.formater_bloc_style) : personne ("je" ou "nous") et genre de l'auteur
    # ("feminin" ou "masculin"). Vide = deduit automatiquement du site, comme avant.
    personne_ecriture = Column(String, default="")
    genre_ecriture = Column(String, default="")
    # Qui parle sur chaque reseau (voir claude_generation.lire_voix_reseaux) : JSON {"fondateur": "Prenom Nom", "linkedin": "fondateur", "facebook": "entreprise", ...}.
    # Ex. le fondateur en « je » sur son profil LinkedIn, l'entreprise en « nous » sur Facebook et Instagram. Vide = meme voix partout, comme avant.
    voix_reseaux = Column(Text, default="")
    # Polices du site du client (reference de charte, voir analyse_site.py) et CMS detecte (utile pour savoir ce qui est modifiable sur son site)
    police_titres = Column(String, default="")
    police_texte = Column(String, default="")
    cms_site = Column(String, default="")
    # Blog WordPress du client (voir wordpress_publish.py) : adresse du site,
    # identifiant et "mot de passe d'application" WordPress (Utilisateurs >
    # Profil, distinct du vrai mot de passe et revocable a tout moment).
    wordpress_url = Column(String, default="")
    wordpress_utilisateur = Column(String, default="")
    wordpress_mot_de_passe = Column(String, default="")
    # Couleur d'accent du site (#rrggbb, voir wordpress_style) pour teinter les
    # blocs des articles, et lien du bouton d'appel a l'action ajoute en fin d'article.
    wordpress_couleur = Column(String, default="")
    wordpress_lien_cta = Column(String, default="")
    # Texte impose du bouton ; vide = l'IA choisit un texte adapte a l'entreprise ("Me contacter", "Nous contacter"...).
    wordpress_texte_cta = Column(String, default="")
    # Propriete Google Search Console du site web du client ("sc-domain:exemple.fr" ou
    # "https://www.exemple.fr/"), voir search_console.py.
    search_console_site = Column(String, default="")
    modele_titre = Column(Text, default="")  # reglages memorises du « titre sur photo » (JSON)
    veille_type = Column(String, default="")  # "" = pas encore determine, "seo" = veille SEO local, "metier" = actualite du secteur du client
    themes_actualite = Column(Text, default="")  # requetes de veille du client (une par ligne) quand veille_type = "metier"
    style_decor = Column(String, default="")  # decor des visuels : "" = automatique (varie selon le client)
    couleur_marque = Column(String, default="")  # couleur principale de la charte (visuels, carrousels, avis)
    couleurs_secondaires = Column(String, default="")  # jusqu'a 2 couleurs secondaires, separees par des virgules
    nom_affiche_carrousel = Column(String, default="")  # nom imprime sur les slides (sinon le nom de la fiche, sans "- Reseaux")
    logo_url = Column(String, default="")  # logo affiche sur les carrousels (voir carrousel_visuel.py)
    logo_position = Column(String, default="")  # "haut_droite" (defaut) / "haut_gauche" / "bas_droite" / "bas_gauche" / "bas_centre"
    logo_style = Column(String, default="")  # "pastille" (defaut) / "cercle"
    logo_couleur_fond = Column(String, default="")  # #rrggbb du fond derriere le logo, blanc si vide
    # Client mis en avant en haut de la liste de choix de /publication-multi
    # (etoile cliquable) : evite de faire defiler la liste pour retrouver les
    # clients publiés le plus souvent.
    favori_publication_multi = Column(Boolean, default=False)
    # Fiche pour laquelle on ne programme pas de posts le mois suivant : plus d'alerte
    # « aucun post programme » sur la liste des clients (reactivable d'un clic).
    alerte_posts_desactivee = Column(Boolean, default=False)
    cree_le = Column(DateTime, default=datetime.utcnow)

    posts = relationship("Post", back_populates="client", cascade="all, delete-orphan")
    photos = relationship("PhotoFiche", back_populates="client", cascade="all, delete-orphan")
    compte_google = relationship("CompteGoogle", back_populates="clients")
    compte_meta = relationship("CompteMeta", back_populates="clients")
    compte_instagram = relationship("CompteInstagram", back_populates="clients")
    etiquettes = relationship("Etiquette", secondary=client_etiquettes, back_populates="clients")
    mots_cles = relationship("MotCle", back_populates="client", cascade="all, delete-orphan")
    releves_position = relationship("ReleveDePosition", back_populates="client", cascade="all, delete-orphan")
    documents_connaissance = relationship("DocumentConnaissance", back_populates="client", cascade="all, delete-orphan")
    envois_recap = relationship("EnvoiRecap", back_populates="client", cascade="all, delete-orphan")
    requetes_visibilite_ia = relationship("RequeteVisibiliteIA", back_populates="client", cascade="all, delete-orphan")
    resultats_visibilite_ia = relationship("ResultatVisibiliteIA", back_populates="client", cascade="all, delete-orphan")
    scores_geo = relationship("ScoreGEO", back_populates="client", cascade="all, delete-orphan")
    demandes_client = relationship("DemandeClient", back_populates="client", cascade="all, delete-orphan")
    controles_techniques_geo = relationship("ControleTechniqueGEO", back_populates="client", cascade="all, delete-orphan")
    avis_connus = relationship("AvisConnu", back_populates="client", cascade="all, delete-orphan")
    alertes_protection = relationship("AlerteProtectionFiche", back_populates="client", cascade="all, delete-orphan")
    alertes_statut = relationship("AlerteStatutFiche", back_populates="client", cascade="all, delete-orphan")
    posts_meta_programmes = relationship("PostMetaProgramme", back_populates="client", cascade="all, delete-orphan")
    posts_instagram_programmes = relationship("PostInstagramProgramme", back_populates="client", cascade="all, delete-orphan")
    suggestions_sujet_jour = relationship("SuggestionSujetJour", back_populates="client", cascade="all, delete-orphan")
    questions_whatsapp_posees = relationship("QuestionWhatsAppPosee", back_populates="client", cascade="all, delete-orphan")
    reponses_interview = relationship("ReponseInterviewClient", back_populates="client", cascade="all, delete-orphan")
    etats_conversation_whatsapp = relationship("EtatConversationWhatsApp", back_populates="client", cascade="all, delete-orphan")
    brouillons_whatsapp = relationship("BrouillonWhatsApp", back_populates="client", cascade="all, delete-orphan")
    photos_reference = relationship("PhotoReferenceClient", back_populates="client", cascade="all, delete-orphan")
    photos_ambiance = relationship("PhotoAmbianceClient", back_populates="client", cascade="all, delete-orphan", order_by="PhotoAmbianceClient.id")
    suivi_agence = relationship("SuiviAgence", back_populates="client", cascade="all, delete-orphan", uselist=False)


class Post(Base):
    __tablename__ = "posts"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    titre = Column(String, default="")
    texte = Column(Text, default="")
    image_url = Column(String, default="")
    prompt_image = Column(Text, default="")
    # "", BOOK, CALL, LEARN_MORE, ORDER, SHOP, SIGN_UP (bouton "appel a l'action" Google)
    # CALL par defaut : Jonathan le laisse tel quel la plupart du temps et le
    # change manuellement au besoin plutot que de le selectionner a chaque post.
    type_appel_action = Column(String, default="CALL")
    url_appel_action = Column(String, default="")
    # STANDARD, EVENT, OFFER (format du post Google)
    type_post = Column(String, default="STANDARD")
    evenement_titre = Column(String, default="")
    evenement_date_debut = Column(Date, nullable=True)
    evenement_heure_debut = Column(String, nullable=True)  # "HH:MM"
    evenement_date_fin = Column(Date, nullable=True)
    evenement_heure_fin = Column(String, nullable=True)  # "HH:MM"
    offre_code = Column(String, default="")
    offre_url = Column(String, default="")
    offre_conditions = Column(Text, default="")
    # BROUILLON, A_PUBLIER, PUBLIE_LIVE, PUBLIE_REJECTED, ECHEC_PUBLICATION, IGNORE, SUPPRIME
    statut = Column(String, default="BROUILLON")
    date_prevue = Column(Date, nullable=True)
    heure_prevue = Column(String, nullable=True)  # "HH:MM", utilise avec date_prevue pour la programmation
    id_post_google = Column(String, default="")
    # Regroupe les posts crees ensemble pour un envoi sur plusieurs fiches (voir /posts).
    lot_id = Column(String, nullable=True, index=True)
    # Raison du dernier echec de publication (reponse de Google), affichee dans l'historique des publications.
    erreur_publication = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)
    maj_le = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    client = relationship("Client", back_populates="posts")
    evenements = relationship(
        "EvenementPublication", back_populates="post", cascade="all, delete-orphan"
    )


class EvenementPublication(Base):
    __tablename__ = "evenements_publication"

    id = Column(Integer, primary_key=True)
    post_id = Column(Integer, ForeignKey("posts.id"), nullable=False)
    etat = Column(String, nullable=False)
    horodatage = Column(DateTime, default=datetime.utcnow)

    post = relationship("Post", back_populates="evenements")


class EnvoiRecap(Base):
    """Trace d'un envoi (reussi ou non) du recap mensuel a un client, voir recap_mensuel.py."""

    __tablename__ = "envois_recap"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    mois = Column(Integer, nullable=False)
    annee = Column(Integer, nullable=False)
    etat = Column(String, nullable=False)  # ENVOYE, ECHEC
    erreur = Column(Text, default="")
    horodatage = Column(DateTime, default=datetime.utcnow)
    # Bilan tel qu'il a ete envoye (HTML), garde pour la page de suivi du client. etat PAGE : bilan garde pour la page sans avoir ete envoye par email.
    html_recap = Column(Text, default="")

    client = relationship("Client", back_populates="envois_recap")


class PhotoFiche(Base):
    """
    Photo importee pour une fiche Google : reste en BROUILLON (simple zone de
    preparation, pas encore envoyee a Google) jusqu'a ce qu'elle soit publiee
    manuellement ou programmee (meme logique que les posts).
    """

    __tablename__ = "photos_fiche"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    url_image = Column(String, default="")
    categorie = Column(String, default="ADDITIONAL")
    legende = Column(Text, default="")
    # Geotag optionnel : coordonnees inscrites dans l'EXIF de la photo au moment de l'envoi.
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    # BROUILLON, A_PUBLIER, PUBLIE_LIVE, ECHEC_PUBLICATION
    statut = Column(String, default="BROUILLON")
    date_prevue = Column(Date, nullable=True)
    heure_prevue = Column(String, nullable=True)  # "HH:MM", utilise avec date_prevue pour la programmation
    id_media_google = Column(String, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)
    maj_le = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    client = relationship("Client", back_populates="photos")


class ComparatifAvis(Base):
    """
    Snapshot enregistre d'un comparatif d'avis multi-fiches (voir /avis/comparatif) :
    permet de retrouver plus tard un comparatif deja genere (les chiffres au
    moment de la generation, pas recalcules) et d'en telecharger le PDF, sans
    re-interroger Google.
    """

    __tablename__ = "comparatifs_avis"

    id = Column(Integer, primary_key=True)
    libelle = Column(String, default="")
    date_debut = Column(Date, nullable=False)
    date_fin = Column(Date, nullable=False)
    donnees_json = Column(Text, nullable=False)
    cree_le = Column(DateTime, default=datetime.utcnow)


class AvisConnu(Base):
    """
    Dernier etat connu de chaque avis Google d'un client, releve par la tache
    de fond quotidienne verifier_avis_supprimes (voir planificateur.py).
    Google ne fournit aucun moyen direct de lister les avis supprimes ; c'est
    la comparaison entre ce qui est deja connu ici et le releve actuel qui
    permet de detecter une suppression (avis connu mais absent du releve ->
    supprime_le renseigne). Ne peut donc detecter que les suppressions
    survenues APRES la premiere execution de cette tache pour un client donne.
    """

    __tablename__ = "avis_connus"
    __table_args__ = (UniqueConstraint("client_id", "review_id", name="uq_avis_connu_client_review"),)

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    review_id = Column(String, nullable=False)
    auteur = Column(String, default="")
    note = Column(Integer, nullable=True)
    commentaire = Column(Text, default="")
    date_avis = Column(String, default="")  # createTime Google, ISO brut
    reponse = Column(Text, default="")
    premiere_detection_le = Column(DateTime, default=datetime.utcnow)
    derniere_confirmation_le = Column(DateTime, default=datetime.utcnow)
    supprime_le = Column(DateTime, nullable=True)

    client = relationship("Client", back_populates="avis_connus")


class AlerteProtectionFiche(Base):
    """
    Changement suspect detecte sur un champ protege d'une fiche (voir
    Client.protection_*_ref et planificateur.verifier_protection_fiches) :
    reste en attente (traite_le NULL) jusqu'a ce que Jonathan choisisse de
    restaurer la valeur de reference ou d'accepter le changement comme
    nouvelle reference, depuis la page /alertes.
    """

    __tablename__ = "alertes_protection_fiche"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    champ = Column(String, nullable=False)  # titre, telephone, categorie, statut
    libelle_champ = Column(String, default="")
    valeur_reference = Column(String, default="")  # texte affichable, pas necessairement la valeur brute API
    valeur_detectee = Column(String, default="")
    detecte_le = Column(DateTime, default=datetime.utcnow)
    traite_le = Column(DateTime, nullable=True)
    action = Column(String, nullable=True)  # RESTAURE, IGNORE, MASQUE

    client = relationship("Client", back_populates="alertes_protection")


class AlerteStatutFiche(Base):
    """
    Changement du statut de validation Google (voir Client.dernier_statut_validation
    et planificateur.verifier_statut_validation_fiches) : "non_valide" (fiche
    en attente de verification Google), "valide" (Voice of Merchant confirme)
    ou "inaccessible" (la fiche ne repond plus - signe probable d'une
    suspension, sans certitude absolue car Google n'expose pas d'etat
    "suspendu" explicite dans l'API). Purement informatif (rien a restaurer
    sur Google) : Jonathan marque juste l'alerte comme vue depuis /alertes.
    """

    __tablename__ = "alertes_statut_fiche"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    statut_avant = Column(String, nullable=False)
    statut_apres = Column(String, nullable=False)
    detecte_le = Column(DateTime, default=datetime.utcnow)
    traite_le = Column(DateTime, nullable=True)

    client = relationship("Client", back_populates="alertes_statut")


class LeadAudit(Base):
    """
    Contact capture sur la page publique d'audit gratuit (/audit-gratuit) -
    coordonnees completes demandees avant tout traitement. Ne declenche plus
    aucun appel DataForSEO a la soumission (protege le solde et filtre le
    spam) : Jonathan lance lui-meme l'audit depuis /leads quand il le juge
    pertinent (voir /prospection, pre-rempli avec ces coordonnees), puis
    envoie le PDF genere par email via Brevo quand il est pret.

    score/details_json : vestiges de l'ancien flux (score calcule
    automatiquement a la soumission) - plus alimentes, conserves pour les
    leads deja enregistres avant ce changement.
    """

    __tablename__ = "leads_audit"

    id = Column(Integer, primary_key=True)
    prenom = Column(String, default="")
    nom = Column(String, default="")
    email = Column(String, default="")
    telephone = Column(String, default="")
    entreprise_nom = Column(String, default="")
    ville = Column(String, default="")
    score = Column(Integer, nullable=True)
    details_json = Column(Text, default="")
    pdf_audit_base64 = Column(Text, nullable=True)
    audite_le = Column(DateTime, nullable=True)
    envoye_le = Column(DateTime, nullable=True)
    cree_le = Column(DateTime, default=datetime.utcnow)


class Etiquette(Base):
    """Etiquette libre posee sur un ou plusieurs clients, pour les regrouper (ex. envoi multi-fiches)."""

    __tablename__ = "etiquettes"

    id = Column(Integer, primary_key=True)
    nom = Column(String, unique=True, nullable=False)
    # Si vrai, les clients de cette etiquette sont exclus des vues generales
    # (accueil, avis, alertes) et geres a part dans un "espace" dedie -
    # voir /espaces et les parametres ?etiquette=... des routes concernees.
    isolee = Column(Boolean, default=False)

    clients = relationship("Client", secondary=client_etiquettes, back_populates="etiquettes")


class MotCle(Base):
    """Mot-cle suivi pour un client, reutilise a chaque releve de position (voir rank_tracking.py)."""

    __tablename__ = "mots_cles"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    texte = Column(String, nullable=False)
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="mots_cles")


class RequeteVisibiliteIA(Base):
    """
    Question suivie pour verifier si le client est cite par les IA
    generatives (ChatGPT, Gemini) - equivalent de MotCle mais pour le
    suivi de visibilite IA ("GEO") plutot que le classement Google
    classique (voir rank_tracking.py).
    """

    __tablename__ = "requetes_visibilite_ia"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    texte = Column(String, nullable=False)
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="requetes_visibilite_ia")


class ResultatVisibiliteIA(Base):
    """
    Un releve de visibilite IA pour une requete donnee, sur un modele donne
    (chatgpt/gemini), a une date donnee. La requete est copiee ici (comme
    ReleveDePosition.mot_cle_texte) pour garder l'historique meme si la
    requete suivie est supprimee ensuite.
    """

    __tablename__ = "resultats_visibilite_ia"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    requete_texte = Column(String, nullable=False)
    modele = Column(String, nullable=False)  # "chatgpt" ou "gemini"
    client_cite = Column(Boolean, default=False)
    position = Column(Integer, nullable=True)  # rang approximatif si cite (1 = premier mentionne)
    concurrents_cites = Column(Text, default="")  # JSON: liste de noms
    suggestion = Column(Text, default="")
    reponse_brute = Column(Text, default="")
    # JSON : sites consultes par l'assistant pour repondre ([{"domaine", "url", "titre"}]) - voir ia_visibilite.py.
    sources = Column(Text, default="")
    erreur = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="resultats_visibilite_ia")


class DocumentConnaissance(Base):
    """
    Document (PDF/Word/texte) fournissant du contexte supplementaire a l'IA
    pour ce client, en complement du champ libre Client.contenu_site. Seul
    le texte extrait est conserve, pas le fichier d'origine.
    """

    __tablename__ = "documents_connaissance"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    nom_fichier = Column(String, default="")
    texte_extrait = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="documents_connaissance")


class ReleveDePosition(Base):
    """
    Une verification de classement sur une grille de points geographiques pour
    un mot-cle donne (equivalent d'un "scan" Localo). Le mot-cle est copie ici
    (independant de MotCle) pour garder l'historique meme si le mot-cle est
    supprime plus tard.
    """

    __tablename__ = "releves_position"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    mot_cle_texte = Column(String, nullable=False)
    taille_grille = Column(Integer, default=5)
    rayon_km = Column(Float, default=2.0)
    latitude_centre = Column(Float, nullable=False)
    longitude_centre = Column(Float, nullable=False)
    # EN_COURS, TERMINE, ECHEC
    statut = Column(String, default="EN_COURS")
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="releves_position")
    points = relationship("PointDeGrille", back_populates="releve", cascade="all, delete-orphan")


class PointDeGrille(Base):
    """Un point de la grille d'un releve, avec le classement trouve a cet endroit (voir rank_tracking.py)."""

    __tablename__ = "points_grille"

    id = Column(Integer, primary_key=True)
    releve_id = Column(Integer, ForeignKey("releves_position.id"), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    # None tant que le point n'a pas ete verifie ; reste None si l'entreprise
    # n'apparait pas dans les resultats renvoyes (hors classement visible).
    position = Column(Integer, nullable=True)
    verifie = Column(Boolean, default=False)
    nom_correspondance = Column(String, default="")
    # Top 10 des resultats a ce point (JSON : [{"position": int, "nom": str}, ...]),
    # conserve pour reafficher le classement sans refaire d'appel API.
    resultats_json = Column(Text, default="")

    releve = relationship("ReleveDePosition", back_populates="points")


class CompteGoogle(Base):
    """
    Un compte Google connecte a la plateforme. Plusieurs comptes peuvent etre
    connectes (Jonathan gere des fiches reparties sur plusieurs comptes Google).
    """

    __tablename__ = "comptes_google"

    id = Column(Integer, primary_key=True)
    libelle = Column(String, default="")  # adresse e-mail du compte Google, si recuperee
    refresh_token = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)

    clients = relationship("Client", back_populates="compte_google")


class CompteMeta(Base):
    """
    Un compte Meta (Facebook/Instagram) connecte a la plateforme via
    "Facebook Login for Business" (voir meta_oauth.py) - token d'acces
    utilisateur systeme, n'expire jamais (choix fait a la creation de la
    Configuration cote tableau de bord developpeur Meta).
    """

    __tablename__ = "comptes_meta"

    id = Column(Integer, primary_key=True)
    libelle = Column(String, default="")
    access_token = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)

    clients = relationship("Client", back_populates="compte_meta")


class CompteInstagram(Base):
    """
    Un compte Instagram connecte via "Business Login for Instagram" (voir
    instagram_oauth.py) - flux distinct de CompteMeta. Le token expire (60
    jours) et doit etre rafraichi avant expiration, contrairement au token
    systeme Meta.
    """

    __tablename__ = "comptes_instagram"

    id = Column(Integer, primary_key=True)
    libelle = Column(String, default="")
    identifiant_instagram = Column(String, default="")
    access_token = Column(Text, default="")
    expire_le = Column(DateTime, nullable=True)
    cree_le = Column(DateTime, default=datetime.utcnow)

    clients = relationship("Client", back_populates="compte_instagram")


class CompteLinkedIn(Base):
    """
    Un profil LinkedIn personnel, ou une page entreprise (identifiant_membre =
    « urn:li:organization:<id> », voir linkedin_pages.py), connecte via OAuth
    (profils : voir linkedin_oauth.py -
    produits "Sign In with LinkedIn using OpenID Connect" + "Share on
    LinkedIn"). Le token expire (~60 jours). Si LinkedIn a aussi envoye un
    jeton de renouvellement (reserve a certaines applications), la plateforme
    le renouvelle seule ; sinon il faut reconnecter le compte a la main.

    Un client peut avoir un profil (Client.compte_linkedin_id) et une page (Client.compte_linkedin_page_id).
    """

    __tablename__ = "comptes_linkedin"

    id = Column(Integer, primary_key=True)
    libelle = Column(String, default="")
    identifiant_membre = Column(String, default="")
    access_token = Column(Text, default="")
    expire_le = Column(DateTime, nullable=True)
    refresh_token = Column(Text, default="")                 # vide si LinkedIn n'en envoie pas
    refresh_expire_le = Column(DateTime, nullable=True)      # fin du renouvellement automatique (environ un an)
    cree_le = Column(DateTime, default=datetime.utcnow)


class CompteYouTube(Base):
    """
    Une chaine YouTube connectee via OAuth Google (voir youtube_oauth.py, scope youtube.upload) - meme identifiant
    OAuth que la fiche Business Profile (GOOGLE_CLIENT_ID/SECRET), mais une autorisation et une redirection
    distinctes : reconnecter separement meme si c'est le meme compte Google. Multi-comptes comme CompteGoogle,
    chaque client peut avoir sa propre chaine. Le refresh token Google se rafraichit indefiniment (contrairement a
    LinkedIn), tant que l'acces n'a pas ete revoque.
    """

    __tablename__ = "comptes_youtube"

    id = Column(Integer, primary_key=True)
    libelle = Column(String, default="")  # e-mail du compte Google connecte
    channel_id = Column(String, default="")
    channel_titre = Column(String, default="")
    refresh_token = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)


class PostYouTube(Base):
    """
    Video publiee ou programmee sur YouTube depuis le composeur multi-reseaux (voir youtube_publish.py) : trace
    locale uniquement, pour l'afficher dans le resume / l'historique des publications - meme principe que
    PostWordPress. Une video programmee est mise en "privee" avec status.publishAt : YouTube la rend publique
    lui-meme a l'heure prevue, pas besoin d'un planificateur local.
    """

    __tablename__ = "posts_youtube"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    titre = Column(String, default="")
    texte = Column(Text, default="")
    video_id = Column(String, nullable=True)
    lien = Column(String, default="")
    publier_le = Column(DateTime, nullable=False)
    programme = Column(Boolean, default=False)
    cree_le = Column(DateTime, default=datetime.utcnow)


class PisteMusicale(Base):
    """
    Musique de fond libre de droits, televersee par l'agence (voir montage_video.py) pour le montage video
    (diaporama de photos ou clip IA + texte incruste + musique). Partagee entre tous les clients - la licence de
    chaque piste est verifiee par l'agence avant televersement, pas par la plateforme.
    """

    __tablename__ = "pistes_musicales"

    id = Column(Integer, primary_key=True)
    nom = Column(String, default="")
    fichier_url = Column(String, default="")
    duree_secondes = Column(Float, default=0.0)
    cree_le = Column(DateTime, default=datetime.utcnow)
    source = Column(String, default="")                         # "ia" : composee par l'IA (Lyria) ; vide : ajoutee a la main
    description = Column(Text, default="")                      # description envoyee a l'IA musicale
    bpm = Column(Float, nullable=True)                          # tempo mesure (ou demande), pour caler les montages
    ambiance = Column(String, default="")


class PostLinkedInProgramme(Base):
    """
    Post LinkedIn en attente de publication a une date/heure future (voir
    linkedin_publish.py + planificateur.publier_posts_linkedin_programmes).
    L'image est stockee directement en base (contrairement aux posts Google,
    qui referencent une image_url hebergee ailleurs) : LinkedIn accepte un
    televersement direct des octets au moment de la publication, pas besoin
    d'hebergement intermediaire.
    """

    __tablename__ = "posts_linkedin_programmes"

    id = Column(Integer, primary_key=True)
    compte_linkedin_id = Column(Integer, ForeignKey("comptes_linkedin.id"), nullable=False)
    texte = Column(Text, default="")
    image_donnees = Column(LargeBinary, nullable=True)
    # Video au lieu d'une image (mutuellement exclusif) : memes octets
    # directement en base, LinkedIn accepte aussi un televersement direct au
    # moment de la publication (voir linkedin_publish.publier_post).
    video_donnees = Column(LargeBinary, nullable=True)
    # Carrousel : PDF publie comme "document" LinkedIn (image_donnees garde la 1re slide, en repli).
    document_donnees = Column(LargeBinary, nullable=True)
    document_titre = Column(String, default="")
    publier_le = Column(DateTime, nullable=False)
    etat = Column(String, default="EN_ATTENTE")  # EN_ATTENTE, PUBLIE, ECHEC
    erreur = Column(Text, nullable=True)
    cree_le = Column(DateTime, default=datetime.utcnow)

    compte = relationship("CompteLinkedIn")


class PostMetaProgramme(Base):
    """
    Post Facebook (Page du client) en attente de publication a une date/heure
    future (voir meta_publish.py + planificateur.publier_posts_meta_programmes).
    image_url : contrairement a LinkedIn, l'API Graph attend une URL
    publique, pas des octets - hebergee sur OVH au moment de la composition
    (voir ovh_upload.py), pas au moment de la publication.
    """

    __tablename__ = "posts_meta_programmes"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    texte = Column(Text, default="")
    image_url = Column(String, nullable=True)
    # Video au lieu d'image(s) (mutuellement exclusif) : URL hebergee sur OVH,
    # Facebook la televerse lui-meme depuis cette URL (voir meta_publish.publier_video_page).
    video_url = Column(String, nullable=True)
    # Couverture de la video (image hebergee, voir couverture_video.py) : vignette dans le fil, a la place de la 1re image.
    couverture_url = Column(String, nullable=True)
    publier_le = Column(DateTime, nullable=False)
    etat = Column(String, default="EN_ATTENTE")  # EN_ATTENTE, PUBLIE, ECHEC
    erreur = Column(Text, nullable=True)
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="posts_meta_programmes")


class PostInstagramProgramme(Base):
    """Post Instagram (compte du client) en attente de publication - voir PostMetaProgramme, meme logique."""

    __tablename__ = "posts_instagram_programmes"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    texte = Column(Text, default="")
    image_url = Column(String, nullable=True)
    # Video au lieu d'image(s) (mutuellement exclusif) : publiee en Reel (voir instagram_publish.publier_reel).
    video_url = Column(String, nullable=True)
    # Couverture du Reel (image hebergee, voir couverture_video.py) : vignette du fil et de la grille du profil.
    couverture_url = Column(String, nullable=True)
    publier_le = Column(DateTime, nullable=False)
    etat = Column(String, default="EN_ATTENTE")  # EN_ATTENTE, PUBLIE, ECHEC
    erreur = Column(Text, nullable=True)
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="posts_instagram_programmes")


class ParametreGoogleAds(Base):
    """
    Configuration Google Ads (Keyword Planner) - un seul compte pour toute
    l'agence (pas un par client comme CompteGoogle), une seule ligne attendue
    en base. refresh_token reste vide tant que la connexion OAuth (scope
    adwords, distinct du scope Business Profile) n'a pas ete faite.
    """

    __tablename__ = "parametre_google_ads"

    id = Column(Integer, primary_key=True)
    developer_token = Column(String, default="")
    customer_id = Column(String, default="")  # 10 chiffres, sans tirets
    refresh_token = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)


class SuiviArticle(Base):
    """
    Suivi d'un article WordPress publie depuis la plateforme (voir performance_articles.py) : la question que l'article vise (celle qu'un
    habitant poserait a Google ou a une IA), son mot-cle local, et les deux mesures IA (JSON) faites au lancement puis environ 30 jours
    plus tard. Les chiffres Google, eux, sont lus en direct dans la Search Console.
    """

    __tablename__ = "suivis_articles"

    id = Column(Integer, primary_key=True)
    post_id = Column(Integer, ForeignKey("posts_wordpress.id"), nullable=False, unique=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    question = Column(String, default="")
    mot_cle = Column(String, default="")
    mesure_avant_json = Column(Text, default="")
    mesure_apres_json = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)


class ParametreSearchConsole(Base):
    """
    Connexion Google Search Console (scope webmasters.readonly, distinct de celui
    des fiches Business Profile) - un seul compte pour toute l'agence, comme
    ParametreGoogleAds, a ajouter comme utilisateur dans la Search Console de
    chaque site client. Une seule ligne attendue.
    """

    __tablename__ = "parametre_search_console"

    id = Column(Integer, primary_key=True)
    refresh_token = Column(Text, default="")
    libelle = Column(String, default="")  # adresse e-mail du compte connecte
    cree_le = Column(DateTime, default=datetime.utcnow)


class RegleMontage(Base):
    """Preference de montage retenue par l'utilisateur (voir regles_montage.py), ajoutee aux consignes des IA a chaque montage."""

    __tablename__ = "regles_montage"

    id = Column(Integer, primary_key=True)
    texte = Column(String, nullable=False)
    cree_le = Column(DateTime, default=datetime.utcnow)


class ParametreMontage(Base):
    """Reglages generaux du montage video (une seule ligne) : modele de style choisi par defaut."""

    __tablename__ = "parametre_montage"

    id = Column(Integer, primary_key=True)
    style_defaut = Column(String, default="")


class CharteMontage(Base):
    """Charte graphique du montage video (couleurs, police, arrondis : voir charte_montage.py). Une seule ligne attendue."""

    __tablename__ = "charte_montage"

    id = Column(Integer, primary_key=True)
    valeurs_json = Column(Text, default="{}")


class VideoMontee(Base):
    """Video montee gardee dans la bibliotheque (voir /videos) : fichier heberge sur OVH, texte de publication, pour y revenir plus tard."""

    __tablename__ = "videos_montees"

    id = Column(Integer, primary_key=True)
    titre = Column(String, default="")
    url = Column(String, nullable=False)
    nom_distant = Column(String, default="")             # nom du fichier sur l'hebergement (pour pouvoir le supprimer)
    duree = Column(Float, default=0.0)
    format = Column(String, default="")                  # vertical / horizontal
    kit_json = Column(Text, default="")                  # {"titre", "texte", "hashtags", ...}
    cree_le = Column(DateTime, default=datetime.utcnow)


class StyleMontage(Base):
    """Modele de style du montage video enregistre par l'utilisateur (voir styles_montage.py) : un jeu de reglages applique en un clic."""

    __tablename__ = "styles_montage"

    id = Column(Integer, primary_key=True)
    nom = Column(String, unique=True, nullable=False)
    reglages_json = Column(Text, default="{}")
    cree_le = Column(DateTime, default=datetime.utcnow)


class ParametreGoogleSheets(Base):
    """
    Reporting mensuel envoye automatiquement dans UN Google Sheet (voir reporting_sheet.py) : connexion Google (scope spreadsheets,
    distinct de celui des fiches), etiquette des agences concernees, fichier utilise et suivi de la derniere mise a jour.
    Une seule ligne attendue.
    """

    __tablename__ = "parametre_google_sheets"

    id = Column(Integer, primary_key=True)
    refresh_token = Column(Text, default="")
    libelle = Column(String, default="")                      # adresse e-mail du compte connecte
    etiquette_id = Column(Integer, nullable=True)             # ancien reglage (une seule etiquette) : remplace par etiquette_ids
    etiquette_ids = Column(String, default="")                # agences incluses : celles de ces etiquettes (identifiants separes par des virgules)
    nom_fichier = Column(String, default="Reporting mensuel - Fiches établissement")
    spreadsheet_id = Column(String, default="")
    spreadsheet_url = Column(String, default="")
    mois_debut = Column(String, default="")                   # AAAA-MM : premier mois affiche (l'historique grandit chaque mois)
    actif = Column(Boolean, default=False)                    # mise a jour automatique chaque mois
    statut = Column(String, default="")                       # "", "en_cours", "ok" ou "erreur"
    message = Column(Text, default="")
    maj_demarree_le = Column(DateTime, nullable=True)
    derniere_maj = Column(DateTime, nullable=True)
    dernier_mois = Column(String, default="")                 # AAAA-MM du dernier mois couvert par une mise a jour reussie
    cree_le = Column(DateTime, default=datetime.utcnow)


class PromptImageGenere(Base):
    """
    Historique des prompts d'images IA generes avec l'option "Varier automatiquement" :
    les derniers d'un client sont passes a l'IA pour qu'elle ne refasse pas la meme scene.
    """

    __tablename__ = "prompt_image_genere"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, index=True, nullable=False)
    prompt = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)


class AvisMisEnAvant(Base):
    """
    Avis Google deja mis en avant dans un post (composeur multi-reseaux) : permet de le signaler ensuite
    pour ne pas le republier. Enregistre a la publication ou a la programmation du post.
    """

    __tablename__ = "avis_mis_en_avant"
    __table_args__ = (UniqueConstraint("client_id", "review_id", name="uq_avis_mis_en_avant"),)

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    review_id = Column(String, nullable=False)
    auteur = Column(String, default="")
    extrait = Column(String, default="")
    utilise_le = Column(DateTime, default=datetime.utcnow)


class PostWordPress(Base):
    """
    Article publie ou programme sur le WordPress d'un client depuis le composeur multi-reseaux : sert uniquement a
    l'afficher dans le resume / l'historique des publications. Un article programme est publie par WordPress
    lui-meme (statut "future") : passee sa date, il est presente comme publie.
    """

    __tablename__ = "posts_wordpress"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    titre = Column(String, default="")
    texte = Column(Text, default="")  # corps de l'article (markdown)
    image_url = Column(String, nullable=True)
    publier_le = Column(DateTime, nullable=False)  # heure locale de Bruxelles
    wp_id = Column(Integer, nullable=True)
    lien = Column(String, default="")
    lien_edition = Column(String, default="")
    programme = Column(Boolean, default=False)
    # Vrai une fois l'etat reel de l'article controle chez WordPress apres sa date (voir
    # planificateur.publier_articles_wordpress_programmes) : WordPress ne publie un article programme que si son
    # « WP-Cron » tourne (declenche par les visites du site), sinon « planification manquee ».
    verifie = Column(Boolean, default=False)
    cree_le = Column(DateTime, default=datetime.utcnow)


class SuggestionSujetJour(Base):
    """
    Sujets tendance generes automatiquement chaque matin (voir
    planificateur.generer_suggestions_quotidiennes) pour une fiche, a partir
    de veille_actualite + claude_generation.suggerer_sujets_actualite -
    permet au composeur multi-reseaux de les afficher deja prets a
    l'ouverture, sans attendre un appel IA en direct. Le lot du jour remplace
    celui de la veille (voir la tache qui les genere) plutot que de
    s'accumuler indefiniment.
    """

    __tablename__ = "suggestions_sujet_jour"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    sujet = Column(Text, default="")
    titre_article = Column(Text, default="")
    source = Column(String, default="")
    url = Column(Text, default="")
    extrait = Column(Text, default="")
    genere_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="suggestions_sujet_jour")


class EtatConversationWhatsApp(Base):
    """
    Suivi d'une conversation WhatsApp en cours (voir whatsapp_business.py et
    le webhook /whatsapp/webhook) : questions envoyees, question choisie par
    numero (reponse "1" a "5"), photo eventuellement recue avant le vocal -
    necessaire car le webhook n'a pas de session navigateur pour garder cet
    etat entre deux messages recus. Supprime des qu'un BrouillonWhatsApp est
    genere avec succes.
    """

    __tablename__ = "etat_conversation_whatsapp"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    numero = Column(String, nullable=False, unique=True)
    questions_json = Column(Text, default="[]")
    question_choisie = Column(Text, nullable=True)
    image_url = Column(String, nullable=True)
    maj_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="etats_conversation_whatsapp")


class MessageWhatsAppTraite(Base):
    """
    Identifiants des messages WhatsApp entrants deja traites (voir _traiter_message_whatsapp) : Meta relivre le
    meme webhook si notre reponse HTTP n'arrive pas assez vite (transcription + generation IA peuvent depasser son
    delai d'attente), et sans ce garde-fou, le second passage retombe sur un etat de conversation deja consomme et
    reste bloque en boucle ("Repondez d'abord avec le numero..."). Purge automatiquement les entrees de plus de
    quelques jours (voir planificateur.py), une simple table de deduplication n'a pas besoin de grandir indefiniment.
    """

    __tablename__ = "messages_whatsapp_traites"

    id = Column(String, primary_key=True)  # identifiant du message fourni par Meta ("wamid...")
    recu_le = Column(DateTime, default=datetime.utcnow)


class QuestionWhatsAppPosee(Base):
    """
    Historique des questions deja envoyees par WhatsApp a un client (voir
    planificateur.envoyer_questions_whatsapp_si_prevu) : sert a exclure les
    questions trop proches lors de la generation suivante, puisque chaque
    envoi doit proposer des questions renouvelees.
    """

    __tablename__ = "questions_whatsapp_posees"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    question = Column(Text, default="")
    posee_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="questions_whatsapp_posees")


class ReponseInterviewClient(Base):
    """
    Reponse vocale (transcrite) donnee par un client a une question
    d'interview WhatsApp, conservee durablement sur la fiche (contrairement a
    BrouillonWhatsApp qui est supprime une fois charge dans le composeur) :
    sert de memoire du positionnement du client pour affiner les questions
    suivantes (voir planificateur.envoyer_questions_whatsapp_si_prevu).
    """

    __tablename__ = "reponses_interview_client"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    question = Column(Text, default="")
    reponse_transcrite = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="reponses_interview")


class BrouillonWhatsApp(Base):
    """
    Post pret, genere a partir d'une reponse vocale recue par WhatsApp (voir
    claude_generation.generer_post_depuis_reponse). La generation se fait au
    moment de la reception du vocal (dans le webhook, sans session
    navigateur) : le resultat attend ici que Jonathan ouvre la plateforme
    pour le charger dans le composeur multi-reseaux (voir /publication-multi
    et le bandeau "brouillon WhatsApp pret").
    """

    __tablename__ = "brouillons_whatsapp"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    texte = Column(Text, default="")
    prompt_image = Column(Text, default="")
    image_url = Column(String, nullable=True)
    # Question posee et transcription COMPLETE du vocal du client : les faits reels (cas, prix, delais, materiel) qui servent ensuite a
    # rediger l'article WordPress, la ou le post court ci-dessus les a deja resumes.
    transcription = Column(Text, default="")
    question = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="brouillons_whatsapp")


class PhotoWhatsAppRecue(Base):
    """
    Chaque photo recue par WhatsApp pour un client (chantier, avant/apres...), conservee independamment du
    brouillon genere par le vocal (qui n'en garde qu'une seule, voir BrouillonWhatsApp.image_url) - sans cette
    table, un client qui envoie plusieurs photos a la suite les perdait toutes sauf la derniere (chaque nouvelle
    photo ecrasait EtatConversationWhatsApp.image_url). Proposees dans le composeur (carrousel, titre sur photo)
    comme source de photos, au meme titre que celles de la fiche Google.
    """

    __tablename__ = "photos_whatsapp_recues"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    image_url = Column(String, nullable=False)
    cree_le = Column(DateTime, default=datetime.utcnow)


class PhotoAmbianceClient(Base):
    """
    Bibliotheque de photos d'ambiance d'une fiche (agences, interieurs, vitrines, produits...), jusqu'a 60 : pour chaque image generee, l'IA en recoit
    un echantillon et s'en inspire (couleurs, matieres, style) pour en creer une nouvelle, sans jamais recopier un logo, une enseigne, un texte ni
    un visage (voir gemini_images.INSTRUCTION_AGENCES et main._references_ambiance).
    """

    __tablename__ = "photos_ambiance_client"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    image_url = Column(String, nullable=False)
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="photos_ambiance")


class PhotoReferenceClient(Base):
    """
    Photo de reference du client (visage, sous differents angles), fournie
    volontairement par le client pour apparaitre comme sujet des images
    generees par l'IA - voir gemini_images.generer_image (parametre
    images_reference) et la case "M'inclure dans l'image" du composeur
    multi-reseaux. Limitee a quelques photos par client (voir la route
    d'upload), tres en dessous des 14 images de reference max de Gemini.
    """

    __tablename__ = "photos_reference_client"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    image_url = Column(String, nullable=False)
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="photos_reference")


class ScriptVideo(Base):
    """
    Script video YouTube genere depuis la page Scripts video (voir main.py) : garde l'historique pour pouvoir y
    revenir et pour que l'IA evite de reproposer un sujet deja traite (voir claude_generation.generer_script_video_youtube
    et _sujets_deja_traites_client). kit_json : kit de publication prepare ensuite (titres, description, posts...), s'il existe.
    """

    __tablename__ = "scripts_video"

    id = Column(Integer, primary_key=True)
    sujet = Column(String, nullable=False, default="")
    script = Column(Text, nullable=False, default="")
    kit_json = Column(Text, default="")
    cree_le = Column(DateTime, default=datetime.utcnow)


class ScoreGEO(Base):
    """
    Instantane mensuel de la visibilite d'un client dans les reponses des assistants IA (voir geo_score.py) :
    une ligne par client et par mois ("AAAA-MM"), remplacee si on reverifie dans le mois.
    """

    __tablename__ = "scores_geo"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    mois = Column(String, nullable=False)
    score = Column(Integer, nullable=True)           # 0 a 100
    nb_questions = Column(Integer, default=0)
    nb_reponses = Column(Integer, default=0)
    nb_cites = Column(Integer, default=0)
    position_moyenne = Column(Float, nullable=True)
    part_de_voix = Column(Integer, nullable=True)    # % des mentions (client + concurrents) qui concernent le client
    details = Column(Text, default="")               # JSON : concurrents_top, sources_top, par_modele
    auto = Column(Boolean, default=False)            # lance par le suivi mensuel automatique
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="scores_geo")


class ControleTechniqueGEO(Base):
    """Resultat d'un controle technique GEO du site d'un client (voir geo_technique.py) ; le plus recent est affiche."""

    __tablename__ = "controles_techniques_geo"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    url = Column(String, default="")
    score = Column(Integer, nullable=True)       # 0 a 100
    resultats = Column(Text, default="")         # JSON : liste des controles {code, titre, statut, detail, correctif}
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="controles_techniques_geo")


class IdeeVocale(Base):
    """
    Idee dictee a l'oral (vocal WhatsApp envoye a la plateforme, ou enregistrement/fichier depuis la page « Idees vocales »),
    transcrite et gardee en attente : Jonathan choisit ensuite la fiche et la transforme en post multi-reseaux.
    """

    __tablename__ = "idees_vocales"

    id = Column(Integer, primary_key=True)
    texte = Column(Text, default="")                 # transcription (modifiable avant de creer le post)
    source = Column(String, default="web")           # "web" ou "whatsapp"
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True)   # fiche choisie (ou deduite) pour cette idee
    statut = Column(String, default="NOUVELLE")      # NOUVELLE, UTILISEE
    cree_le = Column(DateTime, default=datetime.utcnow)


class DemandeClient(Base):
    """
    Demande faite par un client depuis sa page publique (voir /p/{token}) : modification d'une publication programmee
    ("modification") ou envie d'en savoir plus sur un reseau ou une prestation ("interet"). Jonathan est notifie.
    """

    __tablename__ = "demandes_client"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    type = Column(String, default="modification")     # "modification" ou "interet"
    reseau = Column(String, default="")              # google, facebook, instagram, linkedin, wordpress, geo
    extrait = Column(String, default="")              # debut du post concerne (modification)
    date_post = Column(String, default="")            # « vendredi 9 octobre 2026 a 08:30 » (modification)
    message = Column(Text, default="")
    statut = Column(String, default="NOUVELLE")       # NOUVELLE, TRAITEE
    cree_le = Column(DateTime, default=datetime.utcnow)

    client = relationship("Client", back_populates="demandes_client")
    reponses = relationship("ReponseDemandeClient", back_populates="demande", cascade="all, delete-orphan")


class ReponseDemandeClient(Base):
    """Reponse de Jonathan a une demande, envoyee par e-mail au client depuis sa fiche : on garde la trace de ce qui est parti."""

    __tablename__ = "reponses_demandes_client"

    id = Column(Integer, primary_key=True)
    demande_id = Column(Integer, ForeignKey("demandes_client.id"), nullable=False)
    destinataire = Column(String, default="")
    texte = Column(Text, default="")
    envoye_le = Column(DateTime, default=datetime.utcnow)

    demande = relationship("DemandeClient", back_populates="reponses")


class ProfilVideoClient(Base):
    """
    Reglages des videos de motion design d'un client, enregistres une fois (voir /video-motion) : couleurs, nom affiche, ville, ton, format,
    logo ; et les sujets deja traites, pour que les series de videos des mois suivants ne les repetent pas.
    """

    __tablename__ = "profils_video_client"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, unique=True)
    couleur_principale = Column(String, default="")
    couleur_secondaire = Column(String, default="")
    nom_affiche = Column(String, default="")
    ville = Column(String, default="")
    ton = Column(String, default="")
    format_video = Column(String, default="")
    avec_logo = Column(Boolean, default=True)
    sujets_deja = Column(Text, default="[]")          # JSON : titres des idees deja utilisees (les plus recentes en dernier)
    maj_le = Column(DateTime, default=datetime.utcnow)


class Creation(Base):
    """
    Creation gardee dans l'archive d'un client (voir creations.py et la page /creations) : video, visuel ou carrousel dont les fichiers sont heberges
    sur OVH. client_id vide = creation faite sans client. meta_json : reglages et textes utiles pour la republier (legende, scenes, couleurs...).
    """

    __tablename__ = "creations"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True, index=True)
    genre = Column(String, default="visuel", index=True)       # video / visuel / carrousel
    titre = Column(String, default="")
    urls_json = Column(Text, default="[]")                      # adresses publiques des fichiers (une pour une video, plusieurs pour un carrousel)
    format = Column(String, default="")
    duree = Column(Float, default=0.0)
    meta_json = Column(Text, default="{}")
    epingle = Column(Boolean, default=False)                    # une creation epinglee n'est jamais supprimee par la purge automatique
    cree_le = Column(DateTime, default=datetime.utcnow, index=True)


class Enregistrement(Base):
    """
    Video enregistree depuis le navigateur et partagee par un lien public `/v/<token>` (voir enregistrements.py). etat : ENVOI (morceaux en cours de reception ou
    d'envoi vers OVH), TRAITEMENT (assemblage et conversion en MP4 en arriere-plan), PRET, ECHEC ou SUPPRIMEE (fichiers retires, la ligne reste pour que le lien affiche « plus disponible »). expire_le vide = conservee sans limite.
    """

    __tablename__ = "enregistrements"

    id = Column(Integer, primary_key=True)
    token = Column(String, unique=True, index=True)
    titre = Column(String, default="")
    mode = Column(String, default="camera")                      # camera / ecran_camera / ecran
    etat = Column(String, default="ENVOI", index=True)
    erreur = Column(String, default="")
    nom_fichier = Column(String, default="")
    url = Column(String, default="")
    nom_vignette = Column(String, default="")
    url_vignette = Column(String, default="")
    duree = Column(Float, default=0.0)                           # secondes
    taille = Column(Integer, default=0)                          # octets
    jours_conservation = Column(Integer, default=7)              # 0 = illimitee
    mot_de_passe_hash = Column(String, default="")               # facultatif : protege la page de visionnage
    progression = Column(Integer, default=0)                     # 0 a 100 pendant le traitement (decoupe, sequence de fin, conversion MP4)
    etape = Column(String, default="")                           # etape en cours, affichee a l'utilisateur
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True, index=True)
    logo_url = Column(String, default="")                        # logo affiche sur la page de visionnage (vide = aucun)
    cree_le = Column(DateTime, default=datetime.utcnow, index=True)
    expire_le = Column(DateTime, nullable=True, index=True)


class RecetteTitrePhoto(Base):
    """
    Recette d'un visuel « titre sur photo » : adresse de la photo d'origine et reglages du dessin, gardes pour pouvoir changer le titre, le sous-titre ou le logo
    apres coup (le JPEG final, lui, a le texte fondu dans ses pixels). Une ligne par image finale ; recette_json = {"commun", "photo_url", "titre", "numero", "total"}.
    """

    __tablename__ = "recettes_titre_photo"

    id = Column(Integer, primary_key=True)
    url_image = Column(String, unique=True, index=True)          # adresse de l'image finale hebergee
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True, index=True)
    recette_json = Column(Text, default="{}")
    cree_le = Column(DateTime, default=datetime.utcnow)


class ParametreArchive(Base):
    """Reglage de l'archive des creations (voir creations.py) : duree de conservation avant suppression automatique. Une seule ligne attendue."""

    __tablename__ = "parametre_archive"

    id = Column(Integer, primary_key=True)
    mois_conservation = Column(Integer, default=3)            # 0 = jamais supprimer
    derniere_purge = Column(DateTime, nullable=True)
    derniere_purge_nombre = Column(Integer, default=0)
    maj_le = Column(DateTime, default=datetime.utcnow)


class AnalyseSite(Base):
    """Derniere analyse des pages du site d'un client (voir opportunites_seo.py) ; la plus recente est affichee."""

    __tablename__ = "analyses_site"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    url = Column(String, default="")
    score = Column(Integer, nullable=True)       # 0 a 100
    resultats = Column(Text, default="")         # JSON complet de opportunites_seo.explorer()
    cree_le = Column(DateTime, default=datetime.utcnow)


class PersonnageBD(Base):
    """Personnage BD de l'utilisateur pour les videos motion design (voir personnage_bd.py) ; le plus recent est utilise. Ses images sont dans PersonnageBDImage."""

    __tablename__ = "personnages_bd"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True)      # fiche dont les photos de reference ont servi
    style = Column(String, default="plat")
    cree_le = Column(DateTime, default=datetime.utcnow)


class PersonnageBDImage(Base):
    """Une image (PNG transparent) du personnage BD : expression de base (ferme, ouverte, yeux) ou emotion (joie, joie_ouverte, surpris...)."""

    __tablename__ = "personnages_bd_images"

    id = Column(Integer, primary_key=True)
    personnage_id = Column(Integer, ForeignKey("personnages_bd.id"), nullable=False, index=True)
    nom = Column(String, nullable=False)
    png = Column(LargeBinary, nullable=False)


class SuiviAgence(Base):
    """Dernier etat connu d'une agence pour le suivi GoldUnion (voir suivi_goldunion.py) : donnees de la fiche Google et positions, en JSON."""

    __tablename__ = "suivi_agences"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), unique=True, nullable=False)
    donnees_json = Column(Text, default="")
    maj_le = Column(DateTime, nullable=True)
    positions_json = Column(Text, default="")
    positions_maj_le = Column(DateTime, nullable=True)

    client = relationship("Client", back_populates="suivi_agence")


class AuditFiche(Base):
    """Audit complet d'une fiche Google de prospect (voir audit_fiche.py) : donnees collectees et resultat (score, themes, priorites) en JSON, lien public secret."""

    __tablename__ = "audits_fiche"

    id = Column(Integer, primary_key=True)
    token = Column(String, unique=True, nullable=False, index=True)       # lien a partager avec le prospect
    nom = Column(String, default="")
    ville = Column(String, default="")
    statut = Column(String, default="EN_COURS")                          # EN_COURS, PRET, ERREUR
    message = Column(String, default="")
    progression = Column(Integer, default=0)
    score = Column(Integer, nullable=True)
    options_json = Column(Text, default="")
    donnees_json = Column(Text, default="")
    resultat_json = Column(Text, default="")
    lead_id = Column(Integer, nullable=True)
    partage_actif = Column(Boolean, default=True)
    cree_le = Column(DateTime, default=datetime.utcnow)
    maj_le = Column(DateTime, default=datetime.utcnow)


class SuiviBaisse(Base):
    """Analyse de la baisse de visibilite Google d'une agence (voir baisse_google.py) : statistiques par semaine, etat et modifications de la fiche, rangs sur les requetes cles, presence dans les reponses IA, annuaires. Tout en JSON."""

    __tablename__ = "suivi_baisse"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id"), unique=True, nullable=False)
    stats_json = Column(Text, default="")
    stats_maj_le = Column(DateTime, nullable=True)
    fiche_json = Column(Text, default="")
    fiche_maj_le = Column(DateTime, nullable=True)
    rang_json = Column(Text, default="")
    rang_maj_le = Column(DateTime, nullable=True)
    ia_json = Column(Text, default="")
    ia_maj_le = Column(DateTime, nullable=True)
    annuaires_json = Column(Text, default="")
    annuaires_maj_le = Column(DateTime, nullable=True)
    echantillon_ia = Column(Boolean, default=False)            # agence retenue pour le releve de presence dans les reponses IA


class ParametreSuiviGoldUnion(Base):
    """Reglages du suivi GoldUnion d'un pays : lien secret de la page des responsables, agences suivies, groupe Google attendu, mots-cles. Une ligne par pays."""

    __tablename__ = "parametre_suivi_goldunion"

    id = Column(Integer, primary_key=True)
    pays = Column(String, default="FR")                        # un suivi par pays (voir suivi_goldunion.PAYS_SUIVIS)
    token = Column(String, default="")                         # vide = page desactivee
    etiquette_ids = Column(String, default="")                 # vide = toutes les etiquettes dont le nom commence par « GoldUnion »
    groupe_attendu = Column(String, default="")                # morceau du nom du groupe Google attendu (vide = pas de controle)
    mots_cles = Column(String, default="")                     # separes par des virgules ; la ville de l'agence est ajoutee a chacun
    taille_grille = Column(Integer, default=3)                 # points de mesure des positions : 1 (a l'agence), 3x3 ou 5x5
    ecart_km = Column(Float, default=2.0)                      # ecart entre deux points de la grille
    ads_actions_retenues = Column(Text, default="")             # actions de conversion que l'on retient pour juger les agences (liste JSON de noms)
    compte_ads_id = Column(String, default="")                  # compte Google Ads lu (client, dans le compte gestionnaire de la plateforme)
    ads_json = Column(Text, default="")                         # derniere lecture : campagnes, chiffres des 30 derniers jours, zones ciblees
    ads_maj_le = Column(DateTime, nullable=True)
    mot_de_passe_hash = Column(String, default="")             # mot de passe partage de la page des responsables (vide = lien secret seul) ; jamais en clair
    mois_agence_recente = Column(Integer, default=6)           # une agence ouverte depuis moins de ce nombre de mois est « recente » (normal de ne pas etre encore bien positionnee)
    statut = Column(String, default="")                        # "", "en_cours", "ok" ou "erreur"
    message = Column(Text, default="")
    maj_demarree_le = Column(DateTime, nullable=True)
    derniere_maj = Column(DateTime, nullable=True)
    positions_maj_le = Column(DateTime, nullable=True)
