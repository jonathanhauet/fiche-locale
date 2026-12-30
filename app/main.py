"""
Point d'entree de la plateforme web (FastAPI).

Lancement en local : depuis le dossier plateforme_web/,
    uvicorn app.main:app --reload
puis ouvrir http://localhost:8000
"""

from . import memoire_serveur  # en premier : reglages a poser avant numpy et les fils d'execution

import asyncio
import logging
import collections
import base64
import calendar
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import secrets
import threading
import unicodedata
import random
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from html import escape as echapper_html
from time import monotonic
from types import SimpleNamespace
from urllib.parse import quote_plus, urlencode, urlparse
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from fastapi import BackgroundTasks, Body, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import requests
from PIL import Image, ImageOps
from sqlalchemy import func, inspect, text
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.middleware.sessions import SessionMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from . import (
    acces_masse,
    affiche_visuel,
    liens_publics,
    photos_posts,
    audit_backlinks,
    audit_prospect,
    audit_prospect_pdf,
    audit_site_technique,
    banniere_visuel,
    banque_images,
    bilan_pdf,
    brevo_email,
    carrousel_visuel,
    chat_site,
    propositions,
    outil_avis_public,
    outils_gratuits_public,
    citations,
    claude_generation,
    comparatif_avis_pdf,
    deux_facteurs,
    documents,
    export_acces_excel,
    export_avis,
    export_clients_excel,
    detourage,
    gemini_images,
    geocodage,
    google_admins,
    google_ads_keywords,
    google_autocomplete,
    google_business,
    google_location,
    qr_avis,
    google_oauth,
    google_performance,
    google_place_actions,
    google_publish,
    google_reviews,
    horaires_publication,
    geo_prospect,
    geo_score,
    geo_technique,
    ia_visibilite,
    instagram_engagement,
    instagram_oauth,
    instagram_publish,
    video_instagram,
    linkedin_oauth,
    linkedin_pages,
    linkedin_publish,
    meta_engagement,
    meta_oauth,
    meta_publish,
    models,
    miniature_youtube,
    couverture_video,
    montage_editeur,
    motion_video,
    cartes_montage,
    charte_montage,
    creations,
    enregistrements,
    modeles_visuels,
    montage_parole,
    style_reference,
    villes_francaises,
    regles_montage,
    montage_publication,
    sons,
    synthese_vocale,
    personnage_bd,
    opportunites_seo,
    tics_ia,
    styles_montage,
    montage_video,
    musique_ia,
    analyse_site,
    import_site,
    polices_client,
    notifications,
    ovh_upload,
    media_secours,
    qr_generateur,
    performance_articles,
    seo_article,
    rank_tracking,
    rapport_donnees,
    google_sheets,
    reporting_mensuel,
    suivi_goldunion,
    traduction_goldunion,
    illustrations,
    illustrations_catalogue,
    motion_extraits,
    baisse_google,
    pdf_outils,
    pdf_routes,
    compression_media,
    actus_salveo,
    atelier_fiches,
    faq_clients,
    mon_site,
    stories,
    publications_serie,
    tableau_bord,
    calendrier_publications,
    planning_client,
    mois_google,
    compression_routes,
    audit_fiche,
    audit_fiche_routes,
    carte_prospect,
    pipette_routes,
    suivi_ads,
    suivi_assorh,
    suivis_clients,
    maquettes,
    reporting_sheet,
    jsonld_agences,
    audit_photos,
    telechargement_photos,
    rapport_ads,
    rapport_pdf,
    recap_mensuel,
    search_console,
    stats_salveo,
    suivi_site,
    soldes_api,
    veille_actualite,
    veo_video,
    whatsapp_business,
    wordpress_publish,
    wordpress_style,
    pastilles_photo,
    titre_photo,
    youtube_oauth,
    youtube_publish,
)
from .database import Base, SessionLocal, engine, obtenir_session
from .planificateur import (
    _heure_prevue_atteinte,
    envoyer_questions_whatsapp_pour_client,
    envoyer_questions_whatsapp_si_prevu,
    envoyer_recaps_mensuels,
    envoyer_tuto_whatsapp_pour_client,
    generer_suggestions_quotidiennes,
    notifier_expirations_linkedin,
    publier_posts_instagram_programmes,
    publier_posts_linkedin_programmes,
    renouveler_jetons_linkedin,
    publier_articles_wordpress_programmes,
    publier_posts_meta_programmes,
    purger_messages_whatsapp_traites,
    rafraichir_tokens_instagram,
    suivi_geo_mensuel,
    verifier_avis_supprimes,
    verifier_et_publier_photos_programmees,
    verifier_et_publier_posts_programmes,
    verifier_protection_fiches,
    verifier_statut_validation_fiches,
)
from .security import hacher_mot_de_passe, verifier_mot_de_passe

DOSSIER_APP = os.path.dirname(os.path.abspath(__file__))
DOSSIER_PLATEFORME = os.path.dirname(DOSSIER_APP)
load_dotenv(os.path.join(DOSSIER_PLATEFORME, ".env"))

# Destinataire de la notification "nouvelle demande d'audit gratuit" (voir /audit-gratuit).
EMAIL_NOTIFICATION_LEADS = os.getenv("EMAIL_NOTIFICATION_LEADS", "")

Base.metadata.create_all(bind=engine)


def _migrer_vers_multi_comptes():
    """
    Migration legere pour les bases SQLite existantes (creees avant le support
    multi-comptes) : ajoute la colonne clients.compte_google_id si absente, et
    bascule l'ancienne table config_google (un seul compte) vers comptes_google.
    Base.metadata.create_all() cree les nouvelles tables mais n'altere jamais
    les tables existantes, d'ou ce complement fait a la main.
    """
    inspecteur = inspect(engine)
    if "clients" not in inspecteur.get_table_names():
        return  # base toute neuve : deja creee avec le bon schema, rien a faire

    colonnes_clients = [c["name"] for c in inspecteur.get_columns("clients")]
    if "parametre_suivi_goldunion" in inspecteur.get_table_names():
        colonnes_suivi = {c["name"] for c in inspecteur.get_columns("parametre_suivi_goldunion")}
        with engine.begin() as connexion:
            if "taille_grille" not in colonnes_suivi:
                connexion.execute(text("ALTER TABLE parametre_suivi_goldunion ADD COLUMN taille_grille INTEGER DEFAULT 3"))
            if "ecart_km" not in colonnes_suivi:
                connexion.execute(text("ALTER TABLE parametre_suivi_goldunion ADD COLUMN ecart_km REAL DEFAULT 2.0"))
            for colonne, type_sql in (("ads_actions_retenues", "TEXT DEFAULT ''"), ("compte_ads_id", "VARCHAR DEFAULT ''"), ("ads_json", "TEXT DEFAULT ''"), ("ads_maj_le", "TIMESTAMP")):
                if colonne not in colonnes_suivi:
                    connexion.execute(text(f"ALTER TABLE parametre_suivi_goldunion ADD COLUMN {colonne} {type_sql}"))
            if "mot_de_passe_hash" not in colonnes_suivi:
                connexion.execute(text("ALTER TABLE parametre_suivi_goldunion ADD COLUMN mot_de_passe_hash VARCHAR DEFAULT ''"))
            if "mois_agence_recente" not in colonnes_suivi:
                connexion.execute(text("ALTER TABLE parametre_suivi_goldunion ADD COLUMN mois_agence_recente INTEGER DEFAULT 6"))
            if "pays" not in colonnes_suivi:                     # un suivi par pays (voir suivi_goldunion.PAYS_SUIVIS) : la ligne existante est la France
                connexion.execute(text("ALTER TABLE parametre_suivi_goldunion ADD COLUMN pays VARCHAR DEFAULT 'FR'"))
                connexion.execute(text("UPDATE parametre_suivi_goldunion SET pays = 'FR' WHERE pays IS NULL OR pays = ''"))

    if "enregistrements" in inspecteur.get_table_names():
        colonnes_enregistrements = {c["name"] for c in inspecteur.get_columns("enregistrements")}
        with engine.begin() as connexion:
            if "progression" not in colonnes_enregistrements:
                connexion.execute(text("ALTER TABLE enregistrements ADD COLUMN progression INTEGER DEFAULT 0"))
            if "etape" not in colonnes_enregistrements:
                connexion.execute(text("ALTER TABLE enregistrements ADD COLUMN etape VARCHAR DEFAULT ''"))

    with engine.begin() as connexion:
        if "compte_google_id" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN compte_google_id INTEGER"))
        if "consignes_avis" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN consignes_avis TEXT DEFAULT ''"))
        if "latitude" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN latitude REAL"))
        if "longitude" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN longitude REAL"))
        if "email" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN email TEXT DEFAULT ''"))
        if "prenom" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN prenom TEXT DEFAULT ''"))
        if "lien_avis_google" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN lien_avis_google TEXT DEFAULT ''"))
        if "recap_actif" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN recap_actif BOOLEAN DEFAULT TRUE"))
        if "localisation_active" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN localisation_active BOOLEAN DEFAULT FALSE"))
        if "localisation_ville" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN localisation_ville TEXT DEFAULT ''"))
        if "localisation_latitude" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN localisation_latitude REAL"))
        if "localisation_longitude" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN localisation_longitude REAL"))
        if "localisation_rayon_km" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN localisation_rayon_km INTEGER DEFAULT 15"))
        if "protection_fiche_active" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN protection_fiche_active BOOLEAN DEFAULT FALSE"))
        if "protection_titre_ref" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN protection_titre_ref TEXT DEFAULT ''"))
        if "protection_telephone_ref" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN protection_telephone_ref TEXT DEFAULT ''"))
        if "protection_categorie_id_ref" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN protection_categorie_id_ref TEXT DEFAULT ''"))
        if "protection_categorie_nom_ref" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN protection_categorie_nom_ref TEXT DEFAULT ''"))
        if "protection_statut_ref" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN protection_statut_ref TEXT DEFAULT ''"))
        if "protection_reference_maj_le" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN protection_reference_maj_le TIMESTAMP"))
        if "dernier_statut_validation" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN dernier_statut_validation TEXT"))
        if "compte_meta_id" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN compte_meta_id INTEGER"))
        if "page_id_meta" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN page_id_meta TEXT DEFAULT ''"))
        if "page_nom_meta" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN page_nom_meta TEXT DEFAULT ''"))
        if "token_page_meta" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN token_page_meta TEXT DEFAULT ''"))
        if "instagram_id_meta" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN instagram_id_meta TEXT DEFAULT ''"))
        if "instagram_nom_meta" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN instagram_nom_meta TEXT DEFAULT ''"))
        if "compte_instagram_id" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN compte_instagram_id INTEGER"))
        if "token_instagram" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN token_instagram TEXT DEFAULT ''"))
        if "compte_linkedin_id" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN compte_linkedin_id INTEGER"))
        if "compte_linkedin_page_id" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN compte_linkedin_page_id INTEGER"))
            linkedin_pages.ranger_les_pages(connexion)
        if "numero_whatsapp" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN numero_whatsapp TEXT DEFAULT ''"))
        if "whatsapp_jours" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN whatsapp_jours TEXT DEFAULT ''"))
        if "whatsapp_tuto_envoye_le" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN whatsapp_tuto_envoye_le TIMESTAMP"))
        if "whatsapp_tuto_message_id" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN whatsapp_tuto_message_id VARCHAR DEFAULT ''"))
        if "whatsapp_tuto_statut" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN whatsapp_tuto_statut VARCHAR DEFAULT ''"))
        if "whatsapp_opt_in_confirme" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN whatsapp_opt_in_confirme BOOLEAN DEFAULT FALSE"))
        if "hashtags_fixes" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN hashtags_fixes TEXT DEFAULT ''"))
        if "profil_voix" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN profil_voix TEXT DEFAULT ''"))
        if "search_console_site" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN search_console_site TEXT DEFAULT ''"))
        if "modele_titre" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN modele_titre TEXT DEFAULT ''"))
        if "veille_type" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN veille_type TEXT DEFAULT ''"))
        if "themes_actualite" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN themes_actualite TEXT DEFAULT ''"))
        if "compte_youtube_id" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN compte_youtube_id INTEGER"))
        if "suggestions_sujet_jour" in inspecteur.get_table_names():
            # Anciens sujets tendance des autres clients : ils venaient de la veille SEO, hors sujet pour leur metier.
            connexion.execute(text(
                "DELETE FROM suggestions_sujet_jour WHERE client_id IN (SELECT id FROM clients WHERE "
                "(veille_type IS NULL OR veille_type = '') AND nom <> 'Jonathan Hauet Marketing')"
            )) if "veille_type" in colonnes_clients else None
        if "style_decor" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN style_decor TEXT DEFAULT ''"))
        if "couleur_marque" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN couleur_marque TEXT DEFAULT ''"))
        if "couleurs_secondaires" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN couleurs_secondaires TEXT DEFAULT ''"))
        if "nom_affiche_carrousel" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN nom_affiche_carrousel TEXT DEFAULT ''"))
        if "logo_url" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN logo_url TEXT DEFAULT ''"))
        if "logo_position" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN logo_position TEXT DEFAULT ''"))
        if "logo_style" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN logo_style TEXT DEFAULT ''"))
        if "logo_couleur_fond" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN logo_couleur_fond TEXT DEFAULT ''"))
        for colonne_wordpress in (
            "wordpress_url", "wordpress_utilisateur", "wordpress_mot_de_passe", "wordpress_couleur", "wordpress_lien_cta", "wordpress_texte_cta",
        ):
            if colonne_wordpress not in colonnes_clients:
                connexion.execute(text(f"ALTER TABLE clients ADD COLUMN {colonne_wordpress} TEXT DEFAULT ''"))
        if inspecteur.has_table("posts_wordpress"):
            colonnes_posts_wordpress = {c["name"] for c in inspecteur.get_columns("posts_wordpress")}
            if "verifie" not in colonnes_posts_wordpress:
                connexion.execute(text("ALTER TABLE posts_wordpress ADD COLUMN verifie BOOLEAN DEFAULT FALSE"))
        if inspecteur.has_table("brouillons_whatsapp"):
            colonnes_brouillons = {c["name"] for c in inspecteur.get_columns("brouillons_whatsapp")}
            for nom_colonne in ("transcription", "question"):
                if nom_colonne not in colonnes_brouillons:
                    connexion.execute(text(f"ALTER TABLE brouillons_whatsapp ADD COLUMN {nom_colonne} TEXT DEFAULT ''"))
        if inspecteur.has_table("parametre_google_sheets") and "etiquette_ids" not in {c["name"] for c in inspecteur.get_columns("parametre_google_sheets")}:
            connexion.execute(text("ALTER TABLE parametre_google_sheets ADD COLUMN etiquette_ids VARCHAR DEFAULT ''"))
        _colonnes_clients_logo = {c["name"] for c in inspecteur.get_columns("clients")}
        if "exemple_questions" not in _colonnes_clients_logo:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN exemple_questions TEXT DEFAULT ''"))
        if "exemple_questions_maj_le" not in _colonnes_clients_logo:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN exemple_questions_maj_le TIMESTAMP"))
        if "option_ia_active" not in _colonnes_clients_logo:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN option_ia_active BOOLEAN DEFAULT FALSE"))
        if "logo_google_url" not in _colonnes_clients_logo:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN logo_google_url VARCHAR DEFAULT ''"))
        if "logo_google_maj_le" not in _colonnes_clients_logo:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN logo_google_maj_le TIMESTAMP"))
        if "token_page_client" not in {c["name"] for c in inspecteur.get_columns("clients")}:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN token_page_client VARCHAR DEFAULT ''"))
        if "site_web" not in {c["name"] for c in inspecteur.get_columns("clients")}:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN site_web VARCHAR DEFAULT ''"))
        if inspecteur.has_table("resultats_visibilite_ia"):
            colonnes_resultats_ia = {c["name"] for c in inspecteur.get_columns("resultats_visibilite_ia")}
            if "sources" not in colonnes_resultats_ia:
                connexion.execute(text("ALTER TABLE resultats_visibilite_ia ADD COLUMN sources TEXT DEFAULT ''"))
        colonnes_posts_meta = {c["name"] for c in inspecteur.get_columns("posts_meta_programmes")}
        if "video_url" not in colonnes_posts_meta:
            connexion.execute(text("ALTER TABLE posts_meta_programmes ADD COLUMN video_url TEXT"))
        colonnes_posts_instagram = {c["name"] for c in inspecteur.get_columns("posts_instagram_programmes")}
        if "video_url" not in colonnes_posts_instagram:
            connexion.execute(text("ALTER TABLE posts_instagram_programmes ADD COLUMN video_url TEXT"))
        for table_video, colonnes_table in (("posts_meta_programmes", colonnes_posts_meta), ("posts_instagram_programmes", colonnes_posts_instagram)):
            if "couverture_url" not in colonnes_table:
                connexion.execute(text(f"ALTER TABLE {table_video} ADD COLUMN couverture_url TEXT"))
        colonnes_posts_linkedin = {c["name"] for c in inspecteur.get_columns("posts_linkedin_programmes")}
        if "video_donnees" not in colonnes_posts_linkedin:
            type_binaire = "BYTEA" if engine.dialect.name == "postgresql" else "BLOB"
            connexion.execute(text(f"ALTER TABLE posts_linkedin_programmes ADD COLUMN video_donnees {type_binaire}"))
        if "document_donnees" not in colonnes_posts_linkedin:
            type_binaire_doc = "BYTEA" if engine.dialect.name == "postgresql" else "BLOB"
            connexion.execute(text(f"ALTER TABLE posts_linkedin_programmes ADD COLUMN document_donnees {type_binaire_doc}"))
        if "document_titre" not in colonnes_posts_linkedin:
            connexion.execute(text("ALTER TABLE posts_linkedin_programmes ADD COLUMN document_titre TEXT DEFAULT ''"))
        if "favori_publication_multi" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN favori_publication_multi BOOLEAN DEFAULT FALSE"))
        if "alerte_posts_desactivee" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN alerte_posts_desactivee BOOLEAN DEFAULT FALSE"))
        if "personne_ecriture" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN personne_ecriture VARCHAR DEFAULT ''"))
        if "genre_ecriture" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN genre_ecriture VARCHAR DEFAULT ''"))
        if "voix_reseaux" not in colonnes_clients:
            connexion.execute(text("ALTER TABLE clients ADD COLUMN voix_reseaux TEXT DEFAULT ''"))
        for colonne_charte in ("police_titres", "police_texte", "cms_site"):
            if colonne_charte not in colonnes_clients:
                connexion.execute(text(f"ALTER TABLE clients ADD COLUMN {colonne_charte} VARCHAR DEFAULT ''"))
        if inspecteur.has_table("comptes_linkedin"):
            colonnes_linkedin = {c["name"] for c in inspecteur.get_columns("comptes_linkedin")}
            if "refresh_token" not in colonnes_linkedin:
                connexion.execute(text("ALTER TABLE comptes_linkedin ADD COLUMN refresh_token TEXT DEFAULT ''"))
            if "refresh_expire_le" not in colonnes_linkedin:
                connexion.execute(text("ALTER TABLE comptes_linkedin ADD COLUMN refresh_expire_le TIMESTAMP"))
        if inspecteur.has_table("creations") and "epingle" not in {c["name"] for c in inspecteur.get_columns("creations")}:
            connexion.execute(text("ALTER TABLE creations ADD COLUMN epingle BOOLEAN DEFAULT FALSE"))
        if inspecteur.has_table("envois_recap") and "html_recap" not in {c["name"] for c in inspecteur.get_columns("envois_recap")}:
            connexion.execute(text("ALTER TABLE envois_recap ADD COLUMN html_recap TEXT DEFAULT ''"))
        if inspecteur.has_table("pistes_musicales"):
            colonnes_pistes = {c["name"] for c in inspecteur.get_columns("pistes_musicales")}
            for nom_colonne, definition in (("source", "VARCHAR DEFAULT ''"), ("description", "TEXT DEFAULT ''"), ("bpm", "DOUBLE PRECISION"), ("ambiance", "VARCHAR DEFAULT ''")):
                if nom_colonne not in colonnes_pistes:
                    connexion.execute(text(f"ALTER TABLE pistes_musicales ADD COLUMN {nom_colonne} {definition}"))

        if "leads_audit" in inspecteur.get_table_names():
            colonnes_leads = [c["name"] for c in inspecteur.get_columns("leads_audit")]
            if "pdf_audit_base64" not in colonnes_leads:
                connexion.execute(text("ALTER TABLE leads_audit ADD COLUMN pdf_audit_base64 TEXT"))
            if "audite_le" not in colonnes_leads:
                connexion.execute(text("ALTER TABLE leads_audit ADD COLUMN audite_le TIMESTAMP"))
            if "envoye_le" not in colonnes_leads:
                connexion.execute(text("ALTER TABLE leads_audit ADD COLUMN envoye_le TIMESTAMP"))

        if "photos_fiche" in inspecteur.get_table_names():
            colonnes_photos = [c["name"] for c in inspecteur.get_columns("photos_fiche")]
            if "legende" not in colonnes_photos:
                connexion.execute(text("ALTER TABLE photos_fiche ADD COLUMN legende TEXT DEFAULT ''"))
            if "latitude" not in colonnes_photos:
                connexion.execute(text("ALTER TABLE photos_fiche ADD COLUMN latitude REAL"))
            if "longitude" not in colonnes_photos:
                connexion.execute(text("ALTER TABLE photos_fiche ADD COLUMN longitude REAL"))
            if "heure_prevue" not in colonnes_photos:
                connexion.execute(text("ALTER TABLE photos_fiche ADD COLUMN heure_prevue TEXT"))

        if "posts" in inspecteur.get_table_names():
            colonnes_posts = [c["name"] for c in inspecteur.get_columns("posts")]
            if "lot_id" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN lot_id TEXT"))
            if "erreur_publication" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN erreur_publication TEXT DEFAULT ''"))
            if "heure_prevue" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN heure_prevue TEXT"))
            if "type_appel_action" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN type_appel_action TEXT DEFAULT ''"))
            if "url_appel_action" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN url_appel_action TEXT DEFAULT ''"))
            if "type_post" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN type_post TEXT DEFAULT 'STANDARD'"))
            if "evenement_titre" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN evenement_titre TEXT DEFAULT ''"))
            if "evenement_date_debut" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN evenement_date_debut DATE"))
            if "evenement_heure_debut" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN evenement_heure_debut TEXT"))
            if "evenement_date_fin" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN evenement_date_fin DATE"))
            if "evenement_heure_fin" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN evenement_heure_fin TEXT"))
            if "offre_code" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN offre_code TEXT DEFAULT ''"))
            if "offre_url" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN offre_url TEXT DEFAULT ''"))
            if "offre_conditions" not in colonnes_posts:
                connexion.execute(text("ALTER TABLE posts ADD COLUMN offre_conditions TEXT DEFAULT ''"))

        if "points_grille" in inspecteur.get_table_names():
            colonnes_points_grille = [c["name"] for c in inspecteur.get_columns("points_grille")]
            if "resultats_json" not in colonnes_points_grille:
                connexion.execute(text("ALTER TABLE points_grille ADD COLUMN resultats_json TEXT DEFAULT ''"))

        if "utilisateurs" in inspecteur.get_table_names():
            colonnes_utilisateurs = [c["name"] for c in inspecteur.get_columns("utilisateurs")]
            if "totp_secret" not in colonnes_utilisateurs:
                connexion.execute(text("ALTER TABLE utilisateurs ADD COLUMN totp_secret TEXT"))

        if "etiquettes" in inspecteur.get_table_names():
            colonnes_etiquettes = [c["name"] for c in inspecteur.get_columns("etiquettes")]
            if "isolee" not in colonnes_etiquettes:
                connexion.execute(text("ALTER TABLE etiquettes ADD COLUMN isolee BOOLEAN DEFAULT FALSE"))

        if "config_google" in inspecteur.get_table_names():
            ancien = connexion.execute(text("SELECT refresh_token FROM config_google LIMIT 1")).fetchone()
            if ancien and ancien[0]:
                compte_existant = connexion.execute(
                    text("SELECT id FROM comptes_google WHERE refresh_token = :rt"), {"rt": ancien[0]}
                ).fetchone()
                if compte_existant:
                    id_compte_migre = compte_existant[0]
                else:
                    resultat = connexion.execute(
                        text(
                            "INSERT INTO comptes_google (libelle, refresh_token, cree_le) "
                            "VALUES (:l, :rt, :d)"
                        ),
                        {"l": google_oauth.LIBELLE_COMPTE_MIGRE, "rt": ancien[0], "d": datetime.utcnow()},
                    )
                    id_compte_migre = resultat.lastrowid

                connexion.execute(
                    text("UPDATE clients SET compte_google_id = :id WHERE compte_google_id IS NULL"),
                    {"id": id_compte_migre},
                )
            connexion.execute(text("DROP TABLE config_google"))


def _reparer_liens_instagram(connexion) -> int:
    """Clients lies a un compte Instagram (compte_instagram_id) dont l'identifiant a ete efface par la liaison d'une Page Facebook : on le retablit d'apres le compte."""
    if "comptes_instagram" not in inspect(connexion).get_table_names():
        return 0
    resultat = connexion.execute(text(
        "UPDATE clients SET instagram_id_meta = (SELECT identifiant_instagram FROM comptes_instagram WHERE comptes_instagram.id = clients.compte_instagram_id), "
        "instagram_nom_meta = (SELECT libelle FROM comptes_instagram WHERE comptes_instagram.id = clients.compte_instagram_id) "
        "WHERE compte_instagram_id IS NOT NULL AND (instagram_id_meta IS NULL OR instagram_id_meta = '') "
        "AND EXISTS (SELECT 1 FROM comptes_instagram WHERE comptes_instagram.id = clients.compte_instagram_id)"
    ))
    return resultat.rowcount or 0


_migrer_vers_multi_comptes()
with engine.begin() as _connexion_reparation:
    _reparer_liens_instagram(_connexion_reparation)
with engine.begin() as _connexion_nettoyage:
    suivi_goldunion.nettoyer_ancienne_mesure(_connexion_nettoyage)
    suivi_goldunion.liberer_mise_a_jour_interrompue(_connexion_nettoyage)

app = FastAPI(title="Fiche Locale - Plateforme")

# Derriere un proxy inverse (Railway, Heroku...), la requete arrive en HTTP
# en interne meme si le visiteur est en HTTPS : sans ce middleware,
# request.url_for() (utilise pour construire l'URL de callback OAuth Google)
# genererait une URL en http:// qui ne correspondrait a aucune URI de
# redirection autorisee cote Google (redirect_uri_mismatch). On se base sur
# l'en-tete X-Forwarded-Proto envoye par le proxy pour connaitre le vrai
# protocole. Configure ici (plutot qu'en option de ligne de commande uvicorn)
# pour ne pas dependre de la facon dont la plateforme d'hebergement decoupe
# la commande du Procfile.
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="*")

CLE_SESSION = os.getenv("SECRET_KEY")
if not CLE_SESSION:
    raise RuntimeError(
        "SECRET_KEY manquant dans plateforme_web/.env. "
        "Ajoutez une longue chaine aleatoire (voir .env.example)."
    )
app.add_middleware(SessionMiddleware, secret_key=CLE_SESSION)
app.add_middleware(liens_publics.AdressePartage)   # adresse des liens partages (URL_PARTAGE), voir liens_publics.py

app.mount("/static", StaticFiles(directory=os.path.join(DOSSIER_APP, "static")), name="static")


@app.api_route("/media-secours/{nom}", methods=["GET", "HEAD"])
def media_de_secours(nom: str):
    """Copie d'un media que Instagram n'a pas pu telecharger chez OVH (voir media_secours.py) : publique, nom secret, effacee au bout de 24 h."""
    chemin = media_secours.chemin(nom)
    if not chemin:
        return PlainTextResponse("Introuvable.", status_code=404)
    return FileResponse(chemin, media_type=media_secours.type_mime(nom), headers={"Cache-Control": "public, max-age=3600", "X-Robots-Tag": "noindex"})
app.include_router(suivi_assorh.routeur)          # journal de bord AssoRH pour Franck (page /assorh/<jeton>, API /api/assorh/...)
app.include_router(stats_salveo.routeur)          # statistiques Search Console de Salvéo (/salveo/<jeton>, /stats-salveo)
app.include_router(suivi_site.routeur)            # suivi du site d'un client, générique (Jaëvi : /suivi/jaevi/<jeton>, /suivi-site/jaevi)
app.include_router(rapport_ads.routeur)           # rapport Google Ads d'un client, mis à jour tout seul (French Habitat : /rapport-ads/french-habitat/<jeton>)
app.include_router(maquettes.routeur)             # maquettes de sites clients, aperçu public non indexé (/maquettes/<nom>/)
app.include_router(suivis_clients.routeur)        # page de suivi de mission partagée avec un client (/suivi-client/<slug>/)
app.include_router(outil_avis_public.routeur)     # QR code d'avis Google pour l'outil gratuit de jonathanhauet.com (/api/avis-google/...)
app.include_router(outils_gratuits_public.routeur)  # 3 outils gratuits de jonathanhauet.com : site lisible, recherches Google, réponse de l'IA (/api/outils/...)
templates = Jinja2Templates(directory=os.path.join(DOSSIER_APP, "templates"))

# Casse le cache navigateur du CSS/JS statique a chaque modification du
# fichier (evite de servir une version perimee apres une mise a jour de la
# plateforme - calendrier_champ.js notamment, sans quoi un onglet deja
# ouvert peut continuer a executer une ancienne version indefiniment, meme
# apres un rechargement simple de la page).
templates.env.globals["version_css"] = int(
    os.path.getmtime(os.path.join(DOSSIER_APP, "static", "style.css"))
)
templates.env.globals["version_pipette_js"] = int(os.path.getmtime(os.path.join(DOSSIER_APP, "static", "pipette.js")))
templates.env.globals["personnes_ecriture"] = claude_generation.PERSONNES_ECRITURE
templates.env.globals["genres_ecriture"] = claude_generation.GENRES_ECRITURE
templates.env.globals["voix_par_reseau"] = claude_generation.VOIX_PAR_RESEAU
templates.env.globals["lire_voix_reseaux"] = claude_generation.lire_voix_reseaux
templates.env.globals["version_calendrier_js"] = int(
    os.path.getmtime(os.path.join(DOSSIER_APP, "static", "calendrier_champ.js"))
)
templates.env.globals["version_calendrier_multi_js"] = int(
    os.path.getmtime(os.path.join(DOSSIER_APP, "static", "calendrier_multi.js"))
)
# Fonctions appelables directement depuis les templates (barre laterale,
# affichee sur toutes les pages) : voir soldes_api.py pour le detail du cache.
templates.env.globals["solde_dataforseo"] = soldes_api.solde_dataforseo
templates.env.globals["options_visuel"] = claude_generation.OPTIONS_VISUEL
templates.env.globals["libelles_groupes_visuel"] = claude_generation.LIBELLES_GROUPES_VISUEL
templates.env.globals["styles_carrousel_ia"] = claude_generation.STYLES_CARROUSEL_IA
templates.env.filters["explication_echec"] = lambda erreur: explication_echec_publication(erreur)
templates.env.globals["liens_plateformes_paiement"] = soldes_api.LIENS_PLATEFORMES_PAIEMENT


def _clients_json_recherche_globale() -> str:
    """
    Liste {id, nom} de tous les clients, pour la recherche rapide de la barre
    laterale (voir base.html) - utilise une session dediee (pas celle de la
    requete en cours) car appelee comme fonction globale Jinja, sans acces a
    la dependance Depends(obtenir_session) de la route affichee.
    """
    db = SessionLocal()
    try:
        clients = db.query(models.Client).order_by(models.Client.nom).all()
        return json.dumps([{"id": c.id, "nom": c.nom} for c in clients]).replace("</", "<\\/")
    finally:
        db.close()


templates.env.globals["clients_json_recherche_globale"] = _clients_json_recherche_globale


def _nb_changements_suspects() -> int:
    """
    Nombre d'alertes pas encore traitees (changements suspects sur les
    fiches protegees + changements de statut de validation Google), toutes
    fiches confondues - affiche en pastille sur le lien "Alertes" de la
    barre laterale (voir base.html). Session dediee, comme
    _clients_json_recherche_globale ci-dessus (fonction globale Jinja, pas de
    Depends(obtenir_session) disponible ici).
    """
    db = SessionLocal()
    try:
        return (
            db.query(models.AlerteProtectionFiche).filter(models.AlerteProtectionFiche.traite_le.is_(None)).count()
            + db.query(models.AlerteStatutFiche).filter(models.AlerteStatutFiche.traite_le.is_(None)).count()
        )
    finally:
        db.close()


templates.env.globals["nb_changements_suspects"] = _nb_changements_suspects

# Tache de fond : publie automatiquement les posts programmes dont la date
# est arrivee. Remplace la tache planifiee Windows des scripts en ligne de
# commande - tourne tant que ce processus est actif.
INTERVALLE_PLANIFICATEUR_MINUTES = int(os.getenv("PLANIFICATEUR_INTERVALLE_MINUTES", "15"))
planificateur = BackgroundScheduler()
planificateur.add_job(
    verifier_et_publier_posts_programmes,
    "interval",
    minutes=INTERVALLE_PLANIFICATEUR_MINUTES,
    id="publication_programmee",
)
planificateur.add_job(
    verifier_et_publier_photos_programmees,
    "interval",
    minutes=INTERVALLE_PLANIFICATEUR_MINUTES,
    id="publication_photos_programmee",
)
# Limite aux 5 premiers jours du mois (pas tout le mois) : le job reste
# idempotent (EnvoiRecap) et tourne chaque jour dans cette fenetre, donc un
# echec un jour donne (token expire, etc.) est retente le lendemain sans
# intervention manuelle - mais un client devenant eligible APRES cette
# fenetre (email ajoute le 15, par exemple) n'a pas ete rattrape et recoit un
# recap du mois precedent avec deux semaines de retard, sujet+contenu ne
# mentionnant pas ce delai. Borner la fenetre evite ce cas : ce client
# recevra son premier recap au debut du mois suivant, comme les autres.
planificateur.add_job(
    envoyer_recaps_mensuels,
    "cron",
    day="1-5",
    hour=8,
    timezone="Europe/Brussels",
    id="recap_mensuel",
)
# Sujets tendance du jour (voir planificateur.generer_suggestions_quotidiennes) :
# avant le recap mensuel a 8h, pour que la publication multi-reseaux ait deja
# ses suggestions pretes des le debut de journee.
planificateur.add_job(
    generer_suggestions_quotidiennes,
    "cron",
    hour=7,
    timezone="Europe/Brussels",
    id="suggestions_sujet_jour",
)
# Questions du mode rapide vocal par WhatsApp (voir
# planificateur.envoyer_questions_whatsapp_si_prevu) : verifie chaque matin si
# le jour courant fait partie des jours choisis par le client (Client.whatsapp_jours).
planificateur.add_job(
    envoyer_questions_whatsapp_si_prevu,
    "cron",
    hour=9,
    timezone="Europe/Brussels",
    id="questions_whatsapp_hebdomadaire",
)
# Rappel ntfy avant l'expiration d'un profil LinkedIn (voir
# planificateur.notifier_expirations_linkedin) : une fois par jour.
planificateur.add_job(
    notifier_expirations_linkedin,
    "cron",
    hour=9,
    minute=15,
    timezone="Europe/Brussels",
    id="expirations_linkedin",
)
# Solde DataForSEO affiche dans la barre laterale : rafraichi peu apres le
# demarrage (next_run_time proche mais pas immediat, pour ne pas retarder le
# tout premier chargement de page) puis toutes les 6h - jamais a la volee au
# chargement d'une page (voir soldes_api.py).
planificateur.add_job(
    soldes_api.rafraichir_solde_dataforseo,
    "interval",
    hours=6,
    id="solde_dataforseo",
    next_run_time=datetime.now() + timedelta(seconds=5),
)
# Detection des avis supprimes (voir planificateur.verifier_avis_supprimes) :
# une fois par jour suffit (Google ne fournit de toute facon aucune notification
# temps reel), tot le matin pour ne pas concurrencer le recap mensuel a 8h.
planificateur.add_job(
    verifier_avis_supprimes,
    "cron",
    hour=5,
    timezone="Europe/Brussels",
    id="verification_avis_supprimes",
)
# Protection de fiche (voir planificateur.verifier_protection_fiches) : une
# fois par jour, meme creneau matinal que les autres verifications legeres.
planificateur.add_job(
    verifier_protection_fiches,
    "cron",
    hour=6,
    timezone="Europe/Brussels",
    id="verification_protection_fiches",
)
# Changement de statut de validation Google (voir
# planificateur.verifier_statut_validation_fiches) : deux fois par jour (3h
# et 15h) plutot qu'une seule, pour reduire le delai avant detection d'un
# changement sans pour autant appeler l'API a chaque heure.
planificateur.add_job(
    verifier_statut_validation_fiches,
    "cron",
    hour="3,15",
    timezone="Europe/Brussels",
    id="verification_statut_validation_fiches",
)
# Connexions LinkedIn qui se renouvellent seules (voir planificateur.renouveler_jetons_linkedin), avant le rappel de 9 h 15.
planificateur.add_job(
    renouveler_jetons_linkedin,
    "cron",
    hour=7,
    minute=10,
    timezone="Europe/Brussels",
    id="renouvellement_jetons_linkedin",
)
# Rafraichissement des tokens Instagram (voir planificateur.rafraichir_tokens_instagram)
# - contrairement au token systeme Meta, celui-ci expire (60 jours).
planificateur.add_job(
    rafraichir_tokens_instagram,
    "cron",
    hour=7,
    timezone="Europe/Brussels",
    id="rafraichissement_tokens_instagram",
)
# Purge des identifiants de messages WhatsApp deja traites (voir planificateur.purger_messages_whatsapp_traites).
planificateur.add_job(
    purger_messages_whatsapp_traites,
    "cron",
    hour=4,
    timezone="Europe/Brussels",
    id="purge_messages_whatsapp_traites",
)
# Publication programmee LinkedIn (voir planificateur.publier_posts_linkedin_programmes) :
# meme frequence que la publication programmee Google.
planificateur.add_job(
    publier_posts_linkedin_programmes,
    "interval",
    minutes=INTERVALLE_PLANIFICATEUR_MINUTES,
    id="publication_linkedin_programmee",
)
# Publication programmee Facebook/Instagram (voir publication-multi) : meme frequence.
planificateur.add_job(
    publier_posts_meta_programmes,
    "interval",
    minutes=INTERVALLE_PLANIFICATEUR_MINUTES,
    id="publication_meta_programmee",
)
planificateur.add_job(
    publier_posts_instagram_programmes,
    "interval",
    minutes=INTERVALLE_PLANIFICATEUR_MINUTES,
    id="publication_instagram_programmee",
)
# Filet de securite WordPress : publie lui-meme les articles programmes restes « planification manquee » (voir
# planificateur.publier_articles_wordpress_programmes).
planificateur.add_job(
    publier_articles_wordpress_programmes,
    "interval",
    minutes=min(INTERVALLE_PLANIFICATEUR_MINUTES, 10),
    id="publication_wordpress_programmee",
)
# Releve GEO mensuel automatique (voir planificateur.suivi_geo_mensuel) : se declenche la nuit, une fiche par passage.
planificateur.add_job(
    suivi_geo_mensuel,
    "interval",
    minutes=INTERVALLE_PLANIFICATEUR_MINUTES,
    id="suivi_geo_mensuel",
)
# Reporting Google Sheet mensuel (voir reporting_sheet.mise_a_jour_mensuelle) : du 3 au 10, une fois par jour tant que le mois termine n'est pas a jour.
planificateur.add_job(
    reporting_sheet.mise_a_jour_mensuelle,
    "cron",
    day="3-10",
    hour=7,
    minute=30,
    timezone="Europe/Brussels",
    id="reporting_sheet_mensuel",
)
# Stories Instagram programmees (voir stories.py) : verifiees toutes les 5 minutes, jamais les brouillons ni les stories en pause.
planificateur.add_job(lambda: stories.publier_stories_dues(SessionLocal), "interval", minutes=5, id="publication_stories")
# Videos animees des stories programmees : fabriquees une par une (rien a faire = retour immediat).
planificateur.add_job(lambda: stories.preparer_videos(SessionLocal), "interval", minutes=1, id="videos_stories")
# Suivi des articles WordPress (voir performance_articles.suivi_quotidien) : une fois par jour, au calme.
planificateur.add_job(
    lambda: performance_articles.suivi_quotidien(SessionLocal, _question_visee_article),
    "cron", hour=6, minute=40, timezone="Europe/Brussels", id="suivi_articles_wordpress",
)
def _purge_archive_quotidienne():
    """Supprime chaque nuit les creations plus anciennes que la duree de conservation choisie (voir creations.purger ; 0 = jamais)."""
    session = SessionLocal()
    try:
        creations.purger(session, creations.mois_conservation(session))
    except Exception:
        session.rollback()
    finally:
        session.close()


planificateur.add_job(_purge_archive_quotidienne, "cron", hour=4, minute=10, timezone="Europe/Brussels", id="purge_archive_creations")
# Actus Salvéo : prepare les BROUILLONS des newsletters dont le nom contient ACTUS ; ne publie et ne programme rien.
planificateur.add_job(lambda: actus_salveo.preparer_campagnes_marquees(), "cron", hour=8, minute=20, timezone="Europe/Brussels", id="actus_salveo_brouillons")
# Suivi GoldUnion : fiches et avis relus chaque nuit, positions naturelles (payantes) une fois par mois.
planificateur.add_job(lambda: suivi_goldunion.rafraichir(SessionLocal), "cron", hour=5, minute=30, timezone="Europe/Brussels", id="suivi_goldunion_fiches")
planificateur.add_job(lambda: suivi_goldunion.rafraichir(SessionLocal, seulement_positions=True), "cron", day=1, hour=6, minute=0, timezone="Europe/Brussels", id="suivi_goldunion_positions")
# Suivi GoldUnion Italie : meme principe, avant celui de la France (une seule mise a jour a la fois).
planificateur.add_job(lambda: suivi_goldunion.rafraichir(SessionLocal, pays="IT"), "cron", hour=4, minute=45, timezone="Europe/Brussels", id="suivi_goldunion_fiches_it")
planificateur.add_job(lambda: suivi_goldunion.rafraichir(SessionLocal, seulement_positions=True, pays="IT"), "cron", day=1, hour=5, minute=5, timezone="Europe/Brussels", id="suivi_goldunion_positions_it")
# Suivi GoldUnion Espagne : meme principe, avant celui de l'Italie.
planificateur.add_job(lambda: suivi_goldunion.rafraichir(SessionLocal, pays="ES"), "cron", hour=3, minute=45, timezone="Europe/Brussels", id="suivi_goldunion_fiches_es")
planificateur.add_job(lambda: suivi_goldunion.rafraichir(SessionLocal, seulement_positions=True, pays="ES"), "cron", day=1, hour=4, minute=5, timezone="Europe/Brussels", id="suivi_goldunion_positions_es")
# Baisse Google : statistiques des fiches et etat des fiches (gratuits) relus chaque lundi ; les releves payants (rangs, IA, annuaires) restent lances a la main.
planificateur.add_job(lambda: baisse_google.releve_hebdomadaire(SessionLocal), "cron", day_of_week="mon", hour=7, minute=0, timezone="Europe/Brussels", id="suivi_baisse_google")
# Outils PDF : les documents ouverts (dossier temporaire) sont effaces au bout de quelques heures.
planificateur.add_job(pdf_outils.purger, "interval", minutes=30, id="purge_outils_pdf")
# Compresseur photos / videos : lots effaces au bout de quelques heures.
planificateur.add_job(compression_media.purger, "interval", minutes=30, id="purge_compresseur_media")
# Chat du site jonathanhauet.com : reponses non vues envoyees par e-mail, conversations de plus de 12 mois effacees (voir chat_site.py).
planificateur.add_job(lambda: chat_site.envoyer_emails_en_attente(SessionLocal), "interval", minutes=1, id="chat_site_emails", replace_existing=True)
planificateur.start()
# Memoire facturee par Railway : ce que les gros traitements ont libere est rendu au systeme (voir memoire_serveur.py).
memoire_serveur.demarrer([os.path.dirname(os.path.dirname(os.path.abspath(__file__))), tempfile.gettempdir()])


def utilisateur_connecte(request: Request):
    return request.session.get("user_id")


def rediriger_si_non_connecte(request: Request):
    if not utilisateur_connecte(request):
        return RedirectResponse("/connexion")
    return None


# --- Connexion / deconnexion ---------------------------------------------


@app.get("/confidentialite", response_class=HTMLResponse)
def page_confidentialite(request: Request):
    """
    Page publique (pas d'authentification requise) - exigee par Google pour la
    validation du branding de l'ecran de consentement OAuth (voir demande
    d'acces Google Ads API).
    """
    return templates.TemplateResponse(request, "confidentialite.html", {})


@app.get("/audit-gratuit", response_class=HTMLResponse)
def page_audit_gratuit(request: Request):
    """
    Page publique (pas d'authentification requise) de capture de leads. Ne
    declenche plus aucun appel DataForSEO a la soumission (voir
    soumettre_audit_gratuit) - Jonathan lance lui-meme l'audit depuis /leads.
    Destinee a etre exposee sous un sous-domaine du site vitrine de
    l'agence, pas sous le nom "Fiche Locale".
    """
    return templates.TemplateResponse(request, "audit_gratuit.html", {"erreur": None, "envoye": False, "valeurs": {}})


# Pages autorisees a recevoir le visiteur apres sa demande d'audit (formulaire de la page
# /audit-seo-local/ de jonathanhauet.com, demande du 16/12/2026) : jamais une autre adresse.
RETOURS_AUDIT_GRATUIT = ("https://www.jonathanhauet.com/", "https://jonathanhauet.com/")


def _retour_audit_gratuit(formulaire, etat: str):
    """Redirection vers la page d'origine (jonathanhauet.com) avec ?demande=<etat>, ou None (page Fiche Locale)."""
    retour = (formulaire.get("retour") or "").strip()
    if not retour.startswith(RETOURS_AUDIT_GRATUIT) or any(c in retour for c in "\r\n\\"):
        return None
    base, _, ancre = retour.partition("#")
    base = base.split("?", 1)[0]
    return RedirectResponse(f"{base}?demande={etat}" + (f"#{ancre}" if ancre else ""), status_code=303)


@app.post("/audit-gratuit")
async def soumettre_audit_gratuit(request: Request, db: Session = Depends(obtenir_session)):
    """Capture le lead (coordonnees completes) et notifie Jonathan par email (Brevo) - aucun appel DataForSEO ici."""
    formulaire = await request.form()

    # Piege a robots : champ cache que seul un script automatise remplirait -
    # on repond normalement en apparence, sans rien enregistrer.
    if (formulaire.get("site_web_perso") or "").strip():
        return _retour_audit_gratuit(formulaire, "envoyee") or templates.TemplateResponse(request, "audit_gratuit.html", {"erreur": None, "envoye": True, "valeurs": {}})

    prenom = (formulaire.get("prenom") or "").strip()
    nom = (formulaire.get("nom") or "").strip()
    email = (formulaire.get("email") or "").strip()
    telephone = (formulaire.get("telephone") or "").strip()
    entreprise_nom = (formulaire.get("entreprise_nom") or "").strip()
    ville = (formulaire.get("ville") or "").strip()

    if not all([prenom, nom, email, telephone, entreprise_nom, ville]):
        redirection = _retour_audit_gratuit(formulaire, "incomplete")
        if redirection:
            return redirection
        return templates.TemplateResponse(
            request, "audit_gratuit.html",
            {"erreur": "Merci de remplir tous les champs.", "envoye": False, "valeurs": formulaire},
            status_code=400,
        )

    lead = models.LeadAudit(
        prenom=prenom, nom=nom, email=email, telephone=telephone,
        entreprise_nom=entreprise_nom, ville=ville,
    )
    db.add(lead)
    db.commit()

    if EMAIL_NOTIFICATION_LEADS and brevo_email.identifiants_configures():
        try:
            brevo_email.envoyer_email(
                EMAIL_NOTIFICATION_LEADS, "Fiche Locale",
                f"Nouvelle demande d'audit gratuit : {entreprise_nom}",
                (
                    f"<p>{prenom} {nom} ({email}, {telephone}) demande un audit gratuit pour "
                    f"<strong>{entreprise_nom}</strong> ({ville}).</p>"
                    "<p><a href='https://web-production-bf59a.up.railway.app/leads'>Voir la demande sur /leads</a></p>"
                ),
            )
        except Exception:
            pass  # ne bloque jamais la confirmation au visiteur si la notification echoue

    return _retour_audit_gratuit(formulaire, "envoyee") or templates.TemplateResponse(request, "audit_gratuit.html", {"erreur": None, "envoye": True, "valeurs": {}})


_demandes_qr = {}  # adresse -> horodatages recents (limite anti-abus de la page publique /qr-code)
MAX_QR_PAR_MINUTE = 40


def _qr_limite_atteinte(request: Request) -> bool:
    adresse = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "?")
    maintenant = monotonic()
    recentes = [t for t in _demandes_qr.get(adresse, []) if maintenant - t < 60]
    if len(_demandes_qr) > 5000:
        _demandes_qr.clear()
    if len(recentes) >= MAX_QR_PAR_MINUTE:
        _demandes_qr[adresse] = recentes
        return True
    recentes.append(maintenant)
    _demandes_qr[adresse] = recentes
    return False


@app.get("/qr-code", response_class=HTMLResponse)
def page_qr_code(request: Request):
    """Page publique (sans connexion) : createur de QR codes gratuits et permanents, utilisable aussi par les clients."""
    return templates.TemplateResponse(request, "qr_code.html", {"types_json": json.dumps(qr_generateur.description_types(), ensure_ascii=False)})


@app.post("/qr-code/generer")
async def generer_qr_code(request: Request):
    """Apercu (JSON) ou telechargement (PNG / SVG) d'un QR code ; rien n'est enregistre cote serveur."""
    if _qr_limite_atteinte(request):
        return JSONResponse({"erreur": "Trop de demandes en peu de temps : patientez une minute puis réessayez."}, status_code=429)
    formulaire = await request.form()
    type_qr = str(formulaire.get("type") or "lien")
    champs = {cle[2:]: str(valeur) for cle, valeur in formulaire.multi_items() if cle.startswith("c_") and isinstance(valeur, str)}
    logo = formulaire.get("logo")
    octets_logo = await logo.read() if logo is not None and hasattr(logo, "read") else b""
    sortie = str(formulaire.get("sortie") or "apercu")
    options = dict(
        forme=str(formulaire.get("forme") or "carre"), couleur=str(formulaire.get("couleur") or "#000000"), fond=str(formulaire.get("fond") or "#ffffff"),
        octets_logo=octets_logo or None, transparent=str(formulaire.get("transparent") or "") in ("1", "true", "on"),
    )

    def produire():
        contenu = qr_generateur.construire_contenu(type_qr, champs)
        if sortie == "svg":
            svg, avertissements = qr_generateur.generer_svg(contenu, **options)
            return "svg", svg.encode("utf-8"), avertissements, contenu
        png, avertissements = qr_generateur.generer_png(contenu, taille=700 if sortie == "apercu" else formulaire.get("taille"), **options)
        return "png", png, avertissements, contenu

    try:
        genre, octets, avertissements, contenu = await run_in_threadpool(produire)
    except qr_generateur.ErreurQR as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=422)
    if sortie == "apercu":
        return JSONResponse({"image": qr_generateur.apercu_data_uri(octets), "avertissements": avertissements, "contenu": contenu})
    nom = f"qr-code.{genre}"
    return Response(content=octets, media_type="image/svg+xml" if genre == "svg" else "image/png",
                    headers={"Content-Disposition": f'attachment; filename="{nom}"', "Cache-Control": "no-store"})


# --- Performance des articles WordPress (voir performance_articles.py) -----------------------------------------------

def _question_visee_article(post, client):
    return claude_generation.question_visee_article(post.titre, post.texte, client.nom)


def _donnees_suivi_article(db: Session, post, client) -> dict:
    suivi = db.query(models.SuiviArticle).filter_by(post_id=post.id).first()
    avant = performance_articles._json(suivi.mesure_avant_json) if suivi else None
    apres = performance_articles._json(suivi.mesure_apres_json) if suivi else None
    maintenant = datetime.now()
    return {
        "id": post.id, "titre": post.titre, "lien": post.lien, "client_id": client.id, "client": client.nom,
        "publie_le": post.publier_le.strftime("%d/%m/%Y"), "age": performance_articles.age_jours(post), "publie": performance_articles.est_publie(post, maintenant),
        "question": suivi.question if suivi else "", "mot_cle": suivi.mot_cle if suivi else "",
        "avant": avant, "apres": apres, "resume_ia": performance_articles.resume_ia(avant, apres) if suivi else "",
        "search_console": bool(client.search_console_site),
    }


@app.get("/performance-articles", response_class=HTMLResponse)
def page_performance_articles(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    try:
        client_id = int(request.query_params.get("client_id") or 0)
    except ValueError:
        client_id = 0
    requete = db.query(models.PostWordPress).filter(models.PostWordPress.lien != "")
    if client_id:
        requete = requete.filter(models.PostWordPress.client_id == client_id)
    articles = []
    for post in requete.order_by(models.PostWordPress.publier_le.desc()).limit(150).all():
        client = db.get(models.Client, post.client_id)
        if client:
            articles.append(_donnees_suivi_article(db, post, client))
    clients = db.query(models.Client).join(models.PostWordPress, models.PostWordPress.client_id == models.Client.id).order_by(models.Client.nom).distinct().all()
    return templates.TemplateResponse(request, "performance_articles.html", {
        "page_actuelle": "performance_articles", "articles_json": json.dumps(articles, ensure_ascii=False).replace("</", "<\\/"),
        "clients": clients, "client_id": client_id, "nb_articles": len(articles), "modeles_ia": geo_score.modeles_actifs(),
    })


def _article_ou_erreur(db: Session, request: Request, post_id: int):
    if not utilisateur_connecte(request):
        return None, None, JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    post = db.get(models.PostWordPress, post_id)
    client = db.get(models.Client, post.client_id) if post else None
    if not post or not client:
        return None, None, JSONResponse({"erreur": "Article introuvable."}, status_code=404)
    return post, client, None


@app.get("/performance-articles/{post_id}/google")
async def performance_article_google(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    post, client, erreur = _article_ou_erreur(db, request, post_id)
    if erreur:
        return erreur
    if not performance_articles.est_publie(post):
        return JSONResponse({"etat": "programme", "message": "Article programmé : pas encore publié."})
    return JSONResponse(await run_in_threadpool(performance_articles.mesures_google, db, post, client))


@app.post("/performance-articles/{post_id}/question")
async def performance_article_question(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    post, client, erreur = _article_ou_erreur(db, request, post_id)
    if erreur:
        return erreur
    try:
        corps = await request.json()
    except ValueError:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    question, mot_cle = " ".join(str(corps.get("question") or "").split()), " ".join(str(corps.get("mot_cle") or "").split())
    if not question:
        return JSONResponse({"erreur": "Écrivez la question visée par l'article."}, status_code=400)
    suivi = performance_articles.creer_suivi(db, post, question, mot_cle)
    suivi.mot_cle = mot_cle[:120]
    db.commit()
    return JSONResponse({"ok": True})


@app.post("/performance-articles/{post_id}/proposer")
async def performance_article_proposer(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    post, client, erreur = _article_ou_erreur(db, request, post_id)
    if erreur:
        return erreur
    try:
        proposition = await run_in_threadpool(_question_visee_article, post, client)
    except Exception as e:
        return JSONResponse({"erreur": f"L'IA n'a pas pu proposer de question : {str(e)[:200]}"}, status_code=502)
    return JSONResponse(proposition)


@app.post("/performance-articles/{post_id}/tester-ia")
async def performance_article_tester_ia(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Pose la question visee aux assistants IA et garde le resultat : « au lancement » si c'est le premier test, sinon « maintenant »."""
    post, client, erreur = _article_ou_erreur(db, request, post_id)
    if erreur:
        return erreur
    suivi = db.query(models.SuiviArticle).filter_by(post_id=post.id).first()
    if not suivi or not suivi.question:
        return JSONResponse({"erreur": "Enregistrez d'abord la question visée par l'article."}, status_code=400)
    if not geo_score.modeles_actifs():
        return JSONResponse({"erreur": "Aucun assistant IA n'est configuré (clés API)."}, status_code=400)
    mesure = await run_in_threadpool(performance_articles.mesurer_ia, db, client, post, suivi.question)
    phase = "avant" if not suivi.mesure_avant_json else "apres"
    setattr(suivi, f"mesure_{phase}_json", json.dumps(mesure, ensure_ascii=False))
    db.commit()
    avant, apres = performance_articles._json(suivi.mesure_avant_json), performance_articles._json(suivi.mesure_apres_json)
    return JSONResponse({"phase": phase, "avant": avant, "apres": apres, "resume_ia": performance_articles.resume_ia(avant, apres)})


@app.get("/leads", response_class=HTMLResponse)
def liste_leads(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    leads = db.query(models.LeadAudit).order_by(models.LeadAudit.cree_le.desc()).all()
    return templates.TemplateResponse(request, "leads.html", {"leads": leads})


@app.get("/leads/{lead_id}/pdf")
def telecharger_audit_lead(lead_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    lead = db.get(models.LeadAudit, lead_id)
    if not lead or not lead.pdf_audit_base64:
        return RedirectResponse("/leads", status_code=303)

    nom_fichier = f"audit_{lead.entreprise_nom.lower().replace(' ', '_')}.pdf"
    return Response(
        content=base64.b64decode(lead.pdf_audit_base64),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nom_fichier}"'},
    )


@app.post("/leads/{lead_id}/envoyer")
def envoyer_audit_lead(lead_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Envoie par email (Brevo) le PDF d'audit deja genere pour ce lead (voir /prospection/audit) - declenche manuellement."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    lead = db.get(models.LeadAudit, lead_id)
    if not lead or not lead.pdf_audit_base64:
        return RedirectResponse("/leads", status_code=303)

    nom_fichier = f"audit_{lead.entreprise_nom.lower().replace(' ', '_')}.pdf"
    try:
        brevo_email.envoyer_email(
            lead.email, f"{lead.prenom} {lead.nom}".strip(),
            f"Votre audit gratuit de fiche Google — {lead.entreprise_nom}",
            (
                f"<p>Bonjour {lead.prenom},</p>"
                f"<p>Voici l'audit gratuit de la fiche Google de <strong>{lead.entreprise_nom}</strong>, "
                "en pièce jointe.</p>"
            ),
            pieces_jointes=[(nom_fichier, base64.b64decode(lead.pdf_audit_base64))],
        )
    except Exception as erreur:
        return HTMLResponse(f"Echec de l'envoi de l'audit : {erreur}", status_code=400)

    lead.envoye_le = datetime.utcnow()
    db.commit()
    return RedirectResponse("/leads", status_code=303)


@app.get("/connexion", response_class=HTMLResponse)
def page_connexion(request: Request):
    if utilisateur_connecte(request):
        return RedirectResponse("/accueil")
    return templates.TemplateResponse(request, "login.html", {"erreur": None})


@app.post("/connexion")
def connexion(
    request: Request,
    identifiant: str = Form(...),
    mot_de_passe: str = Form(...),
    db: Session = Depends(obtenir_session),
):
    utilisateur = db.query(models.Utilisateur).filter_by(identifiant=identifiant).first()
    if not utilisateur or not verifier_mot_de_passe(mot_de_passe, utilisateur.mot_de_passe_hash):
        return templates.TemplateResponse(
            request,
            "login.html",
            {"erreur": "Identifiant ou mot de passe incorrect."},
            status_code=401,
        )

    request.session["utilisateur_en_attente_2fa"] = utilisateur.id
    if utilisateur.totp_secret:
        return RedirectResponse("/connexion/code", status_code=303)

    request.session["secret_2fa_configuration"] = deux_facteurs.generer_secret()
    return RedirectResponse("/connexion/configurer-2fa", status_code=303)


def _utilisateur_en_attente_2fa(request: Request, db: Session):
    id_utilisateur = request.session.get("utilisateur_en_attente_2fa")
    if not id_utilisateur:
        return None
    return db.query(models.Utilisateur).filter_by(id=id_utilisateur).first()


def _regenerer_codes_recuperation(db: Session, utilisateur) -> list[str]:
    """Invalide les anciens codes de secours et en genere un nouveau lot."""
    db.query(models.CodeRecuperation2FA).filter_by(utilisateur_id=utilisateur.id).delete()
    codes = deux_facteurs.generer_codes_recuperation()
    for code in codes:
        db.add(models.CodeRecuperation2FA(utilisateur_id=utilisateur.id, code_hash=hacher_mot_de_passe(code)))
    db.commit()
    return codes


@app.get("/connexion/configurer-2fa", response_class=HTMLResponse)
def page_configurer_2fa(request: Request, db: Session = Depends(obtenir_session)):
    utilisateur = _utilisateur_en_attente_2fa(request, db)
    secret = request.session.get("secret_2fa_configuration")
    if not utilisateur or not secret:
        return RedirectResponse("/connexion", status_code=303)
    uri = deux_facteurs.uri_provisionnement(secret, utilisateur.identifiant)
    return templates.TemplateResponse(
        request,
        "connexion_2fa_configurer.html",
        {
            "erreur": None,
            "secret": secret,
            "qr_code_data_uri": deux_facteurs.qr_code_data_uri(uri),
        },
    )


@app.post("/connexion/configurer-2fa")
def valider_configuration_2fa(
    request: Request,
    code: str = Form(...),
    db: Session = Depends(obtenir_session),
):
    utilisateur = _utilisateur_en_attente_2fa(request, db)
    secret = request.session.get("secret_2fa_configuration")
    if not utilisateur or not secret:
        return RedirectResponse("/connexion", status_code=303)

    if not deux_facteurs.code_valide(secret, code):
        uri = deux_facteurs.uri_provisionnement(secret, utilisateur.identifiant)
        return templates.TemplateResponse(
            request,
            "connexion_2fa_configurer.html",
            {
                "erreur": "Code incorrect, reessaie.",
                "secret": secret,
                "qr_code_data_uri": deux_facteurs.qr_code_data_uri(uri),
            },
            status_code=401,
        )

    utilisateur.totp_secret = secret
    codes_recuperation = _regenerer_codes_recuperation(db, utilisateur)
    request.session.pop("secret_2fa_configuration", None)
    request.session.pop("utilisateur_en_attente_2fa", None)
    request.session["user_id"] = utilisateur.id
    request.session["codes_recuperation_a_afficher"] = codes_recuperation
    return RedirectResponse("/connexion/codes-recuperation", status_code=303)


@app.get("/connexion/codes-recuperation", response_class=HTMLResponse)
def page_codes_recuperation(request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    codes = request.session.pop("codes_recuperation_a_afficher", None)
    if not codes:
        return RedirectResponse("/accueil", status_code=303)
    return templates.TemplateResponse(request, "connexion_2fa_codes_recuperation.html", {"codes": codes})


@app.get("/connexion/code", response_class=HTMLResponse)
def page_code_2fa(request: Request, db: Session = Depends(obtenir_session)):
    utilisateur = _utilisateur_en_attente_2fa(request, db)
    if not utilisateur or not utilisateur.totp_secret:
        return RedirectResponse("/connexion", status_code=303)
    return templates.TemplateResponse(request, "connexion_2fa_code.html", {"erreur": None})


@app.post("/connexion/code")
def valider_code_2fa(
    request: Request,
    code: str = Form(...),
    db: Session = Depends(obtenir_session),
):
    utilisateur = _utilisateur_en_attente_2fa(request, db)
    if not utilisateur or not utilisateur.totp_secret:
        return RedirectResponse("/connexion", status_code=303)

    if not deux_facteurs.code_valide(utilisateur.totp_secret, code):
        return templates.TemplateResponse(
            request,
            "connexion_2fa_code.html",
            {"erreur": "Code incorrect, reessaie."},
            status_code=401,
        )

    request.session.pop("utilisateur_en_attente_2fa", None)
    request.session["user_id"] = utilisateur.id
    return RedirectResponse("/accueil", status_code=303)


@app.get("/connexion/recuperation", response_class=HTMLResponse)
def page_recuperation_2fa(request: Request, db: Session = Depends(obtenir_session)):
    utilisateur = _utilisateur_en_attente_2fa(request, db)
    if not utilisateur or not utilisateur.totp_secret:
        return RedirectResponse("/connexion", status_code=303)
    return templates.TemplateResponse(request, "connexion_2fa_recuperation.html", {"erreur": None})


@app.post("/connexion/recuperation")
def valider_recuperation_2fa(
    request: Request,
    code: str = Form(...),
    db: Session = Depends(obtenir_session),
):
    utilisateur = _utilisateur_en_attente_2fa(request, db)
    if not utilisateur or not utilisateur.totp_secret:
        return RedirectResponse("/connexion", status_code=303)

    code_normalise = deux_facteurs.normaliser_code_recuperation(code)
    correspondance = None
    for ligne in db.query(models.CodeRecuperation2FA).filter_by(utilisateur_id=utilisateur.id, utilise=False):
        if verifier_mot_de_passe(code_normalise, ligne.code_hash):
            correspondance = ligne
            break

    if not correspondance:
        return templates.TemplateResponse(
            request,
            "connexion_2fa_recuperation.html",
            {"erreur": "Code invalide ou déjà utilisé."},
            status_code=401,
        )

    correspondance.utilise = True
    db.commit()
    request.session.pop("utilisateur_en_attente_2fa", None)
    request.session["user_id"] = utilisateur.id
    return RedirectResponse("/accueil", status_code=303)


@app.get("/parametres/securite", response_class=HTMLResponse)
def page_securite(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    utilisateur = db.query(models.Utilisateur).filter_by(id=utilisateur_connecte(request)).first()
    nb_codes_restants = (
        db.query(models.CodeRecuperation2FA)
        .filter_by(utilisateur_id=utilisateur.id, utilise=False)
        .count()
    )
    return templates.TemplateResponse(
        request,
        "securite.html",
        {
            "page_actuelle": "securite",
            "nb_codes_restants": nb_codes_restants,
        },
    )


@app.post("/parametres/securite/regenerer-codes")
def regenerer_codes_recuperation(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    utilisateur = db.query(models.Utilisateur).filter_by(id=utilisateur_connecte(request)).first()
    request.session["codes_recuperation_a_afficher"] = _regenerer_codes_recuperation(db, utilisateur)
    return RedirectResponse("/connexion/codes-recuperation", status_code=303)


@app.post("/parametres/securite/reinitialiser-2fa")
def reinitialiser_2fa(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    utilisateur = db.query(models.Utilisateur).filter_by(id=utilisateur_connecte(request)).first()
    utilisateur.totp_secret = None
    db.query(models.CodeRecuperation2FA).filter_by(utilisateur_id=utilisateur.id).delete()
    db.commit()
    return RedirectResponse("/parametres/securite", status_code=303)


@app.post("/parametres/notifications/tester")
def tester_notification(request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    notifications.notifier("Test de notification", "Si vous voyez ceci, tout fonctionne !")
    return RedirectResponse("/parametres/securite?notification_testee=1", status_code=303)


@app.get("/deconnexion")
def deconnexion(request: Request):
    request.session.clear()
    return RedirectResponse("/connexion", status_code=303)


# --- Historique des publications --------------------------------------------


FILTRES_HISTORIQUE = {
    "echecs": ("ECHEC_PUBLICATION", "Publications en échec"),
    "refuses": ("PUBLIE_REJECTED", "Posts refusés par Google"),
    "reseaux": (None, "Réseaux sociaux en échec"),
}


def _echecs_reseaux_sociaux(db: Session, ids_clients: set = None) -> list:
    """
    Publications Facebook, Instagram et LinkedIn en echec sur les 14 derniers jours (date prevue), de la plus recente a la plus ancienne :
    [{"reseau", "id", "client", "date", "texte", "erreur"}]. ids_clients : limiter aux clients donnes (None = tous).
    """
    depuis = datetime.combine(date.today() - timedelta(days=JOURS_FILTRES_HISTORIQUE), datetime.min.time())
    lignes = []
    for reseau, modele in (("facebook", models.PostMetaProgramme), ("instagram", models.PostInstagramProgramme)):
        requete = db.query(modele).filter(modele.etat == "ECHEC", modele.publier_le >= depuis)
        if ids_clients is not None:
            requete = requete.filter(modele.client_id.in_(ids_clients or [0]))
        for post in requete.all():
            lignes.append({"reseau": reseau, "id": post.id, "client": post.client.nom if post.client else "", "date": post.publier_le, "texte": post.texte or "", "erreur": post.erreur or ""})
    requete = db.query(models.PostLinkedInProgramme).filter(models.PostLinkedInProgramme.etat == "ECHEC", models.PostLinkedInProgramme.publier_le >= depuis)
    noms_linkedin = {}
    for client in db.query(models.Client).all():
        if ids_clients is None or client.id in ids_clients:
            for compte_lie in linkedin_pages.comptes_du_client(client):
                noms_linkedin.setdefault(compte_lie, []).append(client.nom)
    for post in requete.all():
        if ids_clients is not None and post.compte_linkedin_id not in noms_linkedin:
            continue
        compte = db.get(models.CompteLinkedIn, post.compte_linkedin_id)
        nom = ", ".join(noms_linkedin.get(post.compte_linkedin_id, [])) or (compte.libelle if compte else "LinkedIn")
        lignes.append({"reseau": "linkedin", "id": post.id, "client": nom, "date": post.publier_le, "texte": post.texte or "", "erreur": post.erreur or ""})
    lignes.sort(key=lambda l: l["date"], reverse=True)
    return lignes
JOURS_FILTRES_HISTORIQUE = 14       # meme fenetre que la carte « A faire » de la liste des clients


def _posts_a_traiter_historique(db: Session, statut: str):
    """Posts dont l'etat actuel est `statut` (echec, refus...) sur les 14 derniers jours : exactement ceux que compte la carte « A faire »."""
    depuis = date.today() - timedelta(days=JOURS_FILTRES_HISTORIQUE)
    return db.query(models.Post).join(models.Client).filter(models.Post.statut == statut, models.Post.date_prevue >= depuis).order_by(models.Post.date_prevue.desc())


@app.get("/historique", response_class=HTMLResponse)
def historique(request: Request, filtre: str = "", db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    nombres = {code: _posts_a_traiter_historique(db, statut).count() for code, (statut, _) in FILTRES_HISTORIQUE.items() if statut}
    echecs_reseaux = _echecs_reseaux_sociaux(db)
    nombres["reseaux"] = len(echecs_reseaux)
    if filtre == "reseaux":
        return templates.TemplateResponse(request, "historique.html", {"evenements": [], "lignes": None, "lignes_reseaux": echecs_reseaux, "filtre": filtre, "filtres": FILTRES_HISTORIQUE, "nombres": nombres, "jours": JOURS_FILTRES_HISTORIQUE})
    if filtre in FILTRES_HISTORIQUE:
        # un post par ligne, avec son dernier evenement : c'est le post qui est a reprendre, pas chaque tentative
        posts = _posts_a_traiter_historique(db, FILTRES_HISTORIQUE[filtre][0]).all()
        derniers = {}
        for e in db.query(models.EvenementPublication).filter(models.EvenementPublication.post_id.in_([p.id for p in posts] or [0])).order_by(models.EvenementPublication.horodatage).all():
            derniers[e.post_id] = e
        lignes = [{"post": p, "evenement": derniers.get(p.id)} for p in posts]
        return templates.TemplateResponse(request, "historique.html", {"evenements": [], "lignes": lignes, "filtre": filtre, "filtres": FILTRES_HISTORIQUE, "nombres": nombres, "jours": JOURS_FILTRES_HISTORIQUE})

    evenements = (
        db.query(models.EvenementPublication)
        .join(models.Post)
        .join(models.Client)
        .order_by(models.EvenementPublication.horodatage.desc())
        .all()
    )

    return templates.TemplateResponse(request, "historique.html", {"evenements": evenements, "lignes": None, "filtre": "", "filtres": FILTRES_HISTORIQUE, "nombres": nombres, "jours": JOURS_FILTRES_HISTORIQUE})


STATUTS_POST_GOOGLE_RESUME = {
    "PUBLIE_LIVE": "Publié",
    "A_PUBLIER": "Programmé",
    "EN_PAUSE": "En pause",
    "PUBLIE_REJECTED": "Rejeté",
    "ECHEC_PUBLICATION": "Échec",
}
LIBELLES_ETAT_RESEAU_RESUME = {"PUBLIE": "Publié", "EN_ATTENTE": "Programmé", "EN_PAUSE": "En pause", "ECHEC": "Échec"}


def _extrait_court(texte: str, longueur: int = 60) -> str:
    texte = (texte or "").strip()
    return texte[:longueur] + ("…" if len(texte) > longueur else "")


NB_MAX_IMAGES_PUBLICATION = 10  # limite d'un carrousel Instagram
RESEAUX_UNE_IMAGE = ("google",)  # reseaux qui ne publient qu'une photo : on choisit laquelle parmi celles du post (champ index_image_<reseau>)
WORDPRESS_APP_ID = "b4c6f1a2-7d3e-4f5a-9b8c-2e1d0a3c5f60"  # identifiant fixe de l'application aupres de WordPress (ecran d'autorisation)
NB_POSTS_RECENTS_PHOTO = 15  # fenetre pour avertir d'une photo de la fiche deja reutilisee (voir _reponse_detail_client)
COTE_MAX_IMAGE_PUBLICATION = 2048


def _jpeg_normalise(octets: bytes, cote_max: int = COTE_MAX_IMAGE_PUBLICATION) -> bytes:
    """Image quelconque -> JPEG RGB, orientation EXIF appliquee, cote max reduit. ValueError si illisible."""
    try:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(octets)))
    except Exception:
        raise ValueError("image illisible ou format non pris en charge (utilisez un fichier JPG ou PNG).")
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        fond = Image.new("RGB", image.size, "white")
        fond.paste(image, mask=image.split()[-1])
        image = fond
    else:
        image = image.convert("RGB")
    image.thumbnail((cote_max, cote_max))
    tampon = io.BytesIO()
    image.save(tampon, "JPEG", quality=88, optimize=True)
    return tampon.getvalue()


def _televerser_image_publication(octets: bytes, prefixe: str) -> str:
    """
    Normalise une image choisie par l'utilisateur puis l'heberge sur OVH, sous
    un nom neutre. Deux raisons : (1) Facebook/Instagram telechargent l'image
    depuis son URL, et un nom d'origine avec espaces, parentheses ou accents
    (photos de telephone, WhatsApp : "IMG 2026 (1).jpg") donne une URL qu'ils
    rejettent (erreur 324 "Missing or invalid image file") ; (2) les photos de
    telephone de plusieurs Mo depassent parfois leurs limites de taille.
    Renvoie l'URL publique ; ValueError si le fichier n'est pas une image lisible.
    """
    return ovh_upload.envoyer_octets(_jpeg_normalise(octets), f"{prefixe}-{uuid.uuid4().hex[:12]}.jpg")


EXTENSIONS_VIDEO_AUTORISEES = {"mp4", "mov", "m4v"}
TAILLE_MAX_VIDEO_PUBLICATION = 200 * 1024 * 1024  # 200 Mo : marge large pour une courte video sociale, sans risquer le delai/la memoire du serveur


def _extension_video(nom_fichier: str) -> str:
    return nom_fichier.rsplit(".", 1)[-1].lower() if "." in nom_fichier else ""


def _valider_video(octets: bytes, nom_fichier: str) -> None:
    """
    Pas de retraitement de la video (contrairement aux images) : ni Pillow ni
    ffmpeg ne sont installes sur la plateforme. On se contente de rejeter tot
    un fichier manifestement inexploitable (mauvais format, vide, trop lourd)
    - le reste des erreurs eventuelles remontera de l'API du reseau concerne.
    """
    if _extension_video(nom_fichier) not in EXTENSIONS_VIDEO_AUTORISEES:
        raise ValueError("format non pris en charge (utilisez un fichier MP4 ou MOV).")
    if len(octets) < 1024:
        raise ValueError("fichier vide ou illisible.")
    if len(octets) > TAILLE_MAX_VIDEO_PUBLICATION:
        raise ValueError(f"fichier trop volumineux ({len(octets) // (1024 * 1024)} Mo, {TAILLE_MAX_VIDEO_PUBLICATION // (1024 * 1024)} Mo maximum).")


def _heberger_couverture_video(octets_video: bytes, octets_image: bytes = None, instant=None):
    """
    Couverture d'une video Facebook / Instagram (voir couverture_video.py), hebergee sur OVH : l'image importee si
    l'utilisateur en a choisi une (ValueError si illisible), sinon l'image de la video a l'instant choisi (« instant »,
    texte du formulaire) ou choisi automatiquement. None si l'extraction ou l'hebergement echoue : la video part
    alors sans couverture, comme avant.
    """
    if octets_image:
        return _televerser_image_publication(octets_image, "multi-couverture")
    jpeg, _ = couverture_video.couverture(octets_video, couverture_video.lire_instant(instant))
    if not jpeg:
        return None
    try:
        return _televerser_image_publication(jpeg, "multi-couverture")
    except Exception:
        return None


async def _lire_image_couverture(formulaire):
    """Octets de l'image de couverture importee (champ « couverture_image »), ou None."""
    fichier = formulaire.get("couverture_image")
    if fichier is None or not getattr(fichier, "filename", ""):
        return None
    return await fichier.read() or None


def _televerser_video_publication(octets: bytes, nom_fichier: str, prefixe: str) -> str:
    """Valide puis heberge une video sur OVH sous un nom neutre (voir _televerser_image_publication). Renvoie l'URL publique ; ValueError si le fichier est refuse."""
    _valider_video(octets, nom_fichier)
    return ovh_upload.envoyer_octets(octets, f"{prefixe}-{uuid.uuid4().hex[:12]}.{_extension_video(nom_fichier)}")


FUSEAU_PARIS = ZoneInfo("Europe/Brussels")


def heure_locale(dt: datetime, format: str = "%d/%m/%Y à %H:%M") -> str:
    """
    Filtre Jinja : convertit un datetime naif stocke en UTC (convention cree_le = Column(DateTime,
    default=datetime.utcnow) dans tout models.py) vers l'heure de Bruxelles avant affichage - sans ca, un
    cree_le.strftime() direct dans un template affiche l'heure UTC telle quelle (decalage d'1 a 2h selon la
    saison, jamais l'heure que voit l'utilisateur).
    """
    if dt is None:
        return ""
    return dt.replace(tzinfo=ZoneInfo("UTC")).astimezone(FUSEAU_PARIS).strftime(format)


templates.env.filters["heure_locale"] = heure_locale
DUREE_CACHE_PUBLICATIONS_EXTERNES = 300  # secondes
_cache_publications_externes: dict = {}


def _maintenant_paris() -> datetime:
    """Heure murale de Paris sans fuseau : meme convention que les dates de programmation (voir planificateur._maintenant_local)."""
    return datetime.now(FUSEAU_PARIS).replace(tzinfo=None)


def _datetime_paris(iso: str):
    """Convertit un horodatage ISO d'une API (UTC, "Z" ou "+0000") en heure de Paris sans fuseau ; None si illisible."""
    if not iso:
        return None
    texte = iso.strip().replace("Z", "+0000")
    for format_ in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            return datetime.strptime(texte.replace("+00:00", "+0000"), format_).astimezone(FUSEAU_PARIS).replace(tzinfo=None)
        except ValueError:
            continue
    return None


def _cle_texte(texte: str) -> str:
    """Debut du texte normalise : sert a reconnaitre un meme post entre la base locale et la lecture en direct."""
    return " ".join((texte or "").lower().split())[:40]


def _publications_externes(client: "models.Client", posts_google_en_ligne: list, ids_google_connus: set) -> list:
    """
    Publications lues en direct chez les reseaux, y compris celles faites hors
    plateforme : Google (posts_google_en_ligne, deja lus par l'appelant, ~7
    derniers jours seulement cote API Google), Facebook et Instagram (les 10
    derniers). LinkedIn n'en fait pas partie : son API ne permet pas de relire
    les posts d'un profil (scope r_member_social reserve) - voir
    _journaliser_publication_linkedin. Une erreur d'un reseau est ignoree : le
    resume doit s'afficher meme si un jeton est expire. Cache de quelques
    minutes pour ne pas refaire ces appels a chaque affichage de la fiche.
    """
    lignes = []
    for post in posts_google_en_ligne or []:
        if post.get("id_post_google") in ids_google_connus or post.get("etat") not in ("LIVE", "REJECTED"):
            continue
        moment = _datetime_paris(post.get("date_creation_brute", ""))
        if not moment:
            continue
        rejete = post["etat"] == "REJECTED"
        lignes.append({
            "reseau": "google", "titre": _extrait_court(post.get("texte", "")), "image_url": post.get("url_image", ""),
            "texte": post.get("texte", ""), "images": [post["url_image"]] if post.get("url_image") else [],
            "date": moment.date(), "heure": moment.strftime("%H:%M"), "url": post.get("url_recherche", ""),
            "statut_brut": "PUBLIE_REJECTED" if rejete else "PUBLIE_LIVE", "statut_libelle": "Rejeté" if rejete else "Publié",
            "externe": True,
        })

    maintenant = monotonic()
    en_cache = _cache_publications_externes.get(client.id)
    if en_cache and maintenant - en_cache[0] < DUREE_CACHE_PUBLICATIONS_EXTERNES:
        reseaux_lus = en_cache[1]
    else:
        def lire_facebook():
            if not (client.page_id_meta and client.token_page_meta):
                return []
            return meta_engagement.lister_posts_publies(client.token_page_meta, client.page_id_meta)

        def lire_instagram():
            if not (client.instagram_id_meta and client.token_instagram):
                return []
            return instagram_engagement.lister_medias_recents(client.token_instagram, client.instagram_id_meta)

        def proteger(lecture):
            try:
                return lecture()
            except Exception:
                return []

        with ThreadPoolExecutor(max_workers=2) as pool:
            futur_facebook = pool.submit(proteger, lire_facebook)
            futur_instagram = pool.submit(proteger, lire_instagram)
            reseaux_lus = {"facebook": futur_facebook.result(), "instagram": futur_instagram.result()}
        _cache_publications_externes[client.id] = (maintenant, reseaux_lus)

    for reseau, posts in reseaux_lus.items():
        for post in posts:
            moment = _datetime_paris(post.get("cree_le", ""))
            if not moment:
                continue
            lignes.append({
                "reseau": reseau, "titre": _extrait_court(post.get("texte", "")), "image_url": post.get("image_url", ""),
                "texte": post.get("texte", ""), "images": [post["image_url"]] if post.get("image_url") else [],
                "date": moment.date(), "heure": moment.strftime("%H:%M"), "url": post.get("url", ""),
                "statut_brut": "PUBLIE", "statut_libelle": "Publié", "externe": True,
            })
    return lignes


def _journaliser_publication_meta(db: Session, modele, client_id: int, texte: str, urls: list, video_url: str = None, couverture_url: str = None) -> None:
    """
    Trace d'une publication Facebook/Instagram faite immediatement via le
    composeur (modele : PostMetaProgramme ou PostInstagramProgramme, etat
    PUBLIE). Sans elle, seules les publications programmees etaient suivies :
    une publication immediate n'apparaissait que via la lecture en direct du
    reseau, donc etiquetee a tort "Hors plateforme" dans le resume.
    """
    db.add(modele(
        client_id=client_id, texte=texte, image_url=meta_publish.champ_depuis_urls(urls), video_url=video_url,
        couverture_url=couverture_url, publier_le=_maintenant_paris(), etat="PUBLIE",
    ))
    db.commit()


def _journaliser_publication_linkedin(db: Session, compte_linkedin_id: int, texte: str) -> None:
    """
    LinkedIn ne permet pas de relire les posts d'un profil : on garde donc une
    trace de ceux publies immediatement via la plateforme, en reutilisant
    PostLinkedInProgramme (etat PUBLIE, sans image/video : inutile, et lourd a
    stocker) pour qu'ils apparaissent dans le resume multi-reseaux.
    """
    db.add(models.PostLinkedInProgramme(
        compte_linkedin_id=compte_linkedin_id, texte=texte, image_donnees=None,
        publier_le=_maintenant_paris(), etat="PUBLIE",
    ))
    db.commit()


def _apercu_image_linkedin(octets: bytes, cote_max: int = 240) -> str:
    """
    Miniature (data URI base64) d'une image LinkedIn stockee en octets en base (pas d'URL publique, contrairement
    aux autres reseaux - voir PostLinkedInProgramme.image_donnees) : reduite pour ne pas alourdir la page du resume
    ou plusieurs publications LinkedIn peuvent s'afficher a la fois. "" si l'image est illisible.
    """
    try:
        image = Image.open(io.BytesIO(octets)).convert("RGB")
        image.thumbnail((cote_max, cote_max))
        tampon = io.BytesIO()
        image.save(tampon, "JPEG", quality=70)
        return "data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode()
    except Exception:
        return ""


def explication_echec_publication(erreur: str) -> str:
    """Raison d'un echec de publication, en clair : la reponse brute de Google/Meta/LinkedIn reste visible au survol."""
    brut = (erreur or "").strip()
    if not brut:
        return ""
    minuscule = brut.lower()
    if "2207027" in minuscule or "not ready for publishing" in minuscule:
        return "Instagram n'avait pas fini de préparer les images au moment de publier. Réessayez : la plateforme patiente désormais plus longtemps."
    if "session has been invalidated" in minuscule or "error validating access token" in minuscule or '"code":190' in minuscule.replace(" ", ""):
        return ("La connexion du compte n'est plus valide (mot de passe changé ou contrôle de sécurité de Meta) : reconnectez-le dans Comptes Instagram "
                "(ou Comptes Meta pour Facebook), puis reprogrammez la publication.")
    if "2207052" in minuscule or "media download has failed" in minuscule or "2207003" in minuscule:
        return ("Instagram n'a pas réussi à télécharger l'image ou la vidéo au moment de publier (hébergement lent ou momentanément inaccessible). "
                "Reprogrammez-la : la plateforme fait plusieurs essais, puis redonne le fichier à Instagram depuis son propre serveur, avant d'abandonner.")
    if "statut error" in minuscule:
        return "Instagram a refusé le média pendant son traitement (format ou durée de la vidéo, ou image non acceptée) : vérifiez le fichier puis reprogrammez."
    est_meta_ou_linkedin = any(m in minuscule for m in ("instagram", "oauthexception", "facebook", "graph.", "linkedin"))
    if "code 429" in minuscule or "resource_exhausted" in minuscule or "quota" in minuscule:
        return "Google a limité le nombre de publications envoyées d'un coup : réessayez dans quelques minutes."
    if "code 401" in minuscule or "unauthenticated" in minuscule or "invalid_grant" in minuscule or "expir" in minuscule:
        return "La connexion au compte a expiré : reconnectez-le (Comptes connectés), puis réessayez."
    if "code 403" in minuscule or "permission" in minuscule:
        return "Accès refusé : droits insuffisants sur la fiche, ou fiche suspendue ou non validée."
    if "code 404" in minuscule or "not_found" in minuscule:
        return "Fiche introuvable côté Google : vérifiez l'identifiant de la fiche du client."
    if "pas connecte" in minuscule or "n'est pas connecte" in minuscule:
        return "Le compte n'est pas connecté pour ce client."
    if ("code 400" in minuscule or "invalid_argument" in minuscule) and not est_meta_ou_linkedin:
        return ("Google a refusé le contenu du post : texte trop long (1 500 caractères maximum), numéro de téléphone ou lien "
                "dans le texte, ou image non conforme. Modifiez le post puis réessayez.")
    return "Échec de la publication : " + _extrait_court(brut)


def _sans_liens_markdown(texte: str) -> str:
    """Texte d'un article lisible par un client : [[Bouton|adresse]] et [mot](adresse) ne gardent que leurs mots."""
    texte = re.sub(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]", r"\1", texte or "")
    return re.sub(r"\[([^\]]+)\]\([^)\s]*\)", r"\1", texte).strip()


def _publications_multi_reseaux(
    db: Session, client: "models.Client", limite: int = 30, posts_google_en_ligne: list = None, avec_externes: bool = True,
    tout_a_venir: bool = False,
) -> list:
    """
    Vue unifiee, tous reseaux confondus, des publications d'un client
    (programmees, publiees ou en echec) : ce que la plateforme suit en base
    (Post pour Google, PostMetaProgramme, PostInstagramProgramme,
    PostLinkedInProgramme) completee par la lecture en direct des publications
    faites hors plateforme (voir _publications_externes), sans doublon.
    Triee par date et heure decroissantes. tout_a_venir : garder toutes les
    publications programmees, la limite ne s'appliquant qu'aux autres (sinon une
    longue programmation cache les premieres dates, celles qui partent bientot).
    """
    lignes = []

    for post in (
        db.query(models.Post)
        .filter(models.Post.client_id == client.id, models.Post.statut.in_(STATUTS_POST_GOOGLE_RESUME.keys()))
        .all()
    ):
        lignes.append({
            "reseau": "google",
            "titre": _extrait_court(post.titre or post.texte),
            "texte": post.texte or "",
            "images": [post.image_url] if post.image_url else [],
            "image_url": post.image_url,
            "date": post.date_prevue or post.cree_le.date(),
            "heure": post.heure_prevue or "",
            "id": post.id,
            # en pause (demande du client) : toujours annoncee ; ajoute mais pas encore valide par Jonathan : jamais montre
            "a_venir": post.statut == "A_PUBLIER" or (post.statut == "EN_PAUSE" and post.erreur_publication != publications_serie.A_RELIRE),
            "statut_brut": post.statut,
            "statut_libelle": STATUTS_POST_GOOGLE_RESUME[post.statut],
            "erreur": post.erreur_publication or "" if post.statut == "ECHEC_PUBLICATION" else "",
        })

    for reseau, modele, filtre in [
        ("facebook", models.PostMetaProgramme, {"client_id": client.id}),
        ("instagram", models.PostInstagramProgramme, {"client_id": client.id}),
    ]:
        for post in db.query(modele).filter_by(**filtre).all():
            lignes.append({
                "reseau": reseau,
                "titre": post.texte[:60] + ("…" if len(post.texte) > 60 else ""),
                "texte": post.texte or "",
                "images": [] if post.video_url else meta_publish.urls_depuis_champ(post.image_url),
                "image_url": (post.couverture_url or None) if post.video_url else (meta_publish.urls_depuis_champ(post.image_url) or [None])[0],
                "video": bool(post.video_url),
                "video_url": post.video_url or "",   # URL publique (hebergement) : sa premiere image sert de vignette
                "date": post.publier_le.date(),
                "heure": post.publier_le.strftime("%H:%M"),
                "id": post.id,
                "a_venir": post.etat in ("EN_ATTENTE", "EN_PAUSE"),
                "statut_brut": post.etat,
                "statut_libelle": LIBELLES_ETAT_RESEAU_RESUME.get(post.etat, post.etat),
                "erreur": (post.erreur or "") if post.etat == "ECHEC" else "",
            })

    comptes_linkedin = linkedin_pages.comptes_du_client(client)
    if comptes_linkedin:
        for post in db.query(models.PostLinkedInProgramme).filter(models.PostLinkedInProgramme.compte_linkedin_id.in_(comptes_linkedin)).all():
            # L'image LinkedIn est stockee en octets (pas d'URL publique) : miniature calculee a la volee pour l'afficher.
            apercu_linkedin = _apercu_image_linkedin(post.image_donnees) if post.image_donnees and not post.video_donnees else ""
            lignes.append({
                "reseau": "linkedin",
                "page_linkedin": post.compte_linkedin_id == client.compte_linkedin_page_id,
                "titre": post.texte[:60] + ("…" if len(post.texte) > 60 else ""),
                "texte": post.texte or "",
                "images": [apercu_linkedin] if apercu_linkedin else [],
                "image_url": apercu_linkedin or None,
                "video": bool(post.video_donnees),
                "date": post.publier_le.date(),
                "heure": post.publier_le.strftime("%H:%M"),
                "id": post.id,
                # en pause (demande du client) : toujours annoncee ; ajoutee mais pas encore validee par Jonathan : jamais montree
                "a_venir": post.etat == "EN_ATTENTE" or (post.etat == "EN_PAUSE" and post.erreur != publications_serie.A_RELIRE),
                "statut_brut": post.etat,
                "statut_libelle": LIBELLES_ETAT_RESEAU_RESUME.get(post.etat, post.etat),
                "erreur": (post.erreur or "") if post.etat == "ECHEC" else "",
            })

    # Articles WordPress : programmes par WordPress lui-meme, donc presentes comme publies une fois la date passee.
    maintenant_local = datetime.now(ZoneInfo("Europe/Brussels")).replace(tzinfo=None)
    for article in db.query(models.PostWordPress).filter_by(client_id=client.id).all():
        a_venir = bool(article.programme and article.publier_le > maintenant_local)
        texte_brut = re.sub(r"^\s*(#{1,6}\s*|>\s*)", "", article.texte or "", flags=re.M).replace("**", "")
        lignes.append({
            "reseau": "wordpress", "titre": article.titre[:60] + ("…" if len(article.titre) > 60 else ""),
            "texte": f"{article.titre}\n\n{texte_brut}"[:1500], "texte_complet": f"{article.titre}\n\n{_sans_liens_markdown(texte_brut)}", "images": [article.image_url] if article.image_url else [],
            "image_url": article.image_url, "date": article.publier_le.date(), "heure": article.publier_le.strftime("%H:%M"),
            "id": article.id, "a_venir": a_venir, "statut_brut": "EN_ATTENTE" if a_venir else "PUBLIE",
            "statut_libelle": "Programmé" if a_venir else "Publié", "url": article.lien, "lien_edition": article.lien_edition,
        })

    # Videos YouTube : programmees par YouTube lui-meme (privacyStatus "private" + publishAt), meme principe que
    # les articles WordPress ci-dessus - pas de table locale "EN_ATTENTE" a gerer, juste une trace pour l'affichage.
    for video in db.query(models.PostYouTube).filter_by(client_id=client.id).all():
        a_venir = bool(video.programme and video.publier_le > maintenant_local)
        # Vignette servie par YouTube a partir de l'identifiant de la video (a defaut, lu dans le lien watch?v= / youtu.be/ / shorts/).
        id_youtube = video.video_id or next(iter(re.findall(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})", video.lien or "")), "")
        vignette_youtube = f"https://i.ytimg.com/vi/{id_youtube}/mqdefault.jpg" if id_youtube else None
        lignes.append({
            "reseau": "youtube", "titre": video.titre[:60] + ("…" if len(video.titre) > 60 else ""),
            "texte": video.texte or "", "images": [vignette_youtube] if vignette_youtube else [], "image_url": vignette_youtube, "video": True,
            "date": video.publier_le.date(), "heure": video.publier_le.strftime("%H:%M"),
            "id": video.id, "a_venir": a_venir, "statut_brut": "EN_ATTENTE" if a_venir else "PUBLIE",
            "statut_libelle": "Programmé" if a_venir else "Publié", "url": video.lien,
        })

    ids_google_connus = {
        id_post for (id_post,) in db.query(models.Post.id_post_google).filter(
            models.Post.client_id == client.id, models.Post.id_post_google != "",
        ).all()
    }
    cles_deja_suivies = {(l["reseau"], _cle_texte(l["titre"])) for l in lignes if l["reseau"] != "google"}
    # Les titres locaux sont tronques a 60 caracteres, la cle en garde 40 : comparables.
    for externe in (_publications_externes(client, posts_google_en_ligne, ids_google_connus) if avec_externes else []):
        if externe["reseau"] != "google" and (externe["reseau"], _cle_texte(externe["titre"])) in cles_deja_suivies:
            continue
        lignes.append(externe)

    lignes.sort(key=lambda l: (l["date"], l.get("heure") or "00:00"), reverse=True)
    if tout_a_venir:
        gardees = {id(l) for l in [l for l in lignes if not l.get("a_venir")][:limite]}
        return [l for l in lignes if l.get("a_venir") or id(l) in gardees]
    return lignes[:limite]


@app.get("/clients/{client_id}/historique", response_class=HTMLResponse)
def historique_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    evenements = (
        db.query(models.EvenementPublication)
        .join(models.Post)
        .filter(models.Post.client_id == client_id)
        .order_by(models.EvenementPublication.horodatage.desc())
        .all()
    )

    posts_en_ligne = []
    erreur_posts_en_ligne = None
    if client.account_id and client.location_id:
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
        if identifiants:
            try:
                posts_en_ligne = google_business.lister_posts(identifiants, client.account_id, client.location_id)
            except Exception as erreur:
                erreur_posts_en_ligne = str(erreur)
        else:
            erreur_posts_en_ligne = "Compte Google non valide pour ce client (a reconnecter depuis Comptes Google)."

    return templates.TemplateResponse(
        request,
        "client_historique.html",
        {
            "client": client,
            "evenements": evenements,
            "posts_en_ligne": posts_en_ligne,
            "erreur_posts_en_ligne": erreur_posts_en_ligne,
            "publications_multi_reseaux": _publications_multi_reseaux(db, client, posts_google_en_ligne=posts_en_ligne, tout_a_venir=True),
        },
    )


LIBELLES_MOIS = {
    1: "Janvier", 2: "Février", 3: "Mars", 4: "Avril", 5: "Mai", 6: "Juin",
    7: "Juillet", 8: "Août", 9: "Septembre", 10: "Octobre", 11: "Novembre", 12: "Décembre",
}


# Statuts de post a exclure de tout affichage lie au calendrier (grille de
# contenu et jours "deja occupes" du widget de date) : un post rejete
# (IGNORE, ou PUBLIE_REJECTED par Google) ne va plus etre publie, au meme
# titre qu'un post SUPPRIME - le laisser apparaitre donnerait l'impression
# trompeuse que quelque chose est encore programme ce jour-la.
STATUTS_POST_EXCLUS_CALENDRIER = ["SUPPRIME", "IGNORE", "PUBLIE_REJECTED"]


def _parser_date_iso_calendrier(chaine: str):
    if not chaine:
        return None
    try:
        return datetime.fromisoformat(chaine.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _donnees_calendrier(request: Request, db: Session, client: models.Client, posts_en_ligne: list = None) -> dict:
    """
    Grille du mois (calendrier de contenu, affiche directement sur la fiche
    client). posts_en_ligne (voir _posts_en_ligne_pour_client, sans limite) :
    complete la grille avec les posts publies directement sur Google (hors
    plateforme), pour ne pas les rendre invisibles ici - Google ne les garde
    accessibles par l'API qu'environ 7 jours, donc uniquement pertinent pour
    le mois courant/recent.
    """
    aujourdhui = date.today()
    try:
        annee = int(request.query_params.get("annee", aujourdhui.year))
        mois = int(request.query_params.get("mois", aujourdhui.month))
        date(annee, mois, 1)  # valide que annee/mois forment bien une date
    except (ValueError, TypeError):
        annee, mois = aujourdhui.year, aujourdhui.month

    semaines = calendar.Calendar(firstweekday=0).monthdatescalendar(annee, mois)
    premier_jour_grille = semaines[0][0]
    dernier_jour_grille = semaines[-1][-1]

    posts = (
        db.query(models.Post)
        .filter(
            models.Post.client_id == client.id,
            models.Post.date_prevue >= premier_jour_grille,
            models.Post.date_prevue <= dernier_jour_grille,
            models.Post.statut.notin_(STATUTS_POST_EXCLUS_CALENDRIER),
        )
        .all()
    )
    photos = (
        db.query(models.PhotoFiche)
        .filter(
            models.PhotoFiche.client_id == client.id,
            models.PhotoFiche.date_prevue >= premier_jour_grille,
            models.PhotoFiche.date_prevue <= dernier_jour_grille,
            models.PhotoFiche.statut != "SUPPRIME",
        )
        .all()
    )

    if posts_en_ligne:
        ids_deja_suivis = {
            id_google for (id_google,) in db.query(models.Post.id_post_google)
            .filter(models.Post.client_id == client.id, models.Post.id_post_google.isnot(None))
            .all()
            if id_google
        }
        for post_google in posts_en_ligne:
            if post_google.get("id_post_google") in ids_deja_suivis:
                continue
            jour = _parser_date_iso_calendrier(post_google.get("date_creation_brute", ""))
            if not jour or not (premier_jour_grille <= jour <= dernier_jour_grille):
                continue
            posts.append(SimpleNamespace(
                id=None,
                titre=(post_google.get("texte", "").strip()[:80] or "(sans titre)"),
                type_post="STANDARD",
                statut="PUBLIE_LIVE",
                date_prevue=jour,
                url_recherche=post_google.get("url_recherche", ""),
                hors_plateforme=True,
            ))

    evenements_par_jour = {}
    for post in posts:
        evenements_par_jour.setdefault(post.date_prevue, {"posts": [], "photos": []})["posts"].append(post)
    for photo in photos:
        evenements_par_jour.setdefault(photo.date_prevue, {"posts": [], "photos": []})["photos"].append(photo)

    mois_precedent = mois - 1 if mois > 1 else 12
    annee_mois_precedent = annee if mois > 1 else annee - 1
    mois_suivant = mois + 1 if mois < 12 else 1
    annee_mois_suivant = annee if mois < 12 else annee + 1

    return {
        "annee": annee,
        "mois": mois,
        "libelle_mois": LIBELLES_MOIS[mois],
        "semaines": semaines,
        "evenements_par_jour": evenements_par_jour,
        "aujourdhui": aujourdhui,
        "annee_mois_precedent": annee_mois_precedent,
        "mois_precedent": mois_precedent,
        "annee_mois_suivant": annee_mois_suivant,
        "mois_suivant": mois_suivant,
    }


# --- Gestion des avis --------------------------------------------------------
#
# La page /avis charge la liste des clients instantanement (aucun appel Google),
# puis le navigateur recupere les avis client par client via /avis/donnees/{id}
# pour pouvoir afficher une progression reelle et ne pas bloquer toute la page
# si le compte Google d'un seul client pose probleme.


@app.get("/avis", response_class=HTMLResponse)
def liste_avis(request: Request, etiquette_id: int = None, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    espace = db.get(models.Etiquette, etiquette_id) if etiquette_id else None

    google_connecte = google_oauth.google_est_connecte(db)
    clients = []
    if google_connecte:
        base = db.query(models.Client).filter(
            models.Client.account_id != "", models.Client.location_id != ""
        )
        if espace:
            base = base.filter(models.Client.etiquettes.any(models.Etiquette.id == espace.id))
        else:
            base = base.filter(~models.Client.etiquettes.any(models.Etiquette.isolee == True))  # noqa: E712
        clients = base.order_by(models.Client.nom).all()

    clients_json = json.dumps([
        {"id": c.id, "nom": c.nom, "etiquettes": [e.id for e in c.etiquettes]} for c in clients
    ]).replace("</", "<\\/")

    etiquettes_disponibles = sorted(
        {etiquette for c in clients for etiquette in c.etiquettes}, key=lambda e: e.nom
    )

    return templates.TemplateResponse(
        request,
        "avis.html",
        {
            "clients": clients,
            "clients_json": clients_json,
            "etiquettes_disponibles": etiquettes_disponibles,
            "google_connecte": google_connecte,
            "espace": espace,
        },
    )


@app.get("/avis/donnees/{client_id}")
def avis_donnees_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Renvoie en JSON les avis d'un seul client, pour le chargement progressif cote navigateur."""
    if not utilisateur_connecte(request):
        return JSONResponse({"avis": [], "erreur": "Non connecte."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client or not client.account_id or not client.location_id:
        return JSONResponse({"avis": [], "erreur": None})

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse({
            "avis": [],
            "erreur": f"{client.nom} : compte Google non valide (a reconnecter depuis Comptes Google).",
        })

    try:
        avis = google_reviews.lister_avis_multi_clients({client.id: identifiants}, [client])
        return JSONResponse({"avis": avis, "erreur": None})
    except Exception as erreur:
        return JSONResponse({"avis": [], "erreur": f"{client.nom} : {erreur}"})


@app.get("/avis/export/{client_id}")
def avis_export_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Fichier Excel de TOUS les avis de la fiche Google d'un client (lecture seule chez Google, rien n'est modifie)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée : recharge la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    if not client.account_id or not client.location_id:
        return JSONResponse({"erreur": f"{client.nom} n'a pas de fiche Google reliée."}, status_code=400)
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse({"erreur": f"{client.nom} : compte Google non valide (à reconnecter depuis Comptes Google)."}, status_code=400)
    try:
        avis = google_reviews.lister_avis_complet_client(identifiants, client)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Lecture des avis impossible : {str(erreur)[:300]}"}, status_code=502)
    return Response(
        content=export_avis.generer(client.nom, avis),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{export_avis.nom_fichier(client.nom)}"'},
    )


@app.get("/avis/supprimes/{client_id}")
def avis_supprimes_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Avis detectes comme supprimes pour un client (voir models.AvisConnu et
    planificateur.verifier_avis_supprimes) - simple lecture en base, aucun
    appel a Google ici. Ne peut remonter que les suppressions survenues
    depuis que la tache de fond tourne pour ce client.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"avis": [], "erreur": "Non connecte."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"avis": [], "erreur": None})

    avis_supprimes = (
        db.query(models.AvisConnu)
        .filter(models.AvisConnu.client_id == client_id, models.AvisConnu.supprime_le.isnot(None))
        .order_by(models.AvisConnu.supprime_le.desc())
        .all()
    )

    return JSONResponse({
        "avis": [
            {
                "client_id": client.id,
                "client_nom": client.nom,
                "review_id": a.review_id,
                "auteur": a.auteur,
                "note": a.note,
                "commentaire": a.commentaire,
                "date_avis": a.date_avis,
                "reponse": a.reponse or None,
                "supprime_le": a.supprime_le.isoformat(),
                "premiere_detection_le": a.premiere_detection_le.isoformat() if a.premiere_detection_le else None,
            }
            for a in avis_supprimes
        ],
        "erreur": None,
    })


@app.get("/avis/comparatif", response_class=HTMLResponse)
def avis_comparatif_formulaire(request: Request, db: Session = Depends(obtenir_session)):
    """
    Statistiques d'avis comparees sur plusieurs fiches (typiquement toutes les
    fiches d'un meme client final, regroupees par etiquette) : total, moyenne
    globale, classement par fiche, evolution jour par jour sur une periode.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    debut, fin = _periode_depuis_requete(request)
    return templates.TemplateResponse(
        request,
        "avis_comparatif.html",
        {
            "etiquettes": etiquettes,
            "clients_json": _clients_json_avec_etiquettes(db),
            "debut": debut,
            "fin": fin,
        },
    )


@app.get("/avis/comparatif/donnees/{client_id}")
def avis_comparatif_donnees_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Renvoie l'historique COMPLET des avis d'un client (toutes les pages, pas
    seulement les 50 premiers comme /avis/donnees) - necessaire pour un total
    et une moyenne globale exacts sur les statistiques comparatives.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"avis": [], "erreur": "Non connecte."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client or not client.account_id or not client.location_id:
        return JSONResponse({"avis": [], "erreur": None})

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse({
            "avis": [],
            "erreur": f"{client.nom} : compte Google non valide (a reconnecter depuis Comptes Google).",
        })

    try:
        avis = google_reviews.lister_avis_complet_client(identifiants, client)
        return JSONResponse({"avis": avis, "erreur": None})
    except Exception as erreur:
        return JSONResponse({"avis": [], "erreur": f"{client.nom} : {erreur}"})


@app.post("/avis/comparatif/enregistrer")
async def enregistrer_comparatif_avis(request: Request, db: Session = Depends(obtenir_session)):
    """
    Enregistre en base le resultat (deja calcule cote navigateur, voir
    avis_comparatif.html) d'un comparatif genere - snapshot fige, pas
    recalcule a la consultation - pour alimenter /avis/comparatif/historique
    et permettre le telechargement du PDF sans re-interroger Google.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    corps = await request.json()
    try:
        date_debut = date.fromisoformat(corps["date_debut"])
        date_fin = date.fromisoformat(corps["date_fin"])
    except (KeyError, ValueError, TypeError):
        return JSONResponse({"erreur": "Dates invalides."}, status_code=400)

    comparatif = models.ComparatifAvis(
        libelle=(corps.get("libelle") or "").strip()[:200],
        date_debut=date_debut,
        date_fin=date_fin,
        donnees_json=json.dumps(corps.get("donnees") or {}),
    )
    db.add(comparatif)
    db.commit()
    return JSONResponse({"id": comparatif.id})


@app.get("/avis/comparatif/historique", response_class=HTMLResponse)
def historique_comparatifs_avis(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    comparatifs = db.query(models.ComparatifAvis).order_by(models.ComparatifAvis.cree_le.desc()).all()
    lignes = []
    for c in comparatifs:
        donnees = json.loads(c.donnees_json)
        lignes.append({
            "id": c.id,
            "libelle": c.libelle or "Sans nom",
            "date_debut": c.date_debut,
            "date_fin": c.date_fin,
            "cree_le": c.cree_le,
            "total_periode": donnees.get("total_periode", 0),
            "moyenne_periode": donnees.get("moyenne_periode"),
        })
    return templates.TemplateResponse(request, "avis_comparatif_historique.html", {"comparatifs": lignes})


@app.get("/avis/comparatif/{comparatif_id}", response_class=HTMLResponse)
def voir_comparatif_avis(comparatif_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    comparatif = db.get(models.ComparatifAvis, comparatif_id)
    if not comparatif:
        return HTMLResponse("Comparatif introuvable.", status_code=404)

    donnees = json.loads(comparatif.donnees_json)
    return templates.TemplateResponse(
        request,
        "avis_comparatif_detail.html",
        {
            "comparatif": comparatif,
            "donnees": donnees,
            "donnees_json": json.dumps(donnees).replace("</", "<\\/"),
        },
    )


@app.get("/avis/comparatif/{comparatif_id}/pdf")
def telecharger_comparatif_avis_pdf(comparatif_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    comparatif = db.get(models.ComparatifAvis, comparatif_id)
    if not comparatif:
        return HTMLResponse("Comparatif introuvable.", status_code=404)

    octets_pdf = comparatif_avis_pdf.generer_comparatif_pdf(
        comparatif.libelle, comparatif.date_debut, comparatif.date_fin, json.loads(comparatif.donnees_json)
    )
    nom_fichier = f"comparatif_avis_{comparatif.date_debut}_{comparatif.date_fin}.pdf"
    return Response(
        content=octets_pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nom_fichier}"'},
    )


@app.post("/avis/comparatif/{comparatif_id}/supprimer")
def supprimer_comparatif_avis(comparatif_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    comparatif = db.get(models.ComparatifAvis, comparatif_id)
    if comparatif:
        db.delete(comparatif)
        db.commit()
    return RedirectResponse("/avis/comparatif/historique", status_code=303)


@app.get("/completude/donnees/{client_id}")
def completude_donnees_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Renvoie en JSON le score de completude d'un seul client, pour le chargement progressif cote navigateur."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client or not client.account_id or not client.location_id:
        return JSONResponse({"resultat": None, "erreur": None})

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse({
            "resultat": None,
            "erreur": f"{client.nom} : compte Google non valide (a reconnecter depuis Comptes Google).",
        })

    try:
        infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
        resultat = google_location.score_completude(infos)
        resultat["client_id"] = client.id
        resultat["client_nom"] = client.nom
        resultat["fiche_validee"] = google_location.fiche_validee(infos)
        return JSONResponse({"resultat": resultat, "erreur": None})
    except Exception as erreur:
        return JSONResponse({"resultat": None, "erreur": f"{client.nom} : {erreur}"})


@app.post("/avis/suggerer")
def suggerer_reponse_avis_route(
    request: Request,
    account_id: str = Form(...),
    location_id: str = Form(...),
    review_id: str = Form(...),
    commentaire: str = Form(""),
    note: int = Form(0),
    auteur: str = Form(""),
    db: Session = Depends(obtenir_session),
):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    client = db.query(models.Client).filter_by(account_id=account_id, location_id=location_id).first()
    contenu_site = _contexte_ia_client(client) if client else ""
    consignes_avis = client.consignes_avis if client else ""

    try:
        texte_suggere = claude_generation.suggerer_reponse_avis(commentaire, note, contenu_site, consignes_avis, auteur)
    except Exception as erreur_ia:
        return JSONResponse({"erreur": f"Erreur lors de la suggestion : {erreur_ia}"}, status_code=500)

    return JSONResponse({"texte_suggere": texte_suggere})


@app.post("/avis/repondre")
def repondre_avis_route(
    request: Request,
    account_id: str = Form(...),
    location_id: str = Form(...),
    review_id: str = Form(...),
    texte_reponse: str = Form(...),
    db: Session = Depends(obtenir_session),
):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    client = db.query(models.Client).filter_by(account_id=account_id, location_id=location_id).first()
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id if client else None)
    if not identifiants:
        return JSONResponse({"erreur": "Compte Google non valide pour ce client."}, status_code=400)

    try:
        reponse = google_reviews.repondre_avis(identifiants, account_id, location_id, review_id, texte_reponse)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Erreur lors de l'envoi de la reponse : {erreur}"}, status_code=500)

    return JSONResponse({
        "reponse": reponse.get("comment", texte_reponse),
        "date_reponse": reponse.get("updateTime", ""),
    })


@app.post("/avis/supprimer_reponse")
def supprimer_reponse_avis_route(
    request: Request,
    account_id: str = Form(...),
    location_id: str = Form(...),
    review_id: str = Form(...),
    db: Session = Depends(obtenir_session),
):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    client = db.query(models.Client).filter_by(account_id=account_id, location_id=location_id).first()
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id if client else None)
    if not identifiants:
        return JSONResponse({"erreur": "Compte Google non valide pour ce client."}, status_code=400)

    try:
        google_reviews.supprimer_reponse_avis(identifiants, account_id, location_id, review_id)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Erreur lors de la suppression : {erreur}"}, status_code=500)

    return JSONResponse({"ok": True})


# --- Posts multi-fiches (publier/programmer un meme post sur plusieurs clients) --


HEURES_PREREGLEES = {"0830": "08:30", "1230": "12:30", "1830": "18:30"}


def _heure_depuis_formulaire(source, defaut: str = "08:30") -> str:
    """
    Lit le mode d'heure choisi (une des 3 heures prereglees, ou 'personnalise'
    avec heure_h/heure_m) et renvoie une chaine "HH:MM".
    """
    mode = source.get("heure_mode", "0830")
    if mode == "personnalise":
        try:
            heure = int(source.get("heure_h", 8))
            minute = int(source.get("heure_m", 30))
            return f"{heure:02d}:{minute:02d}"
        except ValueError:
            return defaut
    return HEURES_PREREGLEES.get(mode, defaut)


SUFFIXES_NON_VILLE = {"réseaux", "reseaux", "réseaux sociaux", "reseaux sociaux", "social", "rs"}
REGEX_VARIABLE_POST = re.compile(r"\{\s*(ville|marque|nom)\s*\}", re.IGNORECASE)


def variables_fiche(client) -> dict:
    """
    Valeurs des variables d'un post en masse pour une fiche : {ville}, {marque} (nom avant « - ») et {nom} (nom complet).
    La ville est celle enregistree sur la fiche, sinon ce qui suit « - » dans son nom (« GoldUnion - Agen » -> Agen),
    sauf un suffixe comme « Reseaux » ; vide si elle n'est pas reconnaissable.
    """
    nom = (client.nom or "").strip()
    marque, _, suffixe = nom.partition(" - ")
    ville = (getattr(client, "localisation_ville", "") or "").strip()
    if not ville and suffixe.strip() and suffixe.strip().lower() not in SUFFIXES_NON_VILLE:
        ville = suffixe.strip()
    return {"ville": ville, "marque": marque.strip() or nom, "nom": nom}


def appliquer_variables_post(texte: str, variables: dict, francais: bool = False) -> str:
    if francais and variables.get("ville"):                 # « à {ville} » -> « au Mans », « de {ville} » -> « d'Agen »
        texte = villes_francaises.placer_ville(texte or "", variables["ville"])
    return REGEX_VARIABLE_POST.sub(lambda m: variables.get(m.group(1).lower(), m.group(0)), texte or "")


def _clients_json_avec_etiquettes(db: Session) -> str:
    clients = (
        db.query(models.Client)
        .filter(models.Client.account_id != "", models.Client.location_id != "")
        .order_by(models.Client.nom)
        .all()
    )
    return json.dumps([
        {"id": c.id, "nom": c.nom, "etiquette_ids": [e.id for e in c.etiquettes], **variables_fiche(c), "validation": c.dernier_statut_validation or ""} for c in clients
    ]).replace("</", "<\\/")


def _reponse_posts_multi(request: Request, db: Session, erreur: str = None, valeurs: dict = None, code: int = 200):
    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    clients_reference = db.query(models.Client).order_by(models.Client.nom).all()
    return templates.TemplateResponse(
        request,
        "posts_multi.html",
        {
            "etiquettes": etiquettes,
            "clients_json": _clients_json_avec_etiquettes(db),
            "clients_reference": clients_reference,
            "options_appel_action": google_publish.OPTIONS_APPEL_ACTION,
            "types_post": google_publish.TYPES_POST,
            "erreur": erreur,
            "valeurs": valeurs or {
                "titre": "", "texte": "", "prompt_image": "", "image_url": "",
                "type_appel_action": "CALL", "url_appel_action": "",
                "type_post": "STANDARD", "evenement_titre": "",
                "evenement_date_debut": "", "evenement_heure_debut": "",
                "evenement_date_fin": "", "evenement_heure_fin": "",
                "offre_code": "", "offre_url": "", "offre_conditions": "",
            },
        },
        status_code=code,
    )


@app.get("/posts", response_class=HTMLResponse)
def posts_multi_formulaire(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    return _reponse_posts_multi(request, db)


@app.post("/posts/generer_generique")
def generer_post_generique_route(
    request: Request,
    theme: str = Form(""),
    client_reference_id: str = Form(""),
    db: Session = Depends(obtenir_session),
):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    contenu_reference = ""
    if client_reference_id.strip():
        client_reference = db.get(models.Client, int(client_reference_id))
        if client_reference:
            contenu_reference = _contexte_ia_client(client_reference)

    try:
        post_genere = claude_generation.generer_post_generique(theme, contenu_reference)
    except Exception as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=500)

    return JSONResponse(post_genere)


@app.post("/posts/generer_generique_masse")
def generer_posts_generiques_route(
    request: Request,
    theme: str = Form(""),
    client_reference_id: str = Form(""),
    nombre_posts: int = Form(5),
    db: Session = Depends(obtenir_session),
):
    """Variante en lot de /posts/generer_generique : plusieurs propositions parmi lesquelles choisir."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    contenu_reference = ""
    if client_reference_id.strip():
        client_reference = db.get(models.Client, int(client_reference_id))
        if client_reference:
            contenu_reference = _contexte_ia_client(client_reference)

    try:
        posts_generes = claude_generation.generer_posts_generiques(theme, contenu_reference, nombre_posts)
    except Exception as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=500)

    return JSONResponse({"posts": posts_generes})


@app.post("/posts/generer_masse_et_creer_lots")
async def generer_masse_et_creer_lots(request: Request, db: Session = Depends(obtenir_session)):
    """
    Genere plusieurs posts differents avec l'IA et cree un lot (un exemplaire
    par client selectionne, voir creer_posts_multi) pour CHACUN - contrairement
    a /posts/generer_generique_masse (une seule proposition choisie parmi
    plusieurs), ici tous les posts generes sont bien crees et programmables.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    formulaire = await request.form()
    theme = formulaire.get("theme", "").strip()
    client_reference_id = formulaire.get("client_reference_id", "").strip()
    try:
        nombre_posts = int(formulaire.get("nombre_posts", "5"))
    except ValueError:
        nombre_posts = 5
    client_ids = [int(v) for v in formulaire.getlist("client_ids") if v.strip()]

    if not client_ids:
        return _reponse_posts_multi(request, db, erreur="Selectionnez au moins un client.")

    contenu_reference = ""
    if client_reference_id:
        client_reference = db.get(models.Client, int(client_reference_id))
        if client_reference:
            contenu_reference = _contexte_ia_client(client_reference)

    # Dates optionnelles preselectionnees (une par post genere, dans l'ordre) :
    # prereplit le champ de date de TOUS les exemplaires du lot correspondant
    # (un par client selectionne), mais chaque lot reste en BROUILLON - juste
    # un gain de temps a la relecture, pas une programmation automatique.
    dates_brutes = [d for d in formulaire.getlist("dates_prevues")[:nombre_posts]]

    try:
        posts_generes = claude_generation.generer_posts_generiques(theme, contenu_reference, nombre_posts, _dates_publication_choisies(dates_brutes))
    except Exception as erreur:
        return _reponse_posts_multi(request, db, erreur=str(erreur))

    dates_brutes = [d.isoformat() for d in _dates_publication_choisies(dates_brutes)]                  # les dates vont aux posts dans l'ordre chronologique, comme dans la consigne de l'IA
    clients_valides = [db.get(models.Client, cid) for cid in client_ids]
    clients_valides = [c for c in clients_valides if c]

    photos_par_client = {}
    if _photo_auto_demandee(formulaire):              # chaque fiche recoit SES photos : la plus adaptee a chaque post, jamais vue dans ses 10 derniers posts
        contextes = {client.id: photos_posts.preparer(db, client) for client in clients_valides}

        def photos_du_client(identifiant):
            return identifiant, photos_posts.choisir_pour(contextes[identifiant], posts_generes)

        with ThreadPoolExecutor(max_workers=4) as groupe:
            photos_par_client = dict(await run_in_threadpool(lambda: list(groupe.map(photos_du_client, [c for c in contextes if contextes[c]]))))

    lot_ids = []
    for index, post_genere in enumerate(posts_generes):
        date_prevue = None
        if index < len(dates_brutes) and dates_brutes[index].strip():
            try:
                date_prevue = date.fromisoformat(dates_brutes[index].strip())
            except ValueError:
                date_prevue = None
        lot_id = uuid.uuid4().hex[:12]
        for client in clients_valides:
            photos_client = photos_par_client.get(client.id) or []
            db.add(models.Post(
                client_id=client.id,
                titre=post_genere.get("titre", ""),
                texte=post_genere.get("texte", ""),
                prompt_image=post_genere.get("prompt_image", ""),
                image_url=photos_client[index] if index < len(photos_client) else "",
                statut="BROUILLON",
                lot_id=lot_id,
                date_prevue=date_prevue,
            ))
        lot_ids.append(lot_id)
    db.commit()

    return RedirectResponse(f"/posts/lots-generes?lots={','.join(lot_ids)}", status_code=303)


@app.post("/posts/creer_multi")
async def creer_posts_multi(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    formulaire = await request.form()
    titre = formulaire.get("titre", "").strip()
    texte = formulaire.get("texte", "").strip()
    prompt_image = formulaire.get("prompt_image", "")
    image_url = formulaire.get("image_url", "").strip()
    type_appel_action = formulaire.get("type_appel_action", "")
    url_appel_action = formulaire.get("url_appel_action", "").strip()
    type_post = formulaire.get("type_post", "STANDARD")
    evenement_titre = formulaire.get("evenement_titre", "").strip()
    evenement_date_debut_brut = formulaire.get("evenement_date_debut", "").strip()
    evenement_heure_debut = formulaire.get("evenement_heure_debut", "").strip()
    evenement_date_fin_brut = formulaire.get("evenement_date_fin", "").strip()
    evenement_heure_fin = formulaire.get("evenement_heure_fin", "").strip()
    offre_code = formulaire.get("offre_code", "").strip()
    offre_url = formulaire.get("offre_url", "").strip()
    offre_conditions = formulaire.get("offre_conditions", "")
    client_ids = [int(v) for v in formulaire.getlist("client_ids") if v.strip()]
    valeurs = {
        "titre": titre, "texte": texte, "prompt_image": prompt_image, "image_url": image_url,
        "type_appel_action": type_appel_action, "url_appel_action": url_appel_action,
        "type_post": type_post, "evenement_titre": evenement_titre,
        "evenement_date_debut": evenement_date_debut_brut, "evenement_heure_debut": evenement_heure_debut,
        "evenement_date_fin": evenement_date_fin_brut, "evenement_heure_fin": evenement_heure_fin,
        "offre_code": offre_code, "offre_url": offre_url, "offre_conditions": offre_conditions,
    }
    evenement_date_debut = date.fromisoformat(evenement_date_debut_brut) if evenement_date_debut_brut else None
    evenement_date_fin = date.fromisoformat(evenement_date_fin_brut) if evenement_date_fin_brut else None

    fichier_image = formulaire.get("fichier_image")
    if fichier_image is not None and getattr(fichier_image, "filename", ""):
        try:
            octets = await fichier_image.read()
            extension = os.path.splitext(fichier_image.filename)[1] or ".jpg"
            horodatage = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            image_url = ovh_upload.envoyer_octets(octets, f"posts_multi_{horodatage}{extension}")
            valeurs["image_url"] = image_url
        except Exception as erreur:
            return _reponse_posts_multi(
                request, db, erreur=f"Erreur lors du televersement de l'image : {erreur}", valeurs=valeurs
            )

    if not texte:
        return _reponse_posts_multi(request, db, erreur="Le texte du post est obligatoire.", valeurs=valeurs)
    if not client_ids:
        return _reponse_posts_multi(request, db, erreur="Selectionnez au moins un client.", valeurs=valeurs)

    # Variables {ville}, {marque}, {nom} : une fiche sans ville reconnue bloque la creation (jamais de « {ville} »
    # ni de trou dans un post publie) - on liste les fiches concernees.
    champs_avec_variables = " ".join([titre, texte, evenement_titre, offre_conditions, prompt_image])
    if re.search(r"\{\s*ville\s*\}", champs_avec_variables, re.IGNORECASE):
        sans_ville = [
            c.nom for c in (db.get(models.Client, i) for i in client_ids) if c and not variables_fiche(c)["ville"]
        ]
        if sans_ville:
            return _reponse_posts_multi(
                request, db, valeurs=valeurs,
                erreur="Le texte utilise {ville}, mais la ville n'est pas reconnue pour : " + ", ".join(sans_ville[:15])
                + (f" et {len(sans_ville) - 15} autre(s)" if len(sans_ville) > 15 else "")
                + ". Nommez la fiche « Marque - Ville », renseignez sa ville, ou décochez-la.",
            )

    lot_id = uuid.uuid4().hex[:12]
    francais = villes_francaises.semble_francais(champs_avec_variables)
    for client_id in client_ids:
        client = db.get(models.Client, client_id)
        if not client:
            continue
        variables = variables_fiche(client)

        def perso(valeur):
            return appliquer_variables_post(valeur, variables, francais)

        db.add(models.Post(
            client_id=client.id, titre=perso(titre), texte=perso(texte), prompt_image=perso(prompt_image),
            image_url=image_url, type_appel_action=type_appel_action, url_appel_action=url_appel_action,
            type_post=type_post, evenement_titre=perso(evenement_titre),
            evenement_date_debut=evenement_date_debut, evenement_heure_debut=evenement_heure_debut or None,
            evenement_date_fin=evenement_date_fin, evenement_heure_fin=evenement_heure_fin or None,
            offre_code=offre_code, offre_url=offre_url, offre_conditions=perso(offre_conditions),
            statut="BROUILLON", lot_id=lot_id,
        ))
    db.commit()

    return RedirectResponse(f"/posts/lot/{lot_id}", status_code=303)


@app.get("/posts/lot/{lot_id}", response_class=HTMLResponse)
def posts_lot(lot_id: str, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    posts = (
        db.query(models.Post)
        .join(models.Client)
        .filter(models.Post.lot_id == lot_id)
        .order_by(models.Client.nom)
        .all()
    )
    if not posts:
        return HTMLResponse("Lot introuvable.", status_code=404)

    return templates.TemplateResponse(request, "posts_lot.html", {"lot_id": lot_id, "posts": posts})


@app.get("/posts/lots-generes", response_class=HTMLResponse)
def lots_generes(request: Request, lots: str = "", db: Session = Depends(obtenir_session)):
    """
    Page de relecture apres /posts/generer_masse_et_creer_lots : un lot par
    post genere, chacun avec sa propre image/date/heure/CTA a valider
    independamment (les autres exemplaires du meme lot, un par client
    selectionne, suivent automatiquement une fois le lot valide).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    lot_ids = [l.strip() for l in lots.split(",") if l.strip()]
    groupes = []
    ids_clients_du_groupe = set()
    for lot_id in lot_ids:
        posts = db.query(models.Post).filter(models.Post.lot_id == lot_id).all()
        posts_brouillon = [p for p in posts if p.statut == "BROUILLON"]
        if not posts:
            continue
        premier = posts[0]
        groupes.append({
            "lot_id": lot_id,
            "titre": premier.titre,
            "texte": premier.texte,
            "prompt_image": premier.prompt_image,
            "image_url": premier.image_url,
            "statut": premier.statut,
            "date_prevue": premier.date_prevue,
            "nb_fiches": len(posts),
            "en_attente": len(posts_brouillon) > 0,
        })
        ids_clients_du_groupe.update(p.client_id for p in posts)

    clients_du_groupe = (
        db.query(models.Client)
        .filter(models.Client.id.in_(ids_clients_du_groupe))
        .order_by(models.Client.nom)
        .all()
    )

    return templates.TemplateResponse(
        request,
        "posts_lots_generes.html",
        {
            "lots_param": lots,
            "groupes": groupes,
            "clients_du_groupe": clients_du_groupe,
            "options_appel_action": google_publish.OPTIONS_APPEL_ACTION,
        },
    )


def _tous_posts_du_lot(db: Session, lot_id: str) -> list:
    return db.query(models.Post).filter(models.Post.lot_id == lot_id).all()


def _redirection_apres_action_lot(lot_id: str, lots_param: str) -> RedirectResponse:
    parametres = lots_param if lots_param else lot_id
    return RedirectResponse(f"/posts/lots-generes?lots={parametres}#lot-{lot_id}", status_code=303)


@app.post("/posts/lot/{lot_id}/generer_image_masse")
def generer_image_lot(
    lot_id: str, request: Request, lots_param: str = Form(""), db: Session = Depends(obtenir_session)
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    posts = _tous_posts_du_lot(db, lot_id)
    if not posts:
        return HTMLResponse("Lot introuvable.", status_code=404)
    if not posts[0].prompt_image.strip():
        return HTMLResponse("Aucun prompt image renseigne pour ce lot.", status_code=400)

    try:
        octets_image = gemini_images.generer_image(posts[0].prompt_image)
        horodatage = datetime.now().strftime("%Y%m%d_%H%M%S")
        nom_fichier = f"lot_{lot_id}_{horodatage}.png"
        url_publique = ovh_upload.envoyer_octets(octets_image, nom_fichier)
    except Exception as erreur:
        return HTMLResponse(f"Erreur lors de la generation de l'image : {erreur}", status_code=500)

    for post in posts:
        post.image_url = url_publique
    db.commit()

    return _redirection_apres_action_lot(lot_id, lots_param)


NB_MAX_REFERENCES_LOT = 10          # Gemini accepte 14 images de reference au maximum
NB_MAX_FICHIERS_REFERENCE_LOT = 8
# Options du visuel permises avec des photos d'ambiance : pas de « mots voulus » dans l'image, ni de couleurs de marque, ni de « qui apparait » (voir _generer_image_ia_pour_client) ;
# « prudent » : aucun texte ni logo dans l'image, avec controle automatique (sinon, texte et logos sont permis)
CLES_OPTIONS_AMBIANCE = ("type", "illustration", "cadrage", "decor", "lumiere", "varier", "prudent", "distribution")
def _securite_image(options: dict) -> str:
    """« prudent » si la case du mode prudent est cochee (aucun texte ni logo, avec controle automatique), « libre » sinon."""
    return "prudent" if isinstance(options, dict) and options.get("prudent") is True else "libre"



@app.post("/posts/lot/{lot_id}/generer_image_ia")
async def generer_image_lot_ia(lot_id: str, request: Request, db: Session = Depends(obtenir_session)):
    """
    Image IA d'un lot de posts (la meme image pour toutes les fiches du lot), avec les options du visuel et des photos de reference. Formulaire :
    options (JSON : type, illustration, cadrage, decor, lumiere, varier), client_reference_id (client dont on reprend les photos de reference et un echantillon
    de sa bibliotheque d'ambiance), fichiers (captures ou photos importees pour cette image), prompt_image (description de l'image souhaitee, facultative). Avec des photos de reference, elles montrent plusieurs agences d'une meme marque :
    seule leur ambiance est reprise, et l'image ne contient jamais de logo, d'enseigne, de texte ni de vraie personne (voir gemini_images.INSTRUCTION_AGENCES).
    Format 4:3, celui d'un post Google. En cas de succes, l'image devient celle de tous les posts du lot.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    posts = _tous_posts_du_lot(db, lot_id)
    if not posts:
        return JSONResponse({"erreur": "Lot introuvable."}, status_code=404)

    formulaire = await request.form()
    try:
        options = json.loads(str(formulaire.get("options") or "{}"))
    except ValueError:
        options = {}
    # Dans un lot : pas de texte dans l'image, pas de « couleurs du client » (le lot concerne plusieurs fiches), pas de « qui apparait »
    options = {cle: valeur for cle, valeur in (options if isinstance(options, dict) else {}).items() if cle in CLES_OPTIONS_AMBIANCE}

    references = []
    identifiant_reference = str(formulaire.get("client_reference_id") or "").strip()
    if identifiant_reference:
        client_reference = db.get(models.Client, int(identifiant_reference)) if identifiant_reference.isdigit() else None
        if not client_reference or not (client_reference.photos_reference or client_reference.photos_ambiance):
            return JSONResponse({"erreur": "Cette fiche n'a pas de photos : chargez-les dans sa page (photos de reference ou bibliotheque d'ambiance), ou importez une capture ici."}, status_code=400)
        references = await run_in_threadpool(_references_ambiance, client_reference)
        if not references:
            return JSONResponse({"erreur": "Impossible de recuperer les photos de reference de cette fiche."}, status_code=500)
    fichiers = [f for f in formulaire.getlist("fichiers") if hasattr(f, "read")]
    if len(fichiers) > NB_MAX_FICHIERS_REFERENCE_LOT:
        return JSONResponse({"erreur": f"{NB_MAX_FICHIERS_REFERENCE_LOT} images de reference au maximum."}, status_code=400)
    for fichier in fichiers:
        octets = await fichier.read()
        if len(octets) > 12 * 1024 * 1024:
            return JSONResponse({"erreur": "Image de reference trop lourde (12 Mo maximum)."}, status_code=400)
        try:
            references.append(_jpeg_normalise(octets, 1536))
        except ValueError as erreur:
            return JSONResponse({"erreur": f"Image de reference refusee : {erreur}"}, status_code=400)
    references = references[:NB_MAX_REFERENCES_LOT]
    if references:
        options["personnes"] = "lieu_reference"

    premier = posts[0]
    description = " ".join(str(formulaire.get("prompt_image") or "").split())[:600]           # l'image que tu veux ; sinon, celle que l'IA a prevue avec le post
    donnees = {"prompt_image": description or premier.prompt_image, "texte_post": premier.texte, "inclure_reference": bool(references), "options": options}
    client = db.get(models.Client, premier.client_id)
    charge, code = await _generer_image_ia_pour_client(
        db, client, donnees, "4:3", f"lot-{lot_id}-ia", references=references or None, agences=bool(references), securite=_securite_image(options),
    )
    if code == 200:
        for post in posts:
            post.image_url = charge["url"]
        db.commit()
    return JSONResponse(charge, status_code=code)


@app.post("/posts/lot/{lot_id}/televerser_image_masse")
async def televerser_image_lot(
    lot_id: str, request: Request, db: Session = Depends(obtenir_session)
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    formulaire = await request.form()
    lots_param = formulaire.get("lots_param", "")
    fichier = formulaire.get("fichier")

    posts = _tous_posts_du_lot(db, lot_id)
    if not posts:
        return HTMLResponse("Lot introuvable.", status_code=404)
    if fichier is None or not getattr(fichier, "filename", ""):
        return HTMLResponse("Aucun fichier fourni.", status_code=400)

    try:
        octets = await fichier.read()
        extension = os.path.splitext(fichier.filename)[1] or ".jpg"
        horodatage = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        url_publique = ovh_upload.envoyer_octets(octets, f"lot_{lot_id}_{horodatage}{extension}")
    except Exception as erreur:
        return HTMLResponse(f"Erreur lors du televersement : {erreur}", status_code=500)

    for post in posts:
        post.image_url = url_publique
    db.commit()

    return _redirection_apres_action_lot(lot_id, lots_param)


@app.post("/posts/lot/{lot_id}/choisir_image_fiche_masse")
def choisir_image_fiche_lot(
    lot_id: str, request: Request, image_url: str = Form(...), lots_param: str = Form(""),
    db: Session = Depends(obtenir_session),
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    posts = _tous_posts_du_lot(db, lot_id)
    if not posts:
        return HTMLResponse("Lot introuvable.", status_code=404)

    for post in posts:
        post.image_url = image_url
    db.commit()

    return _redirection_apres_action_lot(lot_id, lots_param)


@app.get("/posts/lots-generes/photos-client/{client_id}")
def photos_client_pour_lot(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Chargement a la demande des photos d'UN client du groupe (JSON), pour eviter d'interroger l'API Google pour chaque client du groupe au chargement de la page."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    try:
        photos = _photos_pour_client(db, client)
    except Exception as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=500)

    return JSONResponse({"photos": photos})


@app.post("/posts/lot/{lot_id}/statut_rapide_masse")
async def statut_rapide_lot(lot_id: str, request: Request, db: Session = Depends(obtenir_session)):
    """
    Equivalent, pour un lot genere en masse, de /posts/{post_id}/statut_rapide :
    valide (avec date/heure/CTA) ou rejette d'un coup tous les exemplaires du
    lot (un par client selectionne), sans passer par chaque post individuellement.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    posts = _tous_posts_du_lot(db, lot_id)
    if not posts:
        return HTMLResponse("Lot introuvable.", status_code=404)

    formulaire = await request.form()
    statut = formulaire.get("statut", "")
    if statut not in ("A_PUBLIER", "IGNORE"):
        return HTMLResponse("Statut invalide.", status_code=400)

    for post in posts:
        post.statut = statut
        if statut == "A_PUBLIER":
            date_prevue = formulaire.get("date_prevue", "")
            post.date_prevue = date.fromisoformat(date_prevue) if date_prevue.strip() else None
            post.heure_prevue = _heure_depuis_formulaire(formulaire)
            type_appel_action = formulaire.get("type_appel_action", "")
            post.type_appel_action = type_appel_action
            post.url_appel_action = (
                formulaire.get("url_appel_action", "").strip()
                if type_appel_action and type_appel_action != "CALL"
                else ""
            )
    db.commit()

    return _redirection_apres_action_lot(lot_id, formulaire.get("lots_param", ""))


@app.post("/posts/lot/{lot_id}/programmer")
def programmer_lot_posts(
    lot_id: str,
    request: Request,
    date_prevue: str = Form(...),
    heure_mode: str = Form("0830"),
    heure_h: str = Form(""),
    heure_m: str = Form(""),
    db: Session = Depends(obtenir_session),
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    try:
        date_programmee = date.fromisoformat(date_prevue)
    except ValueError:
        return HTMLResponse("Date invalide.", status_code=400)

    heure_programmee = _heure_depuis_formulaire({"heure_mode": heure_mode, "heure_h": heure_h, "heure_m": heure_m})

    db.query(models.Post).filter(
        models.Post.lot_id == lot_id, models.Post.statut == "BROUILLON"
    ).update({"statut": "A_PUBLIER", "date_prevue": date_programmee, "heure_prevue": heure_programmee})
    db.commit()

    return RedirectResponse(f"/posts/lot/{lot_id}", status_code=303)


# --- Liste et gestion des clients -----------------------------------------


def _plage_mois_prochain() -> tuple[date, date]:
    aujourdhui = date.today()
    if aujourdhui.month == 12:
        annee, mois = aujourdhui.year + 1, 1
    else:
        annee, mois = aujourdhui.year, aujourdhui.month + 1
    premier_jour = date(annee, mois, 1)
    dernier_jour = date(annee, mois, calendar.monthrange(annee, mois)[1])
    return premier_jour, dernier_jour


@app.get("/manifest.webmanifest")
def manifeste_application():
    """Manifeste de l'application installable sur l'ecran d'accueil du telephone (public : le navigateur le lit avant toute connexion)."""
    return JSONResponse({
        "name": "Fiche Locale", "short_name": "Fiche Locale", "description": "Gestion des fiches Google et de la communication de vos clients.",
        "id": "/", "start_url": "/accueil", "scope": "/", "display": "standalone", "orientation": "portrait",
        "background_color": "#0b0c11", "theme_color": "#14161f", "lang": "fr",
        "icons": [
            {"src": "/static/app-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/static/app-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/static/app-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Publier", "url": "/publication-multi"},
            {"name": "Prompteur", "url": "/prompteur/"},
            {"name": "Alertes", "url": "/alertes"},
        ],
    }, media_type="application/manifest+json")


JOURS_ALERTE_INSTAGRAM = 5     # le jeton est renouvele chaque jour des 10 jours avant l'expiration : a moins de 5 jours, le renouvellement echoue (connexion invalidee)


def _comptes_instagram_a_reconnecter(db: Session) -> list:
    """Comptes Instagram dont la connexion expire bientot (ou a expire) : le renouvellement automatique n'a pas pu se faire, il faut les reconnecter."""
    limite = datetime.utcnow() + timedelta(days=JOURS_ALERTE_INSTAGRAM)
    return db.query(models.CompteInstagram).filter(models.CompteInstagram.expire_le.isnot(None), models.CompteInstagram.expire_le <= limite).order_by(models.CompteInstagram.expire_le).all()


def _a_faire_aujourdhui(db: Session, ids_clients: set, nb_sans_post: int) -> list:
    """Ce qui demande une action (comptes, liens, nombre) : sert la carte « A faire » du haut de la liste des clients."""
    aujourdhui = date.today()
    depuis = aujourdhui - timedelta(days=14)
    posts = db.query(models.Post).filter(models.Post.client_id.in_(ids_clients)) if ids_clients else None

    def compter(statut: str, debut: date, fin: date = None) -> int:
        if posts is None:
            return 0
        requete = posts.filter(models.Post.statut == statut, models.Post.date_prevue >= debut)
        return (requete.filter(models.Post.date_prevue <= fin) if fin else requete).count()

    elements = []
    echecs = compter("ECHEC_PUBLICATION", depuis)
    if echecs:
        elements.append({"icone": "⚠️", "ton": "danger", "texte": f"{echecs} publication{'s' if echecs > 1 else ''} en échec (14 derniers jours)", "lien": "/historique?filtre=echecs"})
    rejetes = compter("PUBLIE_REJECTED", depuis)
    if rejetes:
        elements.append({"icone": "🚫", "ton": "danger", "texte": f"{rejetes} post{'s' if rejetes > 1 else ''} refusé{'s' if rejetes > 1 else ''} par Google (14 derniers jours)", "lien": "/historique?filtre=refuses"})
    echecs_reseaux = len(_echecs_reseaux_sociaux(db, set(ids_clients or [])))
    if echecs_reseaux:
        elements.append({"icone": "⚠️", "ton": "danger", "texte": f"{echecs_reseaux} publication{'s' if echecs_reseaux > 1 else ''} Facebook / Instagram / LinkedIn en échec (14 derniers jours)", "lien": "/historique?filtre=reseaux"})
    a_reconnecter = _comptes_instagram_a_reconnecter(db)
    if a_reconnecter:
        elements.append({"icone": "🔑", "ton": "danger", "texte": f"{len(a_reconnecter)} compte{'s' if len(a_reconnecter) > 1 else ''} Instagram à reconnecter ({', '.join('@' + c.libelle for c in a_reconnecter[:3])}{'…' if len(a_reconnecter) > 3 else ''})", "lien": "/instagram/comptes"})
    suspects = _nb_changements_suspects()
    if suspects:
        elements.append({"icone": "🔔", "ton": "attention", "texte": f"{suspects} changement{'s' if suspects > 1 else ''} suspect{'s' if suspects > 1 else ''} à valider", "lien": "/alertes"})
    if nb_sans_post:
        elements.append({"icone": "📅", "ton": "attention", "texte": f"{nb_sans_post} client{'s' if nb_sans_post > 1 else ''} sans post programmé le mois prochain", "lien": "#filtre-sans-post"})
    programmes = compter("A_PUBLIER", aujourdhui, aujourdhui + timedelta(days=6))
    if programmes:
        elements.append({"icone": "🗓️", "ton": "info", "texte": f"{programmes} post{'s' if programmes > 1 else ''} programmé{'s' if programmes > 1 else ''} dans les 7 prochains jours", "lien": "/recaps"})
    return elements


@app.get("/", response_class=HTMLResponse)
def liste_clients(request: Request, etiquette_id: int = None, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        # Page d'accueil publique (sans connexion) decrivant l'outil - requise
        # par la validation du branding Google (ecran de consentement OAuth) :
        # la page d'accueil doit rester consultable sans se connecter et
        # expliquer l'objet de l'application.
        return templates.TemplateResponse(request, "accueil.html", {})

    espace, clients = _resoudre_espace_et_clients(db, etiquette_id)
    # Favoris en tete (voir Client.favori_publication_multi, meme etoile que
    # /publication-multi) sans toucher au tri de _resoudre_espace_et_clients,
    # partage avec d'autres pages (avis, alertes, export) qui n'en ont pas besoin.
    clients = sorted(clients, key=lambda c: (not c.favori_publication_multi, c.nom))

    ids_avec_connaissance = {
        client_id
        for (client_id,) in db.query(models.DocumentConnaissance.client_id).distinct().all()
    }

    # Fiches sans aucun post programme (A_PUBLIER) sur le mois qui suit le
    # mois en cours - seules les fiches reellement liees a Google sont
    # concernees, une fiche non associee ne pouvant de toute facon rien
    # publier.
    debut_mois_prochain, fin_mois_prochain = _plage_mois_prochain()
    ids_clients_avec_fiche = {c.id for c in clients if c.account_id and c.location_id}
    ids_avec_post_mois_prochain = {
        client_id
        for (client_id,) in db.query(models.Post.client_id).filter(
            models.Post.client_id.in_(ids_clients_avec_fiche),
            models.Post.statut == "A_PUBLIER",
            models.Post.date_prevue >= debut_mois_prochain,
            models.Post.date_prevue <= fin_mois_prochain,
        ).distinct().all()
    }
    ids_alerte_desactivee = {c.id for c in clients if c.alerte_posts_desactivee}
    ids_sans_post_mois_prochain = ids_clients_avec_fiche - ids_avec_post_mois_prochain - ids_alerte_desactivee

    return templates.TemplateResponse(
        request,
        "clients_liste.html",
        {
            "clients": clients,
            "ids_alerte_desactivee": ids_alerte_desactivee & ids_clients_avec_fiche,
            "google_connecte": google_oauth.google_est_connecte(db),
            "ids_avec_connaissance": ids_avec_connaissance,
            "nb_sans_email": sum(1 for c in clients if not c.email),
            "nb_sans_prenom": sum(1 for c in clients if not c.prenom),
            "nb_sans_connaissance": sum(1 for c in clients if c.id not in ids_avec_connaissance),
            "ids_sans_post_mois_prochain": ids_sans_post_mois_prochain,
            "nb_sans_post_mois_prochain": len(ids_sans_post_mois_prochain),
            "a_faire": _a_faire_aujourdhui(db, {c.id for c in clients}, len(ids_sans_post_mois_prochain)),
            "espace": espace,
            "reseaux_disponibles": {c.id: _reseaux_disponibles_client(c) for c in clients},
        },
    )


@app.get("/clients/export.xlsx")
def exporter_clients_excel(request: Request, etiquette_id: int = None, db: Session = Depends(obtenir_session)):
    """
    Export Excel des clients (accueil, ou un seul espace si etiquette_id est
    fourni) avec les donnees disponibles gratuitement via les API Google deja
    utilisees ailleurs dans la plateforme - jamais de donnee payante
    (positions/DataForSEO). Peut prendre un moment sur beaucoup de fiches (3
    appels Google par fiche), comme le rapport PDF ou le bilan.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    espace, clients = _resoudre_espace_et_clients(db, etiquette_id)

    octets = export_clients_excel.generer_export(db, clients)
    nom_fichier = _nom_fichier_export_clients(espace)
    return Response(
        content=octets,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nom_fichier}"'},
    )


def _nom_fichier_export_clients(espace) -> str:
    suffixe = espace.nom.replace(" ", "_") if espace else "tous"
    return f"clients_{suffixe}_{date.today().isoformat()}.xlsx"


@app.post("/clients/export/lancer")
def lancer_export_clients(request: Request, etiquette_id: int = None, db: Session = Depends(obtenir_session)):
    """
    Demarre l'export Excel des clients en tache de fond (lecture de Google en parallele) et renvoie son identifiant : sur 130 fiches ou
    plus, une seule requete depasserait le delai de l'hebergeur. L'avancement se suit avec /clients/export/{id}/etat.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    espace, clients = _resoudre_espace_et_clients(db, etiquette_id)
    if not clients:
        return JSONResponse({"erreur": "Aucun client à exporter."}, status_code=400)
    return JSONResponse({"id": export_clients_excel.lancer(db, clients, _nom_fichier_export_clients(espace))})


@app.get("/clients/export/{identifiant}/etat")
def etat_export_clients(identifiant: str, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    etat = export_clients_excel.etat_tache(identifiant)
    if etat is None:
        return JSONResponse({"erreur": "Export introuvable (le serveur a peut-être redémarré) : relancez-le."}, status_code=404)
    return JSONResponse(etat)


@app.get("/clients/export/{identifiant}/fichier")
def fichier_export_clients(identifiant: str, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    resultat = export_clients_excel.fichier_tache(identifiant)
    if not resultat:
        return JSONResponse({"erreur": "Fichier indisponible : relancez l'export."}, status_code=404)
    octets, nom_fichier = resultat
    return Response(
        content=octets,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nom_fichier}"'},
    )


# Seuil d'inactivite (en jours) au-dela duquel une fiche sans nouveau post
# publie (via cette plateforme) remonte dans les alertes.
SEUIL_INACTIVITE_POSTS_JOURS = 30

LIBELLES_STATUT_VALIDATION = {
    "valide": "Validée",
    "non_valide": "Non validée (en attente Google)",
    "inaccessible": "Inaccessible (suspension probable)",
}


@app.get("/alertes", response_class=HTMLResponse)
def alertes(request: Request, etiquette_id: int = None, db: Session = Depends(obtenir_session)):
    """
    Tableau de bord regroupant deux signaux gratuits (pas d'appel DataForSEO
    payant ici) : fiches sans post recent publie via la plateforme, et avis
    negatifs sans reponse (ces derniers sont charges cote navigateur, comme
    sur la page Avis, pour ne pas bloquer le chargement de la page le temps
    d'interroger l'API Google pour chaque client).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    espace = db.get(models.Etiquette, etiquette_id) if etiquette_id else None
    if espace:
        base = db.query(models.Client).filter(models.Client.etiquettes.any(models.Etiquette.id == espace.id))
    else:
        base = _query_clients_non_isoles(db)

    # Le badge global (barre laterale) compte les alertes de tous les
    # clients, y compris ceux d'un espace isole (exclus de cette page - voir
    # _query_clients_non_isoles). Sur la vue globale, on pointe explicitement
    # vers ces espaces plutot que de laisser un ecart badge/page inexplique.
    alertes_espaces_isoles = []
    if not espace:
        for etiquette_isolee in db.query(models.Etiquette).filter(models.Etiquette.isolee == True).all():  # noqa: E712
            ids_clients_espace = [
                c.id for c in db.query(models.Client.id)
                .filter(models.Client.etiquettes.any(models.Etiquette.id == etiquette_isolee.id))
                .all()
            ]
            if not ids_clients_espace:
                continue
            nb = (
                db.query(models.AlerteProtectionFiche)
                .filter(models.AlerteProtectionFiche.client_id.in_(ids_clients_espace), models.AlerteProtectionFiche.traite_le.is_(None))
                .count()
                + db.query(models.AlerteStatutFiche)
                .filter(models.AlerteStatutFiche.client_id.in_(ids_clients_espace), models.AlerteStatutFiche.traite_le.is_(None))
                .count()
            )
            if nb:
                alertes_espaces_isoles.append({"etiquette": etiquette_isolee, "nb": nb})
    clients_avec_fiche = [
        c for c in base.order_by(models.Client.nom).all()
        if c.account_id and c.location_id
    ]

    derniers_posts = dict(
        db.query(models.Post.client_id, func.max(models.EvenementPublication.horodatage))
        .join(models.EvenementPublication, models.EvenementPublication.post_id == models.Post.id)
        .filter(models.EvenementPublication.etat == "LIVE")
        .group_by(models.Post.client_id)
        .all()
    )

    seuil = datetime.utcnow() - timedelta(days=SEUIL_INACTIVITE_POSTS_JOURS)
    clients_inactifs = []
    for client in clients_avec_fiche:
        dernier = derniers_posts.get(client.id)
        if not dernier or dernier < seuil:
            clients_inactifs.append({
                "client": client,
                "nb_jours": (datetime.utcnow() - dernier).days if dernier else None,
            })
    # Les plus preoccupants en premier : jamais publie, puis les plus anciens.
    clients_inactifs.sort(key=lambda c: c["nb_jours"] if c["nb_jours"] is not None else float("inf"), reverse=True)

    changements_suspects = (
        db.query(models.AlerteProtectionFiche)
        .join(models.Client, models.AlerteProtectionFiche.client_id == models.Client.id)
        .filter(
            models.AlerteProtectionFiche.client_id.in_([c.id for c in clients_avec_fiche]),
            models.AlerteProtectionFiche.traite_le.is_(None),
        )
        .order_by(models.AlerteProtectionFiche.detecte_le.desc())
        .all()
    )
    nb_sans_protection = sum(1 for c in clients_avec_fiche if not c.protection_fiche_active)

    changements_statut = (
        db.query(models.AlerteStatutFiche)
        .join(models.Client, models.AlerteStatutFiche.client_id == models.Client.id)
        .filter(
            models.AlerteStatutFiche.client_id.in_([c.id for c in clients_avec_fiche]),
            models.AlerteStatutFiche.traite_le.is_(None),
        )
        .order_by(models.AlerteStatutFiche.detecte_le.desc())
        .all()
    )

    return templates.TemplateResponse(
        request,
        "alertes.html",
        {
            "clients_json": json.dumps(
                [{"id": c.id, "nom": c.nom} for c in clients_avec_fiche]
            ).replace("</", "<\\/"),
            "clients_inactifs": clients_inactifs,
            "seuil_inactivite_jours": SEUIL_INACTIVITE_POSTS_JOURS,
            "nb_sans_protection": nb_sans_protection,
            "espace": espace,
            "changements_suspects": changements_suspects,
            "changements_statut": changements_statut,
            "libelles_statut_validation": LIBELLES_STATUT_VALIDATION,
            "alertes_espaces_isoles": alertes_espaces_isoles,
        },
    )


@app.post("/alertes/statut/{alerte_id}/vu")
def marquer_alerte_statut_vue(alerte_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Marque une alerte de changement de statut comme vue - purement informatif, aucune ecriture sur Google."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    alerte = db.get(models.AlerteStatutFiche, alerte_id)
    if alerte and alerte.traite_le is None:
        alerte.traite_le = datetime.utcnow()
        db.commit()
    return RedirectResponse("/alertes", status_code=303)


@app.post("/alertes/protection/{alerte_id}/restaurer")
def restaurer_alerte_protection(alerte_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Remet le champ concerne a la valeur de reference sur la fiche Google (ecriture reelle)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    alerte = db.get(models.AlerteProtectionFiche, alerte_id)
    if not alerte or alerte.traite_le is not None:
        return RedirectResponse("/alertes", status_code=303)

    client = alerte.client
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id) if client else None
    if not client or not identifiants:
        return RedirectResponse("/alertes", status_code=303)

    valeur_reference = {
        "titre": client.protection_titre_ref,
        "telephone": client.protection_telephone_ref,
        "categorie": client.protection_categorie_id_ref,
        "statut": client.protection_statut_ref,
    }.get(alerte.champ)

    try:
        google_location.restaurer_champ_protege(
            identifiants, client.location_id, alerte.champ,
            valeur_reference, client.protection_categorie_nom_ref,
        )
    except Exception:
        # L'alerte reste en attente (non marquee traitee) : Jonathan peut reessayer.
        return RedirectResponse("/alertes", status_code=303)

    alerte.traite_le = datetime.utcnow()
    alerte.action = "RESTAURE"
    db.commit()
    return RedirectResponse("/alertes", status_code=303)


@app.post("/alertes/protection/{alerte_id}/ignorer")
def ignorer_alerte_protection(alerte_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Accepte le changement detecte comme nouvelle reference (relit la fiche pour l'etat le plus a jour)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    alerte = db.get(models.AlerteProtectionFiche, alerte_id)
    if not alerte or alerte.traite_le is not None:
        return RedirectResponse("/alertes", status_code=303)

    client = alerte.client
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id) if client else None
    if client and identifiants:
        try:
            infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
            valeurs = google_location.valeurs_protegees(infos)
            if alerte.champ == "titre":
                client.protection_titre_ref = valeurs["titre"]
            elif alerte.champ == "telephone":
                client.protection_telephone_ref = valeurs["telephone"]
            elif alerte.champ == "categorie":
                client.protection_categorie_id_ref = valeurs["categorie_id"]
                client.protection_categorie_nom_ref = valeurs["categorie_nom"]
            elif alerte.champ == "statut":
                client.protection_statut_ref = valeurs["statut_ouvert"]
        except Exception:
            pass  # la reference n'est pas mise a jour, mais l'alerte est quand meme classee

    alerte.traite_le = datetime.utcnow()
    alerte.action = "IGNORE"
    db.commit()
    return RedirectResponse("/alertes", status_code=303)


@app.post("/alertes/protection/{alerte_id}/masquer")
def masquer_alerte_protection(alerte_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Retire l'alerte de la liste sans rien changer (ni ecriture sur Google, ni
    mise a jour de la reference) - pour un cas que Jonathan ne veut pas
    traiter maintenant. La reference restant inchangee, si l'ecart persiste
    encore le lendemain, verifier_protection_fiches la re-signalera.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    alerte = db.get(models.AlerteProtectionFiche, alerte_id)
    if alerte and alerte.traite_le is None:
        alerte.traite_le = datetime.utcnow()
        alerte.action = "MASQUE"
        db.commit()
    return RedirectResponse("/alertes", status_code=303)


@app.get("/clients/nouveau", response_class=HTMLResponse)
def nouveau_client_formulaire(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    google_connecte = google_oauth.google_est_connecte(db)
    fiches = _fiches_google_non_liees(db) if google_connecte else []

    return templates.TemplateResponse(
        request,
        "client_nouveau.html",
        {
            "fiches": fiches,
            "google_connecte": google_connecte,
            "erreur": None,
            "toutes_etiquettes_json": _toutes_etiquettes_json(db),
        },
    )


@app.post("/clients/nouveau")
def creer_client(
    request: Request,
    nom: str = Form(...),
    contenu_site: str = Form(""),
    consignes_avis: str = Form(""),
    fiche_google: str = Form(""),
    adresse_site: str = Form(""),
    etiquettes: list[str] = Form(default=[]),
    fichiers: list[UploadFile] = File(default=[]),
    db: Session = Depends(obtenir_session),
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte_google_id, _, reste = fiche_google.partition("|")
    account_id, _, location_id = reste.partition("|")

    client = models.Client(
        nom=nom.strip(),
        contenu_site=contenu_site,
        consignes_avis=consignes_avis,
        account_id=account_id,
        location_id=location_id,
        compte_google_id=int(compte_google_id) if compte_google_id else None,
    )
    client.etiquettes = _obtenir_ou_creer_etiquettes(db, etiquettes)
    db.add(client)
    db.commit()

    # Base de connaissances renseignee des la creation : on cree quand meme le
    # client si un document echoue a l'extraction, l'erreur est juste affichee
    # sur sa fiche (comme un ajout de document classique).
    erreurs_documents = []
    for fichier in fichiers:
        if not fichier.filename:
            continue
        try:
            octets = fichier.file.read()
            texte_extrait = documents.extraire_texte(fichier.filename, octets)
        except Exception as erreur:
            erreurs_documents.append(f"{fichier.filename} : {erreur}")
            continue
        db.add(models.DocumentConnaissance(
            client_id=client.id, nom_fichier=fichier.filename, texte_extrait=texte_extrait,
        ))
    db.commit()

    # Adresse du site renseignee : son texte est importe tout de suite (le client est cree meme si le site est illisible : l'erreur est affichee sur sa fiche).
    import_site_fait = None
    if adresse_site.strip():
        try:
            import_site_fait = _importer_site_dans_base(db, client, adresse_site.strip())
        except Exception as erreur:
            erreurs_documents.append(f"Site web : {erreur}")

    if erreurs_documents:
        client = db.get(models.Client, client.id)
        return _reponse_detail_client(request, db, client, erreur_document=" ; ".join(erreurs_documents), code=200)

    if import_site_fait:       # le site vient d'etre lu : on montre tout de suite ce qui a ete retenu
        return RedirectResponse(f"/clients/{client.id}/documents/{import_site_fait['document_id']}?import_fait=1&vides={import_site_fait['vides']}", status_code=303)
    return RedirectResponse(f"/clients/{client.id}", status_code=303)


def _fiches_google_non_liees(db: Session) -> list[dict]:
    """Fiches Google (tous comptes connectes confondus) pas encore associees a un client."""
    comptes_avec_identifiants = [
        (compte.id, compte.libelle, google_oauth.obtenir_identifiants(db, compte.id))
        for compte in google_oauth.lister_comptes(db)
    ]
    comptes_avec_identifiants = [c for c in comptes_avec_identifiants if c[2] is not None]
    fiches = google_business.lister_fiches_multi_comptes(comptes_avec_identifiants)

    fiches_deja_liees = {
        (c.compte_google_id, c.account_id, c.location_id)
        for c in db.query(models.Client).filter(models.Client.location_id != "").all()
    }
    fiches = [
        f for f in fiches
        if (f["compte_google_id"], f["account_id"], f["location_id"]) not in fiches_deja_liees
    ]
    fiches.sort(key=lambda f: f["nom_fiche"].lower())
    return fiches


def _query_clients_non_isoles(db: Session):
    """
    Clients n'appartenant a aucune etiquette marquee "isolee" (espace separe,
    voir /espaces) - c'est la base des vues generales (accueil, avis,
    alertes) quand aucun ?etiquette=... n'est demande explicitement.
    """
    return db.query(models.Client).filter(~models.Client.etiquettes.any(models.Etiquette.isolee == True))  # noqa: E712


def _resoudre_espace_et_clients(db: Session, etiquette_id: int):
    """
    Utilise par les vues qui existent en version globale (clients non isoles)
    et en version scopee a un espace (?etiquette_id=...) : accueil, avis,
    alertes, export Excel. Renvoie (espace|None, clients tries par nom).
    """
    espace = db.get(models.Etiquette, etiquette_id) if etiquette_id else None
    if espace:
        clients = (
            db.query(models.Client)
            .filter(models.Client.etiquettes.any(models.Etiquette.id == espace.id))
            .order_by(models.Client.nom)
            .all()
        )
    else:
        clients = _query_clients_non_isoles(db).order_by(models.Client.nom).all()
    return espace, clients


def _toutes_etiquettes_json(db: Session) -> str:
    return json.dumps(
        [e.nom for e in db.query(models.Etiquette).order_by(models.Etiquette.nom).all()]
    ).replace("</", "<\\/")


@app.get("/clients/import-masse", response_class=HTMLResponse)
def import_masse_formulaire(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    google_connecte = google_oauth.google_est_connecte(db)
    fiches = _fiches_google_non_liees(db) if google_connecte else []

    return templates.TemplateResponse(
        request,
        "clients_import_masse.html",
        {
            "fiches": fiches,
            "google_connecte": google_connecte,
            "resultats": None,
            "toutes_etiquettes_json": _toutes_etiquettes_json(db),
        },
    )


@app.post("/clients/import-masse")
async def creer_clients_masse(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    formulaire = await request.form()
    contenu_site = formulaire.get("contenu_site", "")
    consignes_avis = formulaire.get("consignes_avis", "")
    selection = [v.strip() for v in formulaire.getlist("selection") if v.strip()]
    # Memes etiquettes appliquees a tous les clients crees dans ce lot (voir
    # _obtenir_ou_creer_etiquettes, deja utilise par la modification d'un
    # client) : resolues une seule fois plutot qu'une fois par client.
    etiquettes_lot = _obtenir_ou_creer_etiquettes(db, formulaire.getlist("etiquettes"))

    # Le meme document est joint a chaque client cree : on extrait son texte
    # une seule fois plutot que de refaire l'extraction pour chacun.
    documents_extraits = []
    erreurs_documents = []
    for fichier in formulaire.getlist("fichiers"):
        if not getattr(fichier, "filename", ""):
            continue
        try:
            octets = await fichier.read()
            texte_extrait = documents.extraire_texte(fichier.filename, octets)
            documents_extraits.append((fichier.filename, texte_extrait))
        except Exception as erreur:
            erreurs_documents.append(f"{fichier.filename} : {erreur}")

    fiches_deja_liees = {
        (c.compte_google_id, c.account_id, c.location_id)
        for c in db.query(models.Client).filter(models.Client.location_id != "").all()
    }

    details_ignores = list(erreurs_documents)
    nb_crees = 0
    for cle in selection:
        compte_google_id_brut, _, reste = cle.partition("|")
        account_id, _, location_id = reste.partition("|")
        compte_google_id = int(compte_google_id_brut) if compte_google_id_brut else None

        if (compte_google_id, account_id, location_id) in fiches_deja_liees:
            details_ignores.append(f"{formulaire.get(f'nom__{cle}', cle)} : déjà associée à un client.")
            continue

        nom = formulaire.get(f"nom__{cle}", "").strip()
        if not nom:
            details_ignores.append(f"{cle} : nom vide.")
            continue

        client = models.Client(
            nom=nom, contenu_site=contenu_site, consignes_avis=consignes_avis,
            account_id=account_id, location_id=location_id, compte_google_id=compte_google_id,
        )
        client.etiquettes = etiquettes_lot
        db.add(client)
        db.flush()

        for nom_fichier, texte_extrait in documents_extraits:
            db.add(models.DocumentConnaissance(
                client_id=client.id, nom_fichier=nom_fichier, texte_extrait=texte_extrait,
            ))

        fiches_deja_liees.add((compte_google_id, account_id, location_id))
        nb_crees += 1

    db.commit()

    google_connecte = google_oauth.google_est_connecte(db)
    fiches = _fiches_google_non_liees(db) if google_connecte else []

    return templates.TemplateResponse(
        request,
        "clients_import_masse.html",
        {
            "fiches": fiches,
            "google_connecte": google_connecte,
            "resultats": {"crees": nb_crees, "details_ignores": details_ignores},
            "toutes_etiquettes_json": _toutes_etiquettes_json(db),
        },
    )


def _sujets_deja_traites_client(db: Session, client_id: int, limite: int = 40) -> list[str]:
    """
    Titre + debut du texte des posts deja generes pour ce client (tous statuts
    sauf SUPPRIME), les plus recents d'abord - fourni a l'IA pour qu'elle
    evite de reprendre les memes sujets d'un mois sur l'autre (voir
    generer_posts_pour_client). Chaque post porte sa date de publication ou de programmation
    quand elle est connue, pour que l'IA sache ce qui est prevu autour de la date visee.
    Limite a 40 par defaut pour ne pas alourdir le prompt sur un client avec un long historique.
    """
    def date_courte(valeur) -> str:
        return f" (prévu le {valeur.day:02d}/{valeur.month:02d})" if valeur else ""

    posts = (
        db.query(models.Post)
        .filter(models.Post.client_id == client_id, models.Post.statut != "SUPPRIME")
        .order_by(models.Post.cree_le.desc())
        .limit(limite)
        .all()
    )
    elements = [(post.cree_le, f"{post.titre} — {post.texte[:220].strip()}", date_courte(post.date_prevue)) for post in posts if post.texte.strip()]

    # Posts Facebook / Instagram / LinkedIn deja publies ou programmes depuis le composeur multi-reseaux
    # (sans eux, l'IA ne voit que les posts Google et refait le meme sujet sur les autres reseaux).
    for modele in (models.PostMetaProgramme, models.PostInstagramProgramme):
        lignes = (
            db.query(modele).filter(modele.client_id == client_id, modele.etat != "ECHEC")
            .order_by(modele.cree_le.desc()).limit(limite).all()
        )
        elements += [(p.cree_le, p.texte[:220].strip(), date_courte(p.publier_le)) for p in lignes if (p.texte or "").strip()]
    client = db.get(models.Client, client_id)
    if client and linkedin_pages.comptes_du_client(client):
        lignes = (
            db.query(models.PostLinkedInProgramme)
            .filter(models.PostLinkedInProgramme.compte_linkedin_id.in_(linkedin_pages.comptes_du_client(client)), models.PostLinkedInProgramme.etat != "ECHEC")
            .order_by(models.PostLinkedInProgramme.cree_le.desc()).limit(limite).all()
        )
        elements += [(p.cree_le, p.texte[:220].strip(), date_courte(p.publier_le)) for p in lignes if (p.texte or "").strip()]

    if client and _est_marque_personnelle(client.nom):
        scripts = db.query(models.ScriptVideo).order_by(models.ScriptVideo.cree_le.desc()).limit(limite).all()
        elements += [(v.cree_le, f"Vidéo YouTube : {v.sujet}", "") for v in scripts if (v.sujet or "").strip()]

    elements.sort(key=lambda e: e[0] or datetime.min, reverse=True)
    resultat, vus = [], set()
    for _, texte, quand in elements:
        cle = texte[:60].lower()
        if cle in vus:  # le meme texte publie sur plusieurs reseaux ne compte qu'une fois
            continue
        vus.add(cle)
        resultat.append(texte + quand)
    return resultat[:limite]


NB_VOCAUX_ANALYSES_VOIX = 12
NB_EXTRAITS_VOIX = 2
LONGUEUR_EXTRAIT_VOIX = 1200


def _reponses_interview_recentes(client: models.Client, limite: int) -> list:
    return sorted(client.reponses_interview, key=lambda r: r.id, reverse=True)[:limite]


def _bloc_voix_client(client: models.Client) -> str:
    """
    Voix du client (portrait deduit de ses vocaux + quelques extraits bruts),
    a placer dans tout contexte de redaction : voir
    claude_generation.formater_bloc_voix. Vide tant qu'aucun vocal n'a ete recu.
    """
    extraits = [
        r.reponse_transcrite[:LONGUEUR_EXTRAIT_VOIX]
        for r in _reponses_interview_recentes(client, NB_EXTRAITS_VOIX)
    ]
    return claude_generation.formater_bloc_voix(client.profil_voix, extraits)


def _mettre_a_jour_profil_voix(db: Session, client: models.Client) -> None:
    """Recalcule Client.profil_voix depuis les derniers vocaux (appel IA : ne pas l'appeler sur un chemin ou l'utilisateur attend)."""
    transcriptions = [r.reponse_transcrite for r in _reponses_interview_recentes(client, NB_VOCAUX_ANALYSES_VOIX)]
    profil = claude_generation.analyser_voix_client(transcriptions)
    if profil:
        client.profil_voix = profil
        db.commit()


CONSIGNE_MARQUE_SANS_VILLE = (
    "CONSIGNE PRIORITAIRE (contenu de marque) : ce texte sera publie sur les comptes de TOUTE la marque, pour toutes ses agences. "
    "Ne cite AUCUNE ville, adresse, quartier, numero de telephone ni agence en particulier, meme si le contenu ci-dessous en "
    "mentionne : parle de la marque et de son savoir-faire de facon generale, a l'ensemble de ses clients."
)


def _grouper_clients_par(clients: list, attribut: str) -> dict:
    """{valeur de l'attribut: [fiches]} : un meme compte (Instagram, LinkedIn...) peut etre lie a plusieurs fiches."""
    groupes = {}
    for client in clients:
        valeur = getattr(client, attribut)
        if valeur:
            groupes.setdefault(valeur, []).append(client)
    return groupes


def _clients_par_compte_linkedin(clients: list) -> dict:
    """{compte LinkedIn (profil ou page): [fiches]}."""
    groupes = _grouper_clients_par(clients, "compte_linkedin_id")
    for compte, fiches in _grouper_clients_par(clients, "compte_linkedin_page_id").items():
        groupes.setdefault(compte, []).extend(fiches)
    return groupes


def _contexte_ia_client(client: models.Client, marque: bool = False) -> str:
    """
    Contexte complet fourni a l'IA pour ce client : le champ libre
    Client.contenu_site, complete par le texte extrait de chaque document de
    la base de connaissances (voir app/documents.py).
    marque=True : contenu publie sur les comptes de toute la marque (plusieurs agences) - consigne de ne citer aucune ville.
    """
    morceaux = []
    if marque:
        morceaux.append(CONSIGNE_MARQUE_SANS_VILLE)
    # Style d'ecriture choisi a la main (je / nous, feminin / masculin) : tout en haut, il l'emporte sur la deduction automatique
    style = claude_generation.formater_bloc_style(client.personne_ecriture, client.genre_ecriture)
    if style and not marque:                                    # contenu de marque (plusieurs agences) : voix de la marque, pas d'une personne
        morceaux.append(style)
    # Voix en tete : certains prompts tronquent le contexte, et c'est ce qui
    # doit survivre a la troncature.
    bloc_voix = _bloc_voix_client(client)
    if bloc_voix:
        morceaux.append(bloc_voix)
    if client.contenu_site and client.contenu_site.strip():
        morceaux.append(client.contenu_site.strip())
    for document in client.documents_connaissance:
        morceaux.append(f"--- Document : {document.nom_fichier} ---\n{document.texte_extrait}")
    if marque:
        morceaux.append(CONSIGNE_MARQUE_SANS_VILLE)      # rappelee a la fin : le contexte peut etre long
    return "\n\n".join(morceaux)


def _jours_occupes_client(db: Session, client_id: int, posts_en_ligne: list = None) -> str:
    """
    Toutes les dates (posts + photos) deja programmees ou publiees pour ce
    client, en JSON (liste de "AAAA-MM-JJ") - utilise par le calendrier
    personnalise (voir static/calendrier_champ.js) pour signaler visuellement
    les jours deja occupes avant de choisir une nouvelle date. posts_en_ligne
    (voir _posts_en_ligne_pour_client) : inclut aussi les posts publies
    directement sur Google, hors plateforme - sinon invisibles ici.
    """
    dates_posts = (
        db.query(models.Post.date_prevue)
        .filter(
            models.Post.client_id == client_id,
            models.Post.date_prevue.isnot(None),
            models.Post.statut.notin_(STATUTS_POST_EXCLUS_CALENDRIER),
        )
        .distinct()
        .all()
    )
    dates_photos = (
        db.query(models.PhotoFiche.date_prevue)
        .filter(models.PhotoFiche.client_id == client_id, models.PhotoFiche.date_prevue.isnot(None), models.PhotoFiche.statut != "SUPPRIME")
        .distinct()
        .all()
    )
    toutes_dates = {d.isoformat() for (d,) in dates_posts} | {d.isoformat() for (d,) in dates_photos}
    for post_google in posts_en_ligne or []:
        jour = _parser_date_iso_calendrier(post_google.get("date_creation_brute", ""))
        if jour:
            toutes_dates.add(jour.isoformat())
    return json.dumps(sorted(toutes_dates)).replace("</", "<\\/")


def _fiches_google_libres_pour_client(db: Session, client: models.Client) -> list[dict]:
    """Fiches Google pas encore associees, proposees seulement aux clients qui n'en ont pas (evite un appel Google inutile sur les autres pages)."""
    if client.account_id and client.location_id:
        return []
    try:
        return _fiches_google_non_liees(db) if google_oauth.google_est_connecte(db) else []
    except Exception:
        return []


@app.post("/clients/{client_id}/fiche-google/associer")
def associer_fiche_google_client(client_id: int, request: Request, fiche_google: str = Form(""), db: Session = Depends(obtenir_session)):
    """Associe une fiche Google (choisie parmi celles des comptes connectes, pas encore liees) a un client existant qui n'en avait pas."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)
    compte_brut, _, reste = fiche_google.partition("|")
    account_id, _, location_id = reste.partition("|")
    if not (compte_brut.isdigit() and account_id and location_id):
        return RedirectResponse(f"/clients/{client_id}", status_code=303)
    deja = db.query(models.Client).filter(models.Client.account_id == account_id, models.Client.location_id == location_id, models.Client.id != client.id).first()
    if deja:
        return HTMLResponse(f"Cette fiche Google est déjà associée au client « {deja.nom} ».", status_code=409)
    client.account_id, client.location_id, client.compte_google_id = account_id, location_id, int(compte_brut)
    db.commit()
    return RedirectResponse(f"/clients/{client_id}", status_code=303)


def _reponse_detail_client(
    request: Request, db: Session, client: models.Client, erreur_generation: str = None,
    erreur_photo: str = None, erreur_document: str = None, erreur_post_manuel: str = None,
    resultats_citations: list = None, erreur_citations: str = None, erreur_protection: str = None,
    code: int = 200,
):
    posts = (
        db.query(models.Post)
        .filter(models.Post.client_id == client.id, models.Post.statut != "SUPPRIME")
        .order_by(models.Post.cree_le.desc())
        .all()
    )
    photos_en_preparation = (
        db.query(models.PhotoFiche)
        .filter(models.PhotoFiche.client_id == client.id, models.PhotoFiche.statut != "PUBLIE_LIVE")
        .order_by(models.PhotoFiche.cree_le.desc())
        .all()
    )
    toutes_etiquettes_json = _toutes_etiquettes_json(db)
    tous_posts_en_ligne = _posts_en_ligne_pour_client(db, client)
    return templates.TemplateResponse(
        request,
        "client_detail.html",
        {
            "client": client,
            "posts": posts,
            "publications_multi_reseaux": _publications_multi_reseaux(db, client, posts_google_en_ligne=tous_posts_en_ligne, tout_a_venir=True),
            "erreur_generation": erreur_generation,
            # Les photos de la fiche ne sont plus lues ici (lent avec beaucoup de photos) : la page les charge par pages
            # de 24 via /clients/{id}/photos-fiche (voir photos_fiche_client).
            # Avertit si une photo de la fiche qu'on s'apprete a reutiliser a
            # deja servi sur un des NB_POSTS_RECENTS_PHOTO derniers posts
            # Google (voir choix d'image dans client_detail.html) - evite une
            # repetition visuelle sur le profil. Comparaison par URL exacte :
            # rate une repetition si Google a change l'URL de la photo entre
            # temps (arrive), ne se trompe jamais dans l'autre sens.
            "image_urls_deja_utilisees": {p.image_url for p in posts[:NB_POSTS_RECENTS_PHOTO] if p.image_url},
            "photos_en_preparation": photos_en_preparation,
            "google_connecte": google_oauth.google_est_connecte(db),
            "titres_modifiables": _urls_titre_modifiable(db, [p.image_url for p in posts]),
            "fiches_google_libres": _fiches_google_libres_pour_client(db, client),
            "categories_photo": [
                (valeur, google_business.LIBELLES_CATEGORIE_PHOTO.get(valeur, valeur))
                for valeur in google_business.CATEGORIES_PHOTO
            ],
            "erreur_photo": erreur_photo,
            "erreur_document": erreur_document,
            "erreur_post_manuel": erreur_post_manuel,
            "toutes_etiquettes_json": toutes_etiquettes_json,
            "jours_occupes_json": _jours_occupes_client(db, client.id, posts_en_ligne=tous_posts_en_ligne),
            "fiches_sources_copie": db.query(models.Client.id, models.Client.nom).filter(models.Client.id != client.id).order_by(models.Client.nom).all(),
            "options_appel_action": google_publish.OPTIONS_APPEL_ACTION,
            "annuaires_citations": citations.ANNUAIRES,
            "resultats_citations": resultats_citations,
            "erreur_citations": erreur_citations,
            "erreur_protection": erreur_protection,
            "libelles_statut_ouverture": google_location.LIBELLES_STATUT_OUVERTURE,
            "intervalle_planificateur_minutes": INTERVALLE_PLANIFICATEUR_MINUTES,
            "reponses_interview": (
                db.query(models.ReponseInterviewClient)
                .filter(models.ReponseInterviewClient.client_id == client.id)
                .order_by(models.ReponseInterviewClient.cree_le.desc())
                .limit(20)
                .all()
            ),
            "erreur_whatsapp_test": request.session.pop("erreur_whatsapp_test", None),
            "lien_page_client": _lien_page_client(request, client),
            "demandes_client": (
                db.query(models.DemandeClient).filter_by(client_id=client.id, statut="NOUVELLE")
                .order_by(models.DemandeClient.cree_le.desc()).all()
            ),
            "amorce_reponse_demande": _amorce_reponse_demande(client),
            "reponses_envoyees": (
                db.query(models.ReponseDemandeClient).join(models.DemandeClient)
                .filter(models.DemandeClient.client_id == client.id)
                .order_by(models.ReponseDemandeClient.envoye_le.desc()).limit(20).all()
            ),
            "stories_client": stories.resume_client(db, client.id),
            "nom_template_tuto": whatsapp_business.NOM_TEMPLATE_TUTO,
            "texte_modele_tuto": whatsapp_business.TEXTE_MODELE_TUTO,
            "erreur_voix": request.session.pop("erreur_voix", None),
            "message_wordpress": request.session.pop("message_wordpress", None),
            "search_console_connecte": google_oauth.search_console_connecte(db),
            **_donnees_calendrier(request, db, client, posts_en_ligne=tous_posts_en_ligne),
        },
        status_code=code,
    )


@app.get("/clients/{client_id}", response_class=HTMLResponse)
def detail_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    return _reponse_detail_client(request, db, client)


NB_PHOTOS_PAR_PAGE = 24


def _date_photo_affichee(valeur: str) -> str:
    try:
        return datetime.fromisoformat(valeur.replace("Z", "+00:00")).strftime("%d/%m/%Y")
    except (ValueError, AttributeError):
        return ""


# --- Page publique (lien secret) : les publications programmees a venir, a partager avec le client ---

JOURS_FR = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
NOMS_RESEAUX_PAGE_CLIENT = {
    "google": "Google", "facebook": "Facebook", "instagram": "Instagram", "linkedin": "LinkedIn", "wordpress": "Blog", "youtube": "YouTube",
}


def _lien_page_client(request: Request, client) -> str:
    if not client.token_page_client:
        return ""
    return liens_publics.lien(request, f"/p/{client.token_page_client}")


@app.post("/clients/{client_id}/page-client/creer")
def creer_page_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Cree (ou remplace, si le lien a fuite) le lien secret de la page client : l'ancien lien cesse de fonctionner."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = db.get(models.Client, client_id)
    if client:
        client.token_page_client = secrets.token_urlsafe(24)
        db.commit()
        _logo_page_client(db, client, forcer=True)
        _questions_exemple_page_client(db, client, forcer=True)
    return RedirectResponse(f"/clients/{client_id}#page-client", status_code=303)


@app.post("/clients/{client_id}/option-ia/basculer")
def basculer_option_ia(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Active ou desactive l'option « visibilite dans les reponses des IA » de ce client (affichage sur sa page publique)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = db.get(models.Client, client_id)
    if client:
        client.option_ia_active = not bool(client.option_ia_active)
        db.commit()
    return RedirectResponse(f"/clients/{client_id}#page-client", status_code=303)


@app.post("/clients/{client_id}/page-client/desactiver")
def desactiver_page_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = db.get(models.Client, client_id)
    if client:
        client.token_page_client = ""
        db.commit()
    return RedirectResponse(f"/clients/{client_id}#page-client", status_code=303)


# Presentation de chaque canal sur la page client : ce qu'il apporte, et (pour les canaux non connectes) de quoi donner envie.
PRESENTATION_CANAUX_PAGE_CLIENT = [
    ("google", "Google Business Profile",
     "Vos publications Google montrent à celles et ceux qui vous cherchent que votre activité est bien vivante : actualités, offres, réalisations. "
     "Elles enrichissent votre fiche, donnent des raisons de vous choisir et contribuent aux signaux que Google utilise pour présenter les entreprises locales."),
    ("facebook", "Facebook",
     "Facebook entretient le lien avec votre communauté locale : actualités, réalisations, avis, coulisses. Une page active rassure avant le premier contact, "
     "et ses publications sont autant de traces de votre sérieux que les moteurs de recherche et les assistants IA peuvent retrouver."),
    ("instagram", "Instagram",
     "Instagram est la vitrine de votre savoir-faire en images : chantiers, produits, équipe, coulisses. C'est souvent là que l'on vérifie qu'une entreprise est "
     "réelle et active avant de la contacter, et un signal de plus de votre présence sur le terrain."),
    ("linkedin", "LinkedIn",
     "LinkedIn valorise votre expertise auprès des professionnels, partenaires et futurs collaborateurs. Vos publications y construisent votre crédibilité "
     "et vous positionnent comme une référence dans votre métier."),
    ("wordpress", "Blog / site web",
     "Les articles de blog répondent précisément aux questions de vos clients. C'est la base du référencement naturel, et ce type de contenu clair et détaillé est "
     "exactement ce que les assistants IA (ChatGPT, Gemini, Perplexity...) viennent chercher pour recommander une entreprise."),
]
CANAUX_AVEC_PROMOTION = {"facebook", "instagram", "linkedin", "wordpress"}   # YouTube : jamais mis en avant
SUJETS_INTERET_PAGE_CLIENT = {c[0] for c in PRESENTATION_CANAUX_PAGE_CLIENT} | {"geo", "methode"}
_demandes_page_client = {}          # token -> horodatages recents (limite anti-abus)
MAX_DEMANDES_PAR_HEURE = 15


def _canal_connecte(client, code: str) -> bool:
    return {
        "google": bool(client.account_id and client.location_id),
        "facebook": bool(client.page_id_meta and client.token_page_meta),
        "instagram": bool(client.instagram_id_meta and client.token_instagram),
        "linkedin": bool(linkedin_pages.comptes_du_client(client)),
        "wordpress": bool((client.wordpress_url or "").strip()),
    }.get(code, False)


QUESTIONS_EXEMPLE_PAR_DEFAUT = [
    "Quelle panne voyez-vous le plus souvent ?",
    "Quel chantier récent vous a rendu fier ?",
    "Quelle erreur vos clients font-ils avant de vous appeler ?",
    "Quel conseil donneriez-vous avant l'hiver ?",
]
DUREE_QUESTIONS_EXEMPLE = timedelta(days=14)
LONGUEUR_MAX_QUESTION_EXEMPLE = 130


def _raccourcir_question(question: str) -> str:
    """Securite : une question vraiment trop longue est coupee a une virgule (et terminee par « ? »), sinon au dernier mot."""
    question = " ".join(question.split())
    if len(question) <= LONGUEUR_MAX_QUESTION_EXEMPLE:
        return question
    coupe = question[:LONGUEUR_MAX_QUESTION_EXEMPLE - 1]
    virgule = coupe.rfind(", ")
    if virgule > 50:
        return coupe[:virgule].rstrip(" ,;:") + " ?"
    return coupe[: coupe.rfind(" ")].rstrip(" ,;:") + "…"


def _questions_exemple_page_client(db: Session, client, forcer: bool = False) -> list:
    """
    4 questions d'exemple pour le telephone de la page client, propres a l'activite du client : generees a partir de son
    site (comme les vraies questions hebdomadaires), gardees 14 jours. Sans contenu de site, ou si l'IA est indisponible,
    des questions d'exemple generiques - la page ne depend jamais de cet appel.
    """
    maintenant = datetime.utcnow()
    try:
        en_cache = [q for q in json.loads(client.exemple_questions or "[]") if isinstance(q, str) and q.strip()]
    except ValueError:
        en_cache = []
    a_jour = bool(en_cache) and client.exemple_questions_maj_le and maintenant - client.exemple_questions_maj_le < DUREE_QUESTIONS_EXEMPLE
    contexte = _contexte_ia_client(client)
    if (forcer or not a_jour) and contexte.strip():
        try:
            # On demande plus de questions et on garde les 4 plus courtes (dans leur ordre d'origine) : elles tiennent dans le
            # telephone sans etre coupees.
            generees = [
                q for q in claude_generation.generer_questions_interview(contexte, [], nombre=8, nom_client=client.nom, avec_sujet_libre=True)
                if q != claude_generation.QUESTION_SUJET_LIBRE
            ]
            plus_courtes = sorted(range(len(generees)), key=lambda i: len(generees[i]))[:4]
            questions = [_raccourcir_question(generees[i]) for i in sorted(plus_courtes)]
            if len(questions) >= 3:
                client.exemple_questions = json.dumps(questions, ensure_ascii=False)
                client.exemple_questions_maj_le = maintenant
                db.commit()
                return questions
        except Exception:
            pass
        # Echec : on garde les anciennes questions et on reessaie dans un jour, pas a chaque affichage.
        client.exemple_questions_maj_le = maintenant - DUREE_QUESTIONS_EXEMPLE + timedelta(days=1)
        db.commit()
    return en_cache or QUESTIONS_EXEMPLE_PAR_DEFAUT


DUREE_LOGO_GOOGLE = timedelta(days=7)


def _logo_page_client(db: Session, client, forcer: bool = False) -> str:
    """
    Logo affiche en haut de la page client : celui de la fiche Google (relu au plus une fois par semaine, jamais bloquant),
    sinon le logo enregistre dans l'identite visuelle du client, sinon rien.
    """
    maintenant = datetime.utcnow()
    a_jour = client.logo_google_maj_le and maintenant - client.logo_google_maj_le < DUREE_LOGO_GOOGLE
    if (forcer or not a_jour) and client.account_id and client.location_id:
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id) if client.compte_google_id else None
        if identifiants:
            try:
                client.logo_google_url = google_business.trouver_logo_fiche(identifiants, client.account_id, client.location_id)
                client.logo_google_maj_le = maintenant
            except Exception:
                # Lecture impossible : on garde l'ancien logo et on reessaie dans un jour, pas a chaque affichage.
                client.logo_google_maj_le = maintenant - DUREE_LOGO_GOOGLE + timedelta(days=1)
            db.commit()
    return client.logo_google_url or client.logo_url or ""


MOIS_COURTS_FR = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
NOMS_COURTS_PAGE_CLIENT = {"google": "Google", "facebook": "Facebook", "instagram": "Instagram", "linkedin": "LinkedIn", "wordpress": "Blog", "youtube": "YouTube"}
LETTRES_PAGE_CLIENT = {"google": "G", "facebook": "f", "instagram": "IG", "linkedin": "in", "wordpress": "W", "youtube": "YT"}


def _groupe_temporel(jour: date, aujourdhui: date) -> str:
    """Titre de regroupement d'une publication a venir dans la page client : Aujourd'hui, Demain, Cette semaine, La semaine prochaine, puis par mois."""
    ecart = (jour - aujourdhui).days
    if ecart <= 0:
        return "Aujourd'hui"
    if ecart == 1:
        return "Demain"
    debut_semaine = aujourdhui - timedelta(days=aujourdhui.weekday())
    if jour < debut_semaine + timedelta(days=7):
        return "Cette semaine"
    if jour < debut_semaine + timedelta(days=14):
        return "La semaine prochaine"
    if (jour.year, jour.month) == (aujourdhui.year, aujourdhui.month):
        return "Plus tard ce mois-ci"
    return f"{MOIS_FR[jour.month - 1].capitalize()} {jour.year}"


def _publications_a_venir_page_client(db: Session, client) -> list:
    lignes = [l for l in _publications_multi_reseaux(db, client, limite=500, avec_externes=False) if l["a_venir"]]
    lignes.sort(key=lambda l: (l["date"], l.get("heure") or "00:00"))
    aujourdhui = datetime.now(ZoneInfo("Europe/Brussels")).date()
    suivis = publications_serie.identifiants_suivis(db, client.id)          # une demande de modification met celles-ci en pause
    publications = []
    for l in lignes:
        jour = f"{JOURS_FR[l['date'].weekday()]} {l['date'].day} {MOIS_FR[l['date'].month - 1]} {l['date'].year}"
        publications.append({
            "code_reseau": l["reseau"], "id": l["id"], "jour": jour, "heure": l.get("heure") or "",
            "images": (l.get("images") or [])[:NB_MAX_IMAGES_PUBLICATION], "texte": l.get("texte_complet") or l.get("texte") or l.get("titre") or "", "video": bool(l.get("video")),
            "jour_court": f"{JOURS_FR[l['date'].weekday()][:3]}. {l['date'].day} {MOIS_COURTS_FR[l['date'].month - 1]}",
            "groupe": _groupe_temporel(l["date"], aujourdhui),
            "lettre": LETTRES_PAGE_CLIENT.get(l["reseau"], "?"), "nom_reseau": NOMS_COURTS_PAGE_CLIENT.get(l["reseau"], l["reseau"].capitalize()),
            "pause": l.get("statut_brut") == "EN_PAUSE", "suivie": (l["reseau"], l["id"]) in suivis,
            "date_iso": l["date"].strftime("%Y-%m-%d"), "texte_brut": l.get("texte") or "",
        })
    return publications


def _elements_planning_page_client(publications: list, stories_client: list) -> list:
    """Publications et stories a venir, pour le planning par mois de la page client (planning_client)."""
    elements = [{"code": p["code_reseau"], "id": p["id"], "date": p["date_iso"], "heure": p["heure"], "texte": p["texte_brut"], "lettre": p["lettre"],
                 "nom_reseau": p["nom_reseau"], "ancre": f"pub-{p['code_reseau']}-{p['id']}", "pause": p["pause"]} for p in publications]
    return elements + [{"code": "story", "id": s["id"], "date": s["quand"].strftime("%Y-%m-%d"), "heure": s["quand"].strftime("%H:%M"), "texte": s["texte"],
                        "lettre": "📱", "nom_reseau": "Story Instagram", "ancre": "canal-stories", "pause": s["pause"]} for s in stories_client]


NOMS_RESEAUX_ASSORH = {"linkedin": "LinkedIn", "facebook": "Facebook", "instagram": "Instagram"}
JOURS_PUBLIEES_ASSORH = 45          # onglet « Réseaux sociaux » de Franck : publications parues depuis 45 jours au plus
MAX_PUBLIEES_ASSORH = 12
COUPE_TEXTE_ASSORH = 280            # au-dela, « Lire la suite »


def _client_assorh(db: Session):
    """Le client AssoRH de la plateforme (nom « Asso RH », espaces et casse ignores)."""
    return next((c for c in db.query(models.Client).all() if re.sub(r"\s+", "", (c.nom or "")).lower() == "assorh"), None)


def _publications_reseaux_assorh(db: Session) -> dict:
    """
    Onglet « Réseaux sociaux » de la page de suivi de Franck (suivi_assorh.FOURNISSEUR_RESEAUX) : publications LinkedIn (profil relie
    au client), Facebook et Instagram d'AssoRH, lues en base a chaque ouverture. Une meme publication au meme moment sur plusieurs
    reseaux (meme texte) n'apparait qu'une fois. LinkedIn ajoute mais pas encore valide par Jonathan (A_RELIRE) : jamais montre.
    """
    client = _client_assorh(db)
    if client is None:
        return {"a_venir": [], "publiees": []}
    depuis = datetime.now(ZoneInfo("Europe/Paris")).replace(tzinfo=None) - timedelta(days=JOURS_PUBLIEES_ASSORH)
    lignes = []
    for reseau, modele in (("facebook", models.PostMetaProgramme), ("instagram", models.PostInstagramProgramme)):
        for post in db.query(modele).filter(modele.client_id == client.id, modele.etat.in_(("EN_ATTENTE", "EN_PAUSE", "PUBLIE"))).all():
            images = [] if post.video_url else meta_publish.urls_depuis_champ(post.image_url)
            lignes.append((reseau, post, (images or [post.couverture_url or ""])[0], bool(post.video_url)))
    if linkedin_pages.comptes_du_client(client):
        for post in db.query(models.PostLinkedInProgramme).filter(models.PostLinkedInProgramme.compte_linkedin_id.in_(linkedin_pages.comptes_du_client(client)),
                                                                  models.PostLinkedInProgramme.etat.in_(("EN_ATTENTE", "EN_PAUSE", "PUBLIE"))).all():
            if post.etat == "EN_PAUSE" and post.erreur == publications_serie.A_RELIRE:
                continue
            image = _apercu_image_linkedin(post.image_donnees, 720) if post.image_donnees and not post.video_donnees else ""
            lignes.append(("linkedin", post, image, bool(post.video_donnees)))
    groupes = {}
    for reseau, post, image, video in lignes:
        publiee = post.etat == "PUBLIE"
        if publiee and post.publier_le < depuis:
            continue
        cle = (publiee, post.publier_le.replace(second=0, microsecond=0), " ".join((post.texte or "").split()))
        g = groupes.setdefault(cle, {"publier_le": post.publier_le, "texte": (post.texte or "").strip(), "reseaux": [], "image": "",
                                     "video": False, "pause": False, "publiee": publiee, "cibles": []})
        g["reseaux"].append(reseau)
        g["cibles"].append(f"{reseau}:{post.id}")
        g["image"] = g["image"] or image
        g["video"] = g["video"] or video
        g["pause"] = g["pause"] or post.etat == "EN_PAUSE"
    cartes = []
    for g in groupes.values():
        quand = g["publier_le"]
        texte = g["texte"]
        coupe = texte[:COUPE_TEXTE_ASSORH].rsplit(" ", 1)[0] if len(texte) > COUPE_TEXTE_ASSORH else texte
        cartes.append({
            "publier_le": quand, "publiee": g["publiee"], "image": g["image"], "video": g["video"], "pause": g["pause"],
            "quand": f"{JOURS_FR[quand.weekday()].capitalize()} {quand.day}{'er' if quand.day == 1 else ''} {MOIS_FR[quand.month - 1]} à {quand.hour} h{quand.minute:02d}".replace(" h00", " h"),
            "reseaux": [NOMS_RESEAUX_ASSORH[r] for r in ("linkedin", "facebook", "instagram") if r in g["reseaux"]],
            "debut": coupe, "suite": texte[len(coupe):].strip(), "texte": texte,
            "cibles": sorted(g["cibles"]), "cible": sorted(g["cibles"])[0],
        })
    a_venir = sorted((c for c in cartes if not c["publiee"]), key=lambda c: c["publier_le"])
    publiees = sorted((c for c in cartes if c["publiee"]), key=lambda c: c["publier_le"], reverse=True)[:MAX_PUBLIEES_ASSORH]
    return {"a_venir": a_venir, "publiees": publiees}


suivi_assorh.FOURNISSEUR_RESEAUX = _publications_reseaux_assorh


def _demande_modif_reseaux_assorh(db: Session, carte: dict, message: str) -> bool:
    """
    Franck suggere une modification d'une publication a venir (onglet Reseaux sociaux, suivi_assorh.FOURNISSEUR_DEMANDE_RESEAUX) :
    meme circuit que la page client (DemandeClient, pause si la publication vient de « Programmer une periode », notification).
    Renvoie True si la publication a ete mise en pause.
    """
    client = _client_assorh(db)
    if client is None:
        return False
    reseaux = ", ".join(carte["reseaux"])
    db.add(models.DemandeClient(client_id=client.id, type="modification", reseau=carte["cible"].split(":")[0],
                                extrait=" ".join(carte["texte"].split())[:160], date_post=carte["quand"], message=message[:1000]))
    db.commit()
    en_pause = False
    for cible in carte["cibles"]:
        reseau, _, ident = cible.partition(":")
        if publications_serie.demander_modification(db, client, reseau, int(ident), message[:1000]) is not None:
            en_pause = True
            break
    notifications.notifier(
        "Franck : publication à modifier (mise en pause)" if en_pause else "Franck : demande de modification",
        f"{client.nom} ({reseaux}, {carte['quand']}) : {message[:140]}",
        url=f"https://web-production-bf59a.up.railway.app/studio-posts/{client.id}" if en_pause else f"https://web-production-bf59a.up.railway.app/clients/{client.id}#page-client",
    )
    return en_pause


suivi_assorh.FOURNISSEUR_DEMANDE_RESEAUX = _demande_modif_reseaux_assorh


def _client_par_token(db: Session, token: str):
    return db.query(models.Client).filter(models.Client.token_page_client == token).first() if len(token) >= 20 else None


def _limite_demandes_atteinte(token: str) -> bool:
    maintenant = monotonic()
    recentes = [t for t in _demandes_page_client.get(token, []) if maintenant - t < 3600]
    if len(recentes) >= MAX_DEMANDES_PAR_HEURE:
        _demandes_page_client[token] = recentes
        return True
    recentes.append(maintenant)
    _demandes_page_client[token] = recentes
    return False


NB_AVIS_PAGE_CLIENT = 3
LONGUEUR_MAX_AVIS_PAGE_CLIENT = 240
NOTE_MIN_AFFICHEE_PAGE_CLIENT = 4.0


def _avis_page_client(db: Session, client) -> dict:
    """
    Derniers avis Google du client pour sa page de suivi, lus dans le releve quotidien (models.AvisConnu : aucun appel a Google quand la page s'ouvre).
    Contenu montre au client : uniquement des avis 4 et 5 etoiles avec un commentaire, nom abrege ; la note moyenne n'est affichee que si elle est de 4 ou plus.
    Renvoie None s'il n'y a rien de positif a montrer.
    """
    avis_connus = db.query(models.AvisConnu).filter(models.AvisConnu.client_id == client.id, models.AvisConnu.supprime_le.is_(None)).all()
    notes = [a.note for a in avis_connus if a.note]
    retenus = sorted(
        (a for a in avis_connus if (a.note or 0) >= 4 and len((a.commentaire or "").strip()) >= LONGUEUR_MIN_AVIS_MIS_EN_AVANT),
        key=lambda a: a.date_avis or "", reverse=True,
    )[:NB_AVIS_PAGE_CLIENT]
    if not retenus:
        return None
    moyenne = round(sum(notes) / len(notes), 1) if notes else None
    liste = []
    for a in retenus:
        texte = " ".join((a.commentaire or "").split())
        if len(texte) > LONGUEUR_MAX_AVIS_PAGE_CLIENT:
            texte = texte[: LONGUEUR_MAX_AVIS_PAGE_CLIENT].rsplit(" ", 1)[0].rstrip(",;:. ") + "…"
        try:
            jour = datetime.fromisoformat((a.date_avis or "").replace("Z", "+00:00")).date()
            quand = f"{jour.day} {MOIS_FR[jour.month - 1]} {jour.year}"
        except ValueError:
            quand = ""
        liste.append({"auteur": _nom_court_avis(a.auteur), "note": a.note, "texte": texte, "quand": quand})
    return {
        "avis": liste, "total": len(notes),
        "moyenne": str(moyenne).replace(".", ",") if moyenne is not None and moyenne >= NOTE_MIN_AFFICHEE_PAGE_CLIENT else "",
    }


_essais_lien_avis = {}              # client_id -> instant du dernier essai de lecture du lien (pas plus d'un essai par heure : la page est publique)


def _lien_avis_google_client(db: Session, client) -> str:
    """
    Lien « Laisser un avis » de la fiche Google du client : celui deja garde, sinon lu une fois sur la fiche Google (l'API le donne dans les metadonnees)
    puis garde. Jamais bloquant : vide si Google ne le donne pas, ne repond pas dans les 8 secondes ou n'est pas connecte.
    """
    lien = qr_avis.lien_valide(client.lien_avis_google)
    if lien or not (client.account_id and client.location_id):
        return lien
    if monotonic() - _essais_lien_avis.get(client.id, -1e9) < 3600:
        return ""
    _essais_lien_avis[client.id] = monotonic()

    def lire():
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
        if not identifiants:
            return ""
        return ((google_location.obtenir_infos_fiche(identifiants, client.location_id).get("metadata") or {}).get("newReviewUri") or "")

    pool = ThreadPoolExecutor(max_workers=1)
    try:
        lien = qr_avis.lien_valide(pool.submit(lire).result(timeout=8))
    except Exception:
        return ""
    finally:
        pool.shutdown(wait=False)
    if lien:
        client.lien_avis_google = lien
        db.commit()
    return lien


@app.get("/p/{token}/qr-avis.png")
def page_publique_qr_avis(token: str, telecharger: int = 0, db: Session = Depends(obtenir_session)):
    """QR code « Laisser un avis Google » de CE client (affiche PNG a imprimer) ; telecharger=1 : enregistrement du fichier."""
    entetes = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    client = _client_par_token(db, token)
    lien = _lien_avis_google_client(db, client) if client else ""
    if not lien:
        return HTMLResponse("Page introuvable.", status_code=404, headers=entetes)
    try:
        png = qr_avis.affiche_png(lien, nom_affiche_carrousel(client))
    except ValueError:
        return HTMLResponse("Page introuvable.", status_code=404, headers=entetes)
    if telecharger:
        entetes["Content-Disposition"] = f'attachment; filename="{qr_avis.nom_fichier(nom_affiche_carrousel(client))}"'
    return Response(png, media_type="image/png", headers=entetes)


@app.get("/p/{token}", response_class=HTMLResponse)
def page_publique_client(token: str, request: Request, db: Session = Depends(obtenir_session)):
    """
    Page publique en lecture seule, sans connexion, accessible uniquement par son lien secret : les publications
    programmees a venir de la fiche, par canal, avec ce que chaque canal apporte. Les canaux non connectes sont signales
    comme tels (pour donner envie d'en profiter). Seules actions possibles : demander une modification d'un post ou dire
    son interet - Jonathan est prevenu. Aucune donnee interne (erreurs, brouillons...).
    """
    entetes = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    client = _client_par_token(db, token)
    if not client:
        return HTMLResponse("Page introuvable.", status_code=404, headers=entetes)

    publications = _publications_a_venir_page_client(db, client)
    sections = []
    for code, nom, explication in PRESENTATION_CANAUX_PAGE_CLIENT:
        posts = [p for p in publications if p["code_reseau"] == code]
        connecte = _canal_connecte(client, code) or bool(posts)
        sections.append({"code": code, "nom": nom, "explication": explication, "connecte": connecte, "publications": posts})
    videos = [p for p in publications if p["code_reseau"] == "youtube"]
    if videos:
        sections.append({"code": "youtube", "nom": "YouTube", "explication": "", "connecte": True, "publications": videos})
    geo_actif = bool(client.option_ia_active)       # activee a la main depuis la fiche du client, jamais deduite
    lettres = {"google": "G", "facebook": "f", "instagram": "IG", "linkedin": "in", "wordpress": "W"}
    onglets = (
        [{"code": "tout", "nom": "Vue d'ensemble", "lettre": "", "nb": len(publications), "actif": True}]
        + [{"code": sec["code"], "nom": NOMS_COURTS_PAGE_CLIENT.get(sec["code"], sec["nom"]), "lettre": LETTRES_PAGE_CLIENT.get(sec["code"], "?"), "nb": len(sec["publications"]), "actif": sec["connecte"]}
           for sec in sections]
        + [{"code": "geo", "nom": "Réponses des IA", "lettre": "IA", "nb": 0, "actif": geo_actif}, {"code": "methode", "nom": "Ma méthode", "lettre": "💬", "nb": 0, "actif": True}]
    )
    bilans = [
        {"id": b["id"], "libelle": f"{MOIS_FR[b['mois'] - 1].capitalize()} {b['annee']}"} for b in rapport_donnees.bilans_page_client(db, client)
    ]
    if bilans:                                         # l'onglet n'apparait que lorsqu'un bilan est disponible
        onglets.insert(len(onglets) - 2, {"code": "bilans", "nom": "Mes bilans", "lettre": "", "nb": 0, "actif": True})
    stories_brutes = stories.stories_page_client(db, client)
    stories_a_venir = [
        {**s, "jour": f"{JOURS_FR[s['quand'].weekday()]} {s['quand'].day} {MOIS_FR[s['quand'].month - 1]}", "heure": f"{s['quand']:%H:%M}"}
        for s in stories_brutes
    ]
    plannings = planning_client.planning(db, client.id, _elements_planning_page_client(publications, stories_brutes))
    if plannings:
        onglets.insert(1, {"code": "planning", "nom": "Planning", "lettre": "", "nb": 0, "actif": True})
    if stories_a_venir:                                # l'onglet n'apparait que lorsque des stories attendent
        onglets.insert(len(onglets) - 2, {"code": "stories", "nom": "Stories", "lettre": "", "nb": len(stories_a_venir), "actif": True})
    prochaine = next((p for p in publications if not p["pause"]), None)
    canaux = [
        {"code": sec["code"], "nom": sec["nom"], "lettre": lettres[sec["code"]], "actif": sec["connecte"]}
        for sec in sections if sec["code"] in lettres
    ] + [{"code": "geo", "nom": "Réponses des IA", "lettre": "IA", "actif": geo_actif}]
    manquants = [c for c in canaux if not c["actif"]]
    return templates.TemplateResponse(
        request, "page_publique_client.html",
        {"nom": nom_affiche_carrousel(client), "prenom": " ".join((client.prenom or "").split())[:40], "bilans": bilans, "lien_avis": _lien_avis_google_client(db, client), "avis_recents": _avis_page_client(db, client), "sections": sections, "geo_actif": geo_actif, "token": token, "onglets": onglets, "publications": publications, "prochaine": prochaine,
         "nb_publications": len(publications), "logo": _logo_page_client(db, client), "canaux": canaux,
         "exemple_questions": _questions_exemple_page_client(db, client), "stories": stories_a_venir, "plannings": plannings,
         "nb_actifs": len(canaux) - len(manquants), "nb_canaux": len(canaux), "premier_manquant": manquants[0]["code"] if manquants else ""},
        headers=entetes,
    )


@app.get("/p/{token}/bilan/{bilan_id}", response_class=HTMLResponse)
def page_publique_bilan(token: str, bilan_id: int, db: Session = Depends(obtenir_session)):
    """Bilan mensuel garde pour la page de suivi (le meme que celui recu par email), accessible par le lien secret de CE client uniquement."""
    entetes = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    client = _client_par_token(db, token)
    ligne = db.get(models.EnvoiRecap, bilan_id) if client else None
    if not client or not ligne or ligne.client_id != client.id or not ligne.html_recap or ligne.etat not in ("ENVOYE", "PAGE"):
        return HTMLResponse("Page introuvable.", status_code=404, headers=entetes)
    return HTMLResponse(ligne.html_recap, headers=entetes)


@app.post("/p/{token}/modification")
async def page_publique_demande_modification(token: str, request: Request, db: Session = Depends(obtenir_session)):
    """Le client demande une modification d'une publication programmee : enregistree et notifiee a Jonathan."""
    client = _client_par_token(db, token)
    if not client:
        return JSONResponse({"erreur": "Page introuvable."}, status_code=404)
    try:
        corps = await request.json()
    except ValueError:
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    message = str(corps.get("message") or "").strip()[:1000]
    reseau = str(corps.get("reseau") or "")
    if not message:
        return JSONResponse({"erreur": "Écrivez ce que vous souhaitez modifier."}, status_code=400)
    try:
        post_id = int(corps.get("post_id"))
    except (TypeError, ValueError):
        return JSONResponse({"erreur": "Publication introuvable."}, status_code=400)
    if reseau == "story":
        if _limite_demandes_atteinte(token):
            return JSONResponse({"erreur": "Trop de demandes en peu de temps, réessayez plus tard."}, status_code=429)
        story = stories.demander_modification(db, client, post_id, message)
        if not story:
            return JSONResponse({"erreur": "Cette story n'est plus programmée."}, status_code=404)
        quand = stories.date_lisible(story.publier_le)
        db.add(models.DemandeClient(client_id=client.id, type="modification", reseau="story",
                                    extrait=" ".join(x for x in (story.titre, story.texte) if x)[:160], date_post=quand, message=message))
        db.commit()
        notifications.notifier("Story à modifier (mise en pause)", f"{client.nom}, {quand} : {message[:140]}",
                               url=f"https://web-production-bf59a.up.railway.app/studio-stories/{client.id}")
        return JSONResponse({"ok": True})
    post = next((p for p in _publications_a_venir_page_client(db, client) if p["code_reseau"] == reseau and p["id"] == post_id), None)
    if not post:
        return JSONResponse({"erreur": "Cette publication n'est plus programmée."}, status_code=404)
    if _limite_demandes_atteinte(token):
        return JSONResponse({"erreur": "Trop de demandes en peu de temps, réessayez plus tard."}, status_code=429)
    db.add(models.DemandeClient(
        client_id=client.id, type="modification", reseau=reseau, extrait=(post["texte"] or "")[:160].replace("\n", " "),
        date_post=f"{post['jour']}" + (f" à {post['heure']}" if post["heure"] else ""), message=message,
    ))
    db.commit()
    en_pause = publications_serie.demander_modification(db, client, reseau, post_id, message) is not None
    notifications.notifier(
        "Publication à modifier (mise en pause)" if en_pause else "Demande de modification", f"{client.nom} ({reseau}, {post['jour']}) : {message[:140]}",
        url=f"https://web-production-bf59a.up.railway.app/studio-posts/{client.id}" if en_pause else f"https://web-production-bf59a.up.railway.app/clients/{client.id}#page-client",
    )
    return JSONResponse({"ok": True, **({"pause": True} if en_pause else {})})


@app.post("/p/{token}/planning")
async def page_publique_valider_planning(token: str, request: Request, db: Session = Depends(obtenir_session)):
    """« C'est validé » : le client valide le planning d'un mois. Information seulement : rien ne change dans la publication."""
    client = _client_par_token(db, token)
    if not client:
        return JSONResponse({"erreur": "Page introuvable."}, status_code=404)
    if utilisateur_connecte(request):
        return JSONResponse({"erreur": "Vous êtes connecté à la plateforme : seul le client valide son planning."}, status_code=403)
    try:
        mois = str((await request.json()).get("mois") or "")
    except (ValueError, AttributeError):
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", mois):
        return JSONResponse({"erreur": "Mois inconnu."}, status_code=400)
    if _limite_demandes_atteinte(token):
        return JSONResponse({"erreur": "Trop de demandes en peu de temps, réessayez plus tard."}, status_code=429)
    elements = _elements_planning_page_client(_publications_a_venir_page_client(db, client), stories.stories_page_client(db, client))
    nombre = planning_client.valider(db, client.id, mois, elements)
    if not nombre:
        return JSONResponse({"erreur": "Il n'y a rien à valider pour ce mois."}, status_code=404)
    notifications.notifier("Planning validé", f"{client.nom} a validé son planning {planning_client.de_mois(mois)} ({nombre} publication{'s' if nombre > 1 else ''}).",
                           url=f"https://web-production-bf59a.up.railway.app/calendrier?qui=c:{client.id}&mois={mois}")
    return JSONResponse({"ok": True})


@app.post("/p/{token}/interet")
async def page_publique_interet(token: str, request: Request, db: Session = Depends(obtenir_session)):
    """Le client dit qu'un canal ou une prestation l'interesse : enregistre et notifie (une seule fois par sujet et par semaine)."""
    client = _client_par_token(db, token)
    if not client:
        return JSONResponse({"erreur": "Page introuvable."}, status_code=404)
    try:
        corps = await request.json()
    except ValueError:
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    sujet = str(corps.get("sujet") or "")
    if sujet not in SUJETS_INTERET_PAGE_CLIENT:
        return JSONResponse({"erreur": "Sujet inconnu."}, status_code=400)
    if _limite_demandes_atteinte(token):
        return JSONResponse({"erreur": "Trop de demandes en peu de temps, réessayez plus tard."}, status_code=429)
    deja = db.query(models.DemandeClient).filter(
        models.DemandeClient.client_id == client.id, models.DemandeClient.type == "interet", models.DemandeClient.reseau == sujet,
        models.DemandeClient.cree_le >= datetime.utcnow() - timedelta(days=7),
    ).first()
    if not deja:
        geo = sujet == "geo"
        db.add(models.DemandeClient(client_id=client.id, type="interet", reseau=sujet,
                                    message="Souhaite savoir si l'option est possible pour son site : à vérifier d'abord (CMS, configuration)." if geo else "Souhaite en savoir plus."))
        db.commit()
        notifications.notifier(
            "Un client est intéressé",
            f"{client.nom} voudrait savoir si l'option « réponses des IA » est possible pour son site (à vérifier : CMS, configuration)." if geo else f"{client.nom} souhaite en savoir plus sur : {sujet}.",
            url=f"https://web-production-bf59a.up.railway.app/clients/{client.id}#page-client",
        )
    return JSONResponse({"ok": True})


@app.post("/clients/{client_id}/demandes/{demande_id}/traitee")
def marquer_demande_traitee(client_id: int, demande_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    demande = db.get(models.DemandeClient, demande_id)
    if demande and demande.client_id == client_id:
        demande.statut = "TRAITEE"
        db.commit()
    return RedirectResponse(f"/clients/{client_id}#page-client", status_code=303)


def _amorce_reponse_demande(client) -> str:
    """Texte deja present dans la zone de reponse : ce qui est ecrit a l'ecran est exactement ce qui part."""
    prenom = (client.prenom or "").strip()
    return (f"Bonjour {prenom}," if prenom else "Bonjour,") + "\n\n\n\nJonathan"


def _email_reponse_demande(demande, texte: str, lien_page: str) -> tuple[str, str]:
    """
    Sujet et corps de l'e-mail. Formulations neutres (ni « tu » ni « vous » imposes : c'est le texte de Jonathan qui donne le ton).
    La demande n'est citee que pour une modification : pour un « interet », le message enregistre n'a pas ete ecrit par le client.
    """
    modification = demande.type == "modification"
    reseau = "story" if demande.reseau == "story" else NOMS_RESEAUX_PAGE_CLIENT.get(demande.reseau, demande.reseau)
    sujet = "Réponse à la demande de modification" if modification else "Réponse à la demande d'information"
    if modification and demande.date_post:
        sujet += f" ({reseau}, {demande.date_post})"

    def en_html(valeur: str) -> str:
        return echapper_html(valeur).replace("\r", "").replace("\n", "<br>")

    corps = (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.5;color:#1f2937;background:#ffffff">'
        f"<p>{en_html(texte)}</p>"
    )
    if modification:
        concerne = f"publication {reseau}" + (f" du {demande.date_post}" if demande.date_post else "")
        if demande.reseau == "story":
            concerne = "story" + (f" du {demande.date_post}" if demande.date_post else "")
        corps += (
            '<div style="margin-top:22px;border-left:3px solid #d1d5db;padding:2px 0 2px 12px;color:#4b5563;font-size:13px">'
            f"Demande reçue le {heure_locale(demande.cree_le, '%d/%m/%Y')}, {en_html(concerne)} :<br>"
            f"<em>{en_html(demande.message or '')}</em></div>"
        )
    if lien_page:
        corps += f'<p style="margin-top:18px"><a href="{echapper_html(lien_page)}" style="color:#1d4ed8">Voir la page de suivi des publications</a></p>'
    return sujet[:200], corps + "</div>"


@app.post("/clients/{client_id}/demandes/{demande_id}/repondre")
def repondre_demande_client(client_id: int, demande_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
    """Envoie la reponse de Jonathan par e-mail et marque la demande traitee. Rien ne part sans ce clic."""
    if rediriger_si_non_connecte(request):
        return JSONResponse({"erreur": "Reconnectez-vous puis recommencez."}, status_code=401)
    demande = db.get(models.DemandeClient, demande_id)
    if not demande or demande.client_id != client_id:
        return JSONResponse({"erreur": "Demande introuvable."}, status_code=404)
    client = demande.client
    texte = str(corps.get("texte") or "").replace("\r\n", "\n").strip()
    destinataire = str(corps.get("destinataire") or "").strip()
    if not texte or " ".join(texte.split()) == " ".join(_amorce_reponse_demande(client).split()):
        return JSONResponse({"erreur": "Écrivez votre réponse avant de l'envoyer."}, status_code=400)
    if len(texte) > 5000:
        return JSONResponse({"erreur": "Réponse trop longue (5 000 caractères au plus)."}, status_code=400)
    if not re.fullmatch(r"[^@\s,;<>\"']+@[^@\s,;<>\"']+\.[^@\s,;<>\"'.]+", destinataire):
        return JSONResponse({"erreur": "Indiquez une seule adresse e-mail valide."}, status_code=400)
    if not brevo_email.identifiants_configures():
        return JSONResponse({"erreur": "L'envoi d'e-mails n'est pas configuré (Brevo)."}, status_code=400)

    # La demande est reservee avant l'envoi : un double clic ou un second onglet ne peut pas envoyer deux fois.
    prise = db.query(models.DemandeClient).filter_by(id=demande.id, statut="NOUVELLE").update({"statut": "TRAITEE"})
    db.commit()
    if not prise:
        return JSONResponse({"erreur": "Cette demande est déjà traitée : rechargez la page."}, status_code=409)
    sujet, contenu = _email_reponse_demande(demande, texte, _lien_page_client(request, client))
    retour = EMAIL_NOTIFICATION_LEADS if re.fullmatch(r"[^@\s,;]+@[^@\s,;]+", EMAIL_NOTIFICATION_LEADS.strip()) else ""
    try:
        brevo_email.envoyer_email(destinataire, (client.prenom or client.nom or "").strip(), sujet, contenu, repondre_a=retour.strip())
    except (RuntimeError, requests.RequestException) as e:
        demande.statut = "NOUVELLE"
        db.commit()
        incertain = " Brevo n'a pas répondu : vérifiez dans Brevo que rien n'est parti avant de renvoyer." if isinstance(e, requests.Timeout) else ""
        return JSONResponse({"erreur": f"L'e-mail n'est pas parti, la demande reste à traiter.{incertain} ({str(e)[:200]})"}, status_code=502)
    db.add(models.ReponseDemandeClient(demande_id=demande.id, destinataire=destinataire, texte=texte))
    db.commit()
    return JSONResponse({"ok": True})


_SUGGESTIONS_PHOTO = {}                 # post -> (instant, photo suggeree) : une seule analyse par heure et par brouillon, meme si la page est rechargee


@app.get("/posts/{post_id}/photo-suggeree")
def photo_suggeree_post(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    La photo de la fiche qui illustre le mieux ce post, choisie par l'IA parmi celles qui ne sont pas sur les 10 derniers posts du client
    (voir photos_posts). {"photo": {url, miniature, categorie} ou null, "message"}.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    post = db.get(models.Post, post_id)
    if not post:
        return JSONResponse({"erreur": "Post introuvable."}, status_code=404)
    client = db.get(models.Client, post.client_id)
    deja = _SUGGESTIONS_PHOTO.get(post_id)
    if deja and datetime.now().timestamp() - deja[0] < 3600:
        photo = deja[1]
    else:
        contexte = photos_posts.preparer(db, client) if client else None
        if not contexte:
            return JSONResponse({"photo": None, "message": "Ce client n'a pas de fiche Google reliée."})
        photo = photos_posts.choisir_pour(contexte, [{"titre": post.titre, "texte": post.texte}], details=True)[0]
        _SUGGESTIONS_PHOTO[post_id] = (datetime.now().timestamp(), photo)
    if not photo:
        return JSONResponse({"photo": None, "message": "Toutes les photos de la fiche ont servi dans les 10 derniers posts : ajoutez-en de nouvelles sur la fiche, ou générez une image."})
    return JSONResponse({"photo": {k: photo.get(k, "") for k in ("url", "miniature", "categorie")}, "message": ""})


@app.get("/clients/{client_id}/photos-fiche")
def photos_fiche_client(client_id: int, request: Request, token: str = "", db: Session = Depends(obtenir_session)):
    """Une page (24) des photos deja presentes sur la fiche Google, avec le jeton de la suivante : affichage progressif."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client or not client.account_id or not client.location_id:
        return JSONResponse({"erreur": "Ce client n'a pas de fiche Google associée."}, status_code=404)
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse({"erreur": "Compte Google non valide (à reconnecter depuis Comptes Google)."}, status_code=400)
    try:
        photos, suivant = google_business.lister_photos_page(
            identifiants, client.account_id, client.location_id, token or None, NB_PHOTOS_PAR_PAGE,
        )
    except Exception as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=502)
    recentes = {
        p.image_url for p in db.query(models.Post).filter(models.Post.client_id == client.id, models.Post.statut != "SUPPRIME")
        .order_by(models.Post.cree_le.desc()).limit(NB_POSTS_RECENTS_PHOTO).all() if p.image_url
    }
    for photo in photos:
        photo["date_publication_affichee"] = _date_photo_affichee(photo.get("date_publication", ""))
        photo["deja_utilisee"] = photo["url"] in recentes
    return JSONResponse({"photos": photos, "suivant": suivant})


@app.post("/clients/{client_id}/citations/verifier")
async def verifier_citations_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Verifie a la demande la presence de la fiche sur quelques annuaires tiers
    (voir citations.py) - jamais automatique, chaque annuaire coche consomme
    une requete DataForSEO facturee a l'usage.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    formulaire = await request.form()
    annuaires_ids = [v for v in formulaire.getlist("annuaires") if v.strip()]
    if not annuaires_ids:
        return _reponse_detail_client(request, db, client, erreur_citations="Cochez au moins un annuaire a verifier.")

    if not client.account_id or not client.location_id:
        return _reponse_detail_client(
            request, db, client, erreur_citations="Ce client n'a pas de fiche Google associee."
        )

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return _reponse_detail_client(
            request, db, client,
            erreur_citations="Compte Google non valide pour ce client (a reconnecter depuis Comptes Google).",
        )

    try:
        infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
        adresse = infos.get("storefrontAddress") or {}
        ville = adresse.get("locality", "")
        code_pays = adresse.get("regionCode", "")
    except Exception as erreur:
        return _reponse_detail_client(
            request, db, client, erreur_citations=f"Impossible de lire l'adresse de la fiche : {erreur}"
        )

    try:
        resultats = citations.verifier_citations(client.nom, ville, code_pays, annuaires_ids)
    except Exception as erreur:
        return _reponse_detail_client(request, db, client, erreur_citations=str(erreur))

    return _reponse_detail_client(request, db, client, resultats_citations=resultats)


def _capturer_reference_protection(client: models.Client, infos: dict) -> None:
    """Enregistre l'etat actuel des champs surveilles comme reference et active la protection."""
    valeurs = google_location.valeurs_protegees(infos)
    client.protection_titre_ref = valeurs["titre"]
    client.protection_telephone_ref = valeurs["telephone"]
    client.protection_categorie_id_ref = valeurs["categorie_id"]
    client.protection_categorie_nom_ref = valeurs["categorie_nom"]
    client.protection_statut_ref = valeurs["statut_ouvert"]
    client.protection_reference_maj_le = datetime.utcnow()
    client.protection_fiche_active = True


@app.post("/clients/{client_id}/protection/activer")
def activer_protection_fiche(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Capture l'etat actuel des champs surveilles (nom, telephone, categorie
    principale, statut) comme reference, puis active la protection - voir
    planificateur.verifier_protection_fiches pour la verification quotidienne.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    if not client.account_id or not client.location_id:
        return _reponse_detail_client(
            request, db, client, erreur_protection="Ce client n'a pas de fiche Google associee."
        )

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return _reponse_detail_client(
            request, db, client,
            erreur_protection="Compte Google non valide pour ce client (a reconnecter depuis Comptes Google).",
        )

    try:
        infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
    except Exception as erreur:
        return _reponse_detail_client(request, db, client, erreur_protection=f"Impossible de lire la fiche : {erreur}")

    _capturer_reference_protection(client, infos)
    db.commit()
    return RedirectResponse(f"/clients/{client_id}", status_code=303)


@app.post("/clients/protection/activer-toutes")
def activer_protection_toutes_fiches(request: Request, db: Session = Depends(obtenir_session)):
    """
    Active la protection en une fois sur toutes les fiches qui ne l'ont pas
    encore (voir _capturer_reference_protection) - pratique pour l'activer sur
    l'ensemble des clients existants plutot que fiche par fiche. Une fiche en
    erreur (token expire, fiche non lisible...) est simplement ignoree, les
    autres sont quand meme activees.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    clients = (
        db.query(models.Client)
        .filter(models.Client.account_id != "", models.Client.location_id != "")
        .filter(models.Client.protection_fiche_active.is_(False))
        .all()
    )

    identifiants_par_compte = {}
    for client in clients:
        compte_id = client.compte_google_id
        if compte_id not in identifiants_par_compte:
            identifiants_par_compte[compte_id] = google_oauth.obtenir_identifiants(db, compte_id)
        identifiants = identifiants_par_compte[compte_id]
        if not identifiants:
            continue

        try:
            infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
        except Exception:
            continue

        _capturer_reference_protection(client, infos)
        db.commit()

    return RedirectResponse("/alertes", status_code=303)


@app.post("/clients/{client_id}/protection/desactiver")
def desactiver_protection_fiche(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    client.protection_fiche_active = False
    db.commit()
    return RedirectResponse(f"/clients/{client_id}", status_code=303)


def _dates_publication_choisies(dates_brutes: list) -> list:
    """Dates valides choisies dans le calendrier, triees : le 1er post genere prend la plus proche (voir claude_generation.bloc_dates_publication)."""
    dates = []
    for brute in dates_brutes or []:
        try:
            dates.append(date.fromisoformat(str(brute).strip()))
        except ValueError:
            continue
    return sorted(dates)


def _mode_image_demande(formulaire) -> str:
    """
    Image des posts generes sur la fiche d'un client : « fiche » (photo de la fiche choisie par l'IA, par defaut), « ia » (image creee par l'IA pour
    chaque post, utile quand la fiche a peu de photos) ou « aucune ». Ancien formulaire (case a cocher) : comme _photo_auto_demandee.
    """
    mode = formulaire.get("mode_image")
    if mode in ("fiche", "ia", "aucune"):
        return mode
    return "fiche" if _photo_auto_demandee(formulaire) else "aucune"


def _photo_auto_demandee(formulaire) -> bool:
    """Case « photo de la fiche sur chaque post » : cochee par defaut (un formulaire qui ne la connait pas encore la demande aussi)."""
    if not formulaire.get("photo_auto_presente"):
        return True
    return formulaire.get("photo_auto") == "1"


@app.post("/clients/{client_id}/generer")
async def generer_posts_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    formulaire = await request.form()
    try:
        nombre_posts = int(formulaire.get("nombre_posts", "7"))
    except ValueError:
        nombre_posts = 7

    # Dates optionnelles preselectionnees (une par post, dans l'ordre) : le
    # champ de date de chaque post est prerempli avec, mais le post reste en
    # BROUILLON - juste un gain de temps a la relecture, pas une programmation
    # automatique (voir aussi programmer_brouillons_masse, qui lui programme
    # reellement avec des dates espacees automatiquement).
    dates_brutes = [d for d in formulaire.getlist("dates_prevues")[:nombre_posts]]

    localisation = None
    if client.localisation_active and client.localisation_latitude is not None:
        localisation = {
            "ville": client.localisation_ville,
            "latitude": client.localisation_latitude,
            "longitude": client.localisation_longitude,
            "rayon_km": client.localisation_rayon_km,
        }

    dates_choisies = _dates_publication_choisies(dates_brutes)                                    # chaque post est ecrit pour sa date : saison et evenements proches de cette date
    try:
        posts_generes = claude_generation.generer_posts_pour_client(
            _contexte_ia_client(client), nombre_posts, _sujets_deja_traites_client(db, client.id), localisation, dates_choisies
        )
    except Exception as erreur:
        return _reponse_detail_client(request, db, client, erreur_generation=str(erreur), code=500)
    dates_brutes = [d.isoformat() for d in dates_choisies]
    photos = [""] * len(posts_generes)
    mode_image = _mode_image_demande(formulaire)
    if mode_image == "fiche":                         # une photo de la fiche sur chaque post : la plus adaptee, differente, pas vue dans les 10 derniers posts
        contexte_photos = photos_posts.preparer(db, client)
        photos = await run_in_threadpool(photos_posts.choisir_pour, contexte_photos, posts_generes)

    nouveaux_posts = []
    for index, post_genere in enumerate(posts_generes):
        date_prevue = None
        if index < len(dates_brutes) and dates_brutes[index].strip():
            try:
                date_prevue = date.fromisoformat(dates_brutes[index].strip())
            except ValueError:
                date_prevue = None
        nouveau = models.Post(
            client_id=client.id,
            titre=post_genere["titre"],
            texte=post_genere["texte"],
            prompt_image=post_genere["prompt_image"],
            image_url=photos[index] if index < len(photos) else "",
            statut="BROUILLON",
            date_prevue=date_prevue,
        )
        db.add(nouveau)
        nouveaux_posts.append(nouveau)
    db.commit()
    if mode_image == "ia":                            # images IA creees depuis la page du client, une par une, avec l'avancement (voir client_detail.html)
        return RedirectResponse(f"/clients/{client_id}?images_ia=" + ",".join(str(p.id) for p in nouveaux_posts), status_code=303)

    return RedirectResponse(f"/clients/{client_id}", status_code=303)


@app.post("/clients/{client_id}/posts/brouillons/programmer_masse")
def programmer_brouillons_masse(
    client_id: int,
    request: Request,
    date_debut: str = Form(...),
    intervalle_jours: int = Form(3),
    heure_mode: str = Form("0830"),
    heure_h: str = Form(""),
    heure_m: str = Form(""),
    db: Session = Depends(obtenir_session),
):
    """
    Programme tous les brouillons d'un client en une seule action, avec des
    dates espacees automatiquement (ex : tous les 3 jours a partir de la date
    de depart) - evite d'ouvrir chaque post un par un pour lui donner sa date.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    try:
        premiere_date = date.fromisoformat(date_debut)
    except ValueError:
        return HTMLResponse("Date invalide.", status_code=400)

    intervalle_jours = max(1, intervalle_jours)
    heure_programmee = _heure_depuis_formulaire({"heure_mode": heure_mode, "heure_h": heure_h, "heure_m": heure_m})

    brouillons = (
        db.query(models.Post)
        .filter(models.Post.client_id == client_id, models.Post.statut == "BROUILLON")
        .order_by(models.Post.id)
        .all()
    )
    for index, post in enumerate(brouillons):
        post.date_prevue = premiere_date + timedelta(days=index * intervalle_jours)
        post.heure_prevue = heure_programmee
        post.statut = "A_PUBLIER"
    db.commit()

    return RedirectResponse(f"/clients/{client_id}", status_code=303)


@app.post("/clients/{client_id}/posts/creer")
def creer_post_manuel(
    client_id: int, request: Request, titre: str = Form(""), texte: str = Form(...),
    db: Session = Depends(obtenir_session),
):
    """Cree un post directement, sans passer par la generation IA."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    if not texte.strip():
        return _reponse_detail_client(
            request, db, client, erreur_post_manuel="Le texte du post ne peut pas etre vide.", code=400
        )

    db.add(models.Post(client_id=client.id, titre=titre.strip(), texte=texte, statut="BROUILLON"))
    db.commit()

    return RedirectResponse(f"/clients/{client_id}", status_code=303)


NB_MAX_DOCUMENTS_PAR_ENVOI = 30


@app.post("/clients/{client_id}/documents")
def ajouter_document_client(
    client_id: int, request: Request, fichiers: list[UploadFile] = File(default=[]), fichier: UploadFile = File(default=None), db: Session = Depends(obtenir_session)
):
    """Ajoute un ou plusieurs documents (PDF, Word, page web, texte) a la base de connaissances : chaque fichier lisible est ajoute, les autres sont signales un par un."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    envoyes = [f for f in (list(fichiers or []) + ([fichier] if fichier is not None else [])) if f is not None and (f.filename or "")]
    if not envoyes:
        return _reponse_detail_client(request, db, client, erreur_document="Choisissez au moins un fichier.", code=400)
    if len(envoyes) > NB_MAX_DOCUMENTS_PAR_ENVOI:
        return _reponse_detail_client(request, db, client, erreur_document=f"{NB_MAX_DOCUMENTS_PAR_ENVOI} fichiers au maximum par envoi.", code=400)
    ajoutes, erreurs = 0, []
    for envoye in envoyes:
        nom = (envoye.filename or "document")[:200]
        try:
            texte_extrait = documents.extraire_texte(nom, envoye.file.read())
        except Exception as erreur:
            erreurs.append(f"{nom} : {erreur}")
            continue
        db.add(models.DocumentConnaissance(client_id=client.id, nom_fichier=nom, texte_extrait=texte_extrait))
        ajoutes += 1
    db.commit()
    if erreurs:                                           # certains fichiers n'ont pas pu etre lus : les autres sont deja ajoutes
        debut = f"{ajoutes} document{'s' if ajoutes > 1 else ''} ajouté{'s' if ajoutes > 1 else ''}. " if ajoutes else ""
        return _reponse_detail_client(request, db, client, erreur_document=debut + " ; ".join(erreurs), code=200 if ajoutes else 400)

    return RedirectResponse(f"/clients/{client_id}", status_code=303)


@app.post("/clients/{client_id}/documents/{document_id}/supprimer")
def supprimer_document_client(client_id: int, document_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    document = db.get(models.DocumentConnaissance, document_id)
    if document and document.client_id == client_id:
        db.delete(document)
        db.commit()

    return RedirectResponse(f"/clients/{client_id}", status_code=303)


def _importer_site_dans_base(db: Session, client, adresse: str) -> dict:
    """
    Lit le site (voir import_site) et en fait UN document de la base de connaissances, nomme « Site web : domaine » ; un import precedent du meme site est remplace.
    RuntimeError (message clair) si le site est illisible : rien n'est alors modifie.
    """
    resultat = import_site.importer(adresse)
    accueil = resultat["pages"][0]["url"] if resultat["pages"] else adresse
    nom = "Site web : " + (urlparse(accueil).hostname or adresse)
    ancien = db.query(models.DocumentConnaissance).filter(models.DocumentConnaissance.client_id == client.id, models.DocumentConnaissance.nom_fichier == nom).first()
    if ancien:
        ancien.texte_extrait = resultat["texte"]
        ancien.cree_le = datetime.utcnow()
    else:
        db.add(models.DocumentConnaissance(client_id=client.id, nom_fichier=nom, texte_extrait=resultat["texte"]))
    if not (client.site_web or "").strip():
        client.site_web = analyse_site._url(adresse) or ""
    db.commit()
    resultat["document_id"] = (ancien or db.query(models.DocumentConnaissance).filter_by(client_id=client.id, nom_fichier=nom).order_by(models.DocumentConnaissance.id.desc()).first()).id
    return resultat


def _pages_du_document(texte: str) -> list:
    """Pages d'un document importe depuis un site : [{"titre", "url", "caracteres"}] d'apres les lignes « === Page : titre (adresse) === »."""
    reperes = list(re.finditer(r"^=== Page : (.*) \((https?://[^\s)]+)\) ===$", texte or "", re.MULTILINE))
    pages = []
    for i, m in enumerate(reperes):
        fin = reperes[i + 1].start() if i + 1 < len(reperes) else len(texte)
        pages.append({"titre": m.group(1), "url": m.group(2), "caracteres": max(0, fin - m.end()) })
    return pages


@app.get("/clients/{client_id}/documents/{document_id}", response_class=HTMLResponse)
def voir_document_client(client_id: int, document_id: int, request: Request, import_fait: int = 0, vides: int = 0, db: Session = Depends(obtenir_session)):
    """Ce que l'IA lit d'un document de la base de connaissances : texte complet et, pour un site importe, la liste des pages lues."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    document = db.get(models.DocumentConnaissance, document_id)
    client = db.get(models.Client, client_id)
    if not client or not document or document.client_id != client_id:
        return HTMLResponse("Document introuvable.", status_code=404)
    texte = document.texte_extrait or ""
    return templates.TemplateResponse(request, "document_connaissance.html", {
        "client": client, "document": document, "pages": _pages_du_document(texte), "nb_caracteres": len(texte), "import_fait": bool(import_fait), "vides": max(0, vides),
        "date": document.cree_le.strftime("%d/%m/%Y à %H:%M") if document.cree_le else "",
    })


@app.get("/clients/{client_id}/documents/{document_id}/texte.txt")
def telecharger_document_client(client_id: int, document_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    document = db.get(models.DocumentConnaissance, document_id)
    if not document or document.client_id != client_id:
        return HTMLResponse("Document introuvable.", status_code=404)
    nom = re.sub(r"[^A-Za-z0-9._-]+", "_", (document.nom_fichier or "document")).strip("_")[:80] or "document"
    return PlainTextResponse(document.texte_extrait or "", headers={"Content-Disposition": f'attachment; filename="{nom}.txt"'})


@app.post("/clients/{client_id}/documents/importer-site")
async def importer_site_client(client_id: int, request: Request, adresse: str = Form(""), db: Session = Depends(obtenir_session)):
    """Importe le texte du site du client dans sa base de connaissances (adresse saisie, sinon celle de sa fiche)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)
    try:
        resultat = await run_in_threadpool(_importer_site_dans_base, db, client, adresse.strip() or client.site_web or client.wordpress_url or "")
    except Exception as erreur:
        return _reponse_detail_client(request, db, client, erreur_document=str(erreur), code=400)
    return RedirectResponse(f"/clients/{client_id}/documents/{resultat['document_id']}?import_fait=1&vides={resultat['vides']}", status_code=303)


NB_MAX_PHOTOS_REFERENCE = 5


NB_RETENTATIVES_CONTROLE_IMAGE = 2     # une image avec du texte ou un logo est refaite 2 fois au plus avant d'etre montree avec un avertissement
NB_MAX_PHOTOS_AMBIANCE = 60
NB_MAX_REFERENCES_IMAGE = 10        # Gemini accepte 14 images de reference au maximum


def _references_ambiance(client, maximum: int = NB_MAX_REFERENCES_IMAGE) -> list:
    """
    Photos de reference d'une fiche pour une image IA, en JPEG : d'abord ses photos de reference (un collage, par exemple), puis un echantillon pris au
    hasard dans sa bibliotheque d'ambiance, 10 au plus au total. Le tirage change a chaque image, ce qui varie les inspirations. Photo illisible : ignoree.
    """
    urls = [p.image_url for p in client.photos_reference][:maximum]
    bibliotheque = [p.image_url for p in client.photos_ambiance]
    random.shuffle(bibliotheque)
    urls += bibliotheque[:max(0, maximum - len(urls))]
    images = []
    for url in urls:
        try:
            images.append(_jpeg_normalise(requests.get(url, timeout=20).content, 1536))
        except Exception:
            continue
    return images


def _references_fiche_google(db, client, maximum: int = 6) -> list:
    """Photos recentes de la fiche Google, en JPEG, pour inspirer une image IA quand la bibliotheque d'ambiance est vide ([] si la fiche est illisible)."""
    contexte = photos_posts.preparer(db, client)
    if not contexte:
        return []
    try:
        photos, _ = google_business.lister_photos_page(contexte["identifiants"], contexte["account_id"], contexte["location_id"], None, 60)
    except Exception:
        return []
    images = []
    for photo in photos_posts.candidates(photos, set())[:maximum]:
        try:
            images.append(_jpeg_normalise(requests.get(photo["url"], timeout=20).content, 1536))
        except Exception:
            continue
    return images


async def _image_ia_actu_salveo(db, client, article: str, description: str, s_inspirer: bool, options: dict = None):
    """
    Image IA d'une actu Salvéo (voir actus_salveo.py), au format paysage, avec les options de la publication multi-reseaux. s_inspirer : dans l'ambiance
    des vraies photos de Salvéo ; les options « mots en francais », « couleurs de la marque » et « qui apparait » ne s'appliquent alors pas.
    """
    options, references = dict(options or {}), []
    if s_inspirer:
        references = await run_in_threadpool(_references_ambiance, client) or await run_in_threadpool(_references_fiche_google, db, client)
    if references:
        retenues = {**{cle: valeur for cle, valeur in options.items() if cle in CLES_OPTIONS_AMBIANCE}, "personnes": "lieu_reference"}
    else:
        retenues = options
    donnees = {"prompt_image": description, "texte_post": article, "options": retenues,
               "inclure_reference": bool(references) or options.get("personnes") in ("moi", "moi_client", "lieu_reference")}
    charge, code = await _generer_image_ia_pour_client(db, client, donnees, "16:9", f"actu-salveo-{client.id}", references=references or None, agences=bool(references),
                                                       securite=_securite_image(options))
    if code == 200 and s_inspirer and not references:
        charge["avertissement"] = ((charge.get("avertissement") or "") + " Aucune photo de Salvéo n'a pu être lue : l'image ne s'inspire que du texte.").strip()
    return charge, code


# --- Prompteur pour telephone -------------------------------------------------------------------------------------------------------------
# Page web installable (« Ajouter a l'ecran d'accueil ») : camera selfie, texte en surimpression en haut de l'ecran, defilement qui suit la voix.
# Le suivi de la voix passe par Whisper (petits extraits du meme micro, voir static/prompteur_suivi.js) : la reconnaissance vocale du navigateur,
# elle, entre souvent en conflit avec l'enregistrement du son sur telephone.

DUREES_PROMPTEUR = (30, 60, 90, 120, 180)
HALLUCINATIONS_WHISPER = re.compile(r"sous-?titr|amara\.org|merci d.avoir (?:regard|suivi|[ée]cout)|abonnez-vous|n.oubliez pas de vous abonner|a bient[oô]t pour de nouvelles", re.IGNORECASE)


def _page_prompteur(request: Request, db: Session):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    marque = _client_marque_personnelle(db)
    return templates.TemplateResponse(request, "prompteur.html", {
        "scripts": db.query(models.ScriptVideo).order_by(models.ScriptVideo.cree_le.desc()).limit(40).all(),
        "clients": db.query(models.Client).order_by(models.Client.nom).all(), "client_marque_id": marque.id if marque else None,
        "durees": DUREES_PROMPTEUR, "transcription_disponible": bool(whatsapp_business.CLE_OPENAI),
        "version_js": int(os.path.getmtime(os.path.join(DOSSIER_APP, "static", "prompteur_suivi.js"))),
        "version_regard": int(os.path.getmtime(os.path.join(DOSSIER_APP, "static", "prompteur_regard.js"))),
    })


@app.get("/prompteur", response_class=HTMLResponse)
def page_prompteur(request: Request, db: Session = Depends(obtenir_session)):
    return _page_prompteur(request, db)


@app.get("/prompteur/", response_class=HTMLResponse)
def page_prompteur_barre(request: Request, db: Session = Depends(obtenir_session)):
    return _page_prompteur(request, db)


@app.get("/prompteur/manifest.webmanifest")
def prompteur_manifest():
    """Manifeste de l'application installable (public : le navigateur le lit avant toute connexion)."""
    return JSONResponse({
        "name": "Prompteur", "short_name": "Prompteur", "description": "Prompteur vocal pour se filmer en selfie.",
        "start_url": "/prompteur/", "scope": "/prompteur/", "display": "standalone", "orientation": "any",
        "background_color": "#000000", "theme_color": "#000000", "lang": "fr",
        "icons": [
            {"src": "/static/prompteur-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/static/prompteur-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/static/prompteur-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }, media_type="application/manifest+json")


@app.get("/prompteur/sw.js")
def prompteur_service_worker():
    """Service worker minimal (aucune mise en cache) : sa presence rend la page installable sur Android."""
    return Response("self.addEventListener('fetch', () => {});\n", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.post("/prompteur/generer")
async def prompteur_generer(request: Request, db: Session = Depends(obtenir_session)):
    """Texte a lire face camera, ecrit par l'IA. Corps : sujet, secondes (30, 60, 90, 120 ou 180), ton (naturel, dynamique, pose), client_id (facultatif : contexte de l'entreprise)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    try:
        recu = await request.json()
    except Exception:
        recu = None
    if not isinstance(recu, dict):
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    sujet = " ".join(str(recu.get("sujet") or "").split())[:600]
    if not sujet:
        return JSONResponse({"erreur": "Indiquez le sujet de la video."}, status_code=400)
    try:
        secondes = int(recu.get("secondes") or 60)
    except (TypeError, ValueError):
        secondes = 60
    secondes = secondes if secondes in DUREES_PROMPTEUR else 60
    ton = recu.get("ton") if recu.get("ton") in ("naturel", "dynamique", "pose") else "naturel"
    client = None
    if str(recu.get("client_id") or "").isdigit():
        client = db.get(models.Client, int(recu["client_id"]))
    cta = recu.get("cta") if recu.get("cta") in claude_generation.CTA_PROMPTEUR and recu.get("cta") != "defaut" else ""
    try:
        texte = await run_in_threadpool(claude_generation.generer_texte_prompteur, sujet, secondes, ton, _contexte_prompteur(db, client),
                                        **({"cta": cta} if cta else {}))
    except Exception as erreur:
        return JSONResponse({"erreur": f"Impossible d'ecrire le texte : {erreur}"}, status_code=500)
    return JSONResponse({"texte": texte, "mots": len(texte.split())})


def _contexte_prompteur(db: Session, client) -> str:
    """Ce que l'IA sait de l'entreprise pour ecrire un texte de prompteur : sa fiche, sa ville et quelques extraits d'avis deja mis en avant (vrais avis, jamais inventes)."""
    if not client:
        return ""
    morceaux = [_contexte_ia_client(client)]
    ville = (getattr(client, "localisation_ville", "") or "").strip()
    if ville:
        morceaux.append(f"Ville de l'entreprise : {ville}.")
    avis = [a.extrait.strip() for a in db.query(models.AvisMisEnAvant).filter(models.AvisMisEnAvant.client_id == client.id)
            .order_by(models.AvisMisEnAvant.utilise_le.desc()).limit(5).all() if (a.extrait or "").strip()]
    if avis:
        morceaux.append("Extraits d'avis réels de clients (tu peux en citer un fidèlement, sans le modifier) :\n" + "\n".join(f"- {a[:220]}" for a in avis))
    return "\n\n".join(m for m in morceaux if m)


@app.post("/prompteur/accroches")
async def prompteur_accroches(request: Request, db: Session = Depends(obtenir_session)):
    """Trois autres accroches pour le texte en cours (corps : texte, client_id facultatif). Reponse : {"accroches": [...]}."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    try:
        recu = await request.json()
    except Exception:
        recu = None
    if not isinstance(recu, dict) or not str(recu.get("texte") or "").strip():
        return JSONResponse({"erreur": "Ecrivez d'abord le texte."}, status_code=400)
    client = db.get(models.Client, int(recu["client_id"])) if str(recu.get("client_id") or "").isdigit() else None
    try:
        accroches = await run_in_threadpool(claude_generation.accroches_prompteur, str(recu["texte"]), _contexte_prompteur(db, client))
    except Exception as erreur:
        return JSONResponse({"erreur": f"Impossible de proposer des accroches : {erreur}"}, status_code=500)
    return JSONResponse({"accroches": accroches})


@app.post("/prompteur/transcrire")
async def prompteur_transcrire(request: Request, fichier: UploadFile = File(...), vocabulaire: str = Form("")):
    """
    Transcrit un court extrait (WAV mono 16 kHz, quelques secondes) pour que le texte suive la lecture. vocabulaire : mots du texte difficiles a reconnaitre
    (noms propres, termes du metier), jamais une phrase entiere. Reponse : {"texte"} ; vide si l'extrait ne contient que du silence ou une hallucination connue de Whisper.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    if not whatsapp_business.CLE_OPENAI:
        return JSONResponse({"erreur": "Transcription indisponible : cle OpenAI manquante."}, status_code=503)
    octets = await fichier.read(3 * 1024 * 1024 + 1)
    if not octets or len(octets) > 3 * 1024 * 1024:
        return JSONResponse({"erreur": "Extrait audio vide ou trop long."}, status_code=400)
    try:
        texte = await run_in_threadpool(whatsapp_business.transcrire_audio, octets, "audio/wav", vocabulaire)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Transcription impossible : {erreur}"}, status_code=502)
    texte = " ".join((texte or "").split())
    return JSONResponse({"texte": "" if HALLUCINATIONS_WHISPER.search(texte) else texte})


# --- Enregistrements du prompteur : gardes dans l'archive des creations (genre « video », meta source = prompteur), sous-titres via le montage video

TAILLE_MAX_ENREGISTREMENT_PROMPTEUR = 250 * 1024 * 1024
FORMATS_PROMPTEUR = {"portrait": "vertical", "large": "vertical", "paysage": "horizontal"}


def _meta_creation(ligne) -> dict:
    try:
        meta = json.loads(ligne.meta_json or "{}")
    except ValueError:
        meta = {}
    return meta if isinstance(meta, dict) else {}


def _enregistrement_prompteur(db: Session, identifiant: int):
    ligne = db.get(models.Creation, identifiant)
    return ligne if ligne and ligne.genre == "video" and _meta_creation(ligne).get("source") == "prompteur" else None


def _enregistrement_prompteur_dict(ligne) -> dict:
    meta = _meta_creation(ligne)
    urls = json.loads(ligne.urls_json or "[]")
    return {"id": ligne.id, "titre": ligne.titre, "url": urls[0] if urls else "", "date": ligne.cree_le.strftime("%d/%m/%Y %H:%M") if ligne.cree_le else "",
            "duree": round(ligne.duree or 0), "orientation": meta.get("orientation", "portrait"), "taille": meta.get("taille", 0), "client_id": ligne.client_id,
            "texte": (meta.get("texte") or "")[:3000], "coupe": bool(meta.get("coupes")), "avertissement": meta.get("avertissement", "")}


DOSSIER_ENVOIS_PROMPTEUR = os.path.join(tempfile.gettempdir(), "fiche_locale_prompteur_envois")
TAILLE_MORCEAU_PROMPTEUR = 12 * 1024 * 1024
MORCEAUX_MAX_PROMPTEUR = 400
ENVOI_PROMPTEUR_VALIDE = re.compile(r"^[0-9a-f]{16,40}$")
ENVOIS_EN_COURS_PROMPTEUR = set()


def _dossier_envoi_prompteur(uid: str, creer: bool = False):
    """Dossier temporaire des morceaux d'un envoi (identifiant choisi par la page, valide ou refuse) ; None s'il n'existe pas."""
    if not ENVOI_PROMPTEUR_VALIDE.match(uid or ""):
        return None
    chemin = os.path.join(DOSSIER_ENVOIS_PROMPTEUR, uid)
    if creer:
        os.makedirs(chemin, exist_ok=True)
    return chemin if os.path.isdir(chemin) else None


def _nettoyer_envois_prompteur() -> None:
    """Retire les envois abandonnes depuis plus d'un jour et demi."""
    if not os.path.isdir(DOSSIER_ENVOIS_PROMPTEUR):
        return
    limite = datetime.now().timestamp() - 36 * 3600
    for nom in os.listdir(DOSSIER_ENVOIS_PROMPTEUR):
        chemin = os.path.join(DOSSIER_ENVOIS_PROMPTEUR, nom)
        try:
            if os.path.getmtime(chemin) < limite:
                shutil.rmtree(chemin, ignore_errors=True)
        except OSError:
            continue


def _gardes_prompteur(coupes):
    """Parties a garder [(debut, fin)] en secondes d'apres ce que la page envoie (paragraphes refaits retires) ; None si la liste n'a pas de sens."""
    if not isinstance(coupes, list) or not 1 <= len(coupes) <= 80:
        return None
    try:
        gardes = sorted((float(a), float(b)) for a, b in coupes)
    except (TypeError, ValueError):
        return None
    precedent = 0.0
    for debut, fin in gardes:
        if debut < 0 or fin - debut < 0.3 or debut < precedent - 1e-6 or fin > 6 * 3600:
            return None
        precedent = fin
    return gardes


def _couper_enregistrement(source: str, gardes: list, sortie: str) -> None:
    """Assemble les parties gardees de la video (ffmpeg) : image et son restent synchrones, sortie MP4 lisible partout."""
    filtres, entrees = [], ""
    for i, (debut, fin) in enumerate(gardes):
        filtres.append(f"[0:v]trim=start={debut:.3f}:end={fin:.3f},setpts=PTS-STARTPTS[v{i}]")
        filtres.append(f"[0:a]atrim=start={debut:.3f}:end={fin:.3f},asetpts=PTS-STARTPTS[a{i}]")
        entrees += f"[v{i}][a{i}]"
    filtres.append(f"{entrees}concat=n={len(gardes)}:v=1:a=1[v][a]")
    commande = [montage_parole.FFMPEG, "-y", "-i", source, "-filter_complex", ";".join(filtres), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", sortie]
    resultat = montage_parole._lancer(commande, 1200)
    if resultat.returncode != 0 or not os.path.exists(sortie) or os.path.getsize(sortie) < 1024:
        raise RuntimeError(((resultat.stderr or "")[-300:]).strip() or "ffmpeg a echoue")


def _envoyer_enregistrement_prompteur(chemin: str, extension: str, coupes=None) -> dict:
    """
    Envoie la video sur l'hebergement OVH, apres avoir retire les paragraphes refaits (coupes : parties a garder). Si la coupe echoue, la video complete est gardee et
    l'avertissement le dit. Quand elle reussit, la prise complete est aussi conservee (brut_url) pour pouvoir tout reprendre. Leve une exception si l'envoi echoue.
    """
    base = f"prompteur-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
    gardes = _gardes_prompteur(coupes)
    final, extension_finale, avertissement = chemin, extension, ""
    if coupes and not gardes:
        avertissement = "La liste des paragraphes refaits était illisible : la vidéo complète a été gardée."
    elif gardes:
        sortie = os.path.join(os.path.dirname(chemin), "coupee.mp4")
        try:
            _couper_enregistrement(chemin, gardes, sortie)
            final, extension_finale = sortie, "mp4"
        except Exception:
            avertissement = "Les paragraphes refaits n'ont pas pu être coupés automatiquement : la vidéo complète a été gardée."
            gardes = None
    with open(final, "rb") as ouvert:
        url = ovh_upload.envoyer_octets(ouvert, f"{base}.{extension_finale}")
    brut_url = ""
    if final != chemin:
        try:
            with open(chemin, "rb") as ouvert:
                brut_url = ovh_upload.envoyer_octets(ouvert, f"{base}-brut.{extension}")
        except Exception:
            brut_url = ""
    return {"url": url, "taille": os.path.getsize(final), "brut_url": brut_url, "avertissement": avertissement,
            "coupes": [[round(a, 2), round(b, 2)] for a, b in gardes] if gardes else []}


def _archiver_enregistrement_prompteur(db: Session, envoi: dict, texte: str, duree, orientation: str, client_id, uid: str = ""):
    """Inscrit la video envoyee dans l'archive des creations. Renvoie la creation, ou None si l'inscription echoue."""
    try:
        secondes = max(0.0, min(float(duree), 6 * 3600))
    except (TypeError, ValueError):
        secondes = 0.0
    texte = (texte or "").strip()[:12000]
    client = db.get(models.Client, int(client_id)) if str(client_id or "").isdigit() else None
    debut = " ".join(texte.split())[:50]
    titre = "Prompteur · " + (debut or "vidéo") + f" · {datetime.now(ZoneInfo('Europe/Brussels')).strftime('%d/%m %H:%M')}"
    meta = {"source": "prompteur", "texte": texte, "orientation": orientation, "taille": envoi["taille"]}
    if uid:
        meta["envoi"] = uid
    if envoi.get("coupes"):
        meta["coupes"] = envoi["coupes"]
        if envoi.get("brut_url"):
            meta["brut_url"] = envoi["brut_url"]
    if envoi.get("avertissement"):
        meta["avertissement"] = envoi["avertissement"]
    return creations.enregistrer(db, client.id if client else None, "video", titre, [envoi["url"]], FORMATS_PROMPTEUR[orientation], secondes, meta)


@app.post("/prompteur/enregistrements")
async def prompteur_garder_enregistrement(
    request: Request, fichier: UploadFile = File(...), texte: str = Form(""), duree: str = Form("0"), orientation: str = Form("portrait"),
    client_id: str = Form(""), db: Session = Depends(obtenir_session),
):
    """Garde la video filmee (ecrite par morceaux sur le disque, puis envoyee sur l'hebergement OVH) dans l'archive des creations. Reponse : {"id", "url", "titre"}."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    nom = (fichier.filename or "").lower()
    extension = "mp4" if "mp4" in (fichier.content_type or "") or nom.endswith(".mp4") else "webm"
    orientation = orientation if orientation in FORMATS_PROMPTEUR else "portrait"
    dossier = tempfile.mkdtemp(prefix="prompteur_")
    chemin = os.path.join(dossier, f"video.{extension}")
    try:
        taille = 0
        with open(chemin, "wb") as sortie:
            while True:
                morceau = await fichier.read(1024 * 1024)
                if not morceau:
                    break
                taille += len(morceau)
                if taille > TAILLE_MAX_ENREGISTREMENT_PROMPTEUR:
                    return JSONResponse({"erreur": f"Video trop lourde ({TAILLE_MAX_ENREGISTREMENT_PROMPTEUR // (1024 * 1024)} Mo maximum) : filmez plus court ou en 720p."}, status_code=400)
                sortie.write(morceau)
        if taille < 1024:
            return JSONResponse({"erreur": "Video vide."}, status_code=400)
        try:
            envoi = await run_in_threadpool(_envoyer_enregistrement_prompteur, chemin, extension)
        except Exception as erreur:
            return JSONResponse({"erreur": f"Envoi vers l'hebergement impossible : {erreur}"}, status_code=502)
    finally:
        shutil.rmtree(dossier, ignore_errors=True)
    ligne = _archiver_enregistrement_prompteur(db, envoi, texte, duree, orientation, client_id)
    if not ligne:
        return JSONResponse({"erreur": "Enregistrement dans l'archive impossible."}, status_code=500)
    return JSONResponse({"id": ligne.id, "url": envoi["url"], "titre": ligne.titre})


# Envoi par morceaux (reprenable) : la page decoupe la video en morceaux de 4 Mo, les envoie un a un (elle sait lesquels sont deja arrives si la connexion saute),
# puis demande l'assemblage. L'identifiant d'envoi (choisi par la page) rend « terminer » repetable sans doublon.

@app.get("/prompteur/envois/{uid}")
def prompteur_etat_envoi(uid: str, request: Request):
    """Morceaux deja recus pour cet envoi : {"recus": {"0": taille, ...}} (vide si l'envoi n'existe pas)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    dossier = _dossier_envoi_prompteur(uid)
    recus = {}
    for nom in (os.listdir(dossier) if dossier else []):
        if nom.endswith(".part") and nom[:-5].isdigit():
            recus[nom[:-5]] = os.path.getsize(os.path.join(dossier, nom))
    return JSONResponse({"recus": recus})


@app.post("/prompteur/envois/{uid}/terminer")
async def prompteur_terminer_envoi(uid: str, request: Request, db: Session = Depends(obtenir_session)):
    """
    Assemble les morceaux recus, retire les paragraphes refaits (corps : coupes = parties a garder, en secondes), envoie la video sur OVH et l'inscrit dans l'archive.
    Corps : total (nombre de morceaux), extension, texte, duree, orientation, client_id, coupes. Reponse : {"id", "url", "titre", "avertissement"}.
    Sans danger si la page repete la demande : la video deja archivee pour cet envoi est renvoyee.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    try:
        recu = await request.json()
    except Exception:
        recu = None
    if not isinstance(recu, dict) or not ENVOI_PROMPTEUR_VALIDE.match(uid):
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    for ligne in db.query(models.Creation).filter(models.Creation.genre == "video", models.Creation.meta_json.like(f'%"envoi": "{uid}"%')).all():
        if _meta_creation(ligne).get("envoi") == uid:
            urls = json.loads(ligne.urls_json or "[]")
            return JSONResponse({"id": ligne.id, "url": urls[0] if urls else "", "titre": ligne.titre, "avertissement": _meta_creation(ligne).get("avertissement", "")})
    dossier = _dossier_envoi_prompteur(uid)
    if not dossier:
        return JSONResponse({"erreur": "Envoi introuvable : la video doit etre renvoyee."}, status_code=404)
    try:
        total = int(recu.get("total") or 0)
    except (TypeError, ValueError):
        total = 0
    if not 1 <= total <= MORCEAUX_MAX_PROMPTEUR:
        return JSONResponse({"erreur": "Nombre de morceaux invalide."}, status_code=400)
    manquants = [i for i in range(total) if not os.path.exists(os.path.join(dossier, f"{i}.part"))]
    if manquants:
        return JSONResponse({"erreur": "Il manque des morceaux : l'envoi reprend.", "manquants": manquants[:50]}, status_code=409)
    if uid in ENVOIS_EN_COURS_PROMPTEUR:
        return JSONResponse({"erreur": "Cette video est deja en cours de traitement, patiente quelques instants."}, status_code=409)
    ENVOIS_EN_COURS_PROMPTEUR.add(uid)
    try:
        extension = "mp4" if recu.get("extension") == "mp4" else "webm"
        orientation = recu.get("orientation") if recu.get("orientation") in FORMATS_PROMPTEUR else "portrait"
        chemin = os.path.join(dossier, f"video.{extension}")
        taille = 0
        with open(chemin, "wb") as sortie:
            for i in range(total):
                with open(os.path.join(dossier, f"{i}.part"), "rb") as morceau:
                    donnees = morceau.read()
                taille += len(donnees)
                sortie.write(donnees)
        if taille < 1024:
            return JSONResponse({"erreur": "Video vide."}, status_code=400)
        try:
            envoi = await run_in_threadpool(_envoyer_enregistrement_prompteur, chemin, extension, recu.get("coupes") or None)
        except Exception as erreur:
            return JSONResponse({"erreur": f"Envoi vers l'hebergement impossible : {erreur}"}, status_code=502)     # les morceaux restent : la page peut reessayer
        ligne = _archiver_enregistrement_prompteur(db, envoi, str(recu.get("texte") or ""), recu.get("duree"), orientation, recu.get("client_id"), uid)
        if not ligne:
            return JSONResponse({"erreur": "Enregistrement dans l'archive impossible."}, status_code=500)
        shutil.rmtree(dossier, ignore_errors=True)
        return JSONResponse({"id": ligne.id, "url": envoi["url"], "titre": ligne.titre, "avertissement": envoi.get("avertissement", "")})
    finally:
        ENVOIS_EN_COURS_PROMPTEUR.discard(uid)


@app.post("/prompteur/envois/{uid}/{index}")
async def prompteur_envoyer_morceau(uid: str, index: int, request: Request):
    """Recoit un morceau de la video (corps brut). Le meme morceau peut etre renvoye : il remplace le precedent."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    if not ENVOI_PROMPTEUR_VALIDE.match(uid) or not 0 <= index < MORCEAUX_MAX_PROMPTEUR:
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    declare = request.headers.get("content-length") or ""
    if declare.isdigit() and int(declare) > TAILLE_MORCEAU_PROMPTEUR:
        return JSONResponse({"erreur": "Morceau trop gros."}, status_code=413)
    octets = await request.body()
    if not octets or len(octets) > TAILLE_MORCEAU_PROMPTEUR:
        return JSONResponse({"erreur": "Morceau vide ou trop gros."}, status_code=400)
    nouveau = not os.path.isdir(os.path.join(DOSSIER_ENVOIS_PROMPTEUR, uid))
    dossier = _dossier_envoi_prompteur(uid, creer=True)
    if nouveau:
        _nettoyer_envois_prompteur()
    deja = sum(os.path.getsize(os.path.join(dossier, n)) for n in os.listdir(dossier) if n.endswith(".part") and n != f"{index}.part")
    if deja + len(octets) > TAILLE_MAX_ENREGISTREMENT_PROMPTEUR:
        shutil.rmtree(dossier, ignore_errors=True)
        return JSONResponse({"erreur": f"Video trop lourde ({TAILLE_MAX_ENREGISTREMENT_PROMPTEUR // (1024 * 1024)} Mo maximum) : filmez plus court ou en 720p."}, status_code=400)
    provisoire = os.path.join(dossier, f"{index}.tmp")
    with open(provisoire, "wb") as sortie:
        sortie.write(octets)
    os.replace(provisoire, os.path.join(dossier, f"{index}.part"))
    return JSONResponse({"ok": True, "index": index, "taille": len(octets)})


@app.get("/prompteur/enregistrements")
def prompteur_lister_enregistrements(request: Request, db: Session = Depends(obtenir_session)):
    """Les dernieres videos filmees avec le prompteur, de la plus recente a la plus ancienne."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    lignes = (db.query(models.Creation).filter(models.Creation.genre == "video", models.Creation.meta_json.like('%"prompteur"%'))
              .order_by(models.Creation.cree_le.desc()).limit(200).all())
    return JSONResponse({"videos": [_enregistrement_prompteur_dict(l) for l in lignes if _meta_creation(l).get("source") == "prompteur"][:60]})


@app.post("/prompteur/enregistrements/{identifiant}/supprimer")
def prompteur_supprimer_enregistrement(identifiant: int, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    ligne = _enregistrement_prompteur(db, identifiant)
    if not ligne:
        return JSONResponse({"erreur": "Video introuvable."}, status_code=404)
    brut = creations.nom_distant(_meta_creation(ligne).get("brut_url") or "")
    creations.supprimer(db, ligne)
    if brut:
        try:
            ovh_upload.supprimer_fichier(brut)
        except Exception:
            pass
    return JSONResponse({"ok": True})


@app.post("/prompteur/enregistrements/{identifiant}/renommer")
async def prompteur_renommer_enregistrement(identifiant: int, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    ligne = _enregistrement_prompteur(db, identifiant)
    if not ligne:
        return JSONResponse({"erreur": "Video introuvable."}, status_code=404)
    try:
        recu = await request.json()
    except Exception:
        recu = None
    titre = " ".join(str((recu or {}).get("titre") or "").split())[:120] if isinstance(recu, dict) else ""
    if not titre:
        return JSONResponse({"erreur": "Donnez un titre."}, status_code=400)
    ligne.titre = titre
    db.commit()
    return JSONResponse({"ok": True, "titre": titre})


def _telecharger_video(url: str, chemin: str, taille_max: int) -> None:
    """Recupere une video hebergee sur OVH vers le disque, par morceaux."""
    with requests.get(url, stream=True, timeout=60) as reponse:
        reponse.raise_for_status()
        total = 0
        with open(chemin, "wb") as sortie:
            for morceau in reponse.iter_content(1024 * 1024):
                total += len(morceau)
                if total > taille_max:
                    raise RuntimeError("video trop lourde")
                sortie.write(morceau)


async def _montage_depuis_enregistrement(db: Session, identifiant: int, request: Request, genre: str):
    """
    Ouvre la video filmee dans le montage video. genre « sous-titres » : sous-titres seulement (aucun effet) ; « preparer » : montage complet pret a publier (silences et
    « euh » retires, sous-titres, style par defaut de la plateforme, musique) ; « shorts » : plusieurs extraits courts verticaux choisis par l'IA. Corps facultatif :
    caler (sous-titres calques sur le texte lu : noms et mots mal compris corriges, prises ratees retirees), musique (preparer seulement). Reponse : {"id", "adresse"} ;
    le montage reste modifiable quelques heures.
    """
    ligne = _enregistrement_prompteur(db, identifiant)
    urls = json.loads(ligne.urls_json or "[]") if ligne else []
    if not ligne or not urls:
        return JSONResponse({"erreur": "Video introuvable."}, status_code=404)
    try:
        recu = await request.json()
    except Exception:
        recu = None
    recu = recu if isinstance(recu, dict) else {}
    extension = urls[0].split("?")[0].rsplit(".", 1)[-1].lower()
    extension = extension if extension in EXTENSIONS_VIDEO_MONTAGE else "mp4"
    montage_id, dossier = montage_parole.nouveau_dossier_montage()
    source = os.path.join(dossier, f"source.{extension}")
    try:
        await run_in_threadpool(_telecharger_video, urls[0], source, montage_parole.TAILLE_MAX_SOURCE)
    except Exception as erreur:
        shutil.rmtree(dossier, ignore_errors=True)
        return JSONResponse({"erreur": f"Impossible de recuperer la video : {erreur}"}, status_code=502)
    meta = _meta_creation(ligne)
    brut = {"libelle": ligne.titre, "mode": "montage", "format": FORMATS_PROMPTEUR.get(meta.get("orientation", "portrait"), "vertical"), "sous_titres": True}
    if recu.get("caler") and (meta.get("texte") or "").strip():
        brut["script"] = meta["texte"]
    if genre in ("preparer", "shorts"):
        brut.update({"silences": True, "hesitations": True})
        modele = regles_montage.style_par_defaut(db)
        if modele:
            brut["modele"] = modele
        else:
            brut["style"] = "tendance"
    if genre == "shorts":
        brut.update({"mode": "shorts", "format": "vertical", "nb_shorts": max(2, min(6, round((ligne.duree or 0) / 90))), "duree_max_short": 60})
    elif genre == "preparer":
        if recu.get("musique", True):
            pistes = (db.query(models.PisteMusicale).filter(models.PisteMusicale.fichier_url != "").order_by(models.PisteMusicale.cree_le.desc()).limit(10).all())
            if pistes:
                brut["musique_id"] = random.choice(pistes).id
    else:
        brut.update({"silences": False, "hesitations": False, "style": "tendance", "bruitages": False, "pastille": False, "transition": "aucune",
                     "effets": {cle: False for cle in montage_parole.EFFETS_DEFAUT}})
    opts = await run_in_threadpool(_options_montage, brut, dossier, db)
    montage_parole.lancer_montage(montage_id, dossier, source, opts, _choisir_retouches, _choisir_extraits, _choisir_tendance, _aligner_script, _preparer_sortie_auto, relire=_relire_montage)
    return JSONResponse({"id": montage_id, "adresse": f"/montage-video?id={montage_id}"})


@app.post("/prompteur/enregistrements/{identifiant}/sous-titres")
async def prompteur_sous_titrer(identifiant: int, request: Request, db: Session = Depends(obtenir_session)):
    """Ouvre la video filmee dans le montage video avec les seuls sous-titres (corps facultatif : caler). Voir _montage_depuis_enregistrement."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    return await _montage_depuis_enregistrement(db, identifiant, request, "sous-titres")


@app.post("/prompteur/enregistrements/{identifiant}/preparer")
async def prompteur_preparer_publication(identifiant: int, request: Request, db: Session = Depends(obtenir_session)):
    """Ouvre la video filmee dans le montage video, deja montee pour etre publiee (corps facultatif : caler, musique). Voir _montage_depuis_enregistrement."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    return await _montage_depuis_enregistrement(db, identifiant, request, "preparer")


@app.post("/prompteur/enregistrements/{identifiant}/shorts")
async def prompteur_decouper_en_shorts(identifiant: int, request: Request, db: Session = Depends(obtenir_session)):
    """Decoupe une longue video filmee en plusieurs shorts verticaux (2 a 6 extraits de 60 s au plus, choisis par l'IA). Voir _montage_depuis_enregistrement."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    return await _montage_depuis_enregistrement(db, identifiant, request, "shorts")


# Rapport automatique de la camera : ce que le telephone renvoie (taille de l'image, essais) pour corriger sans demander de capture d'ecran.
DIAGNOSTICS_PROMPTEUR = collections.deque(maxlen=60)
CLES_DIAGNOSTIC_PROMPTEUR = ("agent", "format", "qualite", "camera", "essais", "image", "ecran", "installee", "note")


@app.post("/prompteur/diagnostic")
async def prompteur_diagnostic(request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    try:
        recu = await request.json()
    except Exception:
        recu = None
    if not isinstance(recu, dict):
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    ligne = {cle: str(recu.get(cle) if recu.get(cle) is not None else "")[:300] for cle in CLES_DIAGNOSTIC_PROMPTEUR}
    ligne["date"] = datetime.now(ZoneInfo("Europe/Brussels")).strftime("%d/%m/%Y %H:%M:%S")
    DIAGNOSTICS_PROMPTEUR.appendleft(ligne)
    logging.getLogger("uvicorn.error").warning("PROMPTEUR diagnostic camera : %s", json.dumps(ligne, ensure_ascii=False))
    return JSONResponse({"ok": True})


@app.get("/prompteur/diagnostics")
def prompteur_diagnostics(request: Request):
    """Les derniers rapports de camera recus (du plus recent au plus ancien) ; vide apres un redemarrage du serveur."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    return JSONResponse({"rapports": list(DIAGNOSTICS_PROMPTEUR)})


FORMATS_IMAGE_IA = {"4:3": "Google (4:3)", "1:1": "Carré (1:1)", "4:5": "Portrait (4:5)", "9:16": "Vertical (9:16)", "16:9": "Paysage (16:9)"}


@app.get("/images-ia", response_class=HTMLResponse)
def page_images_ia(request: Request, client_id: int = None, db: Session = Depends(obtenir_session)):
    """Images IA d'ambiance : bibliotheque de photos d'une fiche, puis images creees a partir d'une description, a telecharger."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    libres, groupes = _clients_par_espace(db.query(models.Client).order_by(models.Client.nom).all())
    return templates.TemplateResponse(request, "images_ia.html", {
        "clients_libres": libres, "groupes_espaces": groupes, "client_id": client_id, "formats": FORMATS_IMAGE_IA,
        "page_actuelle": "images_ia",
    })


@app.get("/clients/{client_id}/photos_ambiance")
def lister_photos_ambiance_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Bibliotheque d'ambiance d'une fiche : {"photos": [{id, url}], "total", "maximum"}."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    return JSONResponse({
        "photos": [{"id": p.id, "url": p.image_url} for p in client.photos_ambiance], "total": len(client.photos_ambiance),
        "maximum": NB_MAX_PHOTOS_AMBIANCE, "photos_reference": len(client.photos_reference),
    })


NB_VIGNETTES_SUGGESTIONS = 14           # photos de la fiche montrees a l'IA pour lui faire suggerer des images (reparties sur toute la bibliotheque)


def _vignettes_pour_suggestions(client) -> list:
    """Quelques photos de la fiche (reference puis ambiance, reparties sur toute la bibliotheque) en petites vignettes JPEG base64, pour que l'IA les regarde."""
    urls = [p.image_url for p in client.photos_reference] + [p.image_url for p in client.photos_ambiance]
    if len(urls) > NB_VIGNETTES_SUGGESTIONS:
        urls = [urls[int(k * len(urls) / NB_VIGNETTES_SUGGESTIONS)] for k in range(NB_VIGNETTES_SUGGESTIONS)]
    with ThreadPoolExecutor(max_workers=6) as groupe:
        vignettes = list(groupe.map(lambda url: photos_posts._vignette({"url": url}), urls))
    return [v for v in vignettes if v]


@app.post("/images-ia/{client_id}/suggestions")
async def images_ia_suggestions(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Idees d'images DIFFERENTES a creer pour cette fiche, d'apres ce que montrent ses photos d'ambiance (l'IA les regarde) et ce que dit son site. Corps :
    nombre (1 a 8, 6 par defaut), deja (idees deja proposees : a ne pas repeter). Renvoie suggestions : [{titre, description, format}] ; chaque description
    est ensuite envoyee a /images-ia/{id}/generer.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    try:
        recu = await request.json()
    except Exception:
        recu = {}
    recu = recu if isinstance(recu, dict) else {}
    try:
        nombre = max(1, min(int(recu.get("nombre") or 6), 8))
    except (TypeError, ValueError):
        nombre = 6
    deja = [str(x)[:120] for x in (recu.get("deja") or []) if str(x).strip()][:30] if isinstance(recu.get("deja"), list) else []
    vignettes = await run_in_threadpool(_vignettes_pour_suggestions, client)
    contexte = _texte_site_client(client)[:2500] or _contexte_ia_client(client)[:2500]
    if not vignettes and not contexte.strip():
        return JSONResponse({"erreur": "Cette fiche n'a ni photos d'ambiance ni contenu de site : ajoutez des photos (étape 2) pour que l'IA s'en inspire."}, status_code=400)
    try:
        idees = await run_in_threadpool(claude_generation.suggerer_images_ambiance, client.nom, contexte, vignettes, nombre, deja)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Suggestions impossibles pour le moment ({str(erreur)[:120]})."}, status_code=502)
    return JSONResponse({"suggestions": idees, "photos_vues": len(vignettes)})


@app.post("/images-ia/{client_id}/generer")
async def images_ia_generer(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Cree une image a partir d'une description, en s'inspirant des photos de la fiche (bibliotheque d'ambiance + photos de reference). Corps : description,
    format (4:3, 1:1, 4:5, 9:16 ou 16:9), options (type, cadrage, decor, lumiere...), utiliser_bibliotheque (true : l'IA recoit une dizaine de photos de la fiche ;
    seule leur ambiance est reprise, jamais un logo, une enseigne, un texte ni un visage). L'image n'est rattachee a aucun post : elle est gardee dans « Creations par client ».
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    try:
        recu = await request.json()
    except Exception:
        recu = None
    if not isinstance(recu, dict):
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    description = " ".join(str(recu.get("description") or "").split())[:800]
    if not description:
        return JSONResponse({"erreur": "Decrivez l'image voulue."}, status_code=400)
    format_image = recu.get("format") if recu.get("format") in FORMATS_IMAGE_IA else "4:3"
    options = {cle: valeur for cle, valeur in (recu.get("options") if isinstance(recu.get("options"), dict) else {}).items() if cle in CLES_OPTIONS_AMBIANCE}
    references, agences = None, False
    if recu.get("utiliser_bibliotheque") is True:
        references = await run_in_threadpool(_references_ambiance, client)
        if not references:
            return JSONResponse({"erreur": "Cette fiche n'a pas encore de photos : ajoutez-en dans la bibliotheque, ou decochez « S'inspirer des photos de la fiche »."}, status_code=400)
        agences = True
        options["personnes"] = "lieu_reference"
    donnees = {"prompt_image": description, "texte_post": "", "inclure_reference": bool(references), "options": options}
    charge, code = await _generer_image_ia_pour_client(db, client, donnees, format_image, f"image-ia-{client.id}", references=references, agences=agences, securite=_securite_image(options))
    if code == 200:
        charge["references_utilisees"] = len(references or [])
    return JSONResponse(charge, status_code=code)


@app.post("/clients/{client_id}/photos_ambiance")
async def ajouter_photos_ambiance_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Ajoute des photos a la bibliotheque d'ambiance d'une fiche (plusieurs fichiers par appel). Reponse : ajoutees, erreurs (une phrase par fichier refuse), total."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    formulaire = await request.form()
    fichiers = [f for f in formulaire.getlist("fichiers") if hasattr(f, "read")]
    if not fichiers:
        return JSONResponse({"erreur": "Choisissez au moins une image."}, status_code=400)
    ajoutees, erreurs = 0, []
    for fichier in fichiers:
        nom = (getattr(fichier, "filename", "") or "image")[:60]
        if len(client.photos_ambiance) + ajoutees >= NB_MAX_PHOTOS_AMBIANCE:
            erreurs.append(f"{nom} : {NB_MAX_PHOTOS_AMBIANCE} photos au maximum dans la bibliotheque.")
            continue
        octets = await fichier.read()
        if len(octets) > 20 * 1024 * 1024:
            erreurs.append(f"{nom} : image trop lourde (20 Mo maximum).")
            continue
        try:
            jpeg = await run_in_threadpool(_jpeg_normalise, octets, 1600)
        except ValueError:
            erreurs.append(f"{nom} : image illisible (utilisez des fichiers JPG ou PNG).")
            continue
        try:
            url = await run_in_threadpool(ovh_upload.envoyer_octets, jpeg, f"ambiance_{client.id}_{uuid.uuid4().hex[:10]}.jpg")
        except Exception as erreur:
            erreurs.append(f"{nom} : envoi impossible ({erreur}).")
            continue
        db.add(models.PhotoAmbianceClient(client_id=client.id, image_url=url))
        ajoutees += 1
    db.commit()
    return JSONResponse({"ajoutees": ajoutees, "erreurs": erreurs, "total": db.query(models.PhotoAmbianceClient).filter_by(client_id=client.id).count()})


@app.post("/clients/{client_id}/photos_ambiance/tout_supprimer")
def supprimer_toutes_photos_ambiance_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    if not db.get(models.Client, client_id):
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    supprimees = db.query(models.PhotoAmbianceClient).filter_by(client_id=client_id).delete()
    db.commit()
    return JSONResponse({"supprimees": supprimees, "total": 0})


@app.post("/clients/{client_id}/photos_ambiance/{photo_id}/supprimer")
def supprimer_photo_ambiance_client(client_id: int, photo_id: int, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    photo = db.get(models.PhotoAmbianceClient, photo_id)
    if not photo or photo.client_id != client_id:
        return JSONResponse({"erreur": "Photo introuvable."}, status_code=404)
    db.delete(photo)
    db.commit()
    return JSONResponse({"total": db.query(models.PhotoAmbianceClient).filter_by(client_id=client_id).count()})


@app.post("/clients/{client_id}/photos_reference")
def ajouter_photo_reference_client(
    client_id: int, request: Request, fichier: UploadFile = File(...), db: Session = Depends(obtenir_session)
):
    """Ajoute une photo de reference du client (voir models.PhotoReferenceClient), utilisee pour l'inclure comme sujet des images IA."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    if len(client.photos_reference) >= NB_MAX_PHOTOS_REFERENCE:
        return _reponse_detail_client(request, db, client, erreur_document=f"Maximum {NB_MAX_PHOTOS_REFERENCE} photos de reference.", code=400)

    try:
        octets = fichier.file.read()
        extension = ".png" if "png" in (fichier.content_type or "") else ".jpg"
        nom_fichier = f"reference_{client.id}_{uuid.uuid4().hex[:10]}{extension}"
        url_image = ovh_upload.envoyer_octets(octets, nom_fichier)
    except Exception as erreur:
        return _reponse_detail_client(request, db, client, erreur_document=str(erreur), code=400)

    db.add(models.PhotoReferenceClient(client_id=client.id, image_url=url_image))
    db.commit()

    return RedirectResponse(f"/clients/{client_id}", status_code=303)


@app.post("/clients/{client_id}/photos_reference/{photo_id}/supprimer")
def supprimer_photo_reference_client(client_id: int, photo_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    photo = db.get(models.PhotoReferenceClient, photo_id)
    if photo and photo.client_id == client_id:
        db.delete(photo)
        db.commit()

    return RedirectResponse(f"/clients/{client_id}", status_code=303)


@app.get("/geocodage")
def geocodage_route(request: Request, q: str = ""):
    """Recherche de lieux (JSON) pour le champ de geotag des photos."""
    if not utilisateur_connecte(request):
        return JSONResponse({"resultats": []}, status_code=401)

    try:
        resultats = geocodage.rechercher_lieu(q)
    except Exception:
        resultats = []
    return JSONResponse({"resultats": resultats})


@app.get("/clients/{client_id}/categories/recherche")
def rechercher_categories_route(client_id: int, request: Request, q: str = "", db: Session = Depends(obtenir_session)):
    """Recherche de categories Google (JSON) pour le champ categorie de la fiche."""
    if not utilisateur_connecte(request):
        return JSONResponse({"resultats": []}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"resultats": []}, status_code=404)

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse({"resultats": []}, status_code=400)

    try:
        resultats = google_location.rechercher_categories(identifiants, q)
    except Exception:
        resultats = []
    return JSONResponse({"resultats": resultats})


COTE_MAX_PHOTO_FICHE = 4096          # on garde la definition des photos de fiche (Google : 10 Mo au plus, 720 px au moins)
MARQUES_HEIF = (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif")


def _est_heif(octets: bytes, nom: str = "") -> bool:
    """Photo d'iPhone (HEIC/HEIF) ou AVIF : reconnue a son contenu, pas seulement a son nom. Ni les navigateurs ni Google ne l'affichent."""
    return nom.lower().endswith((".heic", ".heif", ".avif")) or (bytes(octets[4:8]) == b"ftyp" and bytes(octets[8:12]).lower() in MARQUES_HEIF)


def _photo_fiche_pour_hebergement(octets: bytes, extension: str) -> tuple:
    """(octets, extension) a heberger pour une photo de fiche : HEIC/HEIF, AVIF, TIFF, BMP... deviennent un JPEG (orientation appliquee), le reste ne change pas."""
    if extension.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif") and not _est_heif(octets):
        return octets, extension
    return _jpeg_normalise(octets, COTE_MAX_PHOTO_FICHE), ".jpg"


@app.post("/clients/{client_id}/photos/importer")
def importer_photos_client(
    client_id: int,
    request: Request,
    categorie: str = Form("ADDITIONAL"),
    fichiers: list[UploadFile] = File(...),
    db: Session = Depends(obtenir_session),
):
    """
    Importe une ou plusieurs photos : envoi immediat vers l'hebergement OVH,
    mais mise en attente cote Google (statut BROUILLON) pour permettre une
    relecture (et un retrait des photos non voulues) avant envoi.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    if not client.account_id or not client.location_id:
        return _reponse_detail_client(request, db, client, erreur_photo="Ce client n'a pas de fiche Google associee.")

    erreurs = []
    for fichier in fichiers:
        if not fichier.filename:
            continue
        try:
            octets, extension = _photo_fiche_pour_hebergement(fichier.file.read(), os.path.splitext(fichier.filename)[1] or ".jpg")
            horodatage = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            nom_fichier = f"fiche_{client.id}_{horodatage}{extension}"
            url_publique = ovh_upload.envoyer_octets(octets, nom_fichier)
        except Exception as erreur:
            erreurs.append(f"{fichier.filename} : {erreur}")
            continue

        db.add(models.PhotoFiche(
            client_id=client.id, url_image=url_publique, categorie=categorie, statut="BROUILLON",
        ))
    db.commit()

    if erreurs:
        return _reponse_detail_client(
            request, db, client, erreur_photo="Erreur lors de l'import : " + " / ".join(erreurs), code=500
        )
    return RedirectResponse(f"/clients/{client_id}", status_code=303)


@app.post("/clients/{client_id}/photos/{photo_id}/modifier")
def modifier_photo_client(
    client_id: int,
    photo_id: int,
    request: Request,
    legende: str = Form(""),
    categorie: str = Form("ADDITIONAL"),
    latitude: str = Form(""),
    longitude: str = Form(""),
    db: Session = Depends(obtenir_session),
):
    """Modifie legende/categorie/geotag d'une photo tant qu'elle n'a pas encore ete envoyee a Google."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    photo = db.get(models.PhotoFiche, photo_id)
    if photo and photo.client_id == client_id and photo.statut != "PUBLIE_LIVE":
        photo.legende = legende.strip()
        photo.categorie = categorie
        try:
            photo.latitude = float(latitude.replace(",", ".")) if latitude.strip() else None
            photo.longitude = float(longitude.replace(",", ".")) if longitude.strip() else None
        except ValueError:
            return _reponse_detail_client(request, db, client=photo.client, erreur_photo="Coordonnees GPS invalides.")
        db.commit()

    return RedirectResponse(f"/clients/{client_id}", status_code=303)


NB_LEGENDES_PAR_APPEL = 6          # le navigateur enchaine les demandes
NB_CONVERSIONS_HEIC_PAR_APPEL = 4


@app.post("/clients/{client_id}/photos/convertir-heic")
def convertir_photos_heic_client(client_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
    """
    Photos d'iPhone (HEIC) deja importees et pas encore sur Google : chacune est relue chez OVH, convertie en JPEG et re-hebergee, l'adresse de la photo est remplacee
    (legende, categorie et geotag gardes). Quelques photos par appel : le navigateur enchaine les demandes. Les anciens fichiers HEIC ne sont pas touches.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree : rechargez la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    ids = [int(i) for i in (corps.get("ids") or []) if str(i).isdigit()][:NB_CONVERSIONS_HEIC_PAR_APPEL]
    photos = db.query(models.PhotoFiche).filter(
        models.PhotoFiche.id.in_(ids or [0]), models.PhotoFiche.client_id == client_id, models.PhotoFiche.statut != "PUBLIE_LIVE"
    ).order_by(models.PhotoFiche.id).all()
    convertis, erreurs = [], []
    for photo in photos:
        if not (photo.url_image or "").lower().endswith((".heic", ".heif", ".avif")):
            continue
        try:
            reponse = requests.get(photo.url_image, timeout=40)
            if reponse.status_code != 200:
                raise ValueError(f"fichier introuvable (code {reponse.status_code})")
            jpeg = _jpeg_normalise(reponse.content, COTE_MAX_PHOTO_FICHE)
            photo.url_image = ovh_upload.envoyer_octets(jpeg, f"fiche_{client.id}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.jpg")
            db.commit()
            convertis.append(photo.id)
        except Exception as erreur:
            db.rollback()
            erreurs.append(f"photo {photo.id} : {erreur}")
    return {"convertis": {str(i): next(p.url_image for p in photos if p.id == i) for i in convertis}, "erreurs": erreurs}


def _ville_et_pays_fiche(db, client) -> tuple:
    """(ville, pays) pour les legendes : l'adresse de la fiche Google, sinon la ville enregistree ou la fin du nom."""
    ville, pays = "", ""
    try:
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
        adresse = google_location.obtenir_infos_fiche(identifiants, client.location_id).get("storefrontAddress") or {}
        ville, pays = (adresse.get("locality") or "").strip(), adresse.get("regionCode") or ""
    except Exception:
        pass
    return (client.localisation_ville or "").strip() or ville or variables_fiche(client)["ville"], pays


@app.post("/clients/{client_id}/photos/legendes")
def legender_photos_client(client_id: int, request: Request, corps: dict = Body(...), db: Session = Depends(obtenir_session)):
    """Legendes proposees par l'IA (referencement local) pour des photos en preparation : enregistrees dans leur champ, a relire avant publication."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree : rechargez la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    ids = [int(i) for i in (corps.get("ids") or []) if str(i).isdigit()][:NB_LEGENDES_PAR_APPEL]
    photos = db.query(models.PhotoFiche).filter(
        models.PhotoFiche.id.in_(ids or [0]), models.PhotoFiche.client_id == client_id, models.PhotoFiche.statut != "PUBLIE_LIVE"
    ).order_by(models.PhotoFiche.id).all()
    lues, vignettes = [], []
    for photo in photos:
        try:
            vignettes.append(base64.b64encode(_jpeg_normalise(requests.get(photo.url_image, timeout=20).content, 768)).decode())
            lues.append(photo)
        except Exception:
            continue
    if not lues:
        return JSONResponse({"erreur": "Photo illisible : impossible de proposer une legende."}, status_code=400)
    ville, pays = _ville_et_pays_fiche(db, client)
    deja = [p.legende for p in db.query(models.PhotoFiche).filter(
        models.PhotoFiche.client_id == client_id, models.PhotoFiche.legende != "", models.PhotoFiche.id.notin_(ids)
    ).order_by(models.PhotoFiche.id.desc()).limit(30) if p.legende]
    try:
        legendes = claude_generation.legender_photos(client.nom, _contexte_ia_client(client), ville, pays, [m.texte for m in client.mots_cles], vignettes, deja)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Impossible de proposer les legendes : {erreur}"}, status_code=502)
    resultat = {}
    for photo, legende in zip(lues, legendes):
        if legende:
            photo.legende = resultat[str(photo.id)] = legende
    db.commit()
    a_verifier = [i for i, texte in resultat.items() if stories._MOTS_A_RISQUE.search(texte)]
    return {"legendes": resultat, "a_verifier": a_verifier, "ville": ville}


@app.post("/clients/{client_id}/photos/appliquer_masse")
def appliquer_masse_photos_client(
    client_id: int, request: Request,
    legende: str = Form(""), latitude: str = Form(""), longitude: str = Form(""),
    db: Session = Depends(obtenir_session),
):
    """
    Applique la meme legende et/ou le meme geotag a toutes les photos
    actuellement en preparation (BROUILLON) pour ce client - evite de
    ressaisir photo par photo quand un import en masse partage les memes
    informations (ex : 28 photos d'une meme intervention). Un champ laisse
    vide n'ecrase pas ce qui existe deja sur chaque photo.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    valeurs = {}
    if legende.strip():
        valeurs["legende"] = legende.strip()
    if latitude.strip() and longitude.strip():
        try:
            valeurs["latitude"] = float(latitude.replace(",", "."))
            valeurs["longitude"] = float(longitude.replace(",", "."))
        except ValueError:
            return _reponse_detail_client(request, db, client, erreur_photo="Coordonnees GPS invalides.")

    if valeurs:
        db.query(models.PhotoFiche).filter(
            models.PhotoFiche.client_id == client_id, models.PhotoFiche.statut == "BROUILLON"
        ).update(valeurs)
        db.commit()

    return RedirectResponse(f"/clients/{client_id}", status_code=303)


@app.post("/clients/{client_id}/photos_google/supprimer")
async def supprimer_photo_fiche_google_route(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Supprime une photo directement sur la fiche Google (galerie "Deja sur la
    fiche", lue en direct - pas un PhotoFiche local). A la difference de
    /photos/{id}/supprimer ci-dessous, ceci retire vraiment la photo de la
    fiche publique, pas seulement du suivi local.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    formulaire = await request.form()
    nom_media = formulaire.get("nom_media", "").strip()
    verifier = str(formulaire.get("verifier", "1")) != "0"          # la suppression groupee controle a la fin, fiche par fiche, plutot qu'a chaque media
    if not nom_media:
        return JSONResponse({"erreur": "Photo introuvable."}, status_code=400)
    if client.account_id and client.location_id and not nom_media.startswith(f"accounts/{client.account_id}/locations/{client.location_id}/media/"):
        return JSONResponse({"erreur": "Ce média n'appartient pas à la fiche de ce client."}, status_code=400)

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse(
            {"erreur": "Compte Google non valide pour ce client (a reconnecter depuis Comptes Google)."},
            status_code=400,
        )

    try:
        google_business.supprimer_photo_fiche_google(identifiants, nom_media)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Echec de la suppression : {erreur}"}, status_code=500)

    # Google peut accepter la demande sans retirer le media : on le relit avant de dire que c'est fait.
    toujours_present = verifier and await run_in_threadpool(google_business.media_existe, identifiants, nom_media) is True
    return JSONResponse({"ok": True, "toujours_present": toujours_present})


@app.post("/clients/{client_id}/photos/{photo_id}/supprimer")
def supprimer_photo_client(client_id: int, photo_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    photo = db.get(models.PhotoFiche, photo_id)
    if photo and photo.client_id == client_id:
        db.delete(photo)
        db.commit()

    return RedirectResponse(f"/clients/{client_id}", status_code=303)


@app.post("/clients/{client_id}/photos/{photo_id}/publier")
def publier_photo_client(client_id: int, photo_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Publie immediatement une seule photo en attente. Appelee en JS photo par photo
    (plutot qu'un endpoint qui publie tout d'un coup) pour permettre une barre de
    progression reelle cote navigateur.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    photo = db.get(models.PhotoFiche, photo_id)
    if not photo or photo.client_id != client_id:
        return JSONResponse({"erreur": "Photo introuvable."}, status_code=404)

    identifiants = google_oauth.obtenir_identifiants(db, photo.client.compte_google_id)
    if not identifiants:
        return JSONResponse(
            {"erreur": "Compte Google non valide pour ce client (a reconnecter depuis Comptes Google)."},
            status_code=400,
        )

    try:
        google_business.publier_photo_fiche(db, identifiants, photo)
    except Exception as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=500)

    return JSONResponse({"ok": True})


DUREES_INTERVALLE_PHOTOS = {"minutes": "minutes", "heures": "hours", "jours": "days"}


@app.post("/clients/{client_id}/photos/programmer")
def programmer_photos_client(
    client_id: int, request: Request,
    date_prevue: str = Form(...),
    taille_lot: int = Form(...),
    intervalle_valeur: int = Form(1),
    intervalle_unite: str = Form("jours"),
    heure_mode: str = Form("0830"),
    heure_h: int = Form(8),
    heure_m: int = Form(30),
    db: Session = Depends(obtenir_session),
):
    """
    Programme l'envoi de toutes les photos actuellement en BROUILLON pour ce
    client, par lots espaces (ex : 10 photos tous les 3 jours, ou toutes les
    30 minutes) plutot que toutes a la meme date - utile pour un import en
    masse (ex : une centaine de photos d'un coup) qu'on ne veut pas voir
    arriver toutes le meme jour sur la fiche Google (Google peut bloquer les
    envois trop massifs en une seule fois).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    try:
        date_debut = date.fromisoformat(date_prevue)
    except ValueError:
        return _reponse_detail_client(request, db, client, erreur_photo="Date invalide.")

    heure_debut = _heure_depuis_formulaire({"heure_mode": heure_mode, "heure_h": heure_h, "heure_m": heure_m})
    heure_debut_h, heure_debut_m = (int(x) for x in heure_debut.split(":"))
    datetime_debut = datetime.combine(date_debut, time(hour=heure_debut_h, minute=heure_debut_m))

    taille_lot = max(1, taille_lot)
    intervalle_valeur = max(1, intervalle_valeur)
    if intervalle_unite == "minutes" and intervalle_valeur < INTERVALLE_PLANIFICATEUR_MINUTES:
        return _reponse_detail_client(
            request, db, client,
            erreur_photo=(
                f"L'espacement minimum est de {INTERVALLE_PLANIFICATEUR_MINUTES} minutes "
                "(fréquence de vérification du planificateur) : en dessous, plusieurs lots "
                "partiraient regroupés au même passage."
            ),
        )
    unite_timedelta = DUREES_INTERVALLE_PHOTOS.get(intervalle_unite, "days")
    pas = timedelta(**{unite_timedelta: intervalle_valeur})

    photos = (
        db.query(models.PhotoFiche)
        .filter(models.PhotoFiche.client_id == client_id, models.PhotoFiche.statut == "BROUILLON")
        .order_by(models.PhotoFiche.id)
        .all()
    )
    for index, photo in enumerate(photos):
        groupe = index // taille_lot
        moment_prevu = datetime_debut + pas * groupe
        photo.date_prevue = moment_prevu.date()
        photo.heure_prevue = moment_prevu.strftime("%H:%M")
        photo.statut = "A_PUBLIER"
    db.commit()

    return RedirectResponse(f"/clients/{client_id}", status_code=303)


# --- Informations de base de la fiche (nom, telephone, adresse, horaires...) -


def _valeurs_formulaire_fiche(infos: dict) -> dict:
    if not infos:
        return {
            "titre": "", "telephone": "", "site_web": "", "description": "",
            "adresse_ligne1": "", "adresse_ligne2": "", "ville": "", "code_postal": "",
            "region": "", "pays": "FR",
        }
    adresse = infos.get("storefrontAddress") or {}
    lignes = adresse.get("addressLines") or []
    return {
        "titre": infos.get("title", ""),
        "telephone": (infos.get("phoneNumbers") or {}).get("primaryPhone", ""),
        "site_web": infos.get("websiteUri", ""),
        "description": (infos.get("profile") or {}).get("description", ""),
        "adresse_ligne1": lignes[0] if len(lignes) > 0 else "",
        "adresse_ligne2": lignes[1] if len(lignes) > 1 else "",
        "ville": adresse.get("locality", ""),
        "code_postal": adresse.get("postalCode", ""),
        "region": adresse.get("administrativeArea", ""),
        "pays": adresse.get("regionCode") or "FR",
    }


def _categorie_ids_fiche(infos: dict) -> list[str]:
    categories = (infos or {}).get("categories") or {}
    ids = []
    if categories.get("primaryCategory"):
        ids.append(categories["primaryCategory"]["name"])
    ids += [c["name"] for c in categories.get("additionalCategories", [])]
    return ids


def _services_fiche(infos: dict, libelles_types: dict = None) -> list[dict]:
    services = []
    for item in (infos or {}).get("serviceItems", []):
        services.append({
            "libelle": google_location.etiquette_service(item, libelles_types),
            "description": google_location.description_service(item),
            "prix": google_location.prix_service(item),
            "json": json.dumps(item),
        })
    return services


def _reponse_fiche_client(
    request: Request, client: models.Client, db: Session, infos: dict = None,
    erreur: str = None, succes: str = None, code: int = 200,
):
    horaires_par_jour, jours_verrouilles = google_location.horaires_par_jour(infos.get("regularHours") if infos else None)

    identifiants = None
    if client.account_id and client.location_id:
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)

    liens_action, erreur_liens_action = [], None
    if identifiants:
        try:
            liens_action = google_place_actions.lister_liens(identifiants, client.location_id)
        except Exception as e:
            erreur_liens_action = str(e)

    # Types de service standard (vocabulaire ferme) pour les categories de la
    # fiche : utilise a la fois pour etiqueter les structuredServiceItem deja
    # presents (sinon affiches avec leur id technique brut) et pour proposer
    # un type standard a l'ajout d'un nouveau service.
    categorie_ids = _categorie_ids_fiche(infos)
    libelles_types_service, types_service_disponibles = {}, []
    if identifiants and categorie_ids:
        try:
            types_par_categorie = google_location.types_service_categories(identifiants, categorie_ids)
            for types in types_par_categorie.values():
                for t in types:
                    libelles_types_service[t["id"]] = t["libelle"]
            types_service_disponibles = types_par_categorie.get(categorie_ids[0], [])
        except Exception:
            pass

    return templates.TemplateResponse(
        request,
        "client_fiche.html",
        {
            "client": client,
            "infos": infos,
            "fiche_validee": google_location.fiche_validee(infos) if infos else None,
            "valeurs": _valeurs_formulaire_fiche(infos),
            "erreur": erreur,
            "succes": succes,
            "jours_semaine": google_location.JOURS_SEMAINE,
            "libelles_jour": google_location.LIBELLES_JOUR,
            "slug_par_jour": google_location.SLUG_PAR_JOUR,
            "jours_verrouilles": jours_verrouilles,
            "horaires_par_jour": horaires_par_jour,
            "types_action": google_place_actions.TYPES_ACTION,
            "liens_action": liens_action,
            "erreur_liens_action": erreur_liens_action,
            "services": _services_fiche(infos, libelles_types_service),
            "types_service_disponibles": types_service_disponibles,
        },
        status_code=code,
    )


@app.get("/clients/{client_id}/fiche", response_class=HTMLResponse)
def fiche_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    if not client.account_id or not client.location_id:
        return _reponse_fiche_client(request, client, db, erreur="Ce client n'a pas de fiche Google associee.")

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return _reponse_fiche_client(
            request, client, db,
            erreur="Compte Google non valide pour ce client (a reconnecter depuis Comptes Google).",
        )

    try:
        infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
    except Exception as erreur:
        return _reponse_fiche_client(request, client, db, erreur=str(erreur))

    return _reponse_fiche_client(request, client, db, infos=infos)


@app.post("/clients/{client_id}/fiche/modifier")
async def modifier_fiche_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return _reponse_fiche_client(
            request, client, db,
            erreur="Compte Google non valide pour ce client (a reconnecter depuis Comptes Google).",
        )

    formulaire = await request.form()

    # On relit la fiche avant d'ecrire pour recuperer telles quelles les
    # plages horaires des jours "verrouilles" (a cheval sur un autre jour) : le
    # formulaire ne les gere pas, il ne faut donc jamais les ecraser.
    try:
        infos_actuelles = google_location.obtenir_infos_fiche(identifiants, client.location_id)
    except Exception as erreur:
        return _reponse_fiche_client(
            request, client, db, erreur=f"Impossible de relire la fiche avant enregistrement : {erreur}"
        )

    _, jours_verrouilles = google_location.horaires_par_jour(infos_actuelles.get("regularHours"))
    periodes = [
        p for p in infos_actuelles.get("regularHours", {}).get("periods", [])
        if p.get("openDay") in jours_verrouilles or p.get("closeDay") in jours_verrouilles
    ]
    for jour, slug in google_location.SLUG_PAR_JOUR.items():
        if jour in jours_verrouilles or formulaire.get(f"{slug}_ferme"):
            continue
        if formulaire.get(f"{slug}_24h"):
            periodes.append({
                "openDay": jour, "openTime": {"hours": 0, "minutes": 0},
                "closeDay": jour, "closeTime": {"hours": 24, "minutes": 0},
            })
            continue
        ouvertures = formulaire.getlist(f"{slug}_ouverture")
        fermetures = formulaire.getlist(f"{slug}_fermeture")
        for ouverture, fermeture in zip(ouvertures, fermetures):
            if not ouverture or not fermeture:
                continue
            h_o, m_o = (int(x) for x in ouverture.split(":"))
            h_f, m_f = (int(x) for x in fermeture.split(":"))
            periodes.append({
                "openDay": jour, "openTime": {"hours": h_o, "minutes": m_o},
                "closeDay": jour, "closeTime": {"hours": h_f, "minutes": m_f},
            })

    lignes_adresse = [
        ligne.strip() for ligne in [formulaire.get("adresse_ligne1", ""), formulaire.get("adresse_ligne2", "")]
        if ligne.strip()
    ]

    donnees = {
        "title": formulaire.get("titre", "").strip(),
        "phoneNumbers": {"primaryPhone": formulaire.get("telephone", "").strip()},
        "websiteUri": formulaire.get("site_web", "").strip(),
        "storefrontAddress": {
            "regionCode": (formulaire.get("pays", "FR") or "FR").strip().upper(),
            "postalCode": formulaire.get("code_postal", "").strip(),
            "administrativeArea": formulaire.get("region", "").strip(),
            "locality": formulaire.get("ville", "").strip(),
            "addressLines": lignes_adresse,
        },
        "regularHours": {"periods": periodes},
        "profile": {"description": formulaire.get("description", "").strip()},
    }
    champs = ["title", "phoneNumbers", "websiteUri", "storefrontAddress", "regularHours", "profile.description"]

    # Categorie principale obligatoire cote Google : on ne touche aux
    # categories que si elle est presente (jamais d'ecriture vide/partielle -
    # primaryCategory et additionalCategories doivent toujours etre envoyes
    # ensemble).
    categorie_principale_id = formulaire.get("categorie_principale_id", "").strip()
    if categorie_principale_id:
        categories_complementaires_id = [
            c for c in formulaire.getlist("categories_complementaires_id") if c.strip()
        ]
        donnees["categories"] = {
            "primaryCategory": {"name": categorie_principale_id},
            "additionalCategories": [{"name": cid} for cid in categories_complementaires_id],
        }
        champs.append("categories")

    # Un service invalide (JSON corrompu cote client, ne devrait pas arriver
    # via l'UI normale) ne doit pas faire echouer tout l'enregistrement de la
    # fiche - on l'ignore silencieusement plutot que de bloquer le reste.
    services = []
    for brut in formulaire.getlist("services_json"):
        try:
            services.append(json.loads(brut))
        except (json.JSONDecodeError, TypeError):
            continue
    donnees["serviceItems"] = services
    champs.append("serviceItems")

    try:
        google_location.mettre_a_jour_fiche(identifiants, client.location_id, donnees, champs)
    except Exception as erreur:
        return _reponse_fiche_client(request, client, db, erreur=f"Erreur lors de l'enregistrement : {erreur}")

    try:
        infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
    except Exception:
        infos = None
    return _reponse_fiche_client(request, client, db, infos=infos, succes="Fiche mise a jour avec succes.")


@app.get("/horaires-exceptionnelles", response_class=HTMLResponse)
def horaires_exceptionnelles_formulaire(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    return templates.TemplateResponse(
        request,
        "horaires_exceptionnelles.html",
        {"etiquettes": etiquettes, "clients_json": _clients_json_avec_etiquettes(db), "resultats": None, "erreur": None},
    )


@app.post("/horaires-exceptionnelles/appliquer")
async def appliquer_horaires_exceptionnelles(request: Request, db: Session = Depends(obtenir_session)):
    """
    Applique une meme date exceptionnelle (fermeture ou horaires reduits) a
    plusieurs fiches d'un coup - utile pour les jours feries. Traite chaque
    fiche independamment (l'echec d'une fiche ne bloque pas les autres) et
    affiche un resultat detaille par fiche, puisqu'il s'agit d'une ecriture
    reelle sur des fiches Google en production.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    formulaire = await request.form()
    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    clients_json = _clients_json_avec_etiquettes(db)

    client_ids = [int(v) for v in formulaire.getlist("client_ids") if v.strip()]
    date_iso = formulaire.get("date", "").strip()
    date_fin_iso = formulaire.get("date_fin", "").strip()
    ferme = bool(formulaire.get("ferme"))
    ouverture = formulaire.get("ouverture", "").strip()
    fermeture = formulaire.get("fermeture", "").strip()
    ouverture2 = formulaire.get("ouverture2", "").strip()
    fermeture2 = formulaire.get("fermeture2", "").strip()

    if not client_ids:
        return templates.TemplateResponse(
            request, "horaires_exceptionnelles.html",
            {"etiquettes": etiquettes, "clients_json": clients_json, "resultats": None,
             "erreur": "Selectionnez au moins une fiche."},
            status_code=400,
        )
    if not date_iso:
        return templates.TemplateResponse(
            request, "horaires_exceptionnelles.html",
            {"etiquettes": etiquettes, "clients_json": clients_json, "resultats": None,
             "erreur": "Choisissez une date."},
            status_code=400,
        )
    try:
        jours = google_location.jours_de_la_plage(date_iso, date_fin_iso)
    except ValueError as erreur_plage:
        message_plage = str(erreur_plage) if "jour" in str(erreur_plage) else "Date invalide."
        return templates.TemplateResponse(
            request, "horaires_exceptionnelles.html",
            {"etiquettes": etiquettes, "clients_json": clients_json, "resultats": None, "erreur": message_plage},
            status_code=400,
        )
    if not ferme and not (ouverture and fermeture):
        return templates.TemplateResponse(
            request, "horaires_exceptionnelles.html",
            {"etiquettes": etiquettes, "clients_json": clients_json, "resultats": None,
             "erreur": "Indiquez une heure d'ouverture et de fermeture, ou cochez «Fermé toute la journée»."},
            status_code=400,
        )
    creneaux = [(ouverture, fermeture)] if not ferme else []
    if not ferme and (ouverture2 or fermeture2):
        erreur_creneau = None
        if not (ouverture2 and fermeture2):
            erreur_creneau = "Après-midi : indiquez l'heure d'ouverture et de fermeture, ou videz les deux champs."
        elif fermeture <= ouverture or fermeture2 <= ouverture2:
            erreur_creneau = "Chaque plage doit se terminer après son début."
        elif ouverture2 < fermeture:
            erreur_creneau = "L'après-midi doit commencer après la fermeture du matin."
        if erreur_creneau:
            return templates.TemplateResponse(
                request, "horaires_exceptionnelles.html",
                {"etiquettes": etiquettes, "clients_json": clients_json, "resultats": None, "erreur": erreur_creneau},
                status_code=400,
            )
        creneaux.append((ouverture2, fermeture2))

    nouvelle_periode = [p for jour in jours for p in google_location.construire_periodes_exceptionnelles(jour, ferme, creneaux)]

    resultats = []
    for client_id in client_ids:
        client = db.get(models.Client, client_id)
        if not client:
            continue
        entree = {"client": client, "succes": False, "erreur": None}
        if not client.account_id or not client.location_id:
            entree["erreur"] = "Pas de fiche Google associee."
            resultats.append(entree)
            continue
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
        if not identifiants:
            entree["erreur"] = "Compte Google non valide (a reconnecter depuis Comptes Google)."
            resultats.append(entree)
            continue
        try:
            infos_actuelles = google_location.obtenir_infos_fiche(identifiants, client.location_id)
            periodes = google_location.fusionner_horaires_exceptionnels(
                infos_actuelles.get("specialHours"), nouvelle_periode
            )
            google_location.mettre_a_jour_fiche(
                identifiants, client.location_id,
                {"specialHours": {"specialHourPeriods": periodes}}, ["specialHours"],
            )
            entree["succes"] = True
        except Exception as erreur:
            entree["erreur"] = str(erreur)
        resultats.append(entree)

    return templates.TemplateResponse(
        request,
        "horaires_exceptionnelles.html",
        {
            "etiquettes": etiquettes,
            "clients_json": clients_json,
            "resultats": resultats,
            "date_appliquee": date_iso if len(jours) == 1 else f"{jours[0]} au {jours[-1]} ({len(jours)} jours)",
            "erreur": None,
        },
    )


@app.post("/clients/{client_id}/fiche/liens_action")
async def creer_lien_action_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return _reponse_fiche_client(
            request, client, db,
            erreur="Compte Google non valide pour ce client (a reconnecter depuis Comptes Google).",
        )

    formulaire = await request.form()
    type_action = formulaire.get("type_action", "")
    uri = formulaire.get("uri", "").strip()
    est_prefere = bool(formulaire.get("est_prefere"))

    if not type_action or not uri:
        return _reponse_fiche_client(request, client, db, erreur="Type d'action et URL obligatoires.")

    try:
        google_place_actions.creer_lien(identifiants, client.location_id, type_action, uri, est_prefere)
    except Exception as erreur:
        return _reponse_fiche_client(request, client, db, erreur=f"Erreur lors de la creation du lien : {erreur}")

    return _reponse_fiche_client(request, client, db, succes="Lien d'action ajoute avec succes.")


@app.post("/clients/{client_id}/fiche/liens_action/{lien_id}/supprimer")
def supprimer_lien_action_client(client_id: int, lien_id: str, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return _reponse_fiche_client(
            request, client, db,
            erreur="Compte Google non valide pour ce client (a reconnecter depuis Comptes Google).",
        )

    try:
        google_place_actions.supprimer_lien(identifiants, client.location_id, lien_id)
    except Exception as erreur:
        return _reponse_fiche_client(request, client, db, erreur=f"Erreur lors de la suppression du lien : {erreur}")

    return _reponse_fiche_client(request, client, db, succes="Lien d'action supprime.")


# --- Carte de positions par mots-cles (grille geographique, type Localo) ----


def _obtenir_coordonnees_client(db: Session, client: models.Client):
    """Renvoie (latitude, longitude) de la fiche, en les mettant en cache sur le client si absentes."""
    if client.latitude is not None and client.longitude is not None:
        return client.latitude, client.longitude

    if not client.account_id or not client.location_id:
        return None, None

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return None, None

    try:
        infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
    except Exception:
        return None, None

    latitude, longitude = google_location.coordonnees(infos)

    # latlng n'est renseigne par Google que si des coordonnees ont ete definies
    # manuellement (rare) : on tente de geocoder l'adresse de la fiche en repli.
    if latitude is None or longitude is None:
        adresse = google_location.adresse_texte(infos)
        if adresse:
            try:
                resultats = geocodage.rechercher_lieu(adresse)
            except Exception:
                resultats = []
            if resultats:
                latitude, longitude = resultats[0]["latitude"], resultats[0]["longitude"]

    if latitude is not None and longitude is not None:
        client.latitude = latitude
        client.longitude = longitude
        db.commit()
    return latitude, longitude


@app.post("/clients/{client_id}/positions/coordonnees")
def definir_coordonnees_client(
    client_id: int, request: Request, latitude: float = Form(...), longitude: float = Form(...),
    db: Session = Depends(obtenir_session),
):
    """Definit manuellement les coordonnees de centrage (repli quand Google/le geocodage n'en fournissent pas)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    client.latitude = latitude
    client.longitude = longitude
    db.commit()

    return RedirectResponse(f"/clients/{client_id}/positions", status_code=303)


@app.get("/clients/{client_id}/positions", response_class=HTMLResponse)
def positions_client(request: Request, client_id: int, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    latitude, longitude = _obtenir_coordonnees_client(db, client)

    releves = (
        db.query(models.ReleveDePosition)
        .filter_by(client_id=client_id)
        .order_by(models.ReleveDePosition.cree_le.desc())
        .all()
    )

    return templates.TemplateResponse(
        request,
        "client_positions.html",
        {
            "client": client,
            "latitude": latitude,
            "longitude": longitude,
            "releves": releves,
            "dataforseo_configure": rank_tracking.identifiants_configures(),
            "erreur": None,
        },
    )


@app.get("/clients/{client_id}/positions/suggestions", response_class=HTMLResponse)
def suggestions_mots_cles(request: Request, client_id: int, db: Session = Depends(obtenir_session)):
    """
    Propose des mots-cles pertinents pour ce client precis, a partir de sa
    categorie Google, sa ville et le contenu de son site (voir
    claude_generation.suggerer_semences_mots_cles), avec leur volume de
    recherche reel (voir google_ads_keywords.idees_mots_cles).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    if not google_oauth.ads_configure(db):
        return RedirectResponse(f"/clients/{client_id}/positions", status_code=303)

    categorie, ville = "", client.localisation_ville or ""
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if identifiants and client.location_id:
        try:
            infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
            categorie = google_location.valeurs_protegees(infos).get("categorie_nom", "")
            if not ville:
                ville = (infos.get("storefrontAddress") or {}).get("locality", "")
        except Exception:
            pass

    erreur, idees = None, None
    try:
        semences = claude_generation.suggerer_semences_mots_cles(client.contenu_site, categorie, ville)
        idees = sorted(
            google_ads_keywords.idees_mots_cles(google_oauth.obtenir_parametre_ads(db), semences),
            key=lambda i: i["volume_moyen_mensuel"] or 0,
            reverse=True,
        )
    except Exception as e:
        erreur = f"Impossible de generer des suggestions pour le moment : {e}"

    return templates.TemplateResponse(
        request, "suggestions_mots_cles.html",
        {"client": client, "categorie": categorie, "ville": ville, "idees": idees, "erreur": erreur},
    )


@app.post("/clients/{client_id}/positions/mots_cles")
def ajouter_mot_cle(client_id: int, request: Request, texte: str = Form(...), db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    if texte.strip():
        db.add(models.MotCle(client_id=client_id, texte=texte.strip()))
        db.commit()

    return RedirectResponse(f"/clients/{client_id}/positions", status_code=303)


@app.post("/clients/{client_id}/positions/mots_cles/{mot_cle_id}/supprimer")
def supprimer_mot_cle(client_id: int, mot_cle_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    mot_cle = db.get(models.MotCle, mot_cle_id)
    if mot_cle and mot_cle.client_id == client_id:
        db.delete(mot_cle)
        db.commit()

    return RedirectResponse(f"/clients/{client_id}/positions", status_code=303)


@app.get("/mots-cles", response_class=HTMLResponse)
def recherche_mots_cles(request: Request, q: str = "", db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    resultats, erreur = None, None
    idees_volume, erreur_volume = None, None
    ads_configure = google_oauth.ads_configure(db)
    if q.strip():
        try:
            resultats = google_autocomplete.rechercher(q)
        except Exception as e:
            erreur = f"Impossible de recuperer des suggestions pour le moment : {e}"

        if ads_configure:
            try:
                idees_volume = sorted(
                    google_ads_keywords.idees_mots_cles(
                        google_oauth.obtenir_parametre_ads(db), google_ads_keywords.variantes_locales(q)
                    ),
                    key=lambda i: i["volume_moyen_mensuel"] or 0,
                    reverse=True,
                )
            except Exception as e:
                erreur_volume = f"Impossible de recuperer les volumes Google Ads pour le moment : {e}"

    clients = db.query(models.Client).order_by(models.Client.nom).all()

    return templates.TemplateResponse(
        request,
        "recherche_mots_cles.html",
        {
            "q": q, "resultats": resultats, "erreur": erreur, "clients": clients,
            "ads_configure": ads_configure, "idees_volume": idees_volume, "erreur_volume": erreur_volume,
        },
    )


@app.post("/mots-cles/envoyer-positions")
def envoyer_mots_cles_positions(
    request: Request,
    client_id: int = Form(...),
    q: str = Form(""),
    mots_cles: list[str] = Form(default=[]),
    db: Session = Depends(obtenir_session),
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    deja_suivis = {m.texte.strip().lower() for m in client.mots_cles}
    for texte in mots_cles:
        texte = texte.strip()
        if texte and texte.lower() not in deja_suivis:
            db.add(models.MotCle(client_id=client_id, texte=texte))
            deja_suivis.add(texte.lower())
    db.commit()

    return RedirectResponse(f"/clients/{client_id}/positions", status_code=303)


def _derniers_resultats_visibilite_ia(db: Session, client_id: int) -> list:
    """Un seul resultat par (requete, modele) - le plus recent - pour l'affichage synthese."""
    tous = (
        db.query(models.ResultatVisibiliteIA)
        .filter_by(client_id=client_id)
        .order_by(models.ResultatVisibiliteIA.cree_le.desc())
        .all()
    )
    derniers_par_cle = {}
    for resultat in tous:
        cle = (resultat.requete_texte, resultat.modele)
        derniers_par_cle.setdefault(cle, resultat)
    return list(derniers_par_cle.values())


def _sources_resultat(resultat) -> list:
    try:
        return json.loads(resultat.sources or "[]")
    except ValueError:
        return []


@app.get("/clients/{client_id}/visibilite-ia", response_class=HTMLResponse)
def visibilite_ia_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    derniers_resultats = []
    for resultat in _derniers_resultats_visibilite_ia(db, client_id):
        derniers_resultats.append({
            "requete_texte": resultat.requete_texte,
            "modele": resultat.modele,
            "client_cite": resultat.client_cite,
            "position": resultat.position,
            "concurrents_cites": json.loads(resultat.concurrents_cites or "[]"),
            "sources": _sources_resultat(resultat),
            "suggestion": resultat.suggestion,
            "erreur": resultat.erreur,
            "cree_le": resultat.cree_le.strftime("%d/%m/%Y %H:%M"),
        })

    return templates.TemplateResponse(
        request,
        "client_visibilite_ia.html",
        {
            "client": client,
            "requetes": client.requetes_visibilite_ia,
            "requetes_json": json.dumps([{"id": r.id, "texte": r.texte} for r in client.requetes_visibilite_ia]).replace("</", "<\\/"),
            "derniers_resultats_json": json.dumps(derniers_resultats).replace("</", "<\\/"),
            "modeles_disponibles": ia_visibilite.MODELES_DISPONIBLES,
            "modeles_disponibles_json": json.dumps(ia_visibilite.MODELES_DISPONIBLES).replace("</", "<\\/"),
            "openai_configure": bool(ia_visibilite.CLE_OPENAI),
            "gemini_configure": bool(ia_visibilite.CLE_GEMINI),
            "synthese": geo_score.synthese_client(db, client),
            "historique_geo": geo_score.historique(db, client_id),
        },
    )


def _infos_google_client(db: Session, client) -> tuple:
    """(infos de la fiche Google ou {}, nom de la categorie principale) - jamais d'exception : le controle marche aussi sans Google."""
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id) if client.compte_google_id else None
    if identifiants and client.location_id:
        try:
            infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
            return infos, google_location.valeurs_protegees(infos).get("categorie_nom", "")
        except Exception:
            pass
    return {}, ""


def _controle_geo_recent(db: Session, client_id: int):
    ligne = (
        db.query(models.ControleTechniqueGEO).filter_by(client_id=client_id)
        .order_by(models.ControleTechniqueGEO.cree_le.desc(), models.ControleTechniqueGEO.id.desc()).first()
    )
    if not ligne:
        return None
    return {"url": ligne.url, "score": ligne.score, "controles": json.loads(ligne.resultats or "[]"), "date": ligne.cree_le.strftime("%d/%m/%Y %H:%M")}


def _site_web_client(db: Session, client) -> str:
    """Adresse du site du client : celle enregistree, ou a defaut celle de sa fiche Google (qui est alors enregistree)."""
    site = client.site_web or client.wordpress_url
    if not site:
        infos, _ = _infos_google_client(db, client)
        site = infos.get("websiteUri", "")
        if site:
            client.site_web = site
            db.commit()
    return site or ""


@app.get("/clients/{client_id}/opportunites-seo", response_class=HTMLResponse)
def opportunites_seo_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)
    derniere = db.query(models.AnalyseSite).filter_by(client_id=client_id).order_by(models.AnalyseSite.cree_le.desc(), models.AnalyseSite.id.desc()).first()
    analyse = None
    if derniere:
        try:
            analyse = {**json.loads(derniere.resultats or "{}"), "date": derniere.cree_le.strftime("%d/%m/%Y %H:%M")}
        except ValueError:
            analyse = None
    return templates.TemplateResponse(request, "client_opportunites_seo.html", {
        "client": client, "analyse": analyse, "site_propose": client.site_web or client.wordpress_url or "",
    })


@app.post("/clients/{client_id}/opportunites-seo/recherches")
def opportunites_seo_recherches(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Recherches presque en page 1 (Search Console, 90 jours), classees par visites supplementaires possibles."""
    if not utilisateur_connecte(request):
        return JSONResponse({"ok": False, "message": "Session expirée, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"ok": False, "message": "Client introuvable."}, status_code=404)
    if not client.search_console_site:
        return JSONResponse({"ok": False, "message": "Ce client n'est pas rattaché à la Search Console (fiche client > Search Console)."}, status_code=400)
    identifiants, erreur = _identifiants_sc_ou_erreur(db)
    if erreur:
        return erreur
    try:
        resultat = opportunites_seo.opportunites_recherches(identifiants, client.search_console_site, client.nom)
    except Exception as e:
        return JSONResponse({"ok": False, "message": str(e)}, status_code=400)
    return JSONResponse({"ok": True, **resultat})


@app.post("/clients/{client_id}/opportunites-seo/titres")
async def opportunites_seo_titres(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Titre, description Google et angle d'article pour des recherches (8 au plus). Corps : requetes."""
    if not utilisateur_connecte(request):
        return JSONResponse({"ok": False, "message": "Session expirée, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"ok": False, "message": "Client introuvable."}, status_code=404)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    requetes = [str(r) for r in (donnees.get("requetes") if isinstance(donnees, dict) and isinstance(donnees.get("requetes"), list) else [])][:8]
    if not requetes:
        return JSONResponse({"ok": False, "message": "Aucune recherche à traiter."}, status_code=400)
    try:
        titres = await run_in_threadpool(claude_generation.titres_pour_requetes, client.nom, client.localisation_ville or "", requetes, _contexte_ia_client(client)[:3000])
    except Exception as e:
        return JSONResponse({"ok": False, "message": f"Impossible de rédiger les titres : {e}"}, status_code=502)
    return JSONResponse({"ok": True, "titres": titres})


@app.post("/clients/{client_id}/opportunites-seo/pages")
def opportunites_seo_pages(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Analyse des pages du site du client (une trentaine de secondes) ; le resultat est enregistre."""
    if not utilisateur_connecte(request):
        return JSONResponse({"ok": False, "message": "Session expirée, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"ok": False, "message": "Client introuvable."}, status_code=404)
    try:
        resultat = opportunites_seo.explorer(_site_web_client(db, client), client.localisation_ville or "")
    except geo_technique.ErreurControle as erreur:
        return JSONResponse({"ok": False, "message": str(erreur)}, status_code=400)
    ligne = models.AnalyseSite(client_id=client_id, url=resultat["url"], score=resultat["score"], resultats=json.dumps(resultat, ensure_ascii=False))
    db.add(ligne)
    db.commit()
    return JSONResponse({"ok": True, **resultat, "date": ligne.cree_le.strftime("%d/%m/%Y %H:%M")})


@app.get("/clients/{client_id}/geo-technique", response_class=HTMLResponse)
def geo_technique_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)
    return templates.TemplateResponse(request, "client_geo_technique.html", {
        "client": client, "controle": _controle_geo_recent(db, client_id),
        "site_propose": client.site_web or client.wordpress_url or "",
    })


@app.post("/clients/{client_id}/geo-technique/site")
def enregistrer_site_geo(client_id: int, request: Request, site_web: str = Form(""), db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = db.get(models.Client, client_id)
    if client:
        client.site_web = site_web.strip()
        db.commit()
    return RedirectResponse(f"/clients/{client_id}/geo-technique", status_code=303)


@app.post("/clients/{client_id}/geo-technique/controler")
def controler_site_geo(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Lance le controle technique du site (une trentaine de secondes) et enregistre le resultat."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    site = client.site_web or client.wordpress_url
    if not site:
        infos, _ = _infos_google_client(db, client)
        site = infos.get("websiteUri", "")
        if site:
            client.site_web = site
            db.commit()
    try:
        resultat = geo_technique.controler_site(site)
    except geo_technique.ErreurControle as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    db.add(models.ControleTechniqueGEO(
        client_id=client_id, url=resultat["url"], score=resultat["score"], resultats=json.dumps(resultat["controles"], ensure_ascii=False),
    ))
    db.commit()
    return JSONResponse({"score": resultat["score"]})


@app.post("/clients/{client_id}/geo-technique/json-ld")
def generer_json_ld_geo(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    infos, categorie = _infos_google_client(db, client)
    site = client.site_web or client.wordpress_url or infos.get("websiteUri", "")
    return JSONResponse({"code": geo_technique.construire_json_ld(client, infos, site, categorie), "depuis_google": bool(infos)})


@app.post("/clients/{client_id}/geo-technique/llms-txt")
def generer_llms_txt_geo(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    infos, categorie = _infos_google_client(db, client)
    site = client.site_web or client.wordpress_url or infos.get("websiteUri", "")
    urls = []
    if site:
        try:
            urls = geo_technique.controler_site(site)["sitemap_urls"]
        except geo_technique.ErreurControle:
            pass
    try:
        texte = geo_technique.generer_llms_txt(client, infos, site, urls, categorie)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Echec de la génération : {erreur}"}, status_code=500)
    return JSONResponse({"texte": texte})


@app.post("/clients/{client_id}/visibilite-ia/contenu-question")
def contenu_pour_question_visibilite_ia(
    client_id: int, request: Request, question: str = Form(...), db: Session = Depends(obtenir_session),
):
    """Genere une publication + une reponse FAQ pour une question ou le client n'est pas cite par les assistants IA."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    question = question.strip()
    if not client or not question:
        return JSONResponse({"erreur": "Question invalide."}, status_code=400)

    concurrents = []
    for resultat in geo_score.derniers_resultats(db, client_id):
        if resultat.requete_texte == question:
            concurrents += [c for c in json.loads(resultat.concurrents_cites or "[]") if c not in concurrents]
    ville = client.localisation_ville or ""
    if not ville:
        ville = (_infos_google_client(db, client)[0].get("storefrontAddress") or {}).get("locality", "")
    try:
        contenu = claude_generation.generer_contenu_pour_question_ia(client.nom, _contexte_ia_client(client), ville, question, concurrents)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Echec de la génération : {erreur}"}, status_code=500)
    return JSONResponse(contenu)


@app.post("/clients/{client_id}/visibilite-ia/vers-composeur")
def visibilite_ia_vers_composeur(client_id: int, request: Request, texte: str = Form(...), db: Session = Depends(obtenir_session)):
    """Envoie un texte dans le composeur multi-reseaux de la fiche (meme mecanisme que les scripts video)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    texte = texte.strip()[:2500]
    if not client or not texte:
        return JSONResponse({"erreur": "Texte invalide."}, status_code=400)
    request.session["brouillon_vocal"] = {"client_id": client.id, "texte": texte, "prompt_image": ""}
    return JSONResponse({"url": f"/publication-multi?client_id={client.id}"})


@app.post("/clients/{client_id}/visibilite-ia/instantane")
def enregistrer_instantane_visibilite_ia(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Enregistre le score GEO du mois a partir des derniers releves (appele par la page apres une verification)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    ligne = geo_score.enregistrer_instantane(db, client)
    return JSONResponse({"score": ligne.score if ligne else None, "mois": ligne.mois if ligne else None})


@app.post("/clients/{client_id}/visibilite-ia/requetes")
def ajouter_requete_visibilite_ia(
    client_id: int, request: Request, texte: str = Form(...), db: Session = Depends(obtenir_session)
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    if texte.strip():
        db.add(models.RequeteVisibiliteIA(client_id=client_id, texte=texte.strip()))
        db.commit()

    return RedirectResponse(f"/clients/{client_id}/visibilite-ia", status_code=303)


@app.post("/clients/{client_id}/visibilite-ia/requetes/ajouter_plusieurs")
def ajouter_plusieurs_requetes_visibilite_ia(
    client_id: int, request: Request, textes: list[str] = Form(default=[]), db: Session = Depends(obtenir_session)
):
    """Ajoute d'un coup plusieurs questions suivies (voir bouton "Suggérer des questions" sur la fiche visibilité IA)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    for texte in textes:
        if texte.strip():
            db.add(models.RequeteVisibiliteIA(client_id=client_id, texte=texte.strip()))
    db.commit()

    return RedirectResponse(f"/clients/{client_id}/visibilite-ia", status_code=303)


@app.post("/clients/{client_id}/visibilite-ia/suggerer_questions")
def suggerer_questions_visibilite_ia_route(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Propose des questions locales plausibles a suivre (voir claude_generation.suggerer_questions_visibilite_ia), a partir de la categorie/ville/site du client."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    categorie, ville = "", client.localisation_ville or ""
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id) if client.compte_google_id else None
    if identifiants and client.location_id:
        try:
            infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
            categorie = google_location.valeurs_protegees(infos).get("categorie_nom", "")
            if not ville:
                ville = (infos.get("storefrontAddress") or {}).get("locality", "")
        except Exception:
            pass

    deja_suivies = [r.texte for r in client.requetes_visibilite_ia]
    try:
        suggestions = claude_generation.suggerer_questions_visibilite_ia(client.contenu_site, categorie, ville, deja_suivies)
    except Exception as e:
        return JSONResponse({"erreur": f"Echec de la génération : {e}"}, status_code=500)

    return JSONResponse({"suggestions": suggestions})


@app.post("/clients/{client_id}/visibilite-ia/requetes/{requete_id}/supprimer")
def supprimer_requete_visibilite_ia(
    client_id: int, requete_id: int, request: Request, db: Session = Depends(obtenir_session)
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    requete = db.get(models.RequeteVisibiliteIA, requete_id)
    if requete and requete.client_id == client_id:
        db.delete(requete)
        db.commit()

    return RedirectResponse(f"/clients/{client_id}/visibilite-ia", status_code=303)


@app.post("/clients/{client_id}/visibilite-ia/verifier-une")
def verifier_une_visibilite_ia(
    client_id: int, request: Request, requete_id: int = Form(...), modele: str = Form(...),
    db: Session = Depends(obtenir_session),
):
    """
    Verifie UNE requete sur UN modele et enregistre le resultat - appelee en
    JS en boucle (une requete x deux modeles a la fois) pour permettre une
    barre de progression reelle, comme /avis/suggerer en boucle sur la page Avis.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    client = db.get(models.Client, client_id)
    requete = db.get(models.RequeteVisibiliteIA, requete_id)
    if not client or not requete or requete.client_id != client_id or modele not in ia_visibilite.MODELES_DISPONIBLES:
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)

    ligne, resultat = geo_score.verifier_et_enregistrer(db, client, requete.texte, modele)

    return JSONResponse({
        "resultat": {
            "requete_texte": ligne.requete_texte,
            "modele": ligne.modele,
            "client_cite": ligne.client_cite,
            "position": ligne.position,
            "sources": resultat.get("sources", []),
            "concurrents_cites": resultat["concurrents_cites"],
            "suggestion": ligne.suggestion,
            "erreur": ligne.erreur,
            "cree_le": ligne.cree_le.strftime("%d/%m/%Y %H:%M"),
        }
    })


@app.post("/clients/{client_id}/positions/releve/{releve_id}/supprimer")
def supprimer_releve_position(client_id: int, releve_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    releve = db.get(models.ReleveDePosition, releve_id)
    if releve and releve.client_id == client_id:
        db.delete(releve)
        db.commit()

    return RedirectResponse(f"/clients/{client_id}/positions", status_code=303)


@app.post("/clients/{client_id}/positions/verifier/demarrer")
def demarrer_releve_position(
    client_id: int,
    request: Request,
    mot_cle_texte: str = Form(...),
    taille_grille: int = Form(5),
    rayon_km: float = Form(2.0),
    db: Session = Depends(obtenir_session),
):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    if not rank_tracking.identifiants_configures():
        return JSONResponse(
            {"erreur": "DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD manquants dans plateforme_web/.env."},
            status_code=400,
        )

    latitude, longitude = _obtenir_coordonnees_client(db, client)
    if latitude is None or longitude is None:
        return JSONResponse(
            {"erreur": "Coordonnees introuvables pour cette fiche (verifiez la connexion Google)."}, status_code=400
        )

    releve = models.ReleveDePosition(
        client_id=client_id, mot_cle_texte=mot_cle_texte.strip(), taille_grille=taille_grille,
        rayon_km=rayon_km, latitude_centre=latitude, longitude_centre=longitude, statut="EN_COURS",
    )
    db.add(releve)
    db.commit()
    db.refresh(releve)

    points_coords = rank_tracking.generer_points_grille(latitude, longitude, taille_grille, rayon_km)
    points = []
    for lat, lng in points_coords:
        point = models.PointDeGrille(releve_id=releve.id, latitude=lat, longitude=lng)
        db.add(point)
        points.append(point)
    db.commit()

    return JSONResponse({
        "releve_id": releve.id,
        "latitude_centre": latitude,
        "longitude_centre": longitude,
        "points": [{"id": p.id, "latitude": p.latitude, "longitude": p.longitude} for p in points],
    })


@app.post("/clients/{client_id}/positions/verifier/point/{point_id}")
def verifier_point_grille(
    client_id: int, point_id: int, request: Request, db: Session = Depends(obtenir_session)
):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    point = db.get(models.PointDeGrille, point_id)
    if not point or point.releve.client_id != client_id:
        return JSONResponse({"erreur": "Point introuvable."}, status_code=404)

    if point.verifie:
        return JSONResponse({"position": point.position, "nom_correspondance": point.nom_correspondance,
                             "classement": json.loads(point.resultats_json) if point.resultats_json else []})

    client = point.releve.client
    try:
        position, nom_correspondance, classement = rank_tracking.verifier_position(
            point.releve.mot_cle_texte, point.latitude, point.longitude, client.nom, stricte=True
        )
    except Exception as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=500)

    point.position = position
    point.nom_correspondance = nom_correspondance
    point.resultats_json = json.dumps(classement)
    point.verifie = True
    db.commit()

    tous_verifies = all(p.verifie for p in point.releve.points)
    if tous_verifies:
        point.releve.statut = "TERMINE"
        db.commit()

    return JSONResponse({"position": position, "nom_correspondance": nom_correspondance, "classement": classement})


@app.get("/clients/{client_id}/positions/releve/{releve_id}")
def obtenir_releve_position(client_id: int, releve_id: int, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    releve = db.get(models.ReleveDePosition, releve_id)
    if not releve or releve.client_id != client_id:
        return JSONResponse({"erreur": "Releve introuvable."}, status_code=404)

    # Auto-guerison : avec des verifications de points concurrentes (requetes
    # paralleles), le dernier point a se terminer peut ne pas voir les autres
    # points comme deja "verifie" au moment de son propre commit (course entre
    # requetes), et le statut reste alors bloque sur EN_COURS malgre un releve
    # en realite complet. On corrige ici a la lecture.
    if releve.statut == "EN_COURS" and releve.points and all(p.verifie for p in releve.points):
        releve.statut = "TERMINE"
        db.commit()

    return JSONResponse({
        "id": releve.id,
        "mot_cle_texte": releve.mot_cle_texte,
        "statut": releve.statut,
        "latitude_centre": releve.latitude_centre,
        "longitude_centre": releve.longitude_centre,
        "resume": rank_tracking.resumer_releve(releve.points),
        "points": [
            {
                "id": p.id, "latitude": p.latitude, "longitude": p.longitude,
                "position": p.position, "verifie": p.verifie, "nom_correspondance": p.nom_correspondance,
                "classement": json.loads(p.resultats_json) if p.resultats_json else [],
            }
            for p in releve.points
        ],
    })


# --- Statistiques et rapport ------------------------------------------------


def _periode_depuis_requete(request: Request):
    aujourdhui = date.today()
    try:
        debut = date.fromisoformat(request.query_params.get("debut", ""))
    except ValueError:
        debut = aujourdhui - timedelta(days=30)
    try:
        fin = date.fromisoformat(request.query_params.get("fin", ""))
    except ValueError:
        fin = aujourdhui
    return debut, fin


@app.get("/clients/{client_id}/stats", response_class=HTMLResponse)
def stats_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    debut, fin = _periode_depuis_requete(request)

    if not client.account_id or not client.location_id:
        return templates.TemplateResponse(
            request, "client_stats.html",
            {"client": client, "debut": debut, "fin": fin, "erreur": "Ce client n'a pas de fiche Google associee.",
             **rapport_donnees.donnees_rapport_vides()},
        )

    try:
        donnees = rapport_donnees.rassembler_donnees_rapport(db, client, debut, fin)
        erreur = None
    except Exception as e:
        donnees = rapport_donnees.donnees_rapport_vides()
        erreur = str(e)

    return templates.TemplateResponse(
        request, "client_stats.html",
        {"client": client, "debut": debut, "fin": fin, "erreur": erreur, **donnees},
    )


@app.get("/clients/{client_id}/avis/historique-mensuel")
def avis_historique_mensuel_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Historique des avis mois par mois (13 derniers mois, avec repartition par
    etoile) pour le graphique de la page Statistiques. Charge cote navigateur
    (voir client_stats.html) plutot qu'au rendu de la page : necessite de
    relire tout l'historique de la fiche (toutes_les_pages=True), potentiellement
    long sur une fiche tres commentee.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"historique": [], "erreur": "Non connecte."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client or not client.account_id or not client.location_id:
        return JSONResponse({"historique": [], "erreur": None})

    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse({
            "historique": [],
            "erreur": "Compte Google non valide pour ce client (a reconnecter depuis Comptes Google).",
        })

    try:
        avis = google_reviews.lister_avis_complet_client(identifiants, client)
        historique = google_reviews.historique_mensuel(avis)
        return JSONResponse({"historique": historique, "erreur": None})
    except Exception as erreur:
        return JSONResponse({"historique": [], "erreur": str(erreur)})


@app.get("/clients/{client_id}/stats/pdf")
def stats_client_pdf(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client or not client.account_id or not client.location_id:
        return HTMLResponse("Client introuvable ou sans fiche Google associee.", status_code=404)

    debut, fin = _periode_depuis_requete(request)
    sections = set(request.query_params.getlist("sections")) & rapport_pdf.SECTIONS_DISPONIBLES
    if not sections:
        sections = rapport_pdf.SECTIONS_DISPONIBLES

    try:
        donnees = rapport_donnees.rassembler_donnees_rapport(db, client, debut, fin)
    except Exception as erreur:
        return HTMLResponse(f"Impossible de generer le rapport : {erreur}", status_code=500)

    octets_pdf = rapport_pdf.generer_rapport_pdf(
        client.nom, debut, fin, donnees["statistiques"], donnees["resume_avis"], donnees["posts_publies"],
        mots_cles=donnees["mots_cles"], comparatif_visibilite=donnees["comparatif_visibilite"],
        evolution_avis=donnees["evolution_avis"], sections=sections, fiche_validee=donnees["fiche_validee"],
    )

    nom_fichier = f"rapport_{client.nom.replace(' ', '_')}_{debut.isoformat()}_{fin.isoformat()}.pdf"
    return Response(
        content=octets_pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nom_fichier}"'},
    )


# --- Recap mensuel (email) --------------------------------------------------


@app.get("/recaps", response_class=HTMLResponse)
def recaps(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    clients = (
        db.query(models.Client)
        .filter(models.Client.account_id != "", models.Client.location_id != "")
        .order_by(models.Client.nom)
        .all()
    )
    mois, annee = rapport_donnees.mois_precedent(date.today())

    lignes = []
    for client in clients:
        dernier_envoi = (
            db.query(models.EnvoiRecap)
            .filter_by(client_id=client.id)
            .filter(models.EnvoiRecap.etat != "PAGE")
            .order_by(models.EnvoiRecap.horodatage.desc())
            .first()
        )
        lignes.append({"client": client, "dernier_envoi": dernier_envoi})

    return templates.TemplateResponse(
        request, "recaps.html",
        {
            "lignes": lignes,
            "mois_cible": recap_mensuel.LIBELLES_MOIS[mois],
            "annee_cible": annee,
            "brevo_configure": brevo_email.identifiants_configures(),
        },
    )


@app.get("/clients/{client_id}/recap/apercu", response_class=HTMLResponse)
def apercu_recap(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client or not client.account_id or not client.location_id:
        return HTMLResponse("Client introuvable ou sans fiche Google associee.", status_code=404)

    mois, annee = rapport_donnees.mois_precedent(date.today())
    try:
        _sujet, html = rapport_donnees.construire_contenu_recap(db, client, mois, annee)
    except Exception as erreur:
        return HTMLResponse(f"Impossible de generer l'apercu : {erreur}", status_code=500)

    return HTMLResponse(html)


@app.post("/clients/{client_id}/recap/page")
def garder_bilan_page_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Met le bilan du mois dernier (celui de l'email) sur la page de suivi du client, sans rien envoyer."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = db.get(models.Client, client_id)
    if not client or not client.account_id or not client.location_id:
        return HTMLResponse("Client introuvable ou sans fiche Google associee.", status_code=404)
    mois, annee = rapport_donnees.mois_precedent(date.today())
    try:
        rapport_donnees.enregistrer_bilan_page(db, client, mois, annee)
    except Exception as erreur:
        db.rollback()
        return HTMLResponse(f"Impossible de preparer le bilan : {erreur}", status_code=500)
    return RedirectResponse("/recaps", status_code=303)


@app.post("/clients/{client_id}/recap/envoyer")
def envoyer_recap_manuel(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    mois, annee = rapport_donnees.mois_precedent(date.today())
    rapport_donnees.envoyer_recap_client(db, client, mois, annee)
    return RedirectResponse("/recaps", status_code=303)


@app.post("/clients/{client_id}/recap/basculer")
def basculer_recap_actif(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Active/desactive l'envoi automatique du recap mensuel pour ce client, sans toucher a son email."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if client:
        client.recap_actif = not client.recap_actif
        db.commit()
    return RedirectResponse("/recaps", status_code=303)


# --- Acces rapide aux positions ----------------------------------------------


@app.get("/positions", response_class=HTMLResponse)
def positions_formulaire(request: Request, db: Session = Depends(obtenir_session)):
    """Raccourci menu vers l'onglet Positions d'une fiche, sans devoir d'abord ouvrir sa page client."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    clients = (
        db.query(models.Client)
        .filter(models.Client.account_id != "", models.Client.location_id != "")
        .order_by(models.Client.nom)
        .all()
    )
    return templates.TemplateResponse(request, "positions_index.html", {"clients": clients})


# --- Bilan ponctuel (PDF multi-fiches) ---------------------------------------


@app.get("/bilan", response_class=HTMLResponse)
def bilan_formulaire(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    debut, fin = _periode_depuis_requete(request)
    return templates.TemplateResponse(
        request,
        "bilan.html",
        {"etiquettes": etiquettes, "clients_json": _clients_json_avec_etiquettes(db), "debut": debut, "fin": fin,
         "mois_defaut": (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m"), "mois_max": date.today().strftime("%Y-%m")},
    )


@app.get("/bilan/pdf")
def telecharger_bilan_pdf(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client_ids = [int(v) for v in request.query_params.getlist("client_ids") if v.strip()]
    if not client_ids:
        return HTMLResponse("Selectionnez au moins une fiche.", status_code=400)

    debut, fin = _periode_depuis_requete(request)

    sections_clients = []
    for client_id in client_ids:
        client = db.get(models.Client, client_id)
        if not client or not client.account_id or not client.location_id:
            continue

        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
        if not identifiants:
            continue

        try:
            donnees = rapport_donnees.rassembler_donnees_rapport(db, client, debut, fin)
        except Exception:
            # Fiche en erreur (token expire, etc.) : on l'ignore plutot que
            # de faire echouer tout le bilan pour les autres fiches valides.
            continue
        try:
            donnees["geo"] = geo_score.donnees_recap_periode(db, client.id, debut, fin)
        except Exception:
            donnees["geo"] = None

        avis_positifs = google_reviews.avis_positifs_periode(
            identifiants, client.account_id, client.location_id, debut, fin
        )
        resume_avis_texte = None
        if len(avis_positifs) > 1:
            try:
                resume_avis_texte = claude_generation.resumer_avis_positifs(avis_positifs)
            except Exception:
                resume_avis_texte = None

        sections_clients.append({
            "nom": client.nom,
            "donnees": donnees,
            "avis_positifs": avis_positifs,
            "resume_avis_texte": resume_avis_texte,
        })

    if not sections_clients:
        return HTMLResponse("Aucune fiche valide parmi la selection (fiche Google associee et compte valide requis).", status_code=400)

    octets_pdf = bilan_pdf.generer_bilan_pdf(sections_clients, debut, fin)
    nom_fichier = f"bilan_{debut.isoformat()}_{fin.isoformat()}.pdf"
    return Response(
        content=octets_pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nom_fichier}"'},
    )


TAILLE_MAX_VIDEO_FICHE = 75 * 1024 * 1024           # limite Google pour une video de fiche
TAILLE_MAX_PHOTO_FICHE = 25 * 1024 * 1024
EXTENSIONS_PHOTO_FICHE = {"jpg", "jpeg", "png", "webp"}


@app.get("/envoi-medias", response_class=HTMLResponse)
def page_envoi_medias(request: Request, db: Session = Depends(obtenir_session)):
    """Envoi direct d'une ou plusieurs photos/videos sur plusieurs fiches Google a la fois (voir envoi_medias.html)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    categories = [(c, google_business.LIBELLES_CATEGORIE_PHOTO.get(c, c)) for c in google_business.CATEGORIES_PHOTO]
    return templates.TemplateResponse(request, "envoi_medias.html", {
        "etiquettes": etiquettes, "clients_json": _clients_json_avec_etiquettes(db), "categories_photo": categories,
        "taille_max_video_mo": TAILLE_MAX_VIDEO_FICHE // (1024 * 1024), "taille_max_photo_mo": TAILLE_MAX_PHOTO_FICHE // (1024 * 1024),
    })


@app.post("/envoi-medias/televerser")
def televerser_media_fiches(request: Request, fichier: UploadFile = File(...)):
    """Heberge UNE fois le fichier (photo normalisee en JPEG, ou video MP4/MOV) sur OVH ; l'URL est ensuite envoyee a chaque fiche choisie."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    nom = fichier.filename or ""
    extension = _extension_video(nom)
    try:
        if extension in EXTENSIONS_VIDEO_AUTORISEES:
            octets = fichier.file.read(TAILLE_MAX_VIDEO_FICHE + 1)
            if len(octets) > TAILLE_MAX_VIDEO_FICHE:
                raise ValueError(f"vidéo trop lourde (Google accepte {TAILLE_MAX_VIDEO_FICHE // (1024 * 1024)} Mo au maximum).")
            url, format_media = _televerser_video_publication(octets, nom, "mediafiche"), "VIDEO"
        elif extension in EXTENSIONS_PHOTO_FICHE:
            octets = fichier.file.read(TAILLE_MAX_PHOTO_FICHE + 1)
            if len(octets) > TAILLE_MAX_PHOTO_FICHE:
                raise ValueError(f"photo trop lourde ({TAILLE_MAX_PHOTO_FICHE // (1024 * 1024)} Mo au maximum).")
            url, format_media = _televerser_image_publication(octets, "mediafiche"), "PHOTO"
        else:
            raise ValueError("format non pris en charge (vidéo MP4/MOV, photo JPG/PNG/WEBP).")
    except ValueError as erreur:
        return JSONResponse({"erreur": f"« {nom} » : {erreur}"}, status_code=400)
    except Exception as erreur:
        return JSONResponse({"erreur": f"« {nom} » : hébergement impossible ({str(erreur)[:150]})."}, status_code=502)
    return JSONResponse({"url": url, "format": format_media, "nom": nom})


@app.post("/envoi-medias/envoyer")
def envoyer_media_sur_fiche(
    request: Request, client_id: int = Form(...), url: str = Form(...), format_media: str = Form("PHOTO"),
    categorie: str = Form("ADDITIONAL"), legende: str = Form(""), db: Session = Depends(obtenir_session),
):
    """Publie directement un media deja heberge (voir televerser_media_fiches) sur UNE fiche ; la page appelle cette route fiche par fiche."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    base = (ovh_upload.URL_PUBLIQUE_BASE or "").rstrip("/")
    if not base or not url.startswith(base + "/"):
        return JSONResponse({"erreur": "Fichier non reconnu : retéléversez-le depuis cette page."}, status_code=400)
    client = db.get(models.Client, client_id)
    if not client or not client.account_id or not client.location_id:
        return JSONResponse({"erreur": "Pas de fiche Google associée."}, status_code=404)
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse({"erreur": "Compte Google non valide (à reconnecter depuis Comptes Google)."}, status_code=400)
    format_media = "VIDEO" if format_media.upper() == "VIDEO" else "PHOTO"
    categorie = categorie if categorie in google_business.CATEGORIES_PHOTO else "ADDITIONAL"
    try:
        reponse = google_business.ajouter_media(identifiants, client.account_id, client.location_id, url, format_media, categorie, legende[:300])
    except Exception as erreur:
        return JSONResponse({"erreur": str(erreur)[:300]}, status_code=502)
    return JSONResponse({"ok": True, "nom_media": reponse.get("name", "")})


@app.get("/nettoyage-medias", response_class=HTMLResponse)
def page_nettoyage_medias(request: Request, db: Session = Depends(obtenir_session)):
    """Chargement des photos et videos d'une selection de fiches, puis suppression groupee de celles qui sont cochees (voir nettoyage_medias.html)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    return templates.TemplateResponse(request, "nettoyage_medias.html", {"etiquettes": etiquettes, "clients_json": _clients_json_avec_etiquettes(db)})


@app.get("/nettoyage-medias/fiche/{client_id}")
def medias_complets_fiche(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Tous les medias (photos et videos) d'UNE fiche, jusqu'a 500, pour la page de suppression groupee."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client or not client.account_id or not client.location_id:
        return JSONResponse({"erreur": "Pas de fiche Google associée."}, status_code=404)
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse({"erreur": "Compte Google non valide (à reconnecter depuis Comptes Google)."}, status_code=400)
    medias, jeton = [], None
    try:
        for _ in range(5):
            page, jeton = google_business.lister_photos_page(identifiants, client.account_id, client.location_id, jeton, 100)
            medias += [{"url": p["url"], "miniature": p["miniature"] or p["url"], "categorie": p["categorie"], "format": p.get("format", "PHOTO"),
                        "nom_media": p["nom_media"], "date": _date_photo_affichee(p.get("date_publication", ""))} for p in page if p.get("nom_media")]
            if not jeton:
                break
    except Exception as erreur:
        return JSONResponse({"erreur": str(erreur)[:200]}, status_code=502)
    return JSONResponse({"nom": client.nom, "medias": medias, "tronque": bool(jeton)})


# ---------------------------------------------------------------------------
# Enregistrements video partageables (facon Loom) : voir enregistrements.py
# ---------------------------------------------------------------------------


def _lien_enregistrement(request: Request, token: str) -> str:
    return liens_publics.lien(request, f"/v/{token}")


def _logo_client_enregistrement(client) -> str:
    """Logo du client pour la page de visionnage : celui de son identite visuelle, sinon celui de sa fiche Google, sinon rien."""
    return (getattr(client, "logo_url", "") or getattr(client, "logo_google_url", "") or "") if client else ""


@app.get("/enregistrer", response_class=HTMLResponse)
def page_enregistrer(request: Request, db: Session = Depends(obtenir_session)):
    """Enregistrer une video (camera, ecran, ou ecran + camera), la partager par lien et choisir sa duree de conservation."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    lignes = db.query(models.Enregistrement).order_by(models.Enregistrement.id.desc()).limit(100).all()
    clients = [c for c in db.query(models.Client).order_by(models.Client.nom).all() if _logo_client_enregistrement(c)]
    return templates.TemplateResponse(request, "enregistrer.html", {
        "page_actuelle": "enregistrer", "modes": enregistrements.MODES, "durees": [(j, enregistrements.LIBELLES_DUREE[j]) for j in enregistrements.DUREES_JOURS], "duree_defaut": enregistrements.DUREE_DEFAUT,
        "duree_max": enregistrements.DUREE_MAX_SECONDES, "clients_logo": [{"id": c.id, "nom": c.nom, "couleur": couleur_marque_client(c)} for c in clients],
        "enregistrements": [enregistrements.en_dict(l, _lien_enregistrement(request, l.token)) for l in lignes],
    })


@app.get("/enregistrements/logo/{client_id}")
def logo_pour_enregistrement(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Logo du client servi depuis la plateforme (meme origine) pour pouvoir l'incruster dans la video enregistree sans bloquer le navigateur."""
    if not utilisateur_connecte(request):
        return Response(status_code=401)
    client = db.get(models.Client, client_id)
    url = _logo_client_enregistrement(client)
    image = _image_depuis_url_publique(url) if url else None
    if image is None:
        return Response(status_code=404)
    image = image.convert("RGBA")
    image.thumbnail((500, 500))
    tampon = io.BytesIO()
    image.save(tampon, "PNG")
    return Response(tampon.getvalue(), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@app.post("/enregistrements/nouveau")
async def nouvel_enregistrement(request: Request, db: Session = Depends(obtenir_session)):
    """Cree l'enregistrement (avant l'envoi des morceaux) : titre, mode, duree de conservation, mot de passe et client (pour le logo) facultatifs."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    mode = donnees.get("mode") if donnees.get("mode") in enregistrements.MODES else "camera"
    client = db.get(models.Client, int(donnees["client_id"])) if str(donnees.get("client_id") or "").isdigit() else None
    mot_de_passe = str(donnees.get("mot_de_passe") or "")
    ligne = models.Enregistrement(
        token=enregistrements.nouveau_jeton(), titre=" ".join(str(donnees.get("titre") or "").split())[:120], mode=mode, etat="ENVOI",
        jours_conservation=enregistrements.duree_valide(donnees.get("jours")), mot_de_passe_hash=hacher_mot_de_passe(mot_de_passe[:100]) if mot_de_passe.strip() else "",
        client_id=client.id if client else None, logo_url=_logo_client_enregistrement(client) if (client and donnees.get("logo_page")) else "",
    )
    db.add(ligne)
    db.commit()
    return JSONResponse({"id": ligne.id, "token": ligne.token, "lien": _lien_enregistrement(request, ligne.token)})


def _enregistrement_en_envoi(db: Session, identifiant: int):
    ligne = db.get(models.Enregistrement, identifiant)
    return ligne if ligne and ligne.etat == "ENVOI" else None


@app.post("/enregistrements/{identifiant}/morceau")
async def recevoir_morceau_enregistrement(identifiant: int, request: Request, numero: int = Form(...), fichier: UploadFile = File(...), db: Session = Depends(obtenir_session)):
    """Recoit un morceau (jusqu'a 16 Mo) de la video : l'envoi en plusieurs petites requetes evite les delais d'une seule grosse requete."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    if not _enregistrement_en_envoi(db, identifiant):
        return JSONResponse({"erreur": "Enregistrement introuvable ou déjà envoyé."}, status_code=404)
    octets = await fichier.read(enregistrements.TAILLE_MORCEAU_MAX + 1)
    try:
        await run_in_threadpool(enregistrements.enregistrer_morceau, identifiant, numero, octets)
    except ValueError:
        return JSONResponse({"erreur": "Morceau invalide ou trop gros."}, status_code=400)
    return JSONResponse({"ok": True})


@app.post("/enregistrements/{identifiant}/finaliser")
async def finaliser_enregistrement(
    identifiant: int, request: Request, nombre: int = Form(...), extension: str = Form("webm"), duree: float = Form(0), vignette: UploadFile = File(None),
    titre: str = Form(None), jours: str = Form(None), mot_de_passe: str = Form(""), client_id: str = Form(""), logo_page: str = Form(""),
    debut: float = Form(0), fin: float = Form(0), fin_active: str = Form(""), fin_couleur: str = Form(""), fin_texte: str = Form(""),
    db: Session = Depends(obtenir_session),
):
    """
    Tous les morceaux sont envoyes : reglages definitifs (titre, conservation, mot de passe, client), puis traitement en arriere-plan (decoupe de `debut` a `fin`,
    sequence de fin animee avec le logo du client, conversion en MP4) et mise en ligne ; suivre l'etat avec /etat. Si des morceaux manquent, 409 avec `recus`
    (nombre de morceaux d'affilee deja recus) pour que la page renvoie le reste.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    ligne = _enregistrement_en_envoi(db, identifiant)
    if not ligne:
        return JSONResponse({"erreur": "Enregistrement introuvable ou déjà envoyé."}, status_code=404)
    recus = enregistrements.compter_morceaux(ligne.id)
    if nombre < 1 or recus < nombre:
        return JSONResponse({"erreur": "Des morceaux de la vidéo n'ont pas été reçus.", "recus": recus}, status_code=409)
    extension = extension if extension in enregistrements.EXTENSIONS else "webm"
    octets_vignette = None
    if vignette is not None and getattr(vignette, "filename", ""):
        brut = await vignette.read(3 * 1024 * 1024)
        try:
            octets_vignette = _jpeg_normalise(brut, 640)
        except ValueError:
            octets_vignette = None
    client = db.get(models.Client, int(client_id)) if str(client_id).isdigit() else None
    if titre is not None:
        ligne.titre = " ".join(titre.split())[:120]
    if jours is not None:
        ligne.jours_conservation = enregistrements.duree_valide(jours)
    if mot_de_passe.strip():
        ligne.mot_de_passe_hash = hacher_mot_de_passe(mot_de_passe[:100])
    if client:
        ligne.client_id = client.id
        ligne.logo_url = _logo_client_enregistrement(client) if logo_page else ""
    options = {"debut": max(0.0, float(debut or 0)), "fin": max(0.0, float(fin or 0))}
    if fin_active:
        logo = await run_in_threadpool(_image_depuis_url_publique, _logo_client_enregistrement(client)) if client and _logo_client_enregistrement(client) else None
        defaut = (couleur_marque_client(client) if client else "") or enregistrements.COULEUR_FIN_DEFAUT
        options["sequence_fin"] = {"couleur": enregistrements.couleur_valide(fin_couleur, defaut), "texte": " ".join(fin_texte.split())[:80], "logo": logo}
    ligne.etat, ligne.progression, ligne.etape, ligne.erreur = "TRAITEMENT", 0, "En attente de traitement", ""
    db.commit()
    enregistrements.lancer_envoi(SessionLocal, ligne.id, int(nombre), extension, float(duree or 0), octets_vignette, options)
    return JSONResponse({"ok": True})


@app.get("/enregistrements/apercu-fin")
def apercu_sequence_fin(request: Request, client_id: str = "", couleur: str = "", texte: str = "", db: Session = Depends(obtenir_session)):
    """Image finale de la sequence de fin (couleur, logo du client, texte) pour la voir avant d'enregistrer."""
    if not utilisateur_connecte(request):
        return Response(status_code=401)
    client = db.get(models.Client, int(client_id)) if str(client_id).isdigit() else None
    url = _logo_client_enregistrement(client)
    logo = _image_depuis_url_publique(url) if url else None
    defaut = (couleur_marque_client(client) if client else "") or enregistrements.COULEUR_FIN_DEFAUT
    image = enregistrements.apercu_fin(960, 540, enregistrements.couleur_valide(couleur, defaut), logo, " ".join(texte.split())[:80])
    tampon = io.BytesIO()
    image.save(tampon, "PNG")
    return Response(tampon.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/enregistrements/{identifiant}/recuperer")
async def recuperer_enregistrement(identifiant: int, request: Request, db: Session = Depends(obtenir_session)):
    """Enregistrement interrompu (onglet ferme, plantage) : publie ce qui avait deja ete envoye, sans decoupe ni sequence de fin."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    ligne = _enregistrement_en_envoi(db, identifiant)
    if not ligne:
        return JSONResponse({"erreur": "Enregistrement introuvable ou déjà envoyé."}, status_code=404)
    nombre = enregistrements.compter_morceaux(ligne.id)
    if nombre < 1:
        return JSONResponse({"erreur": "Rien n'a été reçu pour cet enregistrement."}, status_code=400)
    ligne.etat, ligne.progression, ligne.etape = "TRAITEMENT", 0, "En attente de traitement"
    db.commit()
    enregistrements.lancer_envoi(SessionLocal, ligne.id, nombre, enregistrements.extension_probable(ligne.id), 0.0, None, {})
    return JSONResponse({"ok": True})


@app.get("/enregistrements/{identifiant}/etat")
def etat_enregistrement(identifiant: int, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    ligne = db.get(models.Enregistrement, identifiant)
    if not ligne:
        return JSONResponse({"erreur": "Introuvable."}, status_code=404)
    return JSONResponse({"etat": ligne.etat, "erreur": ligne.erreur or "", "lien": _lien_enregistrement(request, ligne.token), "taille_mo": round((ligne.taille or 0) / 1048576, 1),
                         "progression": ligne.progression or 0, "etape": ligne.etape or "", "duree": int(ligne.duree or 0)})


@app.post("/enregistrements/{identifiant}/prolonger")
async def prolonger_enregistrement(identifiant: int, request: Request, db: Session = Depends(obtenir_session)):
    """Nouvelle duree de conservation, comptee a partir de maintenant (0 = illimitee)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    ligne = db.get(models.Enregistrement, identifiant)
    if not ligne or ligne.etat != "PRET":
        return JSONResponse({"erreur": "Seule une vidéo disponible peut être prolongée."}, status_code=404)
    donnees = await request.json()
    ligne.jours_conservation = enregistrements.duree_valide(donnees.get("jours"))
    ligne.expire_le = enregistrements.expiration(ligne.jours_conservation)
    db.commit()
    return JSONResponse({"ok": True, "illimitee": ligne.expire_le is None, "expire_le": ligne.expire_le.strftime("%d/%m/%Y") if ligne.expire_le else ""})


@app.post("/enregistrements/{identifiant}/titre")
async def renommer_enregistrement(identifiant: int, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    ligne = db.get(models.Enregistrement, identifiant)
    if not ligne:
        return JSONResponse({"erreur": "Introuvable."}, status_code=404)
    donnees = await request.json()
    ligne.titre = " ".join(str(donnees.get("titre") or "").split())[:120]
    db.commit()
    return JSONResponse({"ok": True, "titre": ligne.titre or "Sans titre"})


@app.post("/enregistrements/{identifiant}/supprimer")
def supprimer_enregistrement(identifiant: int, request: Request, db: Session = Depends(obtenir_session)):
    """Supprime la video et sa vignette de l'hebergement tout de suite ; le lien partage affichera « plus disponible »."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    ligne = db.get(models.Enregistrement, identifiant)
    if not ligne:
        return JSONResponse({"erreur": "Introuvable."}, status_code=404)
    if ligne.etat == "TRAITEMENT":
        return JSONResponse({"erreur": "La vidéo est en cours de traitement : attendez la fin pour la supprimer."}, status_code=409)
    enregistrements.supprimer(db, ligne)
    return JSONResponse({"ok": True})


def _page_enregistrement(request: Request, ligne, **supplement):
    """Page publique de visionnage : lecteur, ou formulaire de mot de passe, ou message « plus disponible »."""
    disponible = enregistrements.disponible(ligne)
    traitement = ligne.etat == "TRAITEMENT"
    protege = bool(ligne.mot_de_passe_hash)
    debloque = (not protege) or utilisateur_connecte(request) or request.session.get("enreg_" + ligne.token) == "1"
    contexte = {
        "ligne": ligne, "disponible": disponible, "traitement": traitement, "protege": protege, "debloque": debloque, "erreur": "",
        "expire_texte": ligne.expire_le.strftime("%d/%m/%Y") if (ligne.expire_le and disponible) else "",
        "lien": _lien_enregistrement(request, ligne.token), "extension": (ligne.url.rsplit(".", 1)[-1].lower() if ligne.url else "webm"),
        "meta_titre": (ligne.titre or "Vidéo") if (not protege) else "Vidéo protégée", "meta_image": ligne.url_vignette if (disponible and not protege) else "",
        **supplement,
    }
    return templates.TemplateResponse(request, "enregistrement_public.html", contexte, status_code=200 if (disponible or traitement) else 410, headers=ENTETES_PAGE_PRIVEE)


@app.get("/v/{token}", response_class=HTMLResponse)
def voir_enregistrement(token: str, request: Request, db: Session = Depends(obtenir_session)):
    ligne = db.query(models.Enregistrement).filter(models.Enregistrement.token == token).first()
    if not ligne or ligne.etat in ("ENVOI", "ECHEC"):
        return HTMLResponse("Page introuvable.", status_code=404, headers=ENTETES_PAGE_PRIVEE)
    return _page_enregistrement(request, ligne)


@app.post("/v/{token}/acces", response_class=HTMLResponse)
async def acces_enregistrement(token: str, request: Request, db: Session = Depends(obtenir_session)):
    """Mot de passe d'une video protegee (limite d'essais par adresse, comme la page des responsables)."""
    ligne = db.query(models.Enregistrement).filter(models.Enregistrement.token == token).first()
    if not ligne or ligne.etat in ("ENVOI", "ECHEC") or not ligne.mot_de_passe_hash:
        return HTMLResponse("Page introuvable.", status_code=404, headers=ENTETES_PAGE_PRIVEE)
    adresse = _adresse_visiteur(request)
    if suivi_goldunion.acces_bloque(adresse):
        return _page_enregistrement(request, ligne, erreur="Trop de tentatives. Réessayez dans quelques minutes.")
    formulaire = await request.form()
    if not verifier_mot_de_passe(str(formulaire.get("mot_de_passe", ""))[:100], ligne.mot_de_passe_hash):
        suivi_goldunion.noter_echec(adresse)
        return _page_enregistrement(request, ligne, erreur="Mot de passe incorrect.")
    request.session["enreg_" + ligne.token] = "1"
    return RedirectResponse(f"/v/{token}", status_code=303, headers=ENTETES_PAGE_PRIVEE)


def _purge_enregistrements_quotidienne():
    """Chaque nuit : supprime les enregistrements arrives a echeance (fichiers OVH compris) et abandonne les envois jamais termines."""
    session = SessionLocal()
    try:
        enregistrements.purger(session)
    except Exception:
        session.rollback()
    finally:
        session.close()


planificateur.add_job(_purge_enregistrements_quotidienne, "cron", hour=3, minute=40, timezone="Europe/Brussels", id="purge_enregistrements", replace_existing=True)


@app.get("/photos-fiches", response_class=HTMLResponse)
def page_audit_photos(request: Request, db: Session = Depends(obtenir_session)):
    """Audit des photos actuelles des fiches d'un reseau : choix des fiches, puis tableau des fiches a corriger (voir photos_fiches.html)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    return templates.TemplateResponse(request, "photos_fiches.html", {"etiquettes": etiquettes, "clients_json": _clients_json_avec_etiquettes(db)})


@app.get("/photos-fiches/donnees/{client_id}")
def donnees_audit_photos_fiche(client_id: int, request: Request, ia: int = 0, db: Session = Depends(obtenir_session)):
    """Audit des photos d'UNE fiche en JSON : constats objectifs et, si ia=1, analyse de la qualite des images par l'IA."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Fiche introuvable."}, status_code=404)
    base = {"client_id": client.id, "nom": client.nom, "erreur": "", "ia": bool(ia), "ia_erreur": ""}
    if not client.account_id or not client.location_id:
        return JSONResponse({**base, "erreur": "Pas de fiche Google associée."})
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse({**base, "erreur": "Compte Google non valide (à reconnecter)."})
    try:
        photos, tronque = audit_photos.lire_photos(identifiants, client.account_id, client.location_id)
    except Exception as erreur:
        return JSONResponse({**base, "erreur": str(erreur)[:200]})

    regles = audit_photos.analyse_regles(photos, tronque)
    echantillon = audit_photos.choisir_echantillon(photos)
    analyses = {}
    if ia and echantillon:
        try:
            infos, _ = _infos_google_client(db, client)
            categorie = google_location.valeurs_protegees(infos).get("categorie_nom", "") if infos else ""
            analyses = audit_photos.analyser_images(client.nom, categorie, echantillon)
        except Exception as erreur:
            base["ia_erreur"] = str(erreur)[:200]
    score, a_corriger, observations = audit_photos.score_et_verdict(regles, analyses)
    cles = []
    for indice, photo in enumerate(echantillon):
        analyse = analyses.get(indice)
        cles.append({
            "categorie": photo["categorie"], "libelle": audit_photos.LIBELLES_CATEGORIE.get(photo["categorie"], photo["categorie"] or "Autre"),
            "miniature": photo["miniature"] or photo["url"], "url": photo["url"], "largeur": photo.get("largeur"), "hauteur": photo.get("hauteur"),
            "date": (photo.get("date_publication") or "")[:10] if (photo.get("date_publication") or "")[:4] > "2000" else "",
            "analyse": {**analyse, "libelles_problemes": [audit_photos.PROBLEMES.get(p, p) for p in analyse["problemes"]]} if analyse else None,
        })
    return JSONResponse({
        **base, "nb": regles["nb"], "tronque": regles["tronque"], "par_categorie": {audit_photos.LIBELLES_CATEGORIE.get(k, k): v for k, v in regles["par_categorie"].items()},
        "manquants": regles["manquants"], "nb_petites": regles["nb_petites"], "derniere_photo": regles["derniere_photo"], "alertes": regles["alertes"],
        "score": score, "a_corriger": a_corriger, "observations": observations, "cles": cles,
    })


@app.post("/photos-fiches/zip")
async def lancer_zip_photos(request: Request, db: Session = Depends(obtenir_session)):
    """Demarre la preparation (en arriere-plan) du ZIP des photos des fiches choisies : un dossier par agence."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    try:
        corps = await request.json()
        ids = [int(i) for i in corps.get("client_ids", [])]
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    portee, taille = str(corps.get("portee") or "cles"), str(corps.get("taille") or "1600")
    if portee not in telechargement_photos.PORTEES or taille not in telechargement_photos.TAILLES:
        return JSONResponse({"erreur": "Portee ou taille inconnue."}, status_code=400)
    if not ids or len(ids) > telechargement_photos.NB_FICHES_MAX:
        return JSONResponse({"erreur": f"Choisissez entre 1 et {telechargement_photos.NB_FICHES_MAX} fiches."}, status_code=400)
    clients = [c for c in (db.get(models.Client, i) for i in ids) if c]
    if not clients:
        return JSONResponse({"erreur": "Fiches introuvables."}, status_code=404)
    return JSONResponse({"id": telechargement_photos.lancer(db, clients, portee, taille)})


@app.get("/photos-fiches/zip/{identifiant}/etat")
def etat_zip_photos(identifiant: str, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    etat = telechargement_photos.etat(identifiant) if re.fullmatch(r"[0-9a-f]{32}", identifiant) else None
    if not etat:
        return JSONResponse({"erreur": "Preparation introuvable ou expiree : relancez-la."}, status_code=404)
    return JSONResponse(etat)


@app.get("/photos-fiches/zip/{identifiant}/fichier")
def fichier_zip_photos(identifiant: str, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    tache = telechargement_photos.TACHES.get(identifiant) if re.fullmatch(r"[0-9a-f]{32}", identifiant) else None
    if not tache or tache["etat"] != "termine" or not os.path.exists(tache["chemin"]):
        return JSONResponse({"erreur": "Fichier indisponible : relancez la preparation."}, status_code=404)
    return FileResponse(tache["chemin"], media_type="application/zip", filename="photos_agences.zip")


@app.post("/photos-fiches/export.xlsx")
async def export_audit_photos(request: Request):
    """Index Excel de l'audit affiche a l'ecran (les lignes sont renvoyees par la page : l'analyse IA n'est pas refaite)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    try:
        corps = await request.json()
        lignes = [l for l in corps.get("lignes", []) if isinstance(l, dict)][:500]
    except (ValueError, AttributeError):
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    if not lignes:
        return JSONResponse({"erreur": "Aucune ligne a exporter."}, status_code=400)
    return Response(
        content=audit_photos.en_excel(lignes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="audit_photos_fiches.xlsx"'},
    )


def _mois_reporting_depuis_requete(request: Request):
    """(liste de mois, None) ou (None, message d'erreur) a partir de mois_fin (AAAA-MM, defaut : dernier mois termine) et nb_mois."""
    aujourdhui = date.today()
    mois_precedent = (aujourdhui.replace(day=1) - timedelta(days=1)).replace(day=1)
    try:
        annee_fin, mois_fin = (int(x) for x in (request.query_params.get("mois_fin") or mois_precedent.strftime("%Y-%m")).split("-"))
        fin_demandee = date(annee_fin, mois_fin, 1)
        nb_mois = int(request.query_params.get("nb_mois") or 6)
    except (ValueError, TypeError):
        return None, "Mois ou nombre de mois invalide."
    if fin_demandee > aujourdhui.replace(day=1) or not 1 <= nb_mois <= reporting_mensuel.NB_MOIS_MAX:
        return None, f"Choisissez un mois deja commence et entre 1 et {reporting_mensuel.NB_MOIS_MAX} mois d'historique."
    return reporting_mensuel.derniers_mois(fin_demandee, nb_mois), None


# --- Suivi GoldUnion : page des responsables (lien secret, lecture seule) et sa gestion -----------------------------------------


def _url_page_goldunion(request: Request, parametre) -> str:
    if not parametre.token:
        return ""
    return liens_publics.lien(request, f"/goldunion/{parametre.token}")


def _url_suivi_goldunion(pays: str, message: str = "") -> str:
    """Page de gestion du suivi d'un pays (la France sans parametre, comme avant)."""
    morceaux = ([f"pays={pays}"] if pays != "FR" else []) + ([f"message={quote_plus(message)}"] if message else [])
    return "/suivi-goldunion" + ("?" + "&".join(morceaux) if morceaux else "")


def _retour_suivi_goldunion(pays: str, message: str) -> RedirectResponse:
    return RedirectResponse(_url_suivi_goldunion(pays, message), status_code=303)


def _cle_session_goldunion(parametre) -> str:
    """Mot de passe saisi : retenu par espace (la France garde la cle d'origine)."""
    pays = suivi_goldunion.pays_espace(parametre)
    return "goldunion" if pays == "FR" else f"goldunion_{pays}"


def _etat_suivi_goldunion(parametre) -> dict:
    return {
        "en_cours": suivi_goldunion.est_en_cours(parametre), "statut": parametre.statut or "", "message": parametre.message or "",
        "derniere_maj": heure_locale(parametre.derniere_maj) if parametre.derniere_maj else "",
        "positions_maj_le": heure_locale(parametre.positions_maj_le) if parametre.positions_maj_le else "",
    }


@app.get("/suivi-goldunion", response_class=HTMLResponse)
def page_suivi_goldunion(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    pays = suivi_goldunion.pays_valide(request.query_params.get("pays"))
    parametre = suivi_goldunion.lire_parametre(db, pays)
    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    entrees = suivi_goldunion.lignes(db, parametre)
    mots = suivi_goldunion.mots_cles(parametre)
    diag = suivi_goldunion.diagnostic_mesure(entrees, mots, suivi_goldunion.taille_grille(parametre), pays=pays)
    nb_france = diag["mesurables"]
    cout = diag["cout_centimes"]
    formater = lambda c: f"{c:g} ¢" if c < 100 else f"{c / 100:.1f} $".replace(".", ",")
    return templates.TemplateResponse(request, "suivi_goldunion.html", {
        "page_actuelle": "suivi_goldunion", "parametre": parametre, "etiquettes": etiquettes, "ids_etiquettes": suivi_goldunion.ids_etiquettes(parametre),
        "entrees": entrees, "synthese": suivi_goldunion.synthese(entrees), "mot_de_passe_actif": suivi_goldunion.mot_de_passe_actif(parametre), "lien": _url_page_goldunion(request, parametre), "etat": _etat_suivi_goldunion(parametre),
        "agences": [{"id": e["client"].id, "nom": e["client"].nom, "maj": e["maj_le"].strftime("%d/%m") if e["maj_le"] else "", "positions": (e["positions"].get("maj") or "")[8:10] + "/" + (e["positions"].get("maj") or "")[5:7] if e["positions"].get("maj") else ""} for e in entrees],
        "cout_une_agence": (lambda c: f"{c:g} ¢" if c < 100 else f"{c / 100:.1f} $".replace(".", ","))(suivi_goldunion.cout_mesure_centimes(1, len(mots), suivi_goldunion.taille_grille(parametre))),
        "mots_cles": ", ".join(mots), "cout_positions": formater(cout), "cout_reprise": formater(diag["cout_reprise_centimes"]), "diag": diag, "nb_france": nb_france,
        "mois_recente": suivi_goldunion.mois_recente(parametre), "taille_grille": suivi_goldunion.taille_grille(parametre), "ecart_km": suivi_goldunion.ecart_km(parametre), "tailles_grille": suivi_goldunion.TAILLES_GRILLE, "ecarts_km": suivi_goldunion.ECARTS_KM,
        "dataforseo_configure": rank_tracking.identifiants_configures(), "message": request.query_params.get("message", ""),
        "pays": pays, "nom_pays": suivi_goldunion.PAYS_SUIVIS[pays]["nom"], "espaces": [(code, info["nom"]) for code, info in suivi_goldunion.PAYS_SUIVIS.items()],
    })


@app.post("/suivi-goldunion/reglages")
async def reglages_suivi_goldunion(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    formulaire = await request.form()
    pays = suivi_goldunion.pays_valide(formulaire.get("pays"))
    parametre = suivi_goldunion.lire_parametre(db, pays)
    parametre.etiquette_ids = ",".join(str(int(v)) for v in formulaire.getlist("etiquette_ids") if v.strip().isdigit())
    parametre.groupe_attendu = formulaire.get("groupe_attendu", "").strip()[:120]
    mots = [m.strip() for m in formulaire.get("mots_cles", "").split(",") if m.strip()][:8]
    parametre.mots_cles = ",".join(mots) or suivi_goldunion.PAYS_SUIVIS[pays]["mots"]
    try:
        taille, ecart = int(formulaire.get("taille_grille", 3)), float(formulaire.get("ecart_km", 2))
    except ValueError:
        taille, ecart = 3, 2.0
    try:
        parametre.mois_agence_recente = max(1, min(suivi_goldunion.MOIS_RECENTE_MAX, int(formulaire.get("mois_agence_recente", 6))))
    except ValueError:
        parametre.mois_agence_recente = 6
    parametre.taille_grille = taille if taille in suivi_goldunion.TAILLES_GRILLE else 3
    parametre.ecart_km = ecart if ecart in suivi_goldunion.ECARTS_KM else 2.0
    db.commit()
    return _retour_suivi_goldunion(pays, "Réglages enregistrés.")


@app.post("/suivi-goldunion/lien")
async def lien_suivi_goldunion(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    formulaire = await request.form()
    pays = suivi_goldunion.pays_valide(formulaire.get("pays"))
    parametre = suivi_goldunion.lire_parametre(db, pays)
    if formulaire.get("action") == "desactiver":
        parametre.token = ""
        message = "Lien désactivé : la page n'est plus accessible."
    else:
        parametre.token = suivi_goldunion.nouveau_jeton()
        message = "Nouveau lien créé (l'ancien ne fonctionne plus)."
    db.commit()
    return _retour_suivi_goldunion(pays, message)


def _contexte_ponctuel(db: Session, parametre, entrees: list, formulaire: dict = None, resultat: dict = None, erreur: str = "") -> dict:
    """Donnees de la page de recherche ponctuelle : formulaire (valeurs par defaut = reglages) et, apres une mesure, son resultat."""
    formulaire = formulaire or {}
    return {
        "page_actuelle": "suivi_goldunion", "agences": [{"id": e["client"].id, "nom": e["client"].nom, "ville": e["donnees"].get("ville", "")} for e in entrees],
        "dataforseo_configure": rank_tracking.identifiants_configures(), "formulaire": {
            "client_id": str(formulaire.get("client_id") or ""), "mots": formulaire.get("mots") or ", ".join(suivi_goldunion.mots_cles(parametre)), "taille": int(formulaire.get("taille") or suivi_goldunion.taille_grille(parametre)),
            "ecart": str(formulaire.get("ecart") or f"{suivi_goldunion.ecart_km(parametre):g}"), "ville": formulaire.get("ville") or "", "sans_ville": str(formulaire.get("sans_ville") or "") in ("1", "on", "true")},
        "tailles": suivi_goldunion.TAILLES_PONCTUEL, "max_requetes": suivi_goldunion.MAX_REQUETES_PONCTUEL, "cout_point": suivi_goldunion.COUT_PAR_POINT_CENTIMES,
        "resultat": resultat, "erreur": erreur, "pays": suivi_goldunion.pays_espace(parametre),
        "url_retour": _url_suivi_goldunion(suivi_goldunion.pays_espace(parametre)),
    }


@app.get("/suivi-goldunion/ponctuel", response_class=HTMLResponse)
def page_recherche_ponctuelle(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    parametre = suivi_goldunion.lire_parametre(db, request.query_params.get("pays"))
    entrees = suivi_goldunion.lignes(db, parametre)
    formulaire = {"client_id": request.query_params.get("client_id", "")}
    return templates.TemplateResponse(request, "suivi_goldunion_ponctuel.html", _contexte_ponctuel(db, parametre, entrees, formulaire))


@app.post("/suivi-goldunion/ponctuel", response_class=HTMLResponse)
async def lancer_recherche_ponctuelle(request: Request, db: Session = Depends(obtenir_session)):
    """Mesure de positions ponctuelle sur UNE agence (mots-cles, grille et ecart au choix) : affichee tout de suite, jamais enregistree dans le suivi."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    formulaire = dict(await request.form())
    parametre = suivi_goldunion.lire_parametre(db, formulaire.get("pays"))
    entrees = suivi_goldunion.lignes(db, parametre)
    contexte = lambda **k: templates.TemplateResponse(request, "suivi_goldunion_ponctuel.html", _contexte_ponctuel(db, parametre, entrees, formulaire, **k))
    cible = next((e for e in entrees if str(e["client"].id) == str(formulaire.get("client_id", "")).strip()), None)
    if not cible:
        return contexte(erreur="Choisissez une agence parmi les agences suivies.")
    if not rank_tracking.identifiants_configures():
        return contexte(erreur="DataForSEO n'est pas configuré : les positions ne peuvent pas être mesurées.")
    demande = suivi_goldunion.lire_demande_ponctuelle(formulaire, cible["donnees"].get("ville", ""))
    if demande.get("erreur"):
        return contexte(erreur=demande["erreur"])
    mesure = await run_in_threadpool(suivi_goldunion.mesurer_ponctuel, cible["donnees"], cible["client"].nom, demande, pays=suivi_goldunion.pays_espace(parametre))
    if mesure.get("erreur"):
        return contexte(erreur=mesure["erreur"])
    resume = suivi_goldunion.resume_ponctuel(mesure)
    resume.update({"agence": cible["client"].nom, "ville": demande["ville"], "date": heure_locale(datetime.utcnow())})
    return contexte(resultat=resume)


@app.post("/suivi-goldunion/actualiser")
async def actualiser_suivi_goldunion(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    formulaire = await request.form()
    mode = formulaire.get("mode", "fiches")
    pays = suivi_goldunion.pays_valide(formulaire.get("pays"))
    client_id = None
    if formulaire.get("client_id", "").strip():
        parametre = suivi_goldunion.lire_parametre(db, pays)
        suivies = {c.id: c for c in suivi_goldunion.clients_suivis(db, parametre)}
        client_id = int(formulaire["client_id"]) if formulaire["client_id"].strip().isdigit() else None
        if client_id not in suivies:
            return _retour_suivi_goldunion(pays, "Agence introuvable parmi les agences suivies.")
    demarre = suivi_goldunion.lancer(SessionLocal, avec_positions=(mode == "tout"), seulement_positions=(mode in ("positions", "manquantes")), client_id=client_id, seulement_manquantes=(mode == "manquantes"), pays=pays)
    message = ("Mise à jour de l'agence lancée." if client_id else "Mise à jour lancée.") if demarre else "Une mise à jour est déjà en cours."
    return _retour_suivi_goldunion(pays, message)


@app.get("/suivi-goldunion/etat")
def etat_suivi_goldunion(request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    return JSONResponse(_etat_suivi_goldunion(suivi_goldunion.lire_parametre(db, request.query_params.get("pays"))))


# « strict-origin » : seul le nom du site est transmis (jamais l'adresse secrete de la page) ; les fonds de carte OpenStreetMap refusent les requetes sans referer.
ENTETES_PAGE_PRIVEE = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store", "Referrer-Policy": "strict-origin"}


def _acces_goldunion_autorise(request: Request, parametre) -> bool:
    """Sans mot de passe defini : le lien suffit. Avec : il faut l'avoir saisi (session), ou etre connecte a la plateforme."""
    if not suivi_goldunion.mot_de_passe_actif(parametre) or utilisateur_connecte(request):
        return True
    attendu = suivi_goldunion.empreinte_acces(parametre)
    return bool(attendu) and request.session.get(_cle_session_goldunion(parametre)) == attendu


def _adresse_visiteur(request: Request) -> str:
    return (request.headers.get("x-forwarded-for", "").split(",")[0].strip()) or (request.client.host if request.client else "?")


LANGUES_GOLDUNION = {"IT": "it", "ES": "es"}         # espaces dont la page des responsables peut s'afficher traduite (bouton en haut a droite)
BOUTONS_LANGUE_GOLDUNION = {"IT": "🇮🇹 Versione italiana", "ES": "🇪🇸 Versión española"}


def _langue_goldunion(request: Request, pays: str) -> str:
    """Langue de l'espace (it, es) si la page est demandee dans cette langue (?lang=it, puis memorise dans un cookie), sinon « fr »."""
    langue = LANGUES_GOLDUNION.get(pays)
    if not langue:
        return "fr"
    choix = request.query_params.get("lang") or request.cookies.get("gu_langue") or "fr"
    return langue if choix == langue else "fr"


def _reponse_goldunion_traduite(request: Request, reponse, langue: str):
    """Traduit la page rendue (voir traduction_goldunion) et memorise le choix de langue fait par le bouton."""
    if langue != "fr":
        texte = traduction_goldunion.traduire_page(reponse.body.decode("utf-8"), langue)
        reponse = HTMLResponse(texte, status_code=reponse.status_code, headers={k: v for k, v in reponse.headers.items() if k.lower() not in ("content-length", "content-type")})
    choix = request.query_params.get("lang")
    if choix == "fr" or choix in LANGUES_GOLDUNION.values():
        reponse.set_cookie("gu_langue", choix, max_age=365 * 24 * 3600, path="/goldunion", samesite="lax", httponly=True)
    return reponse


def _page_acces_goldunion(request: Request, jeton: str, erreur: str = "", code: int = 200, pays: str = "FR"):
    langue = _langue_goldunion(request, pays)
    reponse = templates.TemplateResponse(request, "suivi_goldunion_acces.html", {"jeton": jeton, "erreur": erreur, "langue": langue, "langue_espace": LANGUES_GOLDUNION.get(pays, ""), "bouton_langue": BOUTONS_LANGUE_GOLDUNION.get(pays, "")},
                                         status_code=code, headers=ENTETES_PAGE_PRIVEE)
    return _reponse_goldunion_traduite(request, reponse, langue)


@app.post("/goldunion/{jeton}/acces")
async def acces_goldunion(jeton: str, request: Request, db: Session = Depends(obtenir_session)):
    """Saisie du mot de passe de la page des responsables (partage, defini depuis la page de gestion)."""
    parametre = suivi_goldunion.parametre_par_jeton(db, jeton)
    if not suivi_goldunion.jeton_valide(parametre, jeton):
        return HTMLResponse("Page introuvable.", status_code=404, headers=ENTETES_PAGE_PRIVEE)
    if not suivi_goldunion.mot_de_passe_actif(parametre):
        return RedirectResponse(f"/goldunion/{jeton}", status_code=303)
    adresse = _adresse_visiteur(request)
    if suivi_goldunion.acces_bloque(adresse):
        return _page_acces_goldunion(request, jeton, "Trop de tentatives. Réessayez dans quelques minutes.", 429, suivi_goldunion.pays_espace(parametre))
    formulaire = await request.form()
    if not suivi_goldunion.mot_de_passe_correct(parametre, str(formulaire.get("mot_de_passe", ""))):
        suivi_goldunion.noter_echec(adresse)
        return _page_acces_goldunion(request, jeton, "Mot de passe incorrect.", 401, suivi_goldunion.pays_espace(parametre))
    request.session[_cle_session_goldunion(parametre)] = suivi_goldunion.empreinte_acces(parametre)
    return RedirectResponse(f"/goldunion/{jeton}", status_code=303, headers=ENTETES_PAGE_PRIVEE)


@app.post("/goldunion/{jeton}/quitter")
def quitter_goldunion(jeton: str, request: Request, db: Session = Depends(obtenir_session)):
    parametre = suivi_goldunion.parametre_par_jeton(db, jeton)
    request.session.pop(_cle_session_goldunion(parametre) if parametre else "goldunion", None)
    return RedirectResponse(f"/goldunion/{jeton}", status_code=303, headers=ENTETES_PAGE_PRIVEE)


@app.get("/suivi-goldunion/pubs", response_class=HTMLResponse)
def page_suivi_pubs(request: Request, db: Session = Depends(obtenir_session)):
    """Structure du compte Google Ads (lecture seule) : campagnes, chiffres des 30 derniers jours, zones ciblees, agence probable de chaque campagne."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    parametre = suivi_goldunion.lire_parametre(db)
    ads = suivi_ads.charger(parametre)
    agences = suivi_ads.agences_pour_rattachement(suivi_goldunion.lignes(db, parametre, tous_pays=True))
    try:
        retenues = json.loads(parametre.ads_actions_retenues) if parametre.ads_actions_retenues else []
    except ValueError:
        retenues = []
    campagnes = suivi_ads.couverture_campagnes(suivi_ads.appliquer_conversions_retenues(ads.get("campagnes", []), ads.get("conversions_campagnes"), retenues), agences)
    vue_agences = suivi_ads.vue_par_agence(campagnes, agences, ads.get("villes"))
    conv_retenues_total = round(sum(c["conv_retenues"] for c in campagnes), 1)
    return templates.TemplateResponse(request, "suivi_goldunion_pubs.html", {
        "page_actuelle": "suivi_goldunion", "ads": ads, "campagnes": campagnes, "vue_agences": vue_agences,
        "nb_agences_actives": sum(1 for l in vue_agences if l["statut"] == "active"), "nb_agences_aucune": sum(1 for l in vue_agences if l["statut"] == "aucune"), "compte": suivi_ads.formater_id(parametre.compte_ads_id or suivi_ads.COMPTE_ADS_DEFAUT),
        "maj": heure_locale(parametre.ads_maj_le) if parametre.ads_maj_le else "", "connexion_ads": google_oauth.ads_configure(db), "parametre_ads": google_oauth.obtenir_parametre_ads(db),
        "nb_agences": len(agences), "retenues": retenues, "conv_retenues_total": conv_retenues_total,
        "cout_par_conv_total": round(ads.get("total", {}).get("cout", 0) / conv_retenues_total, 2) if conv_retenues_total else None, "message": request.query_params.get("message", ""), "erreur": request.query_params.get("erreur", ""),
    })


@app.post("/suivi-goldunion/pubs/conversions")
async def choisir_conversions_pubs(request: Request, db: Session = Depends(obtenir_session)):
    """Actions de conversion retenues pour juger les agences (cochees dans la page) : le cout par conversion n'est calcule que sur celles-ci."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    formulaire = await request.form()
    parametre = suivi_goldunion.lire_parametre(db)
    connues = {a["nom"] for a in suivi_ads.charger(parametre).get("actions_conversion", [])}
    choisies = sorted({str(n) for n in formulaire.getlist("action") if str(n) in connues})
    parametre.ads_actions_retenues = json.dumps(choisies, ensure_ascii=False)
    db.commit()
    message = f"{len(choisies)} action(s) retenue(s) : le coût par conversion est calculé sur celles-ci." if choisies else "Aucune action retenue."
    return RedirectResponse("/suivi-goldunion/pubs?message=" + quote_plus(message), status_code=303)


@app.post("/suivi-goldunion/pubs/lire")
async def lire_pubs_suivi(request: Request, db: Session = Depends(obtenir_session)):
    """Lit (lecture seule) le compte Google Ads et garde le resultat ; aucune ecriture n'est faite sur le compte."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    formulaire = await request.form()
    parametre = suivi_goldunion.lire_parametre(db)
    compte = suivi_ads.normaliser_id(str(formulaire.get("compte", ""))) or suivi_ads.COMPTE_ADS_DEFAUT
    if not google_oauth.ads_configure(db):
        return RedirectResponse("/suivi-goldunion/pubs?erreur=" + quote_plus("Google Ads n'est pas connecté : renseignez le jeton développeur et le compte gestionnaire puis connectez Google Ads (page Comptes Google)."), status_code=303)
    try:
        resultat = await asyncio.to_thread(suivi_ads.lire_structure, google_oauth.obtenir_parametre_ads(db), compte)
    except Exception as erreur:
        texte = google_ads_keywords.message_erreur_lisible(erreur) if hasattr(erreur, "failure") else str(erreur)
        return RedirectResponse("/suivi-goldunion/pubs?erreur=" + quote_plus(f"Lecture impossible : {texte}"[:500]), status_code=303)
    parametre.compte_ads_id, parametre.ads_json, parametre.ads_maj_le = compte, json.dumps(resultat), datetime.utcnow()
    db.commit()
    t = resultat["total"]
    return RedirectResponse("/suivi-goldunion/pubs?message=" + quote_plus(f"{t['campagnes']} campagne(s) lue(s), dont {t['actives']} active(s)."), status_code=303)


# Chat en direct du site jonathanhauet.com : bulle sur le site, alerte ntfy, reponses depuis /chat (voir chat_site.py)
app.include_router(chat_site.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request)))
app.include_router(calendrier_publications.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request),
                                                         lambda request, client: _lien_page_client(request, client)))
# Propositions aux clients : page a lien secret /proposition/<slug>, remarques par partie, alerte ntfy, reponses depuis /propositions (voir propositions.py)
app.include_router(propositions.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request)))
# --- Outils PDF (voir pdf_outils.py et pdf_routes.py) ----------------------------------------------------------------------------------------------
app.include_router(pdf_routes.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request)))
app.include_router(compression_routes.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request)))
# Actus Salvéo : brouillons tires de la newsletter Brevo, programmes seulement par Jonathan (voir actus_salveo.py)
app.include_router(actus_salveo.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request), lambda client: couleur_marque_client(client),
    heberger=lambda octets, prefixe: _televerser_image_publication(octets, prefixe), creer_image=lambda *a: _image_ia_actu_salveo(*a)))
# Atelier fiches : ce qui manque aux fiches Google, textes proposes par l'IA, envoyes seulement au clic de Jonathan (voir atelier_fiches.py)
app.include_router(atelier_fiches.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request),
    lambda client: _contexte_ia_client(client), lambda db, etiquette_id: _resoudre_espace_et_clients(db, etiquette_id)))
app.include_router(mon_site.creer_routeur(templates))   # page de decision du site de Jonathan (/mon-site, privee)
# FAQ d'apres les vraies questions des internautes : reponses ecrites par l'IA d'apres ce que le client a confirme, a copier sur son site (voir faq_clients.py)
app.include_router(faq_clients.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request),
    lambda client: _contexte_ia_client(client), lambda db, etiquette_id: _resoudre_espace_et_clients(db, etiquette_id)))
# Studio Stories : stories Instagram preparees, validees sur la page de suivi puis publiees a l'heure (voir stories.py)
app.include_router(stories.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request),
    lambda client: _contexte_ia_client(client), lambda db, etiquette_id: _resoudre_espace_et_clients(db, etiquette_id), lambda client: couleur_marque_client(client),
    lambda client: couleurs_secondaires_client(client), lambda client: nom_affiche_carrousel(client),
    lambda *args: _image_ia_selon_choix(*args, securite_sans_bibliotheque="prudent")))
app.include_router(publications_serie.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request),
    lambda client: _contexte_ia_client(client), lambda db, etiquette_id: _resoudre_espace_et_clients(db, etiquette_id), lambda client: nom_affiche_carrousel(client),
    lambda *args: _image_ia_selon_choix(*args, securite_sans_bibliotheque="defaut"),
    lambda *args: _dessiner_affiche_client(*args), lambda client, texte: _rediger_affiche_client(client, texte),
    SimpleNamespace(lister_avis=lambda db, client: _lister_avis_rotation(db, client), dessiner_avis=lambda client, avis, fond: _dessiner_avis_client(client, avis, fond),
                    rediger_carrousel=lambda client, texte, quand: _rediger_carrousel_client(client, texte, quand),
                    dessiner_carrousel=lambda client, slides, fond: _dessiner_carrousel_client(client, slides, fond))))
# Accueil : demande ecrite de publications et resume de ce qui attend (voir tableau_bord.py)
app.include_router(tableau_bord.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request),
    lambda client: _contexte_ia_client(client), lambda client: nom_affiche_carrousel(client)))
# Mois de posts Google par espace : charte et banque d'images de l'espace, brouillons relus sur une page, programmes d'un coup sur toutes les fiches (voir mois_google.py)
app.include_router(mois_google.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request),
    lambda client: variables_fiche(client), lambda db, client: _references_fiche_google(db, client), lambda erreur: explication_echec_publication(erreur)))
app.include_router(pipette_routes.creer_routeur(templates, lambda request: rediriger_si_non_connecte(request)))


def _legendes_pour_client(db: Session, client, vignettes: list, deja: list) -> list:
    ville, pays = _ville_et_pays_fiche(db, client)
    return claude_generation.legender_photos(client.nom, _contexte_ia_client(client), ville, pays, [m.texte for m in client.mots_cles], vignettes, deja)


# --- Photos Instagram vers la fiche Google : comparaison avec la fiche, choix, descriptions (voir photos_instagram.py) ---------------------------
from . import photos_instagram  # noqa: E402
app.include_router(photos_instagram.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request),
    lambda octets: _jpeg_normalise(octets), _legendes_pour_client))
app.include_router(carte_prospect.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request), lambda: SessionLocal()))
app.include_router(audit_fiche_routes.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request), lambda: SessionLocal()))

# --- PagesJaunes GoldUnion : declaration des fiches revendiquees par les agences, logo et photos (voir pagesjaunes_goldunion.py) ---------------
from . import pagesjaunes_goldunion  # noqa: E402
app.include_router(pagesjaunes_goldunion.creer_routeur(templates, lambda request: utilisateur_connecte(request), lambda request: rediriger_si_non_connecte(request)))

# --- API de lecture des statistiques Google des agences GoldUnion, protegee par cle (voir api_stats_goldunion.py) -------------------------------
from . import api_stats_goldunion  # noqa: E402
app.include_router(api_stats_goldunion.routeur)


# --- Baisse de visibilite Google (France, Espagne, Italie) : statistiques, fiches, rangs, reponses des IA, annuaires -------------------------------


def _euros_centimes(centimes: float) -> str:
    return f"{centimes / 100:.2f}".replace(".", ",")


@app.get("/suivi-goldunion/baisse", response_class=HTMLResponse)
def page_baisse_google(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    parametre = suivi_goldunion.lire_parametre(db)
    entrees = baisse_google.lignes_baisse(db, parametre)
    synthese = baisse_google.synthese_stats(entrees)
    cout = baisse_google.COUT_PAR_REQUETE_CENTIMES
    return templates.TemplateResponse(request, "suivi_baisse_google.html", {
        "page_actuelle": "suivi_goldunion", "entrees": entrees, "bg": baisse_google, "synthese": synthese,
        "touchees": {s["code"]: baisse_google.agences_touchees(entrees, s["code"]) for s in synthese},
        "courbes": {s["code"]: {"nom": s["nom"], "points": [[x["debut"], x["vues"]] for x in s["serie"]], "debut": s["debut"]["date"] if s["debut"] else ""} for s in synthese if s["serie"]},
        "fiches": baisse_google.synthese_fiches(entrees), "rangs": baisse_google.synthese_rang(entrees), "ia": baisse_google.synthese_ia(entrees), "annuaires": baisse_google.synthese_annuaires(entrees),
        "etat": baisse_google.etat(), "nb_echantillon": sum(1 for e in entrees if e["echantillon"]), "nb_agences": len(entrees), "mode_ia_possible": rank_tracking.identifiants_configures(),
        "cout_rang": _euros_centimes(sum(len(baisse_google.requetes_pays(e["pays"])) for e in entrees) * cout["rang"]),
        "cout_annuaires": _euros_centimes(sum(sum(1 for a in baisse_google.annuaires_pays(e["pays"]) if a["id"] not in baisse_google.ANNUAIRES_MARQUE) for e in entrees) * cout["annuaires"]),
        "heure_locale": heure_locale, "message": request.query_params.get("message", ""),
    })


@app.post("/suivi-goldunion/baisse/lancer")
async def lancer_baisse_google(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    formulaire = await request.form()
    tache = str(formulaire.get("tache", ""))
    moteurs = [m for m in formulaire.getlist("moteur") if m in baisse_google.MOTEURS_IA] or ["chatgpt", "gemini"]
    cible = int(formulaire["client_id"]) if str(formulaire.get("client_id", "")).isdigit() else None
    demarre = baisse_google.lancer(SessionLocal, tache, {"moteurs": moteurs, "client_id": cible})
    message = f"{baisse_google.LIBELLES_TACHES.get(tache, tache)} : relevé lancé." if demarre else "Un relevé est déjà en cours (ou tâche inconnue)."
    return RedirectResponse("/suivi-goldunion/baisse?message=" + quote_plus(message), status_code=303)


@app.get("/suivi-goldunion/baisse/etat")
def etat_baisse_google(request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    return JSONResponse(baisse_google.etat())


@app.post("/suivi-goldunion/baisse/echantillon")
async def echantillon_baisse_google(request: Request, db: Session = Depends(obtenir_session)):
    """Agences interrogees dans les IA : celles cochees, ou un echantillon automatique (5 par pays)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    formulaire = await request.form()
    entrees = baisse_google.lignes_baisse(db, suivi_goldunion.lire_parametre(db))
    connues = {e["client"].id for e in entrees}
    if formulaire.get("action") == "auto":
        par_pays = str(formulaire.get("par_pays") or "5")
        ids = baisse_google.choisir_echantillon(entrees, max(1, min(30, int(par_pays) if par_pays.isdigit() else 5)))
    else:
        ids = [int(i) for i in formulaire.getlist("agence") if str(i).isdigit() and int(i) in connues]
    baisse_google.fixer_echantillon(SessionLocal, ids)
    return RedirectResponse("/suivi-goldunion/baisse?message=" + quote_plus(f"Échantillon IA : {len(ids)} agence(s).") + "#ia", status_code=303)


@app.post("/suivi-goldunion/baisse/annuaire")
async def annuaire_manuel_baisse_google(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    formulaire = await request.form()
    client_id = int(formulaire["client_id"]) if str(formulaire.get("client_id", "")).isdigit() else 0
    suivies = {c.id for c in suivi_goldunion.clients_suivis(db, suivi_goldunion.lire_parametre(db), tous_pays=True)}
    ok = client_id in suivies and baisse_google.enregistrer_manuel_annuaire(SessionLocal, client_id, str(formulaire.get("annuaire", "")), str(formulaire.get("statut", "")), str(formulaire.get("url", "")), str(formulaire.get("note", "")))
    return RedirectResponse("/suivi-goldunion/baisse?message=" + quote_plus("Annuaire enregistré." if ok else "Saisie refusée.") + "#annuaires", status_code=303)


@app.post("/suivi-goldunion/baisse/ia-manuel")
async def ia_manuelle_baisse_google(request: Request, db: Session = Depends(obtenir_session)):
    """Observation faite a la main (typiquement le Mode IA de Google, sans interface officielle) : l'agence est-elle citee ?"""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    formulaire = await request.form()
    client_id = int(formulaire["client_id"]) if str(formulaire.get("client_id", "")).isdigit() else 0
    suivies = {c.id for c in suivi_goldunion.clients_suivis(db, suivi_goldunion.lire_parametre(db), tous_pays=True)}
    requete = str(formulaire.get("requete", "")).strip()[:120]
    ok = client_id in suivies and requete and baisse_google.enregistrer_manuel_ia(SessionLocal, client_id, requete, str(formulaire.get("cite")) == "1", str(formulaire.get("moteur") or "mode_ia"))
    return RedirectResponse("/suivi-goldunion/baisse?message=" + quote_plus("Observation enregistrée." if ok else "Saisie refusée.") + "#ia", status_code=303)


@app.get("/suivi-goldunion/baisse/export.xlsx")
def export_baisse_google(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    octets = baisse_google.generer_excel(baisse_google.lignes_baisse(db, suivi_goldunion.lire_parametre(db)))
    return Response(octets, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="baisse-google-{date.today().isoformat()}.xlsx"'})


@app.post("/suivi-goldunion/mot-de-passe")
async def mot_de_passe_suivi_goldunion(request: Request, db: Session = Depends(obtenir_session)):
    """Definit, change ou retire le mot de passe de la page des responsables. Le mot de passe n'est jamais conserve en clair."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    formulaire = await request.form()
    pays = suivi_goldunion.pays_valide(formulaire.get("pays"))
    parametre = suivi_goldunion.lire_parametre(db, pays)
    if formulaire.get("action") == "retirer":
        parametre.mot_de_passe_hash = ""
        message = "Mot de passe retiré : le lien seul donne accès à la page."
    else:
        erreur = suivi_goldunion.definir_mot_de_passe(parametre, str(formulaire.get("mot_de_passe", "")), str(formulaire.get("confirmation", "")))
        if erreur:
            return _retour_suivi_goldunion(pays, erreur)
        message = "Mot de passe enregistré. Les personnes déjà connectées devront le saisir de nouveau."
    db.commit()
    return _retour_suivi_goldunion(pays, message)


@app.get("/goldunion/{jeton}", response_class=HTMLResponse)
def page_publique_goldunion(jeton: str, request: Request, db: Session = Depends(obtenir_session)):
    """Page des responsables GoldUnion : etat des agences, en lecture seule, accessible par son lien secret (revocable) et, si defini, un mot de passe."""
    parametre = suivi_goldunion.parametre_par_jeton(db, jeton)
    if not suivi_goldunion.jeton_valide(parametre, jeton):
        return HTMLResponse("Page introuvable.", status_code=404, headers=ENTETES_PAGE_PRIVEE)
    if not _acces_goldunion_autorise(request, parametre):
        return _page_acces_goldunion(request, jeton, pays=suivi_goldunion.pays_espace(parametre))
    langue = _langue_goldunion(request, suivi_goldunion.pays_espace(parametre))
    entrees = suivi_goldunion.lignes(db, parametre)
    mots = suivi_goldunion.mots_cles(parametre)
    nb_par_statut = {code: sum(1 for e in entrees if code in e["statuts"]) for code, _ in suivi_goldunion.STATUTS_FICHE}
    options_reponses = [(code, libelle, sum(1 for e in entrees if code in e["avis_reponses"])) for code, libelle in suivi_goldunion.ETATS_REPONSES]
    options_reponses = [o for o in options_reponses if o[2]]
    nb_par_anciennete = {code: sum(1 for e in entrees if e["anciennete"] == code) for code, _ in suivi_goldunion.CATEGORIES_ANCIENNETE}
    n_mois = suivi_goldunion.mois_recente(parametre)
    options_anciennete = [(code, libelle.replace("{n}", str(n_mois)), nb_par_anciennete[code]) for code, libelle in suivi_goldunion.CATEGORIES_ANCIENNETE if nb_par_anciennete[code]]
    libelles_statut = dict(suivi_goldunion.STATUTS_FICHE)
    options_groupes = {g: [(code, libelles_statut[code], nb_par_statut[code]) for code in codes if nb_par_statut[code]] for g, codes in suivi_goldunion.GROUPES_STATUT.items()}
    reponse = templates.TemplateResponse(request, "suivi_goldunion_public.html", {
        "langue": langue, "langue_espace": LANGUES_GOLDUNION.get(suivi_goldunion.pays_espace(parametre), ""), "bouton_langue": BOUTONS_LANGUE_GOLDUNION.get(suivi_goldunion.pays_espace(parametre), ""),
        "entrees": entrees, "synthese": suivi_goldunion.synthese(entrees), "mots": mots, "avec_mot_de_passe": suivi_goldunion.mot_de_passe_actif(parametre) and not utilisateur_connecte(request), "options_fiche": options_groupes["fiche"], "options_ouverture": options_groupes["ouverture"], "options_anciennete": options_anciennete, "mois_recente": n_mois, "options_reponses": options_reponses,
        "avis_page": suivi_goldunion.avis_pour_page(entrees), "nb_sans_detail_avis": sum(1 for e in entrees if e["donnees"].get("adresse") and (e["donnees"].get("avis") or {}).get("liste") is None), "paliers": suivi_goldunion.repartition_paliers(entrees), "plan_action": suivi_goldunion.plan_action(entrees), "jeton": jeton, "parametre": parametre,
        "libelle_date_ouverture": suivi_goldunion.libelle_date_ouverture,
        "evo_baisse": baisse_google.donnees_evolution(baisse_google.lignes_baisse(db, parametre)),
        "pays": suivi_goldunion.pays_espace(parametre), "nom_pays": suivi_goldunion.PAYS_SUIVIS[suivi_goldunion.pays_espace(parametre)]["nom"],
        "derniere_maj": heure_locale(parametre.derniere_maj) if parametre.derniere_maj else "", "positions_maj": heure_locale(parametre.positions_maj_le) if parametre.positions_maj_le else "",
    }, headers=ENTETES_PAGE_PRIVEE)
    return _reponse_goldunion_traduite(request, reponse, langue)


@app.get("/goldunion/{jeton}/agence/{client_id}/concurrents")
def concurrents_publique_goldunion(jeton: str, client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Fiches classees devant une agence a chaque point de mesure (charge au clic sur une brique de la grille, pour ne pas alourdir la page)."""
    parametre = suivi_goldunion.parametre_par_jeton(db, jeton)
    if not suivi_goldunion.jeton_valide(parametre, jeton) or client_id not in {c.id for c in suivi_goldunion.clients_suivis(db, parametre)}:
        return JSONResponse({"erreur": "Introuvable."}, status_code=404, headers=ENTETES_PAGE_PRIVEE)
    if not _acces_goldunion_autorise(request, parametre):
        return JSONResponse({"erreur": "Mot de passe requis."}, status_code=401, headers=ENTETES_PAGE_PRIVEE)
    suivi = db.query(models.SuiviAgence).filter_by(client_id=client_id).first()
    positions = json.loads(suivi.positions_json) if suivi and suivi.positions_json else {}
    return JSONResponse(suivi_goldunion.detail_concurrents(positions), headers=ENTETES_PAGE_PRIVEE)


@app.get("/goldunion/{jeton}/agence/{client_id}/zone")
def zone_publique_goldunion(jeton: str, client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """« Qui domine la zone » : presence dans le top 3 de l'agence et de ses concurrents (charge a l'ouverture du detail d'une agence)."""
    parametre = suivi_goldunion.parametre_par_jeton(db, jeton)
    if not suivi_goldunion.jeton_valide(parametre, jeton) or client_id not in {c.id for c in suivi_goldunion.clients_suivis(db, parametre)}:
        return JSONResponse({"erreur": "Introuvable."}, status_code=404, headers=ENTETES_PAGE_PRIVEE)
    if not _acces_goldunion_autorise(request, parametre):
        return JSONResponse({"erreur": "Mot de passe requis."}, status_code=401, headers=ENTETES_PAGE_PRIVEE)
    suivi = db.query(models.SuiviAgence).filter_by(client_id=client_id).first()
    return JSONResponse(suivi_goldunion.classement_zone(json.loads(suivi.positions_json) if suivi and suivi.positions_json else {}), headers=ENTETES_PAGE_PRIVEE)


@app.get("/goldunion/{jeton}/export.xlsx")
def export_publique_goldunion(jeton: str, request: Request, db: Session = Depends(obtenir_session)):
    parametre = suivi_goldunion.parametre_par_jeton(db, jeton)
    if not suivi_goldunion.jeton_valide(parametre, jeton):
        return HTMLResponse("Page introuvable.", status_code=404, headers=ENTETES_PAGE_PRIVEE)
    if not _acces_goldunion_autorise(request, parametre):
        return RedirectResponse(f"/goldunion/{jeton}", status_code=303, headers=ENTETES_PAGE_PRIVEE)
    octets = suivi_goldunion.generer_excel(suivi_goldunion.lignes(db, parametre), suivi_goldunion.mots_cles(parametre))
    return Response(content=octets, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={**ENTETES_PAGE_PRIVEE, "Content-Disposition": f'attachment; filename="agences_goldunion{"" if suivi_goldunion.pays_espace(parametre) == "FR" else "_" + suivi_goldunion.pays_espace(parametre).lower()}_{date.today().isoformat()}.xlsx"'})


@app.get("/reporting", response_class=HTMLResponse)
def page_reporting(request: Request, db: Session = Depends(obtenir_session)):
    """Page en ligne du reporting mensuel : choix des fiches, puis tableau filtrable et triable (voir reporting.html)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    return templates.TemplateResponse(request, "reporting.html", {
        "etiquettes": etiquettes, "clients_json": _clients_json_avec_etiquettes(db),
        "mois_defaut": (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m"), "mois_max": date.today().strftime("%Y-%m"),
        "colonnes": reporting_mensuel.COLONNES,
        "sheet": google_oauth.obtenir_parametre_sheets(db), "sheet_etiquette_ids": reporting_sheet.ids_etiquettes(google_oauth.obtenir_parametre_sheets(db)),
        "mois_debut_defaut": "%d-%02d" % reporting_sheet.mois_a_afficher("", date.today())[0],
    })


def _etat_sheet(parametre) -> dict:
    """Etat du reporting Google Sheet pour la page (sans jamais exposer le jeton)."""
    if not parametre:
        return {"connecte": False}
    return {
        "connecte": bool(parametre.refresh_token), "libelle": parametre.libelle, "statut": parametre.statut or "", "message": parametre.message or "",
        "url": parametre.spreadsheet_url or "", "actif": bool(parametre.actif), "dernier_mois": parametre.dernier_mois or "",
        "derniere_maj": parametre.derniere_maj.strftime("%d/%m/%Y %H:%M") if parametre.derniere_maj else "",
    }


@app.get("/google-sheets/connecter")
def google_sheets_connecter(request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    redirect_uri = str(request.url_for("google_sheets_callback"))
    flow = google_oauth.construire_flow_sheets(redirect_uri)
    url_autorisation, state = flow.authorization_url(access_type="offline", prompt="consent")
    request.session["oauth_sheets_state"] = state
    request.session["oauth_sheets_code_verifier"] = flow.code_verifier
    return RedirectResponse(url_autorisation)


@app.get("/google-sheets/callback", name="google_sheets_callback")
def google_sheets_callback(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    state_attendu = request.session.get("oauth_sheets_state")
    if state_attendu and request.query_params.get("state") != state_attendu:
        return HTMLResponse("Etat OAuth invalide, merci de reessayer depuis /google-sheets/connecter.", status_code=400)
    if request.query_params.get("error"):
        return HTMLResponse(f"Connexion refusee : {request.query_params.get('error')}. Retour a /reporting.", status_code=400)

    redirect_uri = str(request.url_for("google_sheets_callback"))
    flow = google_oauth.construire_flow_sheets(redirect_uri, code_verifier=request.session.get("oauth_sheets_code_verifier"))
    flow.fetch_token(authorization_response=str(request.url))
    if not flow.credentials.refresh_token:
        return HTMLResponse("Google n'a pas renvoye de jeton durable : recommencez depuis /google-sheets/connecter.", status_code=400)

    google_oauth.enregistrer_refresh_token_sheets(db, flow.credentials.refresh_token)
    return RedirectResponse("/reporting#bloc-sheet", status_code=303)


@app.post("/google-sheets/deconnecter")
def google_sheets_deconnecter(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    parametre = google_oauth.obtenir_parametre_sheets(db)
    if parametre:
        parametre.refresh_token, parametre.libelle, parametre.actif = "", "", False
        db.commit()
    return RedirectResponse("/reporting#bloc-sheet", status_code=303)


@app.post("/reporting/sheet/config")
async def enregistrer_config_sheet(request: Request, db: Session = Depends(obtenir_session)):
    """Enregistre les reglages du Sheet automatique : etiquette des agences, nom du fichier, Sheet existant (adresse), mois de debut, activation."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    parametre = google_oauth.obtenir_parametre_sheets(db)
    if not parametre or not parametre.refresh_token:
        return JSONResponse({"erreur": "Connectez d'abord Google Sheets."}, status_code=400)
    try:
        corps = await request.json()
        etiquette_ids = sorted({int(i) for i in (corps.get("etiquette_ids") or [])})
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    if not etiquette_ids:
        return JSONResponse({"erreur": "Cochez au moins une etiquette d'agences."}, status_code=400)
    if any(not db.get(models.Etiquette, i) for i in etiquette_ids):
        return JSONResponse({"erreur": "Etiquette introuvable."}, status_code=404)
    mois_debut = str(corps.get("mois_debut") or "").strip()
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", mois_debut):
        return JSONResponse({"erreur": "Mois de debut invalide."}, status_code=400)
    adresse = str(corps.get("sheet_url") or "").strip()
    identifiant_sheet = google_sheets.extraire_id(adresse) if adresse else ""
    if adresse and not identifiant_sheet:
        return JSONResponse({"erreur": "Adresse de Sheet non reconnue (collez l'adresse complete du Google Sheet)."}, status_code=400)
    parametre.etiquette_ids, parametre.etiquette_id, parametre.mois_debut = ",".join(str(i) for i in etiquette_ids), etiquette_ids[0], mois_debut
    parametre.nom_fichier = str(corps.get("nom_fichier") or "").strip()[:150] or "Reporting mensuel - Fiches établissement"
    parametre.actif = bool(corps.get("actif"))
    if identifiant_sheet and identifiant_sheet != parametre.spreadsheet_id:
        parametre.spreadsheet_id, parametre.spreadsheet_url = identifiant_sheet, f"https://docs.google.com/spreadsheets/d/{identifiant_sheet}"
        parametre.dernier_mois = ""
    if corps.get("nouveau"):
        parametre.spreadsheet_id, parametre.spreadsheet_url, parametre.dernier_mois = "", "", ""
    db.commit()
    return JSONResponse({"ok": True, **_etat_sheet(parametre)})


@app.post("/reporting/sheet/maj")
def lancer_maj_sheet(request: Request, db: Session = Depends(obtenir_session)):
    """Lance la mise a jour du Sheet en arriere-plan (plusieurs minutes pour 150 agences) ; l'avancement se suit avec /reporting/sheet/etat."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    parametre = google_oauth.obtenir_parametre_sheets(db)
    if not parametre or not parametre.refresh_token or not reporting_sheet.ids_etiquettes(parametre) or not parametre.mois_debut:
        return JSONResponse({"erreur": "Connectez Google Sheets et enregistrez d'abord les reglages."}, status_code=400)
    if not reporting_sheet.demarrer(db, parametre):
        return JSONResponse({"erreur": "Une mise a jour est deja en cours."}, status_code=409)
    threading.Thread(target=reporting_sheet.executer, args=(parametre.id, False), daemon=True).start()
    return JSONResponse({"ok": True, **_etat_sheet(parametre)})


@app.get("/reporting/sheet/etat")
def etat_maj_sheet(request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    db.expire_all()
    return JSONResponse(_etat_sheet(google_oauth.obtenir_parametre_sheets(db)))


@app.get("/reporting/donnees/{client_id}")
def donnees_reporting_fiche(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Indicateurs mensuels d'UNE fiche en JSON (la page les charge fiche par fiche, avec une barre de progression)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Fiche introuvable."}, status_code=404)
    mois, erreur = _mois_reporting_depuis_requete(request)
    if erreur:
        return JSONResponse({"erreur": erreur}, status_code=400)
    lecture = reporting_mensuel.lire_fiche(db, client, mois)
    return JSONResponse({
        "client_id": client.id, "nom": client.nom, "erreur": lecture["erreur"],
        "mois": {f"{a}-{m:02d}": reporting_mensuel.indicateurs(lecture["mois"].get((a, m), {})) for a, m in mois} if lecture["mois"] else {},
    })


def _entrees_jsonld_depuis_requete(request: Request, db: Session):
    """(entrees, resultats, None) ou (None, None, reponse d'erreur) pour les deux exports JSON-LD."""
    ids = [int(v) for v in request.query_params.getlist("client_ids") if v.strip().isdigit()]
    if not ids:
        return None, None, HTMLResponse("Selectionnez au moins une fiche.", status_code=400)
    if len(ids) > jsonld_agences.NB_FICHES_MAX:
        return None, None, HTMLResponse(f"{jsonld_agences.NB_FICHES_MAX} fiches maximum par fichier.", status_code=400)
    type_schema = (request.query_params.get("type_schema") or "").strip()
    if type_schema and not jsonld_agences.REGEX_TYPE_SCHEMA.match(type_schema):
        return None, None, HTMLResponse("Type schema.org invalide (lettres uniquement, ex. JewelryStore).", status_code=400)
    reseau_url = (request.query_params.get("reseau_url") or "").strip()
    if reseau_url and not reseau_url.lower().startswith(("http://", "https://")):
        return None, None, HTMLResponse("L'adresse du site du reseau doit commencer par http:// ou https://.", status_code=400)
    clients = [c for c in (db.get(models.Client, i) for i in ids) if c]
    if not clients:
        return None, None, HTMLResponse("Fiches introuvables.", status_code=404)
    resultats = jsonld_agences.collecter(db, clients)
    entrees = jsonld_agences.construire_entrees(
        resultats, type_schema, (request.query_params.get("reseau_nom") or "")[:120], reseau_url[:300],
    )
    if not entrees:
        details = " ; ".join(f"{r['client'].nom} : {r['erreur']}" for r in resultats)[:600]
        return None, None, HTMLResponse(f"Aucune fiche Google lue. {details}", status_code=502)
    return entrees, resultats, None


@app.get("/reporting/jsonld.xlsx")
def telecharger_jsonld_agences_excel(request: Request, db: Session = Depends(obtenir_session)):
    """Excel des blocs JSON-LD LocalBusiness de toutes les agences choisies (une ligne par agence), a remettre au developpeur du site."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    entrees, resultats, erreur = _entrees_jsonld_depuis_requete(request, db)
    if erreur:
        return erreur
    return Response(
        content=jsonld_agences.en_excel(entrees, resultats),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="donnees_structurees_agences.xlsx"'},
    )


@app.get("/reporting/jsonld.json")
def telecharger_jsonld_agences_json(request: Request, db: Session = Depends(obtenir_session)):
    """Les memes donnees en JSON (agence, url_page, json_ld, informations_manquantes) pour un traitement automatique."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    entrees, _, erreur = _entrees_jsonld_depuis_requete(request, db)
    if erreur:
        return erreur
    return Response(
        content=jsonld_agences.en_json(entrees), media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="donnees_structurees_agences.json"'},
    )


@app.get("/bilan/mensuel.xlsx")
def telecharger_reporting_mensuel(request: Request, db: Session = Depends(obtenir_session)):
    """
    Reporting mensuel (Excel a un seul onglet) : pour les fiches choisies, les indicateurs Google mois par mois, une ligne par
    agence et par mois. mois_fin (AAAA-MM, defaut : dernier mois termine) et nb_mois (1 a 13, defaut 6).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client_ids = [int(v) for v in request.query_params.getlist("client_ids") if v.strip().isdigit()]
    if not client_ids:
        return HTMLResponse("Selectionnez au moins une fiche.", status_code=400)
    mois, erreur = _mois_reporting_depuis_requete(request)
    if erreur:
        return HTMLResponse(erreur, status_code=400)

    clients = [c for c in (db.get(models.Client, i) for i in client_ids) if c]
    if not clients:
        return HTMLResponse("Fiches introuvables.", status_code=404)
    par_pays = request.query_params.get("mise_en_page") == "pays"
    resultats = reporting_mensuel.collecter(db, clients, mois, avec_pays=par_pays)
    if not any(r["mois"] for r in resultats):
        details = " ; ".join(f"{r['client'].nom} : {r['erreur']}" for r in resultats)[:600]
        return HTMLResponse(f"Aucune donnee lue sur ces fiches. {details}", status_code=502)

    octets = reporting_mensuel.generer_excel(resultats, mois, par_pays=par_pays)
    nom_fichier = f"reporting_mensuel_{'par_pays_' if par_pays else ''}{mois[0][0]}-{mois[0][1]:02d}_a_{mois[-1][0]}-{mois[-1][1]:02d}.xlsx"
    return Response(
        content=octets,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nom_fichier}"'},
    )


# --- Gestion des acces (administrateurs de fiche) ----------------------------


@app.get("/acces", response_class=HTMLResponse)
def acces_formulaire(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    return templates.TemplateResponse(
        request, "acces.html",
        {
            "etiquettes": etiquettes, "clients_json": _clients_json_avec_etiquettes(db),
            "comptes": google_oauth.lister_comptes(db), "resultats": None, "erreur": None, "message_compte": None,
        },
    )


@app.get("/acces/export")
def telecharger_acces_excel(request: Request, db: Session = Depends(obtenir_session)):
    """
    Export en lecture seule (une ligne par administrateur trouve sur chaque
    fiche selectionnee) - sert a la fois d'audit des acces actuels et de base
    pour preparer le fichier de remplacement (voir /acces/remplacer).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client_ids = [int(v) for v in request.query_params.getlist("client_ids") if v.strip()]
    if not client_ids:
        return HTMLResponse("Selectionnez au moins une fiche.", status_code=400)

    clients = db.query(models.Client).filter(models.Client.id.in_(client_ids)).order_by(models.Client.nom).all()
    octets = export_acces_excel.generer_export(db, clients)
    return Response(
        content=octets,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="acces_fiches_{date.today().isoformat()}.xlsx"'},
    )


@app.post("/acces/inviter-masse", response_class=HTMLResponse)
def inviter_acces_masse(
    request: Request, client_ids: list[int] = Form(default=[]), emails: str = Form(""),
    emails_a_retirer: str = Form(""), role: str = Form("MANAGER"), db: Session = Depends(obtenir_session),
):
    """
    Invite (et, si renseigne, retire au prealable) une liste d'emails comme
    administrateurs sur toutes les fiches cochees (voir
    acces_masse.executer_remplacement_masse) - sans passer par l'export/import
    Excel. emails_a_retirer permet un remplacement en masse (ex. deux anciens
    contacts remplaces par une seule adresse partagee).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    contexte_base = {
        "etiquettes": etiquettes, "clients_json": _clients_json_avec_etiquettes(db),
        "comptes": google_oauth.lister_comptes(db), "resultats": None, "message_compte": None,
    }

    emails_valides = acces_masse.parser_emails(emails)
    emails_a_retirer_valides = acces_masse.parser_emails(emails_a_retirer)
    if not client_ids:
        return templates.TemplateResponse(request, "acces.html", {**contexte_base, "erreur": "Sélectionnez au moins une fiche."}, status_code=400)
    if not emails_valides and not emails_a_retirer_valides:
        return templates.TemplateResponse(request, "acces.html", {**contexte_base, "erreur": "Renseignez au moins un email à inviter ou à retirer."}, status_code=400)

    resultats = acces_masse.executer_remplacement_masse(db, client_ids, emails_a_retirer_valides, emails_valides, role)
    return templates.TemplateResponse(request, "acces.html", {**contexte_base, "erreur": None, "resultats": resultats})


@app.post("/acces/remplacer", response_class=HTMLResponse)
async def remplacer_acces(request: Request, fichier: UploadFile = File(...), db: Session = Depends(obtenir_session)):
    """
    Importe un fichier (colonnes : ID client, Ancien email a retirer, Nouvel
    email a inviter, Role) et execute chaque remplacement - voir
    acces_masse.py. Chaque invitation reste en attente jusqu'a acceptation
    par l'adresse invitee elle-meme (aucun moyen de forcer l'acces par API).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    contexte_base = {
        "etiquettes": etiquettes, "clients_json": _clients_json_avec_etiquettes(db),
        "comptes": google_oauth.lister_comptes(db), "resultats": None, "message_compte": None,
    }

    try:
        octets = fichier.file.read()
        lignes = acces_masse.lire_fichier_remplacement(octets)
    except Exception as erreur:
        return templates.TemplateResponse(request, "acces.html", {**contexte_base, "erreur": f"Fichier illisible : {erreur}"}, status_code=400)

    if not lignes:
        return templates.TemplateResponse(
            request, "acces.html",
            {**contexte_base, "erreur": "Aucune ligne exploitable dans ce fichier (colonnes attendues : ID client, Ancien email à retirer, Nouvel email à inviter, Rôle)."},
            status_code=400,
        )

    resultats = acces_masse.executer_remplacements(db, lignes)
    return templates.TemplateResponse(request, "acces.html", {**contexte_base, "erreur": None, "resultats": resultats})


@app.post("/acces/changer-compte-google", response_class=HTMLResponse)
def changer_compte_google_masse(
    request: Request, client_ids: list[int] = Form(default=[]),
    compte_google_id: int = Form(...), db: Session = Depends(obtenir_session),
):
    """
    Change quel compte Google connecte (voir /google/comptes) la plateforme
    utilise pour gerer les fiches selectionnees. Ne touche ni location_id ni
    account_id (l'identifiant de la fiche Google elle-meme, valable quel que
    soit le compte qui la consulte) : aucune donnee locale (historique,
    posts, positions...) n'est perdue, contrairement a une suppression +
    recreation de la fiche. Utile par ex. quand le compte initialement
    connecte n'a qu'un role Gestionnaire et ne peut pas inviter/retirer des
    administrateurs (reserve aux comptes Proprietaire par Google - voir
    google_admins.py) alors qu'un autre compte connecte l'est.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    comptes = google_oauth.lister_comptes(db)
    contexte_base = {"etiquettes": etiquettes, "clients_json": _clients_json_avec_etiquettes(db), "comptes": comptes, "resultats": None}

    compte = db.get(models.CompteGoogle, compte_google_id)
    if not compte:
        return templates.TemplateResponse(request, "acces.html", {**contexte_base, "erreur": "Compte Google introuvable.", "message_compte": None}, status_code=400)
    if not client_ids:
        return templates.TemplateResponse(request, "acces.html", {**contexte_base, "erreur": "Sélectionnez au moins une fiche.", "message_compte": None}, status_code=400)

    clients = db.query(models.Client).filter(models.Client.id.in_(client_ids)).all()
    for client in clients:
        client.compte_google_id = compte.id
    db.commit()

    return templates.TemplateResponse(
        request, "acces.html",
        {**contexte_base, "erreur": None, "message_compte": f"{len(clients)} fiche(s) basculée(s) sur le compte « {compte.libelle} »."},
    )


# --- Audit prospect (demarchage a froid) -------------------------------------


@app.get("/prospection", response_class=HTMLResponse)
def prospection_formulaire(request: Request, nom_entreprise: str = "", ville: str = "", lead_id: int = None):
    """
    nom_entreprise/ville/lead_id : pre-remplissage optionnel depuis une
    demande d'audit gratuit (/leads, bouton "Lancer l'audit") - lead_id est
    reporte jusqu'a la generation du PDF pour le rattacher a cette demande.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    return templates.TemplateResponse(
        request, "prospection.html",
        {"erreur": None, "nom_entreprise": nom_entreprise, "ville": ville, "lead_id": lead_id},
    )


@app.get("/prospection/test-geo", response_class=HTMLResponse)
def prospection_test_geo(request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    modeles = {m: ia_visibilite.MODELES_DISPONIBLES[m] for m in geo_score.modeles_actifs()}
    return templates.TemplateResponse(request, "prospection_geo.html", {"modeles": modeles, "modeles_json": json.dumps(modeles).replace("</", "<\\/")})


@app.post("/prospection/test-geo/questions")
def prospection_test_geo_questions(
    request: Request, nom: str = Form(...), ville: str = Form(...), activite: str = Form(...),
):
    """Cinq questions locales plausibles pour l'activite et la ville du prospect."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    try:
        questions = claude_generation.suggerer_questions_visibilite_ia(f"{nom.strip()} - {activite.strip()}", activite.strip(), ville.strip(), [], nombre=5)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Echec de la génération des questions : {erreur}"}, status_code=500)
    if not questions:
        return JSONResponse({"erreur": "Aucune question générée."}, status_code=500)
    return JSONResponse({"questions": questions})


@app.post("/prospection/test-geo/verifier")
def prospection_test_geo_verifier(
    request: Request, nom: str = Form(...), modele: str = Form(...), question: str = Form(...),
):
    """Pose UNE question a UN assistant (rien n'est enregistre) - appelee en boucle par la page pour la barre de progression."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    if modele not in geo_score.modeles_actifs() or not question.strip() or not nom.strip():
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    resultat = ia_visibilite.verifier_une_requete(nom.strip(), modele, question.strip())
    resultat.pop("reponse_brute", None)
    return JSONResponse({"resultat": dict(resultat, requete_texte=question.strip(), modele=modele)})


@app.post("/prospection/test-geo/rapport")
async def prospection_test_geo_rapport(request: Request):
    """Controle le site puis construit le rapport interne (fragment HTML) a partir des reponses collectees par la page."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    try:
        corps = await request.json()
    except ValueError:
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    nom, ville, site = str(corps.get("nom", "")).strip()[:200], str(corps.get("ville", "")).strip()[:100], str(corps.get("site", "")).strip()[:300]
    if not nom or not isinstance(corps.get("resultats"), list):
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    controle, erreur_site = None, ""
    if site:
        try:
            controle = await asyncio.to_thread(geo_technique.controler_site, site)
        except geo_technique.ErreurControle as erreur:
            erreur_site = str(erreur)
    rapport = geo_prospect.construire_rapport(nom, corps["resultats"][:40], site, controle)
    return templates.TemplateResponse(request, "_rapport_geo_prospect.html", dict(rapport, nom=nom, ville=ville, erreur_site=erreur_site))


@app.post("/prospection/rechercher")
async def rechercher_candidats_prospect(request: Request):
    """
    Recherche a la demande (1 seule requete DataForSEO) les fiches candidates
    correspondant au nom/ville saisis, pour confirmer visuellement la bonne
    entreprise avant de lancer l'audit complet - bien plus couteux (grille de
    positions sur plusieurs points).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    formulaire = await request.form()
    nom_entreprise = (formulaire.get("nom_entreprise") or "").strip()
    ville = (formulaire.get("ville") or "").strip()
    if not nom_entreprise or not ville:
        return JSONResponse({"erreur": "Renseignez le nom de l'entreprise et la ville."}, status_code=400)

    try:
        candidats = audit_prospect.rechercher_candidats_fiche(nom_entreprise, ville)
    except Exception as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)

    return JSONResponse({"candidats": candidats})


def _avis_jonathan(db: Session) -> dict:
    """
    Note et nombre d'avis de la propre fiche de Jonathan (client "Jonathan
    Hauet Marketing" dans la plateforme) - utilises comme preuve sociale sur
    la page de couverture de l'audit prospect PDF ("il applique ce qu'il
    recommande"). Best-effort : renvoie None si le client/compte n'est pas
    configure ou si l'appel echoue, la section est alors simplement omise.
    """
    client = db.query(models.Client).filter(models.Client.nom == "Jonathan Hauet Marketing").first()
    if not client:
        return None
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return None
    aujourdhui = date.today()
    resume = google_reviews.resumer_avis(identifiants, client.account_id, client.location_id, aujourdhui, aujourdhui)
    if resume.get("note_moyenne_globale") is None:
        return None
    return {"note": resume["note_moyenne_globale"], "nombre_avis": resume["total_avis_global"]}


@app.post("/prospection/audit")
async def generer_audit_prospect(request: Request, db: Session = Depends(obtenir_session)):
    """
    Genere un audit PDF pour une entreprise qui n'est PAS cliente (prospection),
    a partir de donnees Google Maps publiques uniquement (voir audit_prospect.py -
    aucun acces authentifie a la fiche, donc pas d'historique de posts/photos).
    Chaque mot-cle teste consomme des requetes DataForSEO facturees a l'usage.
    Si issu d'une demande d'audit gratuit (champ cache lead_id), le PDF est
    rattache a cette demande pour envoi ulterieur depuis /leads.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    formulaire = await request.form()
    nom_entreprise = (formulaire.get("nom_entreprise") or "").strip()
    ville = (formulaire.get("ville") or "").strip()
    mots_cles = [m.strip() for m in [formulaire.get("mot_cle_1"), formulaire.get("mot_cle_2")] if m and m.strip()]
    try:
        taille_grille = int(formulaire.get("taille_grille") or audit_prospect.TAILLE_GRILLE_DEFAUT)
    except ValueError:
        taille_grille = audit_prospect.TAILLE_GRILLE_DEFAUT

    if not nom_entreprise or not ville or not mots_cles:
        return templates.TemplateResponse(
            request, "prospection.html",
            {"erreur": "Renseignez le nom de l'entreprise, la ville, et au moins un mot-cle."}, status_code=400,
        )

    # Si une fiche candidate a deja ete confirmee via /prospection/rechercher
    # (champs caches du formulaire), on evite une deuxieme requete DataForSEO
    # identique pour la retrouver.
    if (formulaire.get("fiche_confirmee") or "") == "1" and formulaire.get("fiche_latitude"):
        fiche = {
            "trouve": True,
            "titre": formulaire.get("fiche_titre") or "",
            "note": float(formulaire["fiche_note"]) if formulaire.get("fiche_note") else None,
            "nombre_avis": int(formulaire["fiche_nombre_avis"]) if formulaire.get("fiche_nombre_avis") else None,
            "adresse": formulaire.get("fiche_adresse") or "",
            "telephone": formulaire.get("fiche_telephone") or "",
            "categorie": formulaire.get("fiche_categorie") or "",
            "site_web": formulaire.get("fiche_site_web") or "",
            "place_id": formulaire.get("fiche_place_id") or "",
            "latitude": float(formulaire["fiche_latitude"]),
            "longitude": float(formulaire["fiche_longitude"]),
            "total_photos": int(formulaire["fiche_total_photos"]) if formulaire.get("fiche_total_photos") else 0,
            "a_horaires": (formulaire.get("fiche_a_horaires") or "") == "1",
            "a_categorie_secondaire": (formulaire.get("fiche_a_categorie_secondaire") or "") == "1",
        }
    else:
        try:
            fiche = audit_prospect.rechercher_fiche_publique(nom_entreprise, ville)
        except Exception as erreur:
            return templates.TemplateResponse(request, "prospection.html", {"erreur": str(erreur)}, status_code=400)

    latitude = fiche.get("latitude") if fiche.get("trouve") else None
    longitude = fiche.get("longitude") if fiche.get("trouve") else None
    if latitude is None or longitude is None:
        try:
            lieux = geocodage.rechercher_lieu(f"{ville}, France")
        except Exception:
            lieux = []
        if not lieux:
            return templates.TemplateResponse(
                request, "prospection.html",
                {"erreur": f"Impossible de localiser la ville '{ville}' pour centrer la grille de positions."},
                status_code=400,
            )
        latitude, longitude = lieux[0]["latitude"], lieux[0]["longitude"]

    releves = []
    try:
        for mot_cle in mots_cles:
            releves.append(audit_prospect.grille_positions_prospect(
                nom_entreprise, mot_cle, latitude, longitude, taille_grille=taille_grille, place_id=fiche.get("place_id") or "",
            ))
    except Exception as erreur:
        return templates.TemplateResponse(request, "prospection.html", {"erreur": str(erreur)}, status_code=400)

    analyse_site = None
    if fiche.get("site_web") and audit_site_technique.identifiants_configures():
        try:
            analyse_site = audit_site_technique.analyser_site(fiche["site_web"])
        except Exception:
            pass  # section omise si l'analyse echoue, ne bloque jamais la generation du PDF

    autorite_site = None
    if fiche.get("site_web"):
        try:
            autorite_site = audit_backlinks.analyser_autorite(fiche["site_web"])
        except Exception:
            pass  # section omise si l'appel echoue, ne bloque jamais la generation du PDF

    citations_resultats = None
    try:
        citations_resultats = citations.verifier_citations(
            nom_entreprise, ville, "FR", [annuaire["id"] for annuaire in citations.ANNUAIRES],
        )
    except Exception:
        pass  # section omise si la verification echoue, ne bloque jamais la generation du PDF

    opportunites_mots_cles = None
    if google_oauth.ads_configure(db):
        try:
            # Variantes reparties equitablement entre les mots-cles testes (jusqu'a 2), pour
            # ne pas laisser le premier accaparer tout le quota MAX_MOTS_CLES_SEMENCE.
            par_mot_cle = google_ads_keywords.MAX_MOTS_CLES_SEMENCE // max(len(mots_cles), 1)
            semences = []
            for mot_cle in mots_cles:
                semences.extend(google_ads_keywords.variantes_locales(mot_cle)[:par_mot_cle])
            semences = semences[:google_ads_keywords.MAX_MOTS_CLES_SEMENCE]
            idees = google_ads_keywords.idees_mots_cles(google_oauth.obtenir_parametre_ads(db), semences)
            deja_testes = {m.strip().lower() for m in mots_cles}
            opportunites_mots_cles = sorted(
                (i for i in idees if i["mot_cle"].strip().lower() not in deja_testes and i["volume_moyen_mensuel"]),
                key=lambda i: i["volume_moyen_mensuel"],
                reverse=True,
            )[:6]
        except Exception:
            pass  # section omise si l'appel echoue, ne bloque jamais la generation du PDF

    plan_action = None
    try:
        plan_action = claude_generation.generer_plan_action_audit(
            nom_entreprise, audit_prospect.evaluer_completude_fiche(fiche), analyse_site, releves,
            citations_resultats, opportunites_mots_cles, autorite_site,
        )
    except Exception:
        pass  # section omise si la generation IA echoue, ne bloque jamais la generation du PDF

    try:
        avis_jonathan = _avis_jonathan(db)
    except Exception:
        avis_jonathan = None  # section omise si l'appel echoue, ne bloque jamais la generation du PDF

    octets_pdf = audit_prospect_pdf.generer_audit_prospect_pdf(
        nom_entreprise, ville, fiche, releves, analyse_site, plan_action,
        citations_resultats, opportunites_mots_cles, autorite_site, avis_jonathan,
    )

    lead_id = (formulaire.get("lead_id") or "").strip()
    if lead_id:
        lead = db.get(models.LeadAudit, int(lead_id))
        if lead:
            lead.pdf_audit_base64 = base64.b64encode(octets_pdf).decode()
            lead.audite_le = datetime.utcnow()
            db.commit()

    nom_fichier = f"audit_{nom_entreprise.lower().replace(' ', '_')}.pdf"
    return Response(
        content=octets_pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nom_fichier}"'},
    )


def _obtenir_ou_creer_etiquettes(db: Session, noms_etiquettes) -> list:
    """Convertit une liste de noms en liste d'objets Etiquette, en creant celles qui n'existent pas encore."""
    noms = {n.strip() for n in noms_etiquettes if n.strip()}
    etiquettes = []
    for nom in noms:
        etiquette = db.query(models.Etiquette).filter_by(nom=nom).first()
        if not etiquette:
            etiquette = models.Etiquette(nom=nom)
            db.add(etiquette)
            db.flush()
        etiquettes.append(etiquette)
    return etiquettes


@app.post("/clients/{client_id}/modifier")
def modifier_client(
    client_id: int,
    request: Request,
    nom: str = Form(...),
    contenu_site: str = Form(""),
    account_id: str = Form(""),
    location_id: str = Form(""),
    consignes_avis: str = Form(""),
    email: str = Form(""),
    prenom: str = Form(""),
    numero_whatsapp: str = Form(""),
    whatsapp_jours: list[str] = Form(default=[]),
    whatsapp_opt_in_confirme: bool = Form(False),
    hashtags_fixes: str = Form(""),
    etiquettes: list[str] = Form(default=[]),
    localisation_active: bool = Form(False),
    localisation_ville: str = Form(""),
    localisation_latitude: str = Form(""),
    localisation_longitude: str = Form(""),
    localisation_rayon_km: int = Form(15),
    db: Session = Depends(obtenir_session),
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    client.nom = nom.strip()
    client.contenu_site = contenu_site
    client.account_id = account_id.strip()
    client.location_id = location_id.strip()
    if client.account_id and client.location_id and client.compte_google_id is None:
        comptes = google_oauth.lister_comptes(db)         # identifiants saisis a la main : sans compte Google relie, la fiche ne pourrait pas etre lue
        if len(comptes) == 1:
            client.compte_google_id = comptes[0].id
    client.consignes_avis = consignes_avis
    client.email = email.strip()
    client.prenom = prenom.strip()
    client.numero_whatsapp = numero_whatsapp.strip().replace(" ", "").replace("+", "")
    client.whatsapp_jours = ",".join(sorted(set(whatsapp_jours), key=int)[:3])
    client.whatsapp_opt_in_confirme = whatsapp_opt_in_confirme
    client.hashtags_fixes = hashtags_fixes.strip()
    client.etiquettes = _obtenir_ou_creer_etiquettes(db, etiquettes)
    client.localisation_active = localisation_active
    client.localisation_ville = localisation_ville.strip()
    client.localisation_latitude = float(localisation_latitude) if localisation_latitude.strip() else None
    client.localisation_longitude = float(localisation_longitude) if localisation_longitude.strip() else None
    client.localisation_rayon_km = max(1, localisation_rayon_km)
    db.commit()
    return RedirectResponse(f"/clients/{client_id}", status_code=303)


@app.post("/clients/{client_id}/whatsapp/envoyer-maintenant")
def envoyer_questions_whatsapp_maintenant(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Envoi manuel immediat des 5 questions WhatsApp (voir planificateur.envoyer_questions_whatsapp_pour_client) : pour tester sans attendre le jour programme."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    if not (client.numero_whatsapp and client.whatsapp_opt_in_confirme and whatsapp_business.identifiants_configures()):
        request.session["erreur_whatsapp_test"] = (
            "Numéro WhatsApp, case d'accord ou identifiants WhatsApp (Railway) manquants."
        )
        return RedirectResponse(f"/clients/{client_id}", status_code=303)

    erreur = envoyer_questions_whatsapp_pour_client(db, client)
    if erreur:
        request.session["erreur_whatsapp_test"] = erreur
        return RedirectResponse(f"/clients/{client_id}", status_code=303)
    return RedirectResponse(f"/clients/{client_id}?whatsapp_envoye=1", status_code=303)


@app.post("/clients/{client_id}/whatsapp/envoyer-tuto")
def envoyer_tuto_whatsapp_maintenant(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Envoie au client le message d'explication WhatsApp (modele WHATSAPP_TEMPLATE_TUTO) avant ses premieres questions."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    if not (client.numero_whatsapp and client.whatsapp_opt_in_confirme and whatsapp_business.identifiants_configures()):
        request.session["erreur_whatsapp_test"] = (
            "Numéro WhatsApp, case d'accord ou identifiants WhatsApp (Railway) manquants."
        )
        return RedirectResponse(f"/clients/{client_id}", status_code=303)

    erreur = envoyer_tuto_whatsapp_pour_client(db, client)
    if erreur:
        request.session["erreur_whatsapp_test"] = erreur
        return RedirectResponse(f"/clients/{client_id}", status_code=303)
    return RedirectResponse(f"/clients/{client_id}?whatsapp_tuto_envoye=1", status_code=303)


@app.post("/clients/{client_id}/voix/regenerer")
def regenerer_profil_voix(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Recalcule a la demande le portrait de la voix du client depuis ses vocaux (voir _mettre_a_jour_profil_voix)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)

    if not client.reponses_interview:
        request.session["erreur_voix"] = "Aucun vocal enregistré pour ce client."
    else:
        try:
            _mettre_a_jour_profil_voix(db, client)
        except Exception as erreur:
            request.session["erreur_voix"] = f"Analyse impossible : {erreur}"
    return RedirectResponse(f"/clients/{client_id}", status_code=303)


def _detacher_tables_sans_cascade(db: Session, client_ids: list) -> None:
    """
    Avant de supprimer des clients : traite les tables qui pointent vers « clients » mais n'ont pas de cascade ORM (sinon la base refuse la suppression,
    « Internal Server Error » : cle etrangere encore referencee). Detecte les tables automatiquement, y compris celles ajoutees plus tard :
    lignes obligatoirement liees supprimees (enfants avant parents), liens facultatifs (creations, idees vocales...) simplement detaches du client.
    """
    if not client_ids:
        return
    couvertes = {relation.mapper.local_table.name for relation in inspect(models.Client).relationships if "delete" in relation.cascade}
    for table in reversed(models.Base.metadata.sorted_tables):
        if table.name in couvertes or table.name == "client_etiquettes":
            continue
        for cle in table.foreign_keys:
            if cle.column.table.name != "clients":
                continue
            colonne = cle.parent
            if colonne.nullable:
                db.execute(table.update().where(colonne.in_(client_ids)).values({colonne.name: None}))
            else:
                db.execute(table.delete().where(colonne.in_(client_ids)))


@app.post("/clients/{client_id}/supprimer")
def supprimer_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if client:
        _detacher_tables_sans_cascade(db, [client.id])
        db.delete(client)
        db.commit()
    return RedirectResponse("/", status_code=303)


@app.post("/clients/supprimer-masse")
def supprimer_clients_masse(
    request: Request, client_ids: list[int] = Form(default=[]), db: Session = Depends(obtenir_session)
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    # Suppression via l'ORM (pas une requete DELETE en masse) : necessaire
    # pour declencher les cascades (posts, photos, documents...) definies sur
    # les relations de Client, comme pour la suppression d'un seul client.
    clients = db.query(models.Client).filter(models.Client.id.in_(client_ids)).all()
    _detacher_tables_sans_cascade(db, [c.id for c in clients])
    for client in clients:
        db.delete(client)
    db.commit()
    return RedirectResponse("/", status_code=303)


# --- Connexion Google (OAuth) ---------------------------------------------


@app.get("/google/connecter")
def google_connecter(request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    redirect_uri = str(request.url_for("google_callback"))
    flow = google_oauth.construire_flow(redirect_uri)
    url_autorisation, state = flow.authorization_url(access_type="offline", prompt="consent")
    request.session["oauth_state"] = state
    request.session["oauth_code_verifier"] = flow.code_verifier
    return RedirectResponse(url_autorisation)


@app.get("/google/callback", name="google_callback")
def google_callback(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    state_attendu = request.session.get("oauth_state")
    if state_attendu and request.query_params.get("state") != state_attendu:
        return HTMLResponse("Etat OAuth invalide, merci de reessayer depuis /google/connecter.", status_code=400)

    redirect_uri = str(request.url_for("google_callback"))
    code_verifier = request.session.get("oauth_code_verifier")
    flow = google_oauth.construire_flow(redirect_uri, code_verifier=code_verifier)
    flow.fetch_token(authorization_response=str(request.url))

    google_oauth.enregistrer_refresh_token(db, flow.credentials.refresh_token)
    return RedirectResponse("/google/comptes", status_code=303)


@app.get("/google/comptes", response_class=HTMLResponse)
def google_comptes(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    comptes = google_oauth.lister_comptes(db)
    return templates.TemplateResponse(
        request, "google_comptes.html",
        {
            "comptes": comptes, "parametre_ads": google_oauth.obtenir_parametre_ads(db),
            "parametre_sc": google_oauth.obtenir_parametre_search_console(db),
        },
    )


# --- Connexion Meta (Facebook/Instagram, OAuth) ----------------------------


@app.get("/meta/connecter")
def meta_connecter(request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    redirect_uri = str(request.url_for("meta_callback"))
    state = uuid.uuid4().hex
    request.session["meta_oauth_state"] = state
    return RedirectResponse(meta_oauth.construire_url_autorisation(redirect_uri, state))


@app.get("/meta/callback", name="meta_callback")
def meta_callback(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    if request.query_params.get("error"):
        return HTMLResponse(
            f"Connexion Meta annulée ou refusée : {request.query_params.get('error_description', '')}",
            status_code=400,
        )

    state_attendu = request.session.get("meta_oauth_state")
    if state_attendu and request.query_params.get("state") != state_attendu:
        return HTMLResponse("Etat OAuth invalide, merci de reessayer depuis /meta/connecter.", status_code=400)

    code = request.query_params.get("code")
    if not code:
        return HTMLResponse("Code d'autorisation manquant.", status_code=400)

    redirect_uri = str(request.url_for("meta_callback"))
    try:
        access_token = meta_oauth.echanger_code(code, redirect_uri)
    except Exception as erreur:
        return HTMLResponse(f"Echec de la connexion Meta : {erreur}", status_code=400)

    meta_oauth.enregistrer_compte(db, access_token)
    return RedirectResponse("/meta/comptes", status_code=303)


@app.post("/meta/comptes/connecter_token")
def meta_connecter_token(request: Request, access_token: str = Form(...), db: Session = Depends(obtenir_session)):
    """
    Connexion alternative avec un jeton d'utilisateur systeme colle directement
    (genere depuis Business Settings > Utilisateurs systeme > Generer un jeton).
    Utile quand la fenetre de connexion habituelle (/meta/connecter) refuse de
    partager une Page appartenant au meme portefeuille business que l'app
    elle-meme - Meta bloque ce partage "vers soi-meme" dans cette fenetre,
    mais un jeton systeme genere manuellement dans Business Settings n'est pas
    concerne par cette limite.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    access_token = access_token.strip()
    try:
        meta_oauth.lister_pages(access_token)
    except Exception as erreur:
        comptes = meta_oauth.lister_comptes(db)
        return templates.TemplateResponse(
            request, "meta_comptes.html",
            {"comptes": comptes, "erreur": f"Jeton invalide ou permissions insuffisantes : {erreur}"},
            status_code=400,
        )

    meta_oauth.enregistrer_compte(db, access_token)
    return RedirectResponse("/meta/comptes", status_code=303)


@app.get("/meta/comptes", response_class=HTMLResponse)
def meta_comptes(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    comptes = meta_oauth.lister_comptes(db)
    return templates.TemplateResponse(request, "meta_comptes.html", {"comptes": comptes, "erreur": None})


@app.get("/meta/comptes/{compte_id}/pages", response_class=HTMLResponse)
def meta_pages(compte_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte = db.get(models.CompteMeta, compte_id)
    if not compte:
        return RedirectResponse("/meta/comptes", status_code=303)

    clients = db.query(models.Client).order_by(models.Client.nom).all()
    contexte = {"compte": compte, "clients": clients}

    try:
        pages = meta_oauth.lister_pages(compte.access_token)
    except Exception as erreur:
        return templates.TemplateResponse(
            request, "meta_pages.html", {**contexte, "pages": [], "clients_par_page_id": {}, "erreur": str(erreur)},
        )

    clients_par_page_id = {}
    for c in clients:
        if c.page_id_meta:
            clients_par_page_id.setdefault(c.page_id_meta, []).append(c)
    return templates.TemplateResponse(
        request, "meta_pages.html", {**contexte, "pages": pages, "clients_par_page_id": clients_par_page_id, "erreur": None},
    )


@app.post("/meta/comptes/{compte_id}/pages/lier")
def meta_lier_page(
    compte_id: int, request: Request, client_id: int = Form(...),
    page_id: str = Form(...), page_nom: str = Form(...), token_page: str = Form(...),
    instagram_id: str = Form(""), instagram_nom: str = Form(""),
    db: Session = Depends(obtenir_session),
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if client:
        client.compte_meta_id = compte_id
        client.page_id_meta = page_id
        client.page_nom_meta = page_nom
        client.token_page_meta = token_page
        if not client.compte_instagram_id:      # Instagram connecte separement (/instagram/comptes) : la Page Facebook n'y touche pas
            client.instagram_id_meta = instagram_id
            client.instagram_nom_meta = instagram_nom
        db.commit()

    return RedirectResponse(f"/meta/comptes/{compte_id}/pages", status_code=303)


@app.post("/meta/comptes/{compte_id}/pages/delier")
def meta_delier_page(compte_id: int, request: Request, client_id: int = Form(...), db: Session = Depends(obtenir_session)):
    """
    Detache la Page Facebook (et l'Instagram lie via cette Page) d'UN client
    precis, sans toucher au compte Meta partage (utilise par les autres
    clients) ni a un eventuel compte Instagram connecte separement (voir
    instagram_oauth.py, non concerne par ce lien Page-Facebook).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if client and client.compte_meta_id == compte_id:
        client.compte_meta_id = None
        client.page_id_meta = ""
        client.page_nom_meta = ""
        client.token_page_meta = ""
        if not client.compte_instagram_id:      # idem : seul l'Instagram lie via la Page est retire
            client.instagram_id_meta = ""
            client.instagram_nom_meta = ""
        db.commit()

    return RedirectResponse(f"/meta/comptes/{compte_id}/pages", status_code=303)


@app.post("/meta/comptes/{compte_id}/deconnecter")
def meta_deconnecter_compte(compte_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte = db.get(models.CompteMeta, compte_id)
    if compte:
        clients_lies = db.query(models.Client).filter_by(compte_meta_id=compte_id).count()
        if clients_lies:
            comptes = meta_oauth.lister_comptes(db)
            return templates.TemplateResponse(
                request, "meta_comptes.html",
                {
                    "comptes": comptes,
                    "erreur": (
                        f"Impossible de deconnecter ce compte : {clients_lies} client(s) y sont "
                        "encore rattaches. Reassignez-les d'abord a un autre compte."
                    ),
                },
                status_code=400,
            )
        db.delete(compte)
        db.commit()

    return RedirectResponse("/meta/comptes", status_code=303)


# --- Connexion LinkedIn (OAuth : profils personnels et pages entreprise) ---


@app.get("/linkedin/connecter")
def linkedin_connecter(request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    redirect_uri = str(request.url_for("linkedin_callback"))
    state = uuid.uuid4().hex
    request.session["linkedin_oauth_state"] = state
    return RedirectResponse(linkedin_oauth.construire_url_autorisation(redirect_uri, state))


@app.get("/linkedin/callback", name="linkedin_callback")
def linkedin_callback(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    if request.query_params.get("error"):
        return HTMLResponse(
            f"Connexion LinkedIn annulée ou refusée : {request.query_params.get('error_description', '')}",
            status_code=400,
        )

    state_attendu = request.session.get("linkedin_oauth_state")
    if state_attendu and request.query_params.get("state") != state_attendu:
        return HTMLResponse("Etat OAuth invalide, merci de reessayer depuis /linkedin/connecter.", status_code=400)

    code = request.query_params.get("code")
    if not code:
        return HTMLResponse("Code d'autorisation manquant.", status_code=400)

    redirect_uri = str(request.url_for("linkedin_callback"))
    try:
        jeton = linkedin_oauth.echanger_code(code, redirect_uri)
        userinfo = linkedin_oauth.obtenir_userinfo(jeton["access_token"])
    except Exception as erreur:
        return HTMLResponse(f"Echec de la connexion LinkedIn : {erreur}", status_code=400)

    linkedin_oauth.enregistrer_compte(db, jeton["access_token"], jeton["expire_le"], userinfo, jeton.get("refresh_token", ""), jeton.get("refresh_expire_le"))
    return RedirectResponse("/linkedin/comptes", status_code=303)


def _posts_linkedin_programmes(db: Session):
    return (
        db.query(models.PostLinkedInProgramme)
        .filter(models.PostLinkedInProgramme.etat == "EN_ATTENTE")
        .order_by(models.PostLinkedInProgramme.publier_le)
        .all()
    )


def _page_linkedin_comptes(request: Request, db: Session, erreur: str = None, info: str = None, resultat_publication: str = None, status_code: int = 200):
    clients = db.query(models.Client).order_by(models.Client.nom).all()
    return templates.TemplateResponse(
        request, "linkedin_comptes.html",
        {
            "comptes": linkedin_oauth.lister_comptes(db), "erreur": erreur, "info": info, "resultat_publication": resultat_publication,
            "posts_programmes": _posts_linkedin_programmes(db),
            "clients": clients, "clients_par_compte_id": _clients_par_compte_linkedin(clients),
            "a_reconnecter": {c.id for c in _comptes_instagram_a_reconnecter(db)},
            "pages_configurees": linkedin_pages.identifiants_configures(), "est_page": linkedin_pages.est_page,
            "adresse_retour_pages": str(request.url_for("linkedin_pages_callback")),
        },
        status_code=status_code,
    )


@app.get("/linkedin/comptes", response_class=HTMLResponse)
def linkedin_comptes(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    return _page_linkedin_comptes(request, db)


# Pages entreprise : 2e application LinkedIn (voir linkedin_pages.py).


@app.get("/linkedin/pages/connecter")
def linkedin_pages_connecter(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    if not linkedin_pages.identifiants_configures():
        return _page_linkedin_comptes(request, db, erreur="Les identifiants de l'application « Fiche Locale - Pages » ne sont pas encore dans Railway.", status_code=400)
    state = uuid.uuid4().hex
    request.session["linkedin_pages_state"] = state
    return RedirectResponse(linkedin_pages.construire_url_autorisation(str(request.url_for("linkedin_pages_callback")), state))


@app.get("/linkedin/pages/callback", name="linkedin_pages_callback")
def linkedin_pages_callback(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    if request.query_params.get("error"):
        return _page_linkedin_comptes(request, db, erreur=f"Connexion des pages annulée ou refusée : {request.query_params.get('error_description', '')}", status_code=400)
    state = request.session.pop("linkedin_pages_state", None)
    code = request.query_params.get("code")
    if not state or request.query_params.get("state") != state or not code:
        return _page_linkedin_comptes(request, db, erreur="Connexion des pages interrompue : recommencez avec le bouton « Connecter mes pages ».", status_code=400)
    try:
        jeton = linkedin_pages.echanger_code(code, str(request.url_for("linkedin_pages_callback")))
        comptes = linkedin_pages.connecter_pages(db, jeton["access_token"], jeton["expire_le"], jeton.get("refresh_token", ""), jeton.get("refresh_expire_le"))
    except Exception as erreur:
        return _page_linkedin_comptes(request, db, erreur=f"Echec de la connexion des pages : {erreur}", status_code=400)
    if not comptes:
        return _page_linkedin_comptes(request, db, info="LinkedIn ne renvoie aucune page : vous devez être super administrateur ou administrateur de contenu d'au moins une page.")
    return _page_linkedin_comptes(request, db, info=f"{len(comptes)} page{'s' if len(comptes) > 1 else ''} connectée{'s' if len(comptes) > 1 else ''} : "
                                  f"{', '.join(c.libelle for c in comptes)}. Reliez chacune à son client ci-dessous. {linkedin_oauth.phrase_renouvellement(jeton)}")


@app.post("/linkedin/comptes/{compte_id}/renommer")
def linkedin_renommer_page(compte_id: int, request: Request, libelle: str = Form(...), db: Session = Depends(obtenir_session)):
    """Seulement pour une page : LinkedIn ne donne pas toujours son nom."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    compte = db.get(models.CompteLinkedIn, compte_id)
    if linkedin_pages.est_page(compte) and libelle.strip():
        compte.libelle = libelle.strip()[:120]
        db.commit()
    return RedirectResponse("/linkedin/comptes", status_code=303)


@app.post("/linkedin/comptes/{compte_id}/lier")
def linkedin_lier_compte(compte_id: int, request: Request, client_id: int = Form(...), db: Session = Depends(obtenir_session)):
    """
    Associe un profil LinkedIn ou une page a un client : chacun a sa case sur
    la fiche, un client peut avoir les deux (lier un profil ne touche pas a sa
    page, et inversement).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte = db.get(models.CompteLinkedIn, compte_id)
    client = db.get(models.Client, client_id)
    if compte and client:
        setattr(client, linkedin_pages.champ_de(compte), compte.id)
        db.commit()

    return RedirectResponse("/linkedin/comptes", status_code=303)


@app.post("/linkedin/comptes/{compte_id}/delier")
def linkedin_delier_compte(compte_id: int, request: Request, client_id: int = Form(...), db: Session = Depends(obtenir_session)):
    """Detache le profil LinkedIn d'UNE fiche (les autres fiches liees au meme profil ne sont pas touchees)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if client:
        for champ in linkedin_pages.CHAMPS_CLIENT.values():
            if getattr(client, champ) == compte_id:
                setattr(client, champ, None)
        db.commit()
    return RedirectResponse("/linkedin/comptes", status_code=303)


@app.post("/linkedin/comptes/{compte_id}/publier")
async def linkedin_publier(
    compte_id: int, request: Request, texte: str = Form(...),
    publier_date: str = Form(""), publier_heure: str = Form(""),
    image: UploadFile = File(None), db: Session = Depends(obtenir_session),
):
    """
    Sans publier_date renseignee : publication immediate (comportement
    d'origine). Avec une date (et une heure optionnelle) future : le post
    est enregistre en attente, publie automatiquement par
    planificateur.publier_posts_linkedin_programmes.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte = db.get(models.CompteLinkedIn, compte_id)
    if not compte:
        return RedirectResponse("/linkedin/comptes", status_code=303)

    erreur, resultat_publication = None, None
    octets_image = await image.read() if image and image.filename else None

    if publier_date.strip():
        try:
            heure = publier_heure.strip() or "00:00"
            publier_le = datetime.strptime(f"{publier_date.strip()} {heure}", "%Y-%m-%d %H:%M")
        except ValueError:
            erreur = "Date ou heure de publication invalide."
        else:
            db.add(models.PostLinkedInProgramme(
                compte_linkedin_id=compte.id, texte=texte, image_donnees=octets_image, publier_le=publier_le,
            ))
            db.commit()
            resultat_publication = f"programmé pour le {publier_le.strftime('%d/%m/%Y à %H:%M')}"
    else:
        try:
            linkedin_publish.publier_post(compte.access_token, compte.identifiant_membre, texte, octets_image)
            _journaliser_publication_linkedin(db, compte.id, texte)
            resultat_publication = compte.libelle
        except Exception as e:
            erreur = f"Echec de la publication : {e}"

    return _page_linkedin_comptes(request, db, erreur=erreur, resultat_publication=resultat_publication)


@app.post("/linkedin/posts-programmes/{post_id}/annuler")
def linkedin_annuler_post_programme(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.PostLinkedInProgramme, post_id)
    if post and post.etat == "EN_ATTENTE":
        db.delete(post)
        db.commit()

    return RedirectResponse("/linkedin/comptes", status_code=303)


@app.post("/linkedin/comptes/{compte_id}/deconnecter")
def linkedin_deconnecter_compte(compte_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte = db.get(models.CompteLinkedIn, compte_id)
    if compte:
        clients = db.query(models.Client).order_by(models.Client.nom).all()
        clients_par_compte_id = _clients_par_compte_linkedin(clients)
        posts_en_attente = (
            db.query(models.PostLinkedInProgramme)
            .filter(models.PostLinkedInProgramme.compte_linkedin_id == compte_id, models.PostLinkedInProgramme.etat.in_(("EN_ATTENTE", "EN_PAUSE")))
            .count()
        )
        clients_lies = clients_par_compte_id.get(compte_id)
        if posts_en_attente or clients_lies:
            if posts_en_attente:
                message = (
                    f"Impossible de deconnecter ce compte : {posts_en_attente} post(s) programme(s) "
                    "en attente. Annulez-les d'abord."
                )
            else:
                message = (
                    f"Impossible de deconnecter ce compte : {', '.join(c.nom for c in clients_lies)} y est encore "
                    "rattache. Reliez-le a un autre compte d'abord (ou retirez le lien)."
                )
            return _page_linkedin_comptes(request, db, erreur=message, status_code=400)
        db.delete(compte)
        db.commit()

    return RedirectResponse("/linkedin/comptes", status_code=303)


# --- Connexion YouTube (OAuth, Data API v3) ---------------------------------


@app.get("/youtube/connecter")
def youtube_connecter(request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    redirect_uri = str(request.url_for("youtube_callback"))
    flow = youtube_oauth.construire_flow(redirect_uri)
    url_autorisation, state = flow.authorization_url(access_type="offline", prompt="consent")
    request.session["oauth_yt_state"] = state
    request.session["oauth_yt_code_verifier"] = flow.code_verifier
    return RedirectResponse(url_autorisation)


@app.get("/youtube/callback", name="youtube_callback")
def youtube_callback(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    if request.query_params.get("error"):
        return HTMLResponse(
            f"Connexion YouTube annulée ou refusée : {request.query_params.get('error_description', '')}",
            status_code=400,
        )

    state_attendu = request.session.get("oauth_yt_state")
    if state_attendu and request.query_params.get("state") != state_attendu:
        return HTMLResponse("Etat OAuth invalide, merci de reessayer depuis /youtube/connecter.", status_code=400)

    redirect_uri = str(request.url_for("youtube_callback"))
    flow = youtube_oauth.construire_flow(redirect_uri, code_verifier=request.session.get("oauth_yt_code_verifier"))
    try:
        flow.fetch_token(authorization_response=str(request.url))
        if not flow.credentials.refresh_token:
            return HTMLResponse("Google n'a pas renvoye de jeton durable : recommencez depuis /youtube/connecter.", status_code=400)
        youtube_oauth.enregistrer_compte(db, flow.credentials.refresh_token)
    except Exception as erreur:
        return HTMLResponse(f"Echec de la connexion YouTube : {erreur}", status_code=400)

    return RedirectResponse("/youtube/comptes", status_code=303)


@app.get("/youtube/comptes", response_class=HTMLResponse)
def youtube_comptes(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    comptes = youtube_oauth.lister_comptes(db)
    clients = db.query(models.Client).order_by(models.Client.nom).all()
    clients_par_compte_id = {c.compte_youtube_id: c for c in clients if c.compte_youtube_id}
    return templates.TemplateResponse(
        request, "youtube_comptes.html",
        {"comptes": comptes, "erreur": None, "clients": clients, "clients_par_compte_id": clients_par_compte_id},
    )


@app.post("/youtube/comptes/{compte_id}/lier")
def youtube_lier_compte(compte_id: int, request: Request, client_id: int = Form(...), db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte = db.get(models.CompteYouTube, compte_id)
    client = db.get(models.Client, client_id)
    if compte and client:
        client.compte_youtube_id = compte.id
        db.commit()

    return RedirectResponse("/youtube/comptes", status_code=303)


@app.post("/youtube/comptes/{compte_id}/deconnecter")
def youtube_deconnecter_compte(compte_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte = db.get(models.CompteYouTube, compte_id)
    if compte:
        clients = db.query(models.Client).order_by(models.Client.nom).all()
        clients_par_compte_id = {c.compte_youtube_id: c for c in clients if c.compte_youtube_id}
        clients_lies = clients_par_compte_id.get(compte_id)
        if clients_lies:
            comptes = youtube_oauth.lister_comptes(db)
            return templates.TemplateResponse(
                request, "youtube_comptes.html",
                {
                    "comptes": comptes, "clients": clients, "clients_par_compte_id": clients_par_compte_id, "a_reconnecter": {c.id for c in _comptes_instagram_a_reconnecter(db)},
                    "erreur": (
                        f"Impossible de deconnecter ce compte : le client {clients_lies.nom} y est encore "
                        "rattache. Reliez-le a un autre compte d'abord (ou retirez le lien)."
                    ),
                },
                status_code=400,
            )
        db.delete(compte)
        db.commit()

    return RedirectResponse("/youtube/comptes", status_code=303)


# --- Bibliotheque musicale (montage video) -----------------------------------


EXTENSIONS_AUDIO_AUTORISEES = {"mp3", "m4a", "wav"}
TAILLE_MAX_AUDIO = 20 * 1024 * 1024  # 20 Mo : largement suffisant pour une piste de quelques minutes en mp3


@app.get("/musiques", response_class=HTMLResponse)
def liste_musiques(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    pistes = db.query(models.PisteMusicale).order_by(models.PisteMusicale.nom).all()
    return templates.TemplateResponse(request, "musiques.html", {"pistes": pistes, "erreur": None})


@app.post("/musiques/ajouter")
async def ajouter_musique(request: Request, nom: str = Form(...), fichier: UploadFile = File(...), db: Session = Depends(obtenir_session)):
    """
    Ajoute une piste a la bibliotheque musicale partagee (voir montage_video.py) - la licence de chaque piste est
    verifiee par l'agence avant televersement (ex : YouTube Audio Library), pas par la plateforme.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    def _erreur(message):
        pistes = db.query(models.PisteMusicale).order_by(models.PisteMusicale.nom).all()
        return templates.TemplateResponse(request, "musiques.html", {"pistes": pistes, "erreur": message}, status_code=400)

    extension = fichier.filename.rsplit(".", 1)[-1].lower() if fichier.filename and "." in fichier.filename else ""
    if extension not in EXTENSIONS_AUDIO_AUTORISEES:
        return _erreur("Format non pris en charge (utilisez un fichier MP3, M4A ou WAV).")

    octets = await fichier.read()
    if not octets:
        return _erreur("Fichier vide ou illisible.")
    if len(octets) > TAILLE_MAX_AUDIO:
        return _erreur(f"Fichier trop volumineux ({len(octets) // (1024 * 1024)} Mo, {TAILLE_MAX_AUDIO // (1024 * 1024)} Mo maximum).")

    try:
        duree = montage_video.duree_octets_audio(octets)
        url = ovh_upload.envoyer_octets(octets, f"musique-{uuid.uuid4().hex[:10]}.{extension}")
    except Exception as erreur:
        return _erreur(f"Échec de l'envoi : {erreur}")

    db.add(models.PisteMusicale(nom=(nom or "").strip()[:100] or "(sans titre)", fichier_url=url, duree_secondes=duree))
    db.commit()
    return RedirectResponse("/musiques", status_code=303)


@app.post("/musiques/importer")
async def importer_musique(request: Request, nom: str = Form(""), fichier: UploadFile = File(...), db: Session = Depends(obtenir_session)):
    """Ajoute une piste a la bibliotheque depuis la page du motion design (sans quitter la page) : renvoie la piste, avec son tempo si on peut le mesurer."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    extension = fichier.filename.rsplit(".", 1)[-1].lower() if fichier.filename and "." in fichier.filename else ""
    if extension not in EXTENSIONS_AUDIO_AUTORISEES:
        return JSONResponse({"erreur": "Format non pris en charge : utilise un fichier MP3, M4A ou WAV."}, status_code=400)
    octets = await fichier.read()
    if not octets:
        return JSONResponse({"erreur": "Fichier vide ou illisible."}, status_code=400)
    if len(octets) > TAILLE_MAX_AUDIO:
        return JSONResponse({"erreur": f"Fichier trop volumineux ({len(octets) // (1024 * 1024)} Mo, {TAILLE_MAX_AUDIO // (1024 * 1024)} Mo maximum)."}, status_code=400)
    try:
        duree = montage_video.duree_octets_audio(octets)
    except Exception:
        return JSONResponse({"erreur": "Ce fichier audio est illisible : essaie un autre MP3, M4A ou WAV."}, status_code=400)
    try:
        url = await run_in_threadpool(ovh_upload.envoyer_octets, octets, f"musique-{uuid.uuid4().hex[:10]}.{extension}")
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec de l'envoi : {str(erreur)[:160]}"}, status_code=502)
    try:
        bpm = await run_in_threadpool(musique_ia.mesurer_bpm, octets)
    except Exception:
        bpm = None
    nom = " ".join((nom or "").split())[:100] or "(sans titre)"
    piste = models.PisteMusicale(nom=nom, fichier_url=url, duree_secondes=duree, bpm=bpm)
    db.add(piste)
    db.commit()
    return JSONResponse({"ok": True, "piste": {**_piste_en_dict(piste), "url": url}})


JOBS_MUSIQUE = {}                            # compositions en cours ou terminees (en memoire) : identifiant -> {"etat", "erreur", "octets", "duree", "bpm", ...}
HISTORIQUE_MUSIQUES = []                     # horodatages (monotonic) des compositions lancees : plafond horaire, chaque composition etant facturee par Google
LIMITE_MUSIQUES_PAR_HEURE = 30
JOBS_MUSIQUE_CONSERVES = 8


def _piste_en_dict(piste) -> dict:
    return {"id": piste.id, "nom": piste.nom, "bpm": piste.bpm, "duree": piste.duree_secondes, "source": piste.source or ""}


@app.get("/musiques/options")
def musiques_options(request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    return JSONResponse({
        "ambiances": [[cle, valeur[0]] for cle, valeur in musique_ia.AMBIANCES.items()], "genres": [[cle, valeur[0]] for cle, valeur in musique_ia.GENRES.items()],
        "energies": [[cle, valeur[0]] for cle, valeur in musique_ia.ENERGIES.items()],
        "durees": [[cle, valeur[0], musique_ia.cout_estime(cle)] for cle, valeur in musique_ia.DUREES.items()],
        "defauts": {"ambiance": "chaleureuse", "genre": "acoustique", "energie": "modere", "duree": musique_ia.DUREE_DEFAUT},
    })


@app.get("/musiques/description")
def musiques_description(request: Request, ambiance: str = "", genre: str = "", energie: str = "", duree: str = "", bpm: str = "", libre: str = ""):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    return JSONResponse({"description": musique_ia.construire_description(ambiance, genre, energie, duree, bpm, libre)})


@app.post("/musiques/suggerer")
async def musiques_suggerer(request: Request):
    """Fait choisir par l'IA le style de musique qui sert le texte a publier."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    donnees = donnees if isinstance(donnees, dict) else {}
    try:
        return JSONResponse(await run_in_threadpool(musique_ia.suggerer, donnees.get("texte"), donnees.get("contexte")))
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except Exception as erreur:
        return JSONResponse({"erreur": f"La proposition de musique a échoué : {str(erreur)[:160]}"}, status_code=502)


@app.post("/musiques/generer")
async def musiques_generer(request: Request):
    """Compose un morceau avec Lyria en tache de fond (une seule composition a la fois, 30 par heure au plus). Rien n'est enregistre tant que l'utilisateur ne garde pas le morceau."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    donnees = donnees if isinstance(donnees, dict) else {}
    description = " ".join(str(donnees.get("description") or "").split())[:musique_ia.TAILLE_MAX_DESCRIPTION]
    if len(description) < 10:
        return JSONResponse({"erreur": "Décris la musique souhaitée (ou clique sur « Proposer une musique adaptée »)."}, status_code=400)
    duree = str(donnees.get("duree") or musique_ia.DUREE_DEFAUT)
    try:
        bpm_demande = float(donnees.get("bpm")) if donnees.get("bpm") not in (None, "") else None
    except (TypeError, ValueError):
        bpm_demande = None
    if any(j["etat"] == "en_cours" for j in JOBS_MUSIQUE.values()):
        return JSONResponse({"erreur": "Une composition est déjà en cours : attends qu'elle se termine."}, status_code=409)
    maintenant = monotonic()
    HISTORIQUE_MUSIQUES[:] = [t for t in HISTORIQUE_MUSIQUES if maintenant - t < 3600]
    if len(HISTORIQUE_MUSIQUES) >= LIMITE_MUSIQUES_PAR_HEURE:
        return JSONResponse({"erreur": f"Limite de {LIMITE_MUSIQUES_PAR_HEURE} compositions par heure atteinte : réessaie un peu plus tard."}, status_code=429)
    HISTORIQUE_MUSIQUES.append(maintenant)
    identifiant = uuid.uuid4().hex[:10]
    job = {"etat": "en_cours", "erreur": "", "octets": b"", "duree": 0.0, "bpm": None, "bpm_mesure": False, "description": description, "piste_id": None}
    JOBS_MUSIQUE[identifiant] = job
    for ancien in list(JOBS_MUSIQUE)[:-JOBS_MUSIQUE_CONSERVES]:                  # on ne garde en memoire que les derniers essais
        JOBS_MUSIQUE.pop(ancien, None)

    def travail():
        try:
            octets = musique_ia.generer(description, duree)
            job["duree"] = montage_video.duree_octets_audio(octets)
            mesure = musique_ia.mesurer_bpm(octets)
            job.update(octets=octets, bpm=mesure or bpm_demande, bpm_mesure=bool(mesure), etat="termine")
        except Exception as erreur:
            job.update(etat="erreur", erreur=str(erreur)[:300] or erreur.__class__.__name__)

    threading.Thread(target=travail, daemon=True).start()
    return JSONResponse({"id": identifiant})


@app.get("/musiques/etat/{identifiant}")
def musiques_etat(identifiant: str, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    job = JOBS_MUSIQUE.get(identifiant)
    if not job:
        return JSONResponse({"etat": "erreur", "erreur": "Composition introuvable (le serveur a redémarré ?). Relance-la."})
    return JSONResponse({"etat": job["etat"], "erreur": job["erreur"], "duree": job["duree"], "bpm": job["bpm"], "bpm_mesure": job["bpm_mesure"]})


@app.get("/musiques/essai/{identifiant}")
def musiques_essai(identifiant: str, request: Request):
    """Ecoute d'une composition pas encore gardee."""
    if not utilisateur_connecte(request):
        return Response(status_code=401)
    job = JOBS_MUSIQUE.get(identifiant)
    if not job or job["etat"] != "termine":
        return Response(status_code=404)
    return Response(content=job["octets"], media_type="audio/mpeg")


@app.post("/musiques/garder")
async def musiques_garder(request: Request, db: Session = Depends(obtenir_session)):
    """Garde une composition dans la bibliotheque musicale (copiee sur OVH comme les autres pistes), avec son tempo et la mention « IA »."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    donnees = donnees if isinstance(donnees, dict) else {}
    job = JOBS_MUSIQUE.get(str(donnees.get("id") or ""))
    if not job or job["etat"] != "termine":
        return JSONResponse({"erreur": "Cette composition n'est plus disponible : relance-la."}, status_code=404)
    if job["piste_id"]:
        deja = db.get(models.PisteMusicale, job["piste_id"])
        if deja:
            return JSONResponse({"ok": True, "piste": _piste_en_dict(deja)})
    nom = " ".join(str(donnees.get("nom") or "").split())[:100] or "Musique IA"
    ambiance = str(donnees.get("ambiance") or "")
    try:
        url = await run_in_threadpool(ovh_upload.envoyer_octets, job["octets"], f"musique-{uuid.uuid4().hex[:10]}.mp3")
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec de l'envoi : {str(erreur)[:160]}"}, status_code=502)
    piste = models.PisteMusicale(nom=nom, fichier_url=url, duree_secondes=job["duree"], source="ia", description=job["description"], bpm=job["bpm"],
                                 ambiance=ambiance if ambiance in musique_ia.AMBIANCES else "")
    db.add(piste)
    db.commit()
    job["piste_id"] = piste.id
    return JSONResponse({"ok": True, "piste": _piste_en_dict(piste)})


@app.post("/musiques/{piste_id}/supprimer")
def supprimer_musique(piste_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    piste = db.get(models.PisteMusicale, piste_id)
    if piste:
        db.delete(piste)
        db.commit()

    return RedirectResponse("/musiques", status_code=303)


def _est_marque_personnelle(nom: str) -> bool:
    """Nom de la fiche de Jonathan lui-meme, sans tenir compte des accents ni de la casse (« Jonathan Hauët Marketing »...)."""
    normalise = "".join(c for c in unicodedata.normalize("NFKD", nom or "") if not unicodedata.combining(c)).lower()
    return "jonathan" in normalise and "hauet" in normalise


def _client_marque_personnelle(db: Session):
    """
    Fiche de Jonathan lui-meme (« Jonathan Hauet Marketing »), utilisee comme ancrage de contenu pour sa marque
    personnelle - reutilisee pour les miniatures (photos de reference) de la page Scripts video. Reconnue de facon
    tolerante (accents, casse), la fiche de la production pouvant etre ecrite differemment ; la variante contenant
    « marketing » est preferee. None si aucune ne correspond.
    """
    candidats = [c for c in db.query(models.Client).all() if _est_marque_personnelle(c.nom)]
    candidats.sort(key=lambda c: ("marketing" not in (c.nom or "").lower(), not c.photos_reference, c.id))
    return candidats[0] if candidats else None


def _sujets_videos_deja_traites(db: Session, limite: int = 40) -> list:
    return [v.sujet for v in db.query(models.ScriptVideo).order_by(models.ScriptVideo.cree_le.desc()).limit(limite).all() if (v.sujet or "").strip()]


@app.get("/scripts-video", response_class=HTMLResponse)
def page_scripts_video(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = _client_marque_personnelle(db)
    historique = db.query(models.ScriptVideo).order_by(models.ScriptVideo.cree_le.desc()).limit(60).all()
    return templates.TemplateResponse(request, "scripts_video.html", {
        "page_actuelle": "scripts_video",
        "client_marque_id": client.id if client else None,
        "historique": historique,
    })


@app.get("/scripts-video/{script_id}")
def scripts_video_ouvrir(script_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Un script enregistre (et son kit de publication s'il a ete prepare), pour le recharger dans la page."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    v = db.get(models.ScriptVideo, script_id)
    if not v:
        return JSONResponse({"erreur": "Script introuvable."}, status_code=404)
    try:
        kit = json.loads(v.kit_json) if (v.kit_json or "").strip() else None
    except ValueError:
        kit = None
    return JSONResponse({"id": v.id, "sujet": v.sujet, "script": v.script, "kit": kit})


@app.post("/scripts-video/enregistrer")
async def scripts_video_enregistrer(request: Request, db: Session = Depends(obtenir_session)):
    """Enregistre (ou met a jour) le script affiche pour pouvoir le relier a un montage : renvoie son identifiant."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except ValueError:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    script = str(donnees.get("script") or "").strip()
    if not script:
        return JSONResponse({"erreur": "Générez ou collez d'abord un script."}, status_code=400)
    try:
        ligne = db.get(models.ScriptVideo, int(donnees.get("script_id") or 0))
    except (TypeError, ValueError):
        ligne = None
    if ligne:
        ligne.script = script
    else:
        ligne = models.ScriptVideo(sujet=(str(donnees.get("sujet") or "").strip() or "(script collé)")[:300], script=script)
        db.add(ligne)
    db.commit()
    return JSONResponse({"id": ligne.id})


@app.post("/scripts-video/{script_id}/supprimer")
def scripts_video_supprimer(script_id: int, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    v = db.get(models.ScriptVideo, script_id)
    if v:
        db.delete(v)
        db.commit()
    return JSONResponse({"ok": True})


@app.post("/scripts-video/generer")
async def generer_script_video(request: Request, db: Session = Depends(obtenir_session)):
    """
    Script face camera pour YouTube dans le ton de Jonathan (voir claude_generation.generer_script_video_youtube),
    enregistre dans l'historique (models.ScriptVideo) ; les sujets deja traites sont transmis a l'IA pour eviter les redites.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)

    donnees = await request.json()
    sujet = (donnees.get("sujet") or "").strip()
    angle = (donnees.get("angle") or "").strip()
    format_script = donnees.get("format") if donnees.get("format") in claude_generation.FORMATS_SCRIPT_VIDEO else claude_generation.FORMAT_SCRIPT_DEFAUT

    try:
        resultat = await run_in_threadpool(
            claude_generation.generer_script_video_youtube, sujet, angle, _sujets_videos_deja_traites(db), format_script,
        )
    except Exception as e:
        return JSONResponse({"erreur": f"Impossible de générer le script : {e}"}, status_code=500)

    enregistrement = models.ScriptVideo(sujet=(sujet or resultat.get("sujet_utilise") or "(sujet libre)")[:300], script=resultat["script"])
    db.add(enregistrement)
    db.commit()
    resultat["id"] = enregistrement.id
    resultat["sujet"] = enregistrement.sujet
    return JSONResponse(resultat)


async def _parametres_suggestions(request: Request):
    """Corps JSON des boutons de suggestions : nombre voulu (4 a 15, 12 par defaut) et sujets deja affiches a ne pas repeter."""
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    try:
        nombre = max(4, min(int(donnees.get("nombre") or 12), 15))
    except (TypeError, ValueError):
        nombre = 12
    deja = [str(x)[:200] for x in (donnees.get("deja") or []) if str(x).strip()][:40]
    return nombre, deja


@app.post("/scripts-video/sujets_tendance")
async def scripts_video_sujets_tendance(request: Request, db: Session = Depends(obtenir_session)):
    """
    Sujets tendance pour une video : toujours la veille SEO local / Google Business (c'est le sujet de la chaine de
    Jonathan), sur un plus grand nombre d'articles que le composeur, sans les sujets deja traites ni deja affiches.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    nombre, deja_affiches = await _parametres_suggestions(request)
    client = _client_marque_personnelle(db)
    deja_traites = (_sujets_deja_traites_client(db, client.id, limite=15) if client else _sujets_videos_deja_traites(db, 15)) + deja_affiches
    try:
        articles = await run_in_threadpool(veille_actualite.rechercher_actualites, 15, 45)
        suggestions = await run_in_threadpool(
            claude_generation.suggerer_sujets_actualite, articles, nombre, deja_traites,
        )
    except Exception as e:
        return JSONResponse({"erreur": f"Echec de la veille : {e}"}, status_code=500)
    return JSONResponse({"suggestions": suggestions})


@app.post("/scripts-video/sujets_evergreen")
async def scripts_video_sujets_evergreen(request: Request, db: Session = Depends(obtenir_session)):
    """Idees evergreen pour une video, ancrees dans le contenu de la fiche de Jonathan si elle existe ; sans les sujets deja traites ni deja affiches."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    nombre, deja_affiches = await _parametres_suggestions(request)
    client = _client_marque_personnelle(db)
    deja_traites = (_sujets_deja_traites_client(db, client.id, limite=15) if client else _sujets_videos_deja_traites(db, 15)) + deja_affiches
    try:
        suggestions = await run_in_threadpool(
            claude_generation.suggerer_sujets_evergreen,
            _contexte_ia_client(client) if client else "", deja_traites, nombre, client.nom if client else "Jonathan Hauët",
        )
    except Exception as e:
        return JSONResponse({"erreur": f"Echec de la generation : {e}"}, status_code=500)
    return JSONResponse({"suggestions": suggestions})


@app.post("/scripts-video/kit")
async def scripts_video_kit(request: Request, db: Session = Depends(obtenir_session)):
    """Declinaisons d'un script (titres, description, tags, Short, posts, concepts de miniature) - voir generer_kit_publication_video."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    donnees = await request.json()
    script = (donnees.get("script") or "").strip()
    if not script:
        return JSONResponse({"erreur": "Générez ou collez d'abord un script."}, status_code=400)
    client = _client_marque_personnelle(db)
    try:
        kit = await run_in_threadpool(
            claude_generation.generer_kit_publication_video, script, bool(client and client.photos_reference),
        )
    except Exception as e:
        return JSONResponse({"erreur": f"Impossible de préparer le kit : {e}"}, status_code=500)

    # Le kit est rattache au script enregistre (id transmis par la page) ; un script colle a la main est enregistre aussi.
    try:
        enregistrement = db.get(models.ScriptVideo, int(donnees.get("script_id") or 0))
    except (TypeError, ValueError):
        enregistrement = None
    if enregistrement:
        enregistrement.script = script
    else:
        enregistrement = models.ScriptVideo(sujet=(donnees.get("sujet") or (kit["titres"][0] if kit["titres"] else "(script collé)"))[:300], script=script)
        db.add(enregistrement)
    enregistrement.kit_json = json.dumps(kit, ensure_ascii=False)
    db.commit()
    kit["script_id"] = enregistrement.id
    return JSONResponse(kit)


async def _fabriquer_miniatures(db: Session, concepts: list) -> dict:
    """Miniatures YouTube des concepts fournis : scene par Gemini avec les photos de reference de la fiche de Jonathan, titre ajoute par la plateforme (voir miniature_youtube.py)."""
    client = _client_marque_personnelle(db)
    images_reference = None
    if client and client.photos_reference:
        images_reference = []
        for photo in client.photos_reference:
            try:
                images_reference.append(_jpeg_normalise(requests.get(photo.image_url, timeout=20).content, 1536))
            except Exception:
                continue
        images_reference = images_reference or None
    couleur = couleur_marque_client(client) if client else ""
    secondaires = couleurs_secondaires_client(client) if client else []

    def fabriquer(concept):
        octets = gemini_images.generer_image(
            concept["scene"].strip(), "16:9", images_reference, False, instruction_personne=INSTRUCTION_MINIATURE,
        )
        final = miniature_youtube.composer(octets, concept.get("texte") or "", couleur or "#1f4e8c", secondaires)
        return {"texte": concept.get("texte") or "", "image": "data:image/jpeg;base64," + base64.b64encode(final).decode()}

    resultats = await asyncio.gather(*(run_in_threadpool(fabriquer, c) for c in concepts), return_exceptions=True)
    miniatures = [r for r in resultats if not isinstance(r, Exception)]
    if not miniatures:
        raise RuntimeError(str(resultats[0]))
    return {"miniatures": miniatures, "avec_personne": bool(images_reference)}


@app.post("/scripts-video/miniatures")
async def scripts_video_miniatures(request: Request, db: Session = Depends(obtenir_session)):
    """Genere les miniatures YouTube (1280x720) des concepts fournis. Renvoie des data URL (pas d'hebergement : on les telecharge depuis la page)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    donnees = await request.json()
    concepts = [c for c in (donnees.get("miniatures") or []) if isinstance(c, dict) and (c.get("scene") or "").strip()][:2]
    if not concepts:
        return JSONResponse({"erreur": "Aucun concept de miniature."}, status_code=400)
    try:
        return JSONResponse(await _fabriquer_miniatures(db, concepts))
    except Exception as e:
        return JSONResponse({"erreur": f"Échec de la génération : {e}"}, status_code=500)


@app.post("/scripts-video/nouvelles-miniatures")
async def scripts_video_nouvelles_miniatures(request: Request, db: Session = Depends(obtenir_session)):
    """
    « Regenerer » : 2 nouveaux concepts, differents de ceux deja proposes (voir claude_generation.generer_concepts_miniatures),
    puis les miniatures correspondantes. Renvoie aussi les concepts, que la page retransmet la fois suivante.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    donnees = await request.json()
    script = (donnees.get("script") or "").strip()
    if not script:
        return JSONResponse({"erreur": "Générez ou collez d'abord un script."}, status_code=400)
    deja = [c for c in (donnees.get("deja") or []) if isinstance(c, dict)][-8:]
    client = _client_marque_personnelle(db)
    try:
        concepts = await run_in_threadpool(
            claude_generation.generer_concepts_miniatures, script, deja, bool(client and client.photos_reference),
        )
        resultat = await _fabriquer_miniatures(db, concepts)
    except Exception as e:
        return JSONResponse({"erreur": f"Échec de la génération : {e}"}, status_code=500)
    resultat["concepts"] = concepts
    return JSONResponse(resultat)


@app.post("/scripts-video/vers-composeur")
async def scripts_video_vers_composeur(request: Request, db: Session = Depends(obtenir_session)):
    """Envoie un texte (post LinkedIn, Google...) dans le composeur multi-reseaux de la fiche de marque personnelle."""
    if not utilisateur_connecte(request):
        return RedirectResponse("/connexion", status_code=303)
    formulaire = await request.form()
    texte = (formulaire.get("texte") or "").strip()[:2500]
    client = _client_marque_personnelle(db)
    if not client or not texte:
        return RedirectResponse("/scripts-video", status_code=303)
    request.session["brouillon_vocal"] = {"client_id": client.id, "texte": texte, "prompt_image": ""}
    return RedirectResponse(f"/publication-multi?client_id={client.id}", status_code=303)


INSTRUCTION_MINIATURE = (
    "The attached photos show one real person (the author) from several angles. Create a bold, eye-catching YouTube "
    "thumbnail background in which THIS SAME PERSON is the main subject, with a recognizable face faithful to the "
    "reference photos (facial features, hair, skin tone, age, build), large, well lit and fully visible, with an "
    "expressive reaction. Photorealistic, high contrast, saturated colors, no legible text anywhere. Scene to depict: "
)


# --- Montage automatique d'une video face camera (voir montage_parole.py) ---

EXTENSIONS_VIDEO_MONTAGE = {"mp4", "mov", "m4v", "webm", "mkv"}


# --- Video motion design (sans tournage) : voir motion_video.py -------------------------------------------------------

@app.get("/video-motion", response_class=HTMLResponse)
def page_video_motion(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    clients = db.query(models.Client).order_by(models.Client.nom).all()
    pistes = db.query(models.PisteMusicale).order_by(models.PisteMusicale.nom).all()
    return templates.TemplateResponse(request, "video_motion.html", {"page_actuelle": "video_motion", "clients": clients, "charte": charte_montage.lire(db), "pistes": pistes, "voix_off_choix": synthese_vocale.VOIX, "genres_voix": synthese_vocale.GENRES_VOIX,
        "voix_defaut": synthese_vocale.VOIX_DEFAUT, "voix_personnage_defaut": synthese_vocale.VOIX_PERSONNAGE_DEFAUT, "personnage_bd": _personnage_bd_existe(db), "banque_active": banque_images.configuree()})


def _durees_extraits(donnees: dict) -> list:
    """Durees (secondes) des extraits video choisis dans la page, pour que l'IA les place dans le scenario."""
    durees = []
    for valeur in (donnees.get("durees_videos") or [])[:6]:
        try:
            durees.append(round(max(0.5, min(float(valeur), motion_extraits.DUREE_MAX_EXTRAIT)), 1))
        except (TypeError, ValueError):
            continue
    return durees


def _photos_ambiance(donnees: dict, nb_photos: int) -> list:
    """Numeros (a partir de 1) des photos choisies qui viennent de la banque d'images : ce ne sont pas des realisations du client."""
    numeros = set()
    for valeur in donnees.get("photos_ambiance") or []:
        try:
            if 1 <= int(valeur) <= nb_photos:
                numeros.add(int(valeur))
        except (TypeError, ValueError):
            pass
    return sorted(numeros)


@app.get("/video-motion/banque/recherche")
async def video_motion_banque_recherche(request: Request, q: str = "", page: int = 1, orientation: str = ""):
    """Recherche dans la banque d'images libres de droits (Pixabay) : {"photos": [...], "suivante": bool}. Sans cle ou sans mot cherche : liste vide, jamais une erreur serveur."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    if not banque_images.configuree():
        return JSONResponse({"photos": [], "suivante": False, "erreur": "Banque d'images non configurée (PIXABAY_API_KEY)."})
    if not q.strip():
        return JSONResponse({"photos": [], "suivante": False})
    try:
        return JSONResponse(await run_in_threadpool(banque_images.rechercher, q, page, orientation))
    except banque_images.ErreurBanque as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=502)


@app.post("/video-motion/banque/importer")
async def video_motion_banque_importer(request: Request):
    """Telecharge la photo choisie dans la banque et la garde comme une image importee. Corps : id. Reponse : id de l'import, photographe, lien."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    try:
        octets, infos = await run_in_threadpool(banque_images.telecharger, donnees.get("id") if isinstance(donnees, dict) else None)
        identifiant = motion_video.enregistrer_import(octets)
    except (banque_images.ErreurBanque, motion_video.ErreurMotion) as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=502 if isinstance(erreur, banque_images.ErreurBanque) else 400)
    return JSONResponse({"id": identifiant, **infos})


@app.post("/video-motion/scenario")
async def video_motion_scenario(request: Request, db: Session = Depends(obtenir_session)):
    """Scenario ecrit par l'IA a partir du brief (et du contenu du site du client choisi). Corps : nom, ville, brief, faits, ton, duree, client_id."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    nom = str(donnees.get("nom") or "").strip()
    contenu_site = ""
    try:
        client = db.get(models.Client, int(donnees.get("client_id") or 0))
    except (TypeError, ValueError):
        client = None
    if client:
        nom = nom or client.nom
        contenu_site = _texte_site_client(client)
    if not nom and not str(donnees.get("brief") or "").strip():
        return JSONResponse({"erreur": "Indiquez le nom de l'entreprise ou ce que la vidéo doit faire passer."}, status_code=400)
    try:
        nb_photos = max(0, min(int(donnees.get("nb_photos") or 0), 12))
    except (TypeError, ValueError):
        nb_photos = 0
    modele = donnees.get("modele") if (donnees.get("modele") in claude_generation.MODELES_MOTION or donnees.get("modele") in claude_generation.MODELES_YOUTUBE) else "libre"
    if modele in claude_generation.MODELES_MOTION and nb_photos < claude_generation.MODELES_MOTION[modele]["photos_min"]:
        return JSONResponse({"erreur": "Choisissez d'abord " + ("2 photos : la 1re sera l'avant, la 2e l'après." if modele == "avant_apres" else "au moins 1 photo du chantier.")}, status_code=400)
    ambiance = _photos_ambiance(donnees, nb_photos)
    vignettes = await run_in_threadpool(_vignettes_photos_choisies, donnees, nb_photos) if nb_photos and modele not in claude_generation.MODELES_MOTION else []       # l'IA regarde les photos
    if modele in claude_generation.MODELES_MOTION and ambiance:
        imposees = {1, 2} if modele == "avant_apres" else set(range(1, min(nb_photos, 3) + 1))
        if imposees & set(ambiance):
            return JSONResponse({"erreur": "Les photos de banque d'images ne peuvent pas servir d'avant/après ni de réalisation : choisissez d'abord les photos du chantier."}, status_code=400)
    try:
        resultat = await run_in_threadpool(
            claude_generation.generer_scenario_motion, nom, str(donnees.get("ville") or ""), str(donnees.get("brief") or ""), str(donnees.get("faits") or ""),
            contenu_site, str(donnees.get("ton") or "dynamique"), donnees.get("duree") or 30, nb_photos, bool(donnees.get("avec_logo")), modele,
            **({"style": "google"} if donnees.get("style") == "google" else {}), **({"voix_off": True} if donnees.get("voix_off") else {}),
            **({"photos_ambiance": ambiance} if ambiance else {}), **({"videos": _durees_extraits(donnees)} if _durees_extraits(donnees) else {}),
            **({"vignettes": vignettes} if vignettes else {}))
    except Exception as erreur:
        return JSONResponse({"erreur": f"Impossible d'écrire le scénario : {erreur}"}, status_code=500)
    return JSONResponse(resultat)


def _vignettes_photos_choisies(donnees: dict, nb_photos: int) -> list:
    """Photos choisies dans la page (corps : images, comme pour le rendu) en petites vignettes JPEG base64, DANS L'ORDRE de leurs numeros, pour que l'IA les regarde. [] si illisibles."""
    sources = []
    for brut in (donnees.get("images") or [])[:12]:
        if isinstance(brut, dict) and brut.get("type") == "google" and isinstance(brut.get("url"), str):
            sources.append(("google", brut["url"]))
        elif isinstance(brut, dict) and brut.get("type") == "import" and isinstance(brut.get("id"), str):
            sources.append(("import", brut["id"]))
    if len(sources) != nb_photos:                         # numerotation incertaine : mieux vaut ne rien montrer qu'un mauvais numero
        return []
    try:
        images, _ = motion_video.charger_medias(sources, None, True)
    except Exception:
        return []
    vignettes = []
    for image in images:
        petite = image.convert("RGB")
        petite.thumbnail((512, 512))
        tampon = io.BytesIO()
        petite.save(tampon, "JPEG", quality=75)
        vignettes.append(base64.b64encode(tampon.getvalue()).decode())
    return vignettes


def _texte_site_client(client) -> str:
    """Contenu du site d'un client pour le motion design : le champ « contenu du site », sinon sa base de connaissances (site importe, documents)."""
    if (client.contenu_site or "").strip():
        return client.contenu_site
    return "\n\n".join(f"--- {d.nom_fichier} ---\n{d.texte_extrait}" for d in client.documents_connaissance if (d.texte_extrait or "").strip())


async def _client_et_site(request: Request, db: Session):
    """(client, contenu du site, reponse d'erreur) pour les boutons de suggestion de la video motion design."""
    if not utilisateur_connecte(request):
        return None, "", JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401), {}
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    donnees = donnees if isinstance(donnees, dict) else {}
    try:
        client = db.get(models.Client, int(donnees.get("client_id") or 0))
    except (TypeError, ValueError):
        client = None
    contenu = _texte_site_client(client) if client else ""
    if not contenu.strip():
        return client, "", JSONResponse({"erreur": "Choisissez un client dont le contenu du site est enregistré.", "site_manquant": bool(client),
                                         "site_suggere": (client.site_web or "") if client else ""}, status_code=400), donnees
    return client, contenu, None, donnees


MAX_SUJETS_MEMORISES = 150             # sujets de videos deja faits ou ecartes, par client (les plus anciens sortent)


def _sujets_motion(profil) -> list:
    try:
        return [str(x) for x in json.loads(profil.sujets_deja or "[]")] if profil else []
    except ValueError:
        return []


def _resume_fiche_pour_idees(db: Session, client, infos_sortie: dict = None) -> str:
    """
    Ce que la fiche Google du client dit de lui (categories, description, services, ville, note, avis recents), pour trouver des idees de videos ; "" sinon.
    infos_sortie (facultatif) recoit l'adresse du site indiquee sur la fiche (cle « site »).
    """
    if not (client.compte_google_id and client.location_id):
        return ""
    try:
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
        if not identifiants:
            return ""
        infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
    except Exception:
        return ""
    if infos_sortie is not None:
        infos_sortie["site"] = infos.get("websiteUri", "") or ""
    lignes = []
    categories = infos.get("categories") or {}
    noms = [(categories.get("primaryCategory") or {}).get("displayName", "")] + [c.get("displayName", "") for c in categories.get("additionalCategories") or []]
    if any(noms):
        lignes.append("Catégories : " + ", ".join(n for n in noms if n))
    ville = (infos.get("storefrontAddress") or {}).get("locality", "")
    if ville:
        lignes.append(f"Ville : {ville}")
    description = ((infos.get("profile") or {}).get("description") or "").strip()
    if description:
        lignes.append(f"Description : {description[:1200]}")
    services = []
    for service in infos.get("serviceItems") or []:
        libre = ((service.get("freeFormServiceItem") or {}).get("label") or {}).get("displayName", "")
        structure = (service.get("structuredServiceItem") or {}).get("description", "") or (service.get("structuredServiceItem") or {}).get("serviceTypeId", "").replace("job_type_id:", "").replace("_", " ")
        if libre or structure:
            services.append(libre or structure)
    if services:
        lignes.append("Services : " + ", ".join(services[:25]))
    try:
        avis = google_reviews.resume_avis_fiche(identifiants, client.account_id, client.location_id) if client.account_id else {}
    except Exception:
        avis = {}
    if avis.get("total"):
        note = f"{float(avis['note']):.1f}".replace(".", ",") if avis.get("note") else ""
        lignes.append(f"Note Google : {note} sur 5 ({avis['total']} avis)" if note else f"{avis['total']} avis Google")
    for a in (avis.get("avis") or [])[:8]:
        if a.get("note", 0) >= 4:
            lignes.append(f"Avis de {a['auteur'] or 'un client'} ({a['note']}/5) : « {a['texte'][:300]} »")
    return "\n".join(lignes)


@app.post("/video-motion/idees")
async def video_motion_idees(request: Request, db: Session = Depends(obtenir_session)):
    """
    Idees de videos pour un client, tirees de son site ET de sa fiche Google, sans les sujets deja faits ou ecartes (memorises par client, voir
    /video-motion/idees/memoriser) ni ceux deja affiches. Corps : client_id, deja (idees deja affichees). Renvoie idees et deja_traites (nombre de sujets memorises).
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
        client = db.get(models.Client, int((donnees or {}).get("client_id") or 0))
    except Exception:
        donnees, client = {}, None
    if not client:
        return JSONResponse({"erreur": "Choisissez d'abord un client."}, status_code=400)
    affichees = [str(x)[:120] for x in (donnees.get("deja") or []) if str(x).strip()][:30]
    memorises = _sujets_motion(db.query(models.ProfilVideoClient).filter_by(client_id=client.id).first())
    infos_fiche = {}
    fiche = await run_in_threadpool(_resume_fiche_pour_idees, db, client, infos_fiche)
    site_manquant = not _texte_site_client(client).strip()
    site_suggere = (client.site_web or "").strip() or infos_fiche.get("site", "")
    contenu = "" if site_manquant else _contexte_ia_client(client)
    if not contenu.strip() and not fiche:
        return JSONResponse({"erreur": "Le site de ce client n'est pas encore enregistré : indiquez son adresse ci-dessous pour que je le lise.", "site_manquant": True,
                             "site_suggere": site_suggere}, status_code=400)
    try:
        idees = await run_in_threadpool(claude_generation.suggerer_idees_video_motion, client.nom, contenu, memorises[-80:] + affichees, 6, fiche)
    except Exception as e:
        return JSONResponse({"erreur": f"Impossible de proposer des idées : {e}"}, status_code=500)
    return JSONResponse({"idees": idees, "deja_traites": len(memorises), "sources": ("son site et sa fiche Google" if fiche and contenu.strip() else "sa fiche Google" if fiche else "son site"),
                         "site_manquant": site_manquant, "site_suggere": site_suggere})


@app.post("/video-motion/site")
async def video_motion_site(request: Request, db: Session = Depends(obtenir_session)):
    """
    Lit le site d'un client a partir de l'adresse donnee dans la page (jusqu'a 2 minutes) et l'enregistre dans sa base de connaissances (voir
    _importer_site_dans_base) : idees, faits et scenarios s'en servent ensuite, comme les autres outils de la plateforme. Corps : client_id, adresse.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
        client = db.get(models.Client, int((donnees or {}).get("client_id") or 0))
    except Exception:
        donnees, client = {}, None
    adresse = str((donnees or {}).get("adresse") or "").strip()[:300]
    if not client:
        return JSONResponse({"erreur": "Choisissez d'abord un client."}, status_code=400)
    if not adresse:
        return JSONResponse({"erreur": "Indiquez l'adresse du site (par exemple https://www.exemple.fr)."}, status_code=400)
    try:
        resultat = await run_in_threadpool(_importer_site_dans_base, db, client, adresse)
    except RuntimeError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    return JSONResponse({"pages": len(resultat.get("pages") or []), "avertissement": resultat.get("avertissement") or "", "site": client.site_web or adresse})


@app.post("/video-motion/idees/memoriser")
async def video_motion_idees_memoriser(request: Request, db: Session = Depends(obtenir_session)):
    """Retient un sujet fait (« choisie ») ou ecarte (« ecartee ») pour ce client : il ne sera plus propose. Corps : client_id, titre, oublier (vrai : le retire)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
        client = db.get(models.Client, int((donnees or {}).get("client_id") or 0))
    except Exception:
        donnees, client = {}, None
    titre = " ".join(str((donnees or {}).get("titre") or "").split())[:120]
    if not client or not titre:
        return JSONResponse({"erreur": "Client ou sujet manquant."}, status_code=400)
    profil = db.query(models.ProfilVideoClient).filter_by(client_id=client.id).first()
    if not profil:
        profil = models.ProfilVideoClient(client_id=client.id, sujets_deja="[]")
        db.add(profil)
    sujets = [s for s in _sujets_motion(profil) if s.lower() != titre.lower()]
    if not donnees.get("oublier"):
        sujets.append(titre)
    profil.sujets_deja = json.dumps(sujets[-MAX_SUJETS_MEMORISES:], ensure_ascii=False)
    db.commit()
    return JSONResponse({"sujets": sujets[-MAX_SUJETS_MEMORISES:]})


@app.get("/video-motion/idees/sujets/{client_id}")
def video_motion_idees_sujets(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Sujets deja faits ou ecartes pour ce client (du plus recent au plus ancien)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    return JSONResponse({"sujets": list(reversed(_sujets_motion(db.query(models.ProfilVideoClient).filter_by(client_id=client_id).first())))})


@app.post("/video-motion/idees-actualite")
async def video_motion_idees_actualite(request: Request, db: Session = Depends(obtenir_session)):
    """
    Idees de videos tirees de l'actualite recente (meme veille que les sujets tendance du composeur : SEO local et Google, ou l'actualite du metier du client choisi).
    Corps : client_id (facultatif : sans client, actualite du SEO local), deja (idees deja affichees). Les faits sont a verifier : chaque idee garde son article source.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    donnees = donnees if isinstance(donnees, dict) else {}
    try:
        client = db.get(models.Client, int(donnees.get("client_id") or 0))
    except (TypeError, ValueError):
        client = None
    deja = [str(x)[:120] for x in (donnees.get("deja") or []) if str(x).strip()][:20]
    nom_metier, themes = "", []
    try:
        if client:
            await run_in_threadpool(_determiner_veille_client, db, client)
            if client.veille_type == "metier":
                nom_metier, themes = client.nom, _themes_actualite_client(client)
        if nom_metier:
            articles = await run_in_threadpool(veille_actualite.rechercher_actualites_metier, themes)
        else:
            articles = await run_in_threadpool(veille_actualite.rechercher_actualites)
        articles_lus = await run_in_threadpool(veille_actualite.lire_articles, articles, 12)          # l'IA lit les articles en entier : jamais de simple titre
        if not articles_lus:
            return JSONResponse({"erreur": "Aucun article n'a pu être lu en entier pour le moment (sites bloqués ou illisibles) : réessayez dans quelques minutes."}, status_code=502)
        idees = await run_in_threadpool(claude_generation.idees_video_depuis_actualite, articles_lus, nom_metier, deja, 5)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Impossible de proposer des idées d'actualité : {str(erreur)[:200]}"}, status_code=500)
    for idee in idees:                                           # faits a verifier, repris dans « Faits verifies » avec l'article source
        idee["faits"] = f"Actualité : {idee['titre_article']} ({idee['source'] or 'source inconnue'})" + "".join(f"\n- {fait}" for fait in idee.get("faits") or [])
    return JSONResponse({"idees": idees, "veille": "metier" if nom_metier else "seo", "articles_lus": len(articles_lus)})


@app.post("/video-motion/faits")
async def video_motion_faits(request: Request, db: Session = Depends(obtenir_session)):
    """Faits verifiables ecrits sur le site du client (a relire par l'utilisateur avant de generer le scenario). Corps : client_id."""
    client, contenu, erreur, _ = await _client_et_site(request, db)
    if erreur:
        return erreur
    try:
        faits = await run_in_threadpool(claude_generation.extraire_faits_site, client.nom, contenu)
    except Exception as e:
        return JSONResponse({"erreur": f"Impossible de relever les faits : {e}"}, status_code=500)
    return JSONResponse({"faits": faits})


_COULEUR_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _profil_video_en_dict(profil) -> dict:
    return {"couleur_principale": profil.couleur_principale or "", "couleur_secondaire": profil.couleur_secondaire or "", "nom_affiche": profil.nom_affiche or "",
            "ville": profil.ville or "", "ton": profil.ton or "", "format_video": profil.format_video or "", "avec_logo": bool(profil.avec_logo)}


@app.get("/video-motion/profil/{client_id}")
def video_motion_profil(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Reglages enregistres des videos de ce client (ou null), pour pre-remplir la page."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    if not db.get(models.Client, client_id):
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    profil = db.query(models.ProfilVideoClient).filter_by(client_id=client_id).first()
    client = db.get(models.Client, client_id)
    charte = _charte_client(db, client)
    return JSONResponse({"profil": _profil_video_en_dict(profil) if profil else None, "defauts": charte_montage.lire(db),
                         "charte": {"couleur_principale": charte["principale"], "couleur_secondaire": charte["secondaires"][0] if charte["secondaires"] else "", "nom": charte["nom"],
                                    "police_titres": charte["police_titres"], "police_texte": charte["police_texte"]}})


@app.post("/video-motion/profil/{client_id}")
async def video_motion_profil_enregistrer(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Enregistre les reglages des videos de ce client : couleurs, nom, ville, ton, format, logo (les valeurs invalides sont ignorees)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    if not db.get(models.Client, client_id):
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    donnees = donnees if isinstance(donnees, dict) else {}
    profil = db.query(models.ProfilVideoClient).filter_by(client_id=client_id).first() or models.ProfilVideoClient(client_id=client_id, sujets_deja="[]")
    profil.couleur_principale = donnees["couleur1"].lower() if isinstance(donnees.get("couleur1"), str) and _COULEUR_HEX.match(donnees["couleur1"]) else ""
    profil.couleur_secondaire = donnees["couleur2"].lower() if isinstance(donnees.get("couleur2"), str) and _COULEUR_HEX.match(donnees["couleur2"]) else ""
    profil.nom_affiche = " ".join(str(donnees.get("nom") or "").split())[:80]
    profil.ville = " ".join(str(donnees.get("ville") or "").split())[:60]
    profil.ton = donnees["ton"] if donnees.get("ton") in claude_generation.TONS_MOTION else ""
    profil.format_video = donnees["format"] if donnees.get("format") in motion_video.FORMATS else ""
    profil.avec_logo = bool(donnees.get("avec_logo", True))
    profil.maj_le = datetime.utcnow()
    db.add(profil)
    db.commit()
    return JSONResponse({"ok": True, "profil": _profil_video_en_dict(profil)})


@app.post("/video-motion/serie")
async def video_motion_serie(request: Request, db: Session = Depends(obtenir_session)):
    """
    Serie de videos (« les videos du mois ») : N idees DIFFERENTES tirees du site du client (en excluant celles des series precedentes), puis un scenario
    par idee, ecrits en parallele. Corps : client_id, nom, ville, faits, ton, duree, nb_videos (2 a 6), nb_photos, avec_logo.
    """
    client, contenu, erreur, donnees = await _client_et_site(request, db)
    if erreur:
        return erreur
    try:
        nombre = max(2, min(int(donnees.get("nb_videos") or 4), 6))
        nb_photos = max(0, min(int(donnees.get("nb_photos") or 0), 12))
    except (TypeError, ValueError):
        nombre, nb_photos = 4, 0
    profil = db.query(models.ProfilVideoClient).filter_by(client_id=client.id).first()
    try:
        deja = [str(x) for x in json.loads(profil.sujets_deja or "[]")] if profil else []
    except ValueError:
        deja = []
    nom, ville = str(donnees.get("nom") or client.nom).strip(), str(donnees.get("ville") or "").strip()
    faits, ton, duree, avec_logo = str(donnees.get("faits") or ""), str(donnees.get("ton") or "dynamique"), donnees.get("duree") or 30, bool(donnees.get("avec_logo"))
    ambiance = _photos_ambiance(donnees, nb_photos)
    try:
        idees = await run_in_threadpool(claude_generation.suggerer_idees_video_motion, client.nom, contenu, deja[-80:], nombre)
    except Exception as e:
        return JSONResponse({"erreur": f"Impossible de proposer des idées : {e}"}, status_code=502)

    def ecrire(idee):
        try:
            resultat = claude_generation.generer_scenario_motion(nom, ville, f"{idee['titre']} : {idee['brief']}", faits, contenu, ton, duree, nb_photos, avec_logo, "libre",
                                                                 **({"photos_ambiance": ambiance} if ambiance else {}))
            return {**resultat, "idee": idee}
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=3) as groupe:
        resultats = list(await run_in_threadpool(lambda: list(groupe.map(ecrire, idees[:nombre]))))
    videos = [r for r in resultats if r]
    if not videos:
        return JSONResponse({"erreur": "Aucun scénario n'a pu être écrit : réessayez dans un instant."}, status_code=502)
    if not profil:
        profil = models.ProfilVideoClient(client_id=client.id, sujets_deja="[]")
    profil.sujets_deja = json.dumps((deja + [v["idee"]["titre"] for v in videos])[-MAX_SUJETS_MEMORISES:], ensure_ascii=False)
    db.add(profil)
    db.commit()
    return JSONResponse({"videos": videos, "echecs": len(resultats) - len(videos)})


def _archiver_creation(db: Session, client_id, genre: str, titre: str, urls, **autres) -> None:
    """Garde une trace de ce qui vient d'etre cree (archive par client, voir creations.py). Jamais bloquant : une erreur ici ne doit pas faire echouer la creation."""
    try:
        creations.enregistrer(db, client_id, genre, titre, urls if isinstance(urls, list) else [urls], **autres)
    except Exception:
        db.rollback()


@app.get("/creations", response_class=HTMLResponse)
def page_creations(request: Request, client_id: int = None, genre: str = "", db: Session = Depends(obtenir_session)):
    """Archive des creations (videos, visuels, carrousels) et des scripts video, par client."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    clients = db.query(models.Client).order_by(models.Client.favori_publication_multi.desc(), models.Client.nom).all()
    noms = {c.id: c.nom for c in clients}
    requete = db.query(models.Creation)
    if client_id:
        requete = requete.filter(models.Creation.client_id == client_id)
    if genre in creations.GENRES:
        requete = requete.filter(models.Creation.genre == genre)
    elements = [] if genre == "script" else [creations.en_dict(c) for c in requete.order_by(models.Creation.cree_le.desc(), models.Creation.id.desc()).limit(300).all()]
    for element in elements:
        element["client_nom"] = noms.get(element["client_id"], "Sans client")
    personnel = _client_marque_personnelle(db)
    scripts_concernes = (not client_id or (personnel is not None and personnel.id == client_id)) and (not genre or genre == "script")
    scripts = db.query(models.ScriptVideo).order_by(models.ScriptVideo.cree_le.desc()).limit(100).all() if scripts_concernes else []
    mois = creations.mois_conservation(db)
    reglage = db.query(models.ParametreArchive).first()
    a_supprimer, protegees = creations.a_purger(db, mois)
    return templates.TemplateResponse(request, "creations.html", {
        "page_actuelle": "creations", "clients": clients, "elements": elements, "scripts": scripts, "client_id": client_id, "genre": genre, "genres": creations.GENRES,
        "mois": mois, "choix_conservation": creations.CHOIX_CONSERVATION, "nb_a_supprimer": len(a_supprimer), "nb_protegees": protegees,
        "derniere_purge": reglage.derniere_purge.strftime("%d/%m/%Y") if reglage and reglage.derniere_purge else "", "derniere_purge_nombre": reglage.derniere_purge_nombre if reglage else 0,
    })


@app.post("/creations/reglages")
async def creations_reglages(request: Request, db: Session = Depends(obtenir_session)):
    """Duree de conservation des creations avant suppression automatique (0 = jamais). Corps : mois."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        corps = await request.json()
        mois = creations.enregistrer_reglage(db, corps.get("mois"))
    except (ValueError, AttributeError):
        return JSONResponse({"erreur": "Durée invalide."}, status_code=400)
    a_supprimer, protegees = creations.a_purger(db, mois)
    return JSONResponse({"ok": True, "mois": mois, "a_supprimer": len(a_supprimer), "protegees": protegees})


@app.post("/creations/purger")
def creations_purger_maintenant(request: Request, db: Session = Depends(obtenir_session)):
    """Lance tout de suite la suppression des anciennes creations (selon la duree choisie)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    mois = creations.mois_conservation(db)
    if not mois:
        return JSONResponse({"erreur": "La suppression automatique est désactivée (durée : jamais)."}, status_code=400)
    return JSONResponse({"ok": True, **creations.purger(db, mois)})


@app.post("/creations/{creation_id}/epingler")
def creations_epingler(creation_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Epingle (ou desepingle) une creation : une creation epinglee n'est jamais supprimee automatiquement."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    ligne = db.get(models.Creation, creation_id)
    if not ligne:
        return JSONResponse({"erreur": "Création introuvable."}, status_code=404)
    ligne.epingle = not bool(ligne.epingle)
    db.commit()
    return JSONResponse({"ok": True, "epingle": ligne.epingle})


@app.post("/creations/{creation_id}/supprimer")
def creations_supprimer(creation_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Retire la creation de l'archive et supprime ses fichiers sur l'hebergement OVH."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    ligne = db.get(models.Creation, creation_id)
    if not ligne:
        return JSONResponse({"erreur": "Création introuvable."}, status_code=404)
    return JSONResponse({"ok": True, "fichiers": creations.supprimer(db, ligne)})


@app.post("/creations/{creation_id}/client")
async def creations_attribuer_client(creation_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Rattache une creation archivee « sans client » (ou la change de client). Corps : client_id."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    ligne = db.get(models.Creation, creation_id)
    if not ligne:
        return JSONResponse({"erreur": "Création introuvable."}, status_code=404)
    try:
        corps = await request.json()
        client = db.get(models.Client, int(corps.get("client_id")))
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    ligne.client_id = client.id
    db.commit()
    return JSONResponse({"ok": True, "client": client.nom})


@app.post("/creations/{creation_id}/composeur")
async def creations_vers_composeur(creation_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Republie : ouvre le composeur multi-reseaux du client avec le fichier (video ou 1re image) et le texte d'origine. Corps : client_id (facultatif)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    ligne = db.get(models.Creation, creation_id)
    if not ligne:
        return JSONResponse({"erreur": "Création introuvable."}, status_code=404)
    try:
        corps = await request.json()
    except Exception:
        corps = {}
    corps = corps if isinstance(corps, dict) else {}
    try:
        client = db.get(models.Client, int(corps.get("client_id") or ligne.client_id or 0))
    except (TypeError, ValueError):
        client = None
    if not client:
        return JSONResponse({"erreur": "Choisissez la fiche pour laquelle publier."}, status_code=400)
    element = creations.en_dict(ligne)
    brouillon = {"client_id": client.id, "texte": str(element["meta"].get("legende") or element["titre"])[:3000]}
    brouillon["video_url" if ligne.genre == "video" else "image_url"] = element["urls"][0]
    request.session["brouillon_vocal"] = brouillon
    return JSONResponse({"url": f"/publication-multi?client_id={client.id}"})


@app.get("/video-motion/photos/{client_id}")
def video_motion_photos(client_id: int, request: Request, page: str = "", db: Session = Depends(obtenir_session)):
    """
    Photos de la fiche Google du client (pour les scenes photo) et son logo, par pages de 36 : `page` est le jeton renvoye (« suivante ») pour
    afficher la suite. Jamais bloquant : sans compte Google valide, listes vides.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    resultat = {"photos": [], "videos": [], "logo": "", "avertissement": "", "suivante": ""}
    if not page:                                   # le logo n'est lu qu'avec la premiere page
        try:
            resultat["logo"] = _logo_page_client(db, client)
        except Exception:
            pass
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id) if client.compte_google_id else None
    if not (client.account_id and client.location_id and identifiants):
        resultat["avertissement"] = "Pas de fiche Google reliée à ce client : importez vos propres images."
        return JSONResponse(resultat)
    try:
        photos, suivante = google_business.lister_photos_page(identifiants, client.account_id, client.location_id, page or None, 36)
        resultat["suivante"] = suivante or ""
        resultat["photos"] = [{"url": p["url"], "miniature": p["miniature"] or p["url"], "categorie": p["categorie"]} for p in photos
                              if p["categorie"] not in ("LOGO", "COVER", "PROFILE") and p.get("format") != "VIDEO"]
        resultat["videos"] = [{"url": p["url"], "miniature": p["miniature"] or p["url"]} for p in photos if p.get("format") == "VIDEO"]
    except Exception as erreur:
        resultat["avertissement"] = f"Photos de la fiche illisibles pour le moment : {erreur}"
    return JSONResponse(resultat)


@app.post("/video-motion/televerser")
async def video_motion_televerser(request: Request, fichier: UploadFile = File(...)):
    """Image importee depuis l'ordinateur (une par appel) : gardee en memoire jusqu'a la generation de la video."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    octets = await fichier.read(motion_video.TAILLE_MAX_IMAGE + 1)
    try:
        identifiant = motion_video.enregistrer_import(octets)
    except motion_video.ErreurMotion as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    return JSONResponse({"id": identifiant})


@app.post("/video-motion/televerser-video")
async def video_motion_televerser_video(request: Request, fichier: UploadFile = File(...)):
    """Video importee depuis l'ordinateur pour une scene « extrait video » : ecrite sur le disque du serveur (quelques heures), puis controlee."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    temporaire = tempfile.NamedTemporaryFile(prefix="extrait_", suffix=os.path.splitext(fichier.filename or "")[1][:6] or ".mp4", delete=False)
    try:
        total = 0
        with temporaire:
            while True:
                morceau = await fichier.read(1024 * 1024)
                if not morceau:
                    break
                total += len(morceau)
                if total > motion_extraits.TAILLE_MAX:
                    return JSONResponse({"erreur": "Vidéo trop lourde (400 Mo au plus)."}, status_code=400)
                temporaire.write(morceau)
        resultat = await run_in_threadpool(motion_extraits.enregistrer, temporaire.name, fichier.filename or "")
    except motion_extraits.ErreurExtrait as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    finally:
        if os.path.exists(temporaire.name):
            try:
                os.remove(temporaire.name)
            except OSError:
                pass
    return JSONResponse(resultat)


@app.post("/video-motion/importer-video-fiche")
async def video_motion_importer_video_fiche(request: Request):
    """Video de la fiche Google du client (adresse renvoyee par /video-motion/photos) : le fichier d'origine est recupere pour en garder un extrait."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
        resultat = await run_in_threadpool(motion_extraits.importer_fiche, str(donnees.get("url") or ""))
    except motion_extraits.ErreurExtrait as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except (ValueError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    return JSONResponse(resultat)


@app.get("/video-motion/extrait/{identifiant}")
def video_motion_extrait(identifiant: str, request: Request):
    """La video importee, pour la relire et choisir le debut et la fin de l'extrait dans la page (lecture par morceaux)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    chemin = motion_extraits.chemin(identifiant)
    if not chemin:
        return JSONResponse({"erreur": "Vidéo expirée : importez-la de nouveau."}, status_code=404)
    return FileResponse(chemin, media_type="video/webm" if chemin.endswith(".webm") else "video/mp4")


def _extraits_manquants(scenes: list, videos: list) -> list:
    """Numeros des extraits video que des scenes demandent et que le serveur n'a plus (importes avant un redemarrage, ou trop anciens)."""
    manquants = []
    for scene in scenes:
        numero = scene.get("video") if scene.get("type") == "video" else None
        if numero and not (1 <= numero <= len(videos) and videos[numero - 1]) and numero not in manquants:
            manquants.append(numero)
    return manquants


def _message_extraits_manquants(numeros: list) -> str:
    noms = ", ".join(f"n°{n}" for n in numeros)
    return (f"L'extrait vidéo {noms} n'est plus sur le serveur (les vidéos importées sont gardées 6 heures et perdues à chaque mise à jour de la plateforme) : "
            "retirez-le puis réimportez la vidéo avant de générer.")


@app.get("/video-motion/extrait/{identifiant}/existe")
def video_motion_extrait_existe(identifiant: str, request: Request):
    """La video importee est-elle toujours sur le serveur ? (la page le verifie avant de generer)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    return JSONResponse({"existe": bool(motion_extraits.chemin(identifiant))})


def _extraits_demandes(donnees: dict) -> list:
    """Extraits choisis dans la page (dans l'ordre de leurs numeros) : morceaux prets pour le rendu ; None pour un extrait expire (numerotation gardee)."""
    resultat = []
    for brut in (donnees.get("videos") or [])[:12]:
        if not isinstance(brut, dict):
            resultat.append(None)
            continue
        resultat.append(motion_extraits.extrait(str(brut.get("id") or ""), brut.get("debut"), brut.get("fin"), bool(brut.get("son")), brut.get("vitesse") or 1.0,
                                                str(brut.get("cadrage") or "remplir"), brut.get("annotations") if isinstance(brut.get("annotations"), list) else None))
    return resultat


@app.post("/video-motion/voix-perso")
async def video_motion_voix_perso(request: Request, fichier: UploadFile = File(...)):
    """Voix enregistree par l'utilisateur pour une scene (micro de la page ou fichier audio) : convertie, mesuree et transcrite pour les sous-titres."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    temporaire = tempfile.NamedTemporaryFile(prefix="voix_", suffix=os.path.splitext(fichier.filename or "")[1][:6] or ".webm", delete=False)
    try:
        with temporaire:
            octets = await fichier.read(60 * 1024 * 1024 + 1)
            if len(octets) > 60 * 1024 * 1024:
                return JSONResponse({"erreur": "Enregistrement trop lourd."}, status_code=400)
            temporaire.write(octets)
        resultat = await run_in_threadpool(motion_extraits.enregistrer_voix, temporaire.name)
    except motion_extraits.ErreurExtrait as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    finally:
        try:
            os.remove(temporaire.name)
        except OSError:
            pass
    return JSONResponse(resultat)


@app.get("/video-motion/voix-perso/{identifiant}")
def video_motion_voix_perso_ecouter(identifiant: str, request: Request):
    """Reecouter une voix enregistree."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    voix = motion_extraits.voix(identifiant)
    if not voix:
        return JSONResponse({"erreur": "Enregistrement expiré : enregistrez-le de nouveau."}, status_code=404)
    return FileResponse(voix[0], media_type="audio/mpeg")


@app.post("/video-motion/apercu-scene")
async def video_motion_apercu_scene(request: Request, db: Session = Depends(obtenir_session)):
    """Apercu d'une scene (3 images) pour la relire avant de generer la video. Corps : comme /video-motion/rendre, plus index (numero de la scene, a partir de 0)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    format_video = donnees.get("format") if donnees.get("format") in motion_video.FORMATS else "vertical"
    scenario = {"scenes": donnees.get("scenes") or [], "transition": donnees.get("transition"), "illustrations": donnees.get("illustrations"),
                **{cle: donnees.get(cle) for cle in ("direction", "rythme", "anim_texte") if isinstance(donnees.get(cle), str)},
                **({"focales": donnees["focales"]} if isinstance(donnees.get("focales"), dict) else {})}
    scenes_valides = motion_video.nettoyer_scenario(scenario)
    try:
        index = int(donnees.get("index"))
    except (TypeError, ValueError):
        return JSONResponse({"erreur": "Scène introuvable."}, status_code=400)
    if not 0 <= index < len(scenes_valides):
        return JSONResponse({"erreur": "Scène introuvable."}, status_code=400)
    charte = charte_montage.nettoyer({**charte_montage.lire(db), **{k: v for k, v in (("principale", donnees.get("couleur1")), ("secondaire", donnees.get("couleur2"))) if isinstance(v, str)}})
    sources_images = []
    for brut in (donnees.get("images") or [])[:12]:
        if isinstance(brut, dict) and brut.get("type") == "google" and isinstance(brut.get("url"), str):
            sources_images.append(("google", brut["url"]))
        elif isinstance(brut, dict) and brut.get("type") == "import" and isinstance(brut.get("id"), str):
            sources_images.append(("import", brut["id"]))
    source_logo, logo = None, donnees.get("logo")
    if isinstance(logo, dict) and logo.get("type") == "client":
        try:
            client_logo = db.get(models.Client, int(logo.get("client_id") or 0))
        except (TypeError, ValueError):
            client_logo = None
        adresse = _logo_page_client(db, client_logo) if client_logo else ""
        source_logo = ("url", adresse) if adresse.startswith("https://") else None
    elif isinstance(logo, dict) and logo.get("type") == "import" and isinstance(logo.get("id"), str):
        source_logo = ("import", logo["id"])
    tete_bd = None
    if scenes_valides[index]["type"] == "personnage" and scenes_valides[index].get("forme") == "moi":
        tete_bd = _tete_bd_pour_rendu(db)
        if not tete_bd:
            return JSONResponse({"erreur": "Crée d'abord ton personnage BD (menu « Mon personnage BD »)."}, status_code=400)
    try:
        id_client = int(donnees.get("client_id") or 0)
    except (TypeError, ValueError):
        id_client = 0
    client_polices = db.get(models.Client, id_client) if id_client else None
    polices = (client_polices.police_titres or "", client_polices.police_texte or "") if client_polices and donnees.get("polices_charte", True) and (client_polices.police_titres or client_polices.police_texte) else None
    try:
        resultat = await run_in_threadpool(
            motion_video.apercu_scene, scenario, charte, format_video, index, str(donnees.get("nom") or "").strip()[:80], str(donnees.get("ville") or "").strip()[:60], sources_images, source_logo,
            (donnees.get("style") if donnees.get("style") in motion_video.STYLES else ""), tete_bd, polices, _extraits_demandes(donnees),
        )
    except motion_video.ErreurMotion as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=409)
    return JSONResponse(resultat)


DUREE_MAX_APERCU_ANIME = 8.0           # apercu anime d'une scene : quelques secondes suffisent pour juger le mouvement et le son


@app.post("/video-motion/reecrire-scene")
async def video_motion_reecrire_scene(request: Request):
    """
    Reecrit les textes d'UNE scene par l'IA (plus court, plus percutant, autre angle, plus simple, ou consigne libre), sans toucher au type,
    aux photos, aux chiffres ni a la duree. Corps : scene, consigne, precision, nom, ville, ton, faits, voisines (textes des scenes autour).
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    scene, consigne = donnees.get("scene"), str(donnees.get("consigne") or "")
    precision = " ".join(str(donnees.get("precision") or "").split())[:300]
    if not isinstance(scene, dict) or scene.get("type") not in motion_video.TYPES_SCENES:
        return JSONResponse({"erreur": "Scène invalide."}, status_code=400)
    if consigne not in claude_generation.CONSIGNES_REECRITURE and not (consigne == "libre" and precision):
        return JSONResponse({"erreur": "Dites ce qu'il faut changer."}, status_code=400)
    voisines = [str(v)[:300] for v in (donnees.get("voisines") or []) if str(v).strip()][:4] if isinstance(donnees.get("voisines"), list) else []
    try:
        nouvelle = await run_in_threadpool(claude_generation.reecrire_scene_motion, scene, consigne, precision, str(donnees.get("nom") or "")[:80], str(donnees.get("ville") or "")[:60],
                                           str(donnees.get("ton") or "dynamique"), str(donnees.get("faits") or "")[:3000], voisines)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Réécriture impossible pour le moment ({str(erreur)[:120]})."}, status_code=502)
    return JSONResponse({"scene": nouvelle})


@app.post("/video-motion/rendre")
async def video_motion_rendre(request: Request, db: Session = Depends(obtenir_session)):
    """
    Lance la generation de la video depuis le scenario relu. Corps : scenes, format, nom, ville, couleur1, couleur2.
    apercu_index : apercu anime d'une seule scene (8 s au plus, son compris), jamais archive.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    format_video = donnees.get("format") if donnees.get("format") in motion_video.FORMATS else "vertical"
    scenario = {"scenes": donnees.get("scenes") or [], "transition": donnees.get("transition"), "illustrations": donnees.get("illustrations"),
                **{cle: donnees.get(cle) for cle in ("direction", "rythme", "anim_texte") if isinstance(donnees.get(cle), str)},
                **({"focales": donnees["focales"]} if isinstance(donnees.get("focales"), dict) else {})}
    valides = motion_video.nettoyer_scenario(scenario)
    if not valides:
        return JSONResponse({"erreur": "Le scénario ne contient aucune scène."}, status_code=400)
    apercu = donnees.get("apercu_index") is not None                     # apercu anime d'UNE scene (avec le son), sans archive
    if apercu:
        try:
            index_apercu = int(donnees.get("apercu_index"))
        except (TypeError, ValueError):
            index_apercu = -1
        brutes = scenario["scenes"] if isinstance(scenario["scenes"], list) else []
        seule = motion_video.nettoyer_scenario({"scenes": [brutes[index_apercu]], "apercu": True}) if 0 <= index_apercu < len(brutes) else []
        if not seule:
            return JSONResponse({"erreur": "Scène introuvable."}, status_code=400)
        scene_apercu = dict(seule[0])
        if scene_apercu["type"] != "video":
            scene_apercu["duree"] = min(scene_apercu["duree"], DUREE_MAX_APERCU_ANIME)
        scenario = {"scenes": [scene_apercu], "transition": donnees.get("transition"), "illustrations": donnees.get("illustrations"),
                **{cle: donnees.get(cle) for cle in ("direction", "rythme", "anim_texte") if isinstance(donnees.get(cle), str)},
                **({"focales": donnees["focales"]} if isinstance(donnees.get("focales"), dict) else {}), "apercu": True}
    charte = charte_montage.nettoyer({**charte_montage.lire(db), **{k: v for k, v in (("principale", donnees.get("couleur1")), ("secondaire", donnees.get("couleur2"))) if isinstance(v, str)}})
    sources_images = []
    for brut in (donnees.get("images") or [])[:12]:
        if isinstance(brut, dict) and brut.get("type") == "google" and isinstance(brut.get("url"), str):
            sources_images.append(("google", brut["url"]))
        elif isinstance(brut, dict) and brut.get("type") == "import" and isinstance(brut.get("id"), str):
            sources_images.append(("import", brut["id"]))
    source_logo = None
    logo = donnees.get("logo")
    if isinstance(logo, dict) and logo.get("type") == "client":          # logo du client lu par le serveur (fiche Google ou identite visuelle)
        try:
            client = db.get(models.Client, int(logo.get("client_id") or 0))
        except (TypeError, ValueError):
            client = None
        adresse = _logo_page_client(db, client) if client else ""
        source_logo = ("url", adresse) if adresse.startswith("https://") else None
    elif isinstance(logo, dict) and logo.get("type") == "import" and isinstance(logo.get("id"), str):
        source_logo = ("import", logo["id"])
    url_musique = ""
    try:
        piste = db.get(models.PisteMusicale, int(donnees.get("musique_id") or 0))
    except (TypeError, ValueError):
        piste = None
    if piste and piste.fichier_url:
        url_musique = piste.fichier_url
    try:
        bpm = float(donnees.get("bpm")) if donnees.get("bpm") not in (None, "") else None
    except (TypeError, ValueError):
        bpm = None
    try:
        id_client = int(donnees.get("client_id") or 0)
    except (TypeError, ValueError):
        id_client = 0
    tete_bd = None
    if any(s.get("forme") == "moi" for s in motion_video.nettoyer_scenario(scenario) if s["type"] == "personnage"):           # personnage « Moi en BD » : sa tete doit exister
        tete_bd = _tete_bd_pour_rendu(db)
        if not tete_bd:
            return JSONResponse({"erreur": "Crée d'abord ton personnage BD (menu « Mon personnage BD »)."}, status_code=400)
    voix_off = None
    demande_voix = donnees.get("voix_off")
    if isinstance(demande_voix, dict):                                   # voix off demandee : {"voix": "nova", "ton": "dynamique"}
        if not synthese_vocale.disponible():
            return JSONResponse({"erreur": "La voix off demande la clé OpenAI (OPENAI_API_KEY manquant dans plateforme_web/.env)."}, status_code=400)
        voix_off = {"voix": synthese_vocale.voix_valide(demande_voix.get("voix")), "ton": demande_voix.get("ton") if demande_voix.get("ton") in claude_generation.TONS_MOTION else "dynamique"}
        if demande_voix.get("voix_personnage"):                          # voix du personnage quand il parle (scenes « personnage »)
            voix_off["voix_personnage"] = synthese_vocale.voix_valide(demande_voix.get("voix_personnage"), synthese_vocale.VOIX_PERSONNAGE_DEFAUT)
    polices = None                                                       # polices Google Fonts de la charte du client (voir polices_client), si la case est cochee
    client_polices = db.get(models.Client, id_client) if id_client else None
    if client_polices and donnees.get("polices_charte", True) and (client_polices.police_titres or client_polices.police_texte):
        polices = (client_polices.police_titres or "", client_polices.police_texte or "")
    try:
        scene_couverture = max(0, min(int(donnees.get("couverture") or 0), 11))
    except (TypeError, ValueError):
        scene_couverture = 0
    titre_archive = " ".join(str(donnees.get("titre") or donnees.get("nom") or "Vidéo motion design").split())[:150]
    meta_archive = {"legende": str(donnees.get("legende") or "")[:3000], "scenes": scenario["scenes"][:motion_video.MAX_SCENES], "couleurs": [charte["principale"], charte["secondaire"]],
                    "nom": str(donnees.get("nom") or "")[:80], "ville": str(donnees.get("ville") or "")[:60], "source": "motion_design", "style": (donnees.get("style") if donnees.get("style") in motion_video.STYLES else ""), "voix": voix_off["voix"] if voix_off else ""}

    def archiver(chemin_video: str, duree_video: float) -> dict:
        with open(chemin_video, "rb") as fichier:
            octets = fichier.read()
        nom_fichier = f"motion-{uuid.uuid4().hex[:12]}.mp4"
        url = ovh_upload.envoyer_octets(octets, nom_fichier)
        session = SessionLocal()
        try:
            creations.enregistrer(session, id_client or None, "video", titre_archive, [url], format_video, duree_video, meta_archive)
        finally:
            session.close()
        return {"url": url, "nom_distant": nom_fichier}

    videos = _extraits_demandes(donnees)
    manquants = _extraits_manquants(scenario["scenes"] if apercu else valides, videos)
    if manquants:                                                        # jamais de scene « Video » remplacee en silence par un simple mot
        return JSONResponse({"erreur": _message_extraits_manquants(manquants)}, status_code=410)
    if apercu:                                                           # apercu : un extrait video long est coupe a quelques secondes
        for morceau in videos:
            if morceau and (morceau["fin"] - morceau["debut"]) / (morceau.get("vitesse") or 1) > DUREE_MAX_APERCU_ANIME:
                morceau["fin"] = morceau["debut"] + DUREE_MAX_APERCU_ANIME * (morceau.get("vitesse") or 1)
        scene_couverture = 0
    try:
        identifiant = motion_video.demarrer(scenario, charte, format_video, str(donnees.get("nom") or "").strip()[:80], str(donnees.get("ville") or "").strip()[:60],
                                            sources_images, source_logo, url_musique, bpm, None if apercu else archiver, (donnees.get("style") if donnees.get("style") in motion_video.STYLES else ""),
                                            **({"voix_off": voix_off} if voix_off else {}), **({"tete_bd": tete_bd} if tete_bd else {}),
                                            polices=polices, sous_titres=bool(donnees.get("sous_titres")), scene_couverture=scene_couverture,
                                            videos=videos,
                                            mixage={"musique": donnees.get("volume_musique", 100), "bruitages": donnees.get("volume_bruitages", 100)})
    except motion_video.ErreurMotion as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=409)
    return JSONResponse({"id": identifiant})


@app.post("/video-motion/voix/extrait")
async def video_motion_voix_extrait(request: Request):
    """Court extrait de la voix choisie (pour l'ecouter avant de lancer la video). Corps : voix, ton. Renvoie un MP3."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    donnees = donnees if isinstance(donnees, dict) else {}
    if not synthese_vocale.disponible():
        return JSONResponse({"erreur": "La voix off demande la clé OpenAI (OPENAI_API_KEY manquant dans plateforme_web/.env)."}, status_code=400)
    ton = donnees.get("ton") if donnees.get("ton") in claude_generation.TONS_MOTION else "dynamique"
    try:
        phrase = synthese_vocale.PHRASE_EXTRAIT_PERSONNAGE if donnees.get("role") == "personnage" else synthese_vocale.PHRASE_EXTRAIT
        audio = await run_in_threadpool(synthese_vocale.synthese, phrase, synthese_vocale.voix_valide(donnees.get("voix")), ton)
    except synthese_vocale.ErreurVoix as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=502)
    return Response(content=audio, media_type="audio/mpeg")


JOBS_PERSONNAGE_BD = {}                      # generations en cours ou terminees (en memoire) : identifiant -> {"etat", "etape", "total", "erreur"}


def _personnage_bd_existe(db: Session) -> bool:
    return db.query(models.PersonnageBD.id).first() is not None


def _dernier_personnage_bd(db: Session):
    return db.query(models.PersonnageBD).order_by(models.PersonnageBD.cree_le.desc(), models.PersonnageBD.id.desc()).first()


def _images_personnage_bd(db: Session, ligne) -> dict:
    return {i.nom: i.png for i in db.query(models.PersonnageBDImage).filter_by(personnage_id=ligne.id).all() if i.png} if ligne else {}


def _tete_bd_pour_rendu(db: Session):
    """{nom: octets PNG} des images du personnage BD le plus recent (expressions de base et emotions), ou None s'il est absent ou incomplet."""
    images = _images_personnage_bd(db, _dernier_personnage_bd(db))
    return images if all(nom in images for nom in personnage_bd.EXPRESSIONS) else None


def _lancer_job_personnage_bd(travail_avec_job):
    """Demarre une generation en tache de fond (une seule a la fois). Renvoie (identifiant, None) ou (None, reponse d'erreur)."""
    if any(j["etat"] == "en_cours" for j in JOBS_PERSONNAGE_BD.values()):
        return None, JSONResponse({"erreur": "Une génération est déjà en cours : attends qu'elle se termine."}, status_code=409)
    identifiant = uuid.uuid4().hex[:10]
    job = {"etat": "en_cours", "etape": 0, "total": 0, "erreur": ""}
    JOBS_PERSONNAGE_BD[identifiant] = job

    def travail():
        try:
            travail_avec_job(job)
            job["etat"] = "termine"
        except Exception as erreur:
            job.update(etat="erreur", erreur=str(erreur)[:300] or erreur.__class__.__name__)

    threading.Thread(target=travail, daemon=True).start()
    return identifiant, None


@app.get("/personnage-bd", response_class=HTMLResponse)
def personnage_bd_page(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    avec_photos = [c for c in db.query(models.Client).order_by(models.Client.nom).all() if c.photos_reference]
    defaut = _client_marque_personnelle(db)
    defaut_id = defaut.id if defaut and defaut.photos_reference else (avec_photos[0].id if avec_photos else None)
    ligne = _dernier_personnage_bd(db)
    actuel, manquantes = None, []
    if ligne:
        presentes = _images_personnage_bd(db, ligne)
        actuel = {"date": ligne.cree_le.strftime("%d/%m/%Y %H:%M"), "style_libelle": personnage_bd.LIBELLES_STYLES.get(ligne.style, ligne.style), "version": ligne.id,
                  "images": [{"nom": n, "libelle": personnage_bd.libelle_image(n)} for n in personnage_bd.tous_les_noms() if n in presentes]}
        manquantes = [(cle, libelle) for cle, libelle in personnage_bd.LIBELLES_EMOTIONS.items() if cle not in presentes]
    return templates.TemplateResponse(request, "personnage_bd.html", {
        "page_actuelle": "personnage_bd", "clients_photos": avec_photos, "client_defaut_id": defaut_id, "actuel": actuel,
        "styles": personnage_bd.LIBELLES_STYLES, "emotions_toutes": personnage_bd.LIBELLES_EMOTIONS, "emotions_defaut": personnage_bd.EMOTIONS_PAR_DEFAUT, "emotions_manquantes": manquantes,
    })


@app.get("/personnage-bd/image/{nom}")
def personnage_bd_image(nom: str, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return Response(status_code=401)
    images = _images_personnage_bd(db, _dernier_personnage_bd(db))
    if nom not in images:
        return Response(status_code=404)
    return Response(content=images[nom], media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@app.post("/personnage-bd/generer")
async def personnage_bd_generer(request: Request, db: Session = Depends(obtenir_session)):
    """
    Dessine le personnage BD (3 expressions de base, plus les emotions demandees) en tache de fond. Corps : client_id (photos de reference), style, description (sans photo),
    emotions. Suivi : /personnage-bd/etat/{id}.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    donnees = donnees if isinstance(donnees, dict) else {}
    try:
        client = db.get(models.Client, int(donnees.get("client_id") or 0))
    except (TypeError, ValueError):
        client = None
    style = donnees.get("style") if donnees.get("style") in personnage_bd.STYLES else personnage_bd.STYLE_DEFAUT
    description = " ".join(str(donnees.get("description") or "").split())[:300]
    emotions = personnage_bd.emotions_valides(donnees.get("emotions") if isinstance(donnees.get("emotions"), list) else [])
    urls = [p.image_url for p in client.photos_reference][:NB_MAX_PHOTOS_REFERENCE] if client else []
    if not urls and not description:
        return JSONResponse({"erreur": "Ajoute des photos de visage à la fiche (Photos de référence) ou décris le personnage."}, status_code=400)
    client_id = client.id if client else None

    def travail(job):
        octets_photos = []
        for url in urls:
            try:
                octets_photos.append(requests.get(url, timeout=20).content)
            except Exception:
                continue
        if urls and not octets_photos:
            raise RuntimeError("Les photos de référence sont introuvables.")
        tetes = personnage_bd.generer_tetes(octets_photos, gemini_images.generer_image, style, description, lambda i, n: job.update(etape=i, total=n), emotions)
        session = SessionLocal()
        try:
            ligne = models.PersonnageBD(client_id=client_id, style=style)
            session.add(ligne)
            session.flush()
            for nom, png in tetes.items():
                session.add(models.PersonnageBDImage(personnage_id=ligne.id, nom=nom, png=png))
            session.commit()
            for ancien in session.query(models.PersonnageBD).order_by(models.PersonnageBD.cree_le.desc(), models.PersonnageBD.id.desc()).offset(3).all():
                session.query(models.PersonnageBDImage).filter_by(personnage_id=ancien.id).delete()
                session.delete(ancien)
            session.commit()
        finally:
            session.close()

    identifiant, erreur = _lancer_job_personnage_bd(travail)
    return erreur or JSONResponse({"id": identifiant})


@app.post("/personnage-bd/emotions")
async def personnage_bd_emotions(request: Request, db: Session = Depends(obtenir_session)):
    """Ajoute (ou redessine) des emotions au personnage BD actuel, d'apres son image « bouche fermee » : 2 images par emotion. Corps : emotions."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    donnees = donnees if isinstance(donnees, dict) else {}
    emotions = personnage_bd.emotions_valides(donnees.get("emotions") if isinstance(donnees.get("emotions"), list) else [])
    if not emotions:
        return JSONResponse({"erreur": "Choisis au moins une émotion."}, status_code=400)
    ligne = _dernier_personnage_bd(db)
    images = _images_personnage_bd(db, ligne)
    if not ligne or "ferme" not in images:
        return JSONResponse({"erreur": "Crée d'abord ton personnage."}, status_code=400)
    personnage_id, ferme = ligne.id, images["ferme"]

    def travail(job):
        job["total"] = 2 * len(emotions)
        nouvelles = personnage_bd.generer_emotions(ferme, emotions, gemini_images.generer_image, lambda i, n: job.update(etape=i, total=n))
        session = SessionLocal()
        try:
            for nom, png in nouvelles.items():
                session.query(models.PersonnageBDImage).filter_by(personnage_id=personnage_id, nom=nom).delete()
                session.add(models.PersonnageBDImage(personnage_id=personnage_id, nom=nom, png=png))
            session.commit()
        finally:
            session.close()

    identifiant, erreur = _lancer_job_personnage_bd(travail)
    return erreur or JSONResponse({"id": identifiant})


@app.get("/personnage-bd/etat/{identifiant}")
def personnage_bd_etat(identifiant: str, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    job = JOBS_PERSONNAGE_BD.get(identifiant)
    if not job:
        return JSONResponse({"erreur": "Génération introuvable."}, status_code=404)
    return JSONResponse(job)


@app.post("/personnage-bd/supprimer")
def personnage_bd_supprimer(request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    db.query(models.PersonnageBDImage).delete()
    db.query(models.PersonnageBD).delete()
    db.commit()
    return JSONResponse({"ok": True})


@app.get("/video-motion/{identifiant}/etat")
def video_motion_etat(identifiant: str, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    etat = motion_video.ETATS.get(identifiant)
    if not etat:
        return JSONResponse({"erreur": "Vidéo introuvable (elle est conservée quelques heures)."}, status_code=404)
    hebergement = etat.get("hebergement") or {"etat": "absent", "erreur": ""}
    return JSONResponse({**{cle: etat[cle] for cle in ("etat", "progression", "erreur", "duree")}, "hebergement": hebergement["etat"], "erreur_hebergement": hebergement["erreur"],
                         "couverture": bool(etat.get("couverture")), "couverture_url": hebergement.get("couverture_url", ""),
                         "chapitres": [{**c, "horodatage": motion_video.horodatage(c["debut"])} for c in etat.get("chapitres") or []]})


@app.get("/video-motion/{identifiant}/miniature.jpg")
def video_motion_miniature(identifiant: str, request: Request, texte: str = "", couleur1: str = "", couleur2: str = "", telecharger: int = 0):
    """Miniature YouTube 1280x720 : l'image de couverture de la video, un degrade sombre a gauche et le titre en gros (voir miniature_youtube)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    etat = motion_video.ETATS.get(identifiant)
    if not etat or not etat.get("couverture") or not os.path.exists(etat["couverture"]):
        return JSONResponse({"erreur": "Image de couverture indisponible : générez d'abord la vidéo."}, status_code=404)
    couleur = couleur1 if REGEX_COULEUR.fullmatch(couleur1 or "") else "#1f4e8c"
    secondaires = [couleur2] if REGEX_COULEUR.fullmatch(couleur2 or "") else None
    with open(etat["couverture"], "rb") as fichier:
        octets = miniature_youtube.composer(fichier.read(), " ".join(texte.split())[:90], couleur, secondaires)
    entetes = {"Content-Disposition": 'attachment; filename="miniature-youtube.jpg"'} if telecharger else {}
    return Response(octets, media_type="image/jpeg", headers=entetes)


@app.post("/video-motion/{identifiant}/youtube")
async def video_motion_youtube(identifiant: str, request: Request, db: Session = Depends(obtenir_session)):
    """
    Publie la video generee sur la chaine YouTube du client : titre, description (chapitres compris), mots-cles, publication immediate ou programmee,
    puis la miniature si la chaine le permet (chaine validee par telephone). Corps : client_id, titre, description, tags, publier_le (AAAA-MM-JJTHH:MM), miniature.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    etat = motion_video.ETATS.get(identifiant)
    if not etat or etat.get("etat") != "termine" or not os.path.exists(etat.get("chemin") or ""):
        return JSONResponse({"erreur": "Vidéo introuvable : générez-la de nouveau."}, status_code=404)
    try:
        donnees = await request.json()
        client = db.get(models.Client, int(donnees.get("client_id") or 0))
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    if not client:
        return JSONResponse({"erreur": "Choisissez le client dont la chaîne YouTube publiera la vidéo."}, status_code=400)
    if not client.compte_youtube_id:
        return JSONResponse({"erreur": "Aucune chaîne YouTube n'est reliée à ce client : reliez-la depuis Comptes YouTube."}, status_code=400)
    identifiants = youtube_oauth.obtenir_identifiants(db, client.compte_youtube_id)
    if not identifiants:
        return JSONResponse({"erreur": "Accès YouTube expiré ou révoqué : reconnectez la chaîne depuis Comptes YouTube."}, status_code=400)
    titre = " ".join(str(donnees.get("titre") or "").split())[:100]
    if not titre:
        return JSONResponse({"erreur": "Le titre YouTube est obligatoire."}, status_code=400)
    description = str(donnees.get("description") or "")[:5000]
    brut_tags = donnees.get("tags") or []
    tags = [str(t).strip().lstrip("#")[:30] for t in (brut_tags if isinstance(brut_tags, list) else str(brut_tags).split(",")) if str(t).strip()][:15]
    publier_le = None
    if donnees.get("publier_le"):
        try:
            publier_le = datetime.fromisoformat(str(donnees["publier_le"]))
        except ValueError:
            return JSONResponse({"erreur": "Date de publication illisible."}, status_code=400)
        if publier_le <= datetime.now(ZoneInfo("Europe/Brussels")).replace(tzinfo=None):
            return JSONResponse({"erreur": "La date de publication doit être dans le futur."}, status_code=400)
    with open(etat["chemin"], "rb") as fichier:
        octets = fichier.read()
    try:
        resultat = await run_in_threadpool(youtube_publish.publier_video, identifiants.token, octets, titre, description, publier_le, tags)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Publication YouTube impossible : {str(erreur)[:300]}"}, status_code=502)
    miniature = ""
    if donnees.get("miniature") and etat.get("couverture") and os.path.exists(etat["couverture"]):
        try:
            with open(etat["couverture"], "rb") as fichier:
                image = miniature_youtube.composer(fichier.read(), " ".join(str(donnees.get("miniature_texte") or titre).split())[:90],
                                                   str(donnees.get("couleur1") or "#1f4e8c") if REGEX_COULEUR.fullmatch(str(donnees.get("couleur1") or "")) else "#1f4e8c")
            await run_in_threadpool(youtube_publish.definir_miniature, identifiants.token, resultat.get("id", ""), image)
            miniature = "ok"
        except Exception as erreur:
            miniature = f"Miniature non envoyée ({str(erreur)[:160]}) : ajoutez-la dans YouTube Studio."
    db.add(models.PostYouTube(client_id=client.id, titre=titre[:200], texte=description, video_id=resultat.get("id", ""), lien=resultat.get("lien", ""),
                              publier_le=publier_le or datetime.now(ZoneInfo("Europe/Brussels")).replace(tzinfo=None, second=0, microsecond=0), programme=bool(publier_le)))
    db.commit()
    return JSONResponse({"lien": resultat.get("lien", ""), "id": resultat.get("id", ""), "programmee": bool(publier_le), "miniature": miniature})


@app.post("/video-motion/{identifiant}/publication/preparer")
def video_motion_publication_preparer(identifiant: str, request: Request):
    """Heberge la video generee (en arriere-plan) pour la publier ; suivi avec /video-motion/{id}/etat (champ « hebergement »)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        hebergement = motion_video.heberger(identifiant, _heberger_video)
    except motion_video.ErreurMotion as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=404 if identifiant not in motion_video.ETATS else 409)
    return JSONResponse({"hebergement": hebergement["etat"]})


@app.post("/video-motion/{identifiant}/publication/composeur")
async def video_motion_publication_composeur(identifiant: str, request: Request, db: Session = Depends(obtenir_session)):
    """Envoie la video hebergee et son texte au composeur multi-reseaux de la fiche choisie (brouillon garde dans la session)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    etat = motion_video.ETATS.get(identifiant)
    if not etat:
        return JSONResponse({"erreur": "Vidéo introuvable (elle est conservée quelques heures)."}, status_code=404)
    try:
        corps = await request.json()
        client = db.get(models.Client, int(corps.get("client_id")))
        texte = str(corps.get("texte") or "")[:3000]
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    if not client:
        return JSONResponse({"erreur": "Choisissez la fiche pour laquelle publier."}, status_code=400)
    hebergement = etat.get("hebergement") or {}
    if hebergement.get("etat") != "pret":
        return JSONResponse({"erreur": "La vidéo n'est pas encore hébergée : patientez un instant."}, status_code=409)
    request.session["brouillon_vocal"] = {"client_id": client.id, "texte": texte, "video_url": hebergement["url"]}
    return JSONResponse({"url": f"/publication-multi?client_id={client.id}"})


@app.post("/video-motion/{identifiant}/publication/bibliotheque")
async def video_motion_publication_bibliotheque(identifiant: str, request: Request, db: Session = Depends(obtenir_session)):
    """Garde la video hebergee (et son texte) dans la bibliotheque /videos. Corps : titre, texte."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    etat = motion_video.ETATS.get(identifiant)
    if not etat:
        return JSONResponse({"erreur": "Vidéo introuvable (elle est conservée quelques heures)."}, status_code=404)
    hebergement = etat.get("hebergement") or {}
    if hebergement.get("etat") != "pret":
        return JSONResponse({"erreur": "La vidéo n'est pas encore hébergée : patientez un instant."}, status_code=409)
    try:
        corps = await request.json()
    except Exception:
        corps = {}
    corps = corps if isinstance(corps, dict) else {}
    existante = db.query(models.VideoMontee).filter(models.VideoMontee.url == hebergement["url"]).first()
    if existante:
        return JSONResponse({"id": existante.id, "deja": True})
    titre = " ".join(str(corps.get("titre") or etat.get("marque") or "Vidéo motion design").split())[:150]
    ligne = models.VideoMontee(
        titre=titre, url=hebergement["url"], nom_distant=hebergement.get("nom_distant", ""), duree=etat["duree"], format=etat.get("format", ""),
        kit_json=json.dumps({"titre": titre, "texte": str(corps.get("texte") or "")[:3000]}, ensure_ascii=False),
    )
    db.add(ligne)
    db.commit()
    return JSONResponse({"id": ligne.id, "deja": False})


@app.get("/video-motion/{identifiant}/couverture.jpg")
def video_motion_couverture(identifiant: str, request: Request, telecharger: int = 0):
    """Image de couverture de la video (scene choisie, sans barre de progression), pour la miniature d'une publication."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    etat = motion_video.ETATS.get(identifiant)
    if not etat or not etat.get("couverture") or not os.path.exists(etat["couverture"]):
        return JSONResponse({"erreur": "Image de couverture indisponible."}, status_code=404)
    return FileResponse(etat["couverture"], media_type="image/jpeg", filename="couverture-video.jpg" if telecharger else None)


@app.get("/video-motion/{identifiant}/video.mp4")
def video_motion_fichier(identifiant: str, request: Request, telecharger: int = 0):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    etat = motion_video.ETATS.get(identifiant)
    if not etat or etat["etat"] != "termine" or not os.path.exists(etat["chemin"]):
        return JSONResponse({"erreur": "Vidéo pas encore prête."}, status_code=404)
    return FileResponse(etat["chemin"], media_type="video/mp4", filename="video-motion-design.mp4" if telecharger else None)


@app.get("/montage-video", response_class=HTMLResponse)
def page_montage_video(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    pistes = db.query(models.PisteMusicale).order_by(models.PisteMusicale.nom).all()
    script = None
    try:
        ligne = db.get(models.ScriptVideo, int(request.query_params.get("script_id") or 0))
    except (TypeError, ValueError):
        ligne = None
    if ligne and (ligne.script or "").strip():
        script = {"id": ligne.id, "sujet": ligne.sujet, "texte": ligne.script}
    return templates.TemplateResponse(request, "montage_video.html", {"page_actuelle": "montage_video", "pistes": pistes, "script": script,
                                                                        "styles_json": json.dumps(styles_montage.lister(db)).replace("</", "<\\/"),
                                                                        "style_defaut": regles_montage.style_par_defaut(db),
                                                                        "fiches": db.query(models.Client).filter(models.Client.location_id != "").order_by(models.Client.nom).all(),
                                                                        "fiche_defaut": getattr(_client_marque_personnelle(db), "id", None)})


JOURS_GOOGLE = (("MONDAY", "Lundi"), ("TUESDAY", "Mardi"), ("WEDNESDAY", "Mercredi"), ("THURSDAY", "Jeudi"), ("FRIDAY", "Vendredi"), ("SATURDAY", "Samedi"), ("SUNDAY", "Dimanche"))


def _horaires_en_lignes(regular_hours: dict) -> list:
    """Horaires de la fiche regroupes par jours qui se suivent : [("Lundi – Vendredi", "09:00 – 18:00"), ("Dimanche", "Fermé")] ; [] quand Google n'en donne pas."""
    if not (regular_hours or {}).get("periods"):
        return []
    horaires, verrouilles = google_location.horaires_par_jour(regular_hours)
    lignes = []
    for code, nom in JOURS_GOOGLE:
        if code in verrouilles:                 # horaires a cheval sur minuit : pas affiches plutot que faux
            return []
        jour = horaires.get(code)
        if not jour:
            texte = "Fermé"
        elif jour["vingt_quatre_heures"]:
            texte = "24 h/24"
        else:
            texte = " / ".join(f"{p['ouverture']} – {p['fermeture']}" for p in jour["periodes"][:2])
        if lignes and lignes[-1][2] == texte:
            lignes[-1][1] = nom
        else:
            lignes.append([nom, nom, texte])
    if len(lignes) > 4:                          # une carte lisible tient 4 lignes ; au-dela on ne montre pas d'horaires incomplets
        return []
    return [(a if a == b else f"{a} – {b}", texte) for a, b, texte in lignes]


def _fiche_pour_habillage(db: Session, client_id, dossier: str) -> dict:
    """
    Ce que « Vitrine » et « Preuve » montrent d'une fiche Google, en lecture seule : nom, categorie, ville, note, nombre d'avis, horaires et 3 photos
    (copiees dans le dossier du montage). Sans choix, la fiche de Jonathan ; « aucune » = pas de fiche. Ce qui ne se lit pas n'est simplement pas montre.
    """
    if str(client_id) == "aucune":
        return {}
    try:
        client = db.get(models.Client, int(client_id))
    except (TypeError, ValueError):
        client = None
    client = client or _client_marque_personnelle(db)
    if not client:
        return {}
    fiche = {"nom": client.nom}
    if not (client.compte_google_id and client.account_id and client.location_id):
        return fiche
    try:
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    except Exception:
        identifiants = None
    if not identifiants:
        return fiche
    try:
        infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
        fiche["nom"] = infos.get("title") or fiche["nom"]
        categorie = ((infos.get("categories") or {}).get("primaryCategory") or {}).get("displayName", "")
        ville = (infos.get("storefrontAddress") or {}).get("locality", "")
        fiche["categorie"] = " · ".join(x for x in (categorie, ville) if x)
        fiche["horaires"] = _horaires_en_lignes(infos.get("regularHours"))
    except Exception:
        pass
    try:
        avis = google_reviews.resume_avis_fiche(identifiants, client.account_id, client.location_id, 1)
        if avis.get("note") and avis.get("total"):
            fiche["note"], fiche["total"] = float(avis["note"]), int(avis["total"])
    except Exception:
        pass
    try:
        photos, _ = google_business.lister_photos_page(identifiants, client.account_id, client.location_id, None, 30)
        fiche["photos"] = []
        for photo in [p for p in photos if p.get("format") == "PHOTO" and p.get("categorie") not in ("LOGO", "PROFILE")]:
            try:
                reponse = requests.get(photo.get("miniature") or photo["url"], timeout=20)
                reponse.raise_for_status()
                image = Image.open(io.BytesIO(reponse.content)).convert("RGB")
                image.thumbnail((700, 700))
                chemin = os.path.join(dossier, f"fiche-photo-{len(fiche['photos'])}.jpg")
                image.save(chemin, quality=90)
                fiche["photos"].append(chemin)
            except Exception:
                continue
            if len(fiche["photos"]) == 3:
                break
    except Exception:
        pass
    return fiche


def _options_montage(brut, dossier: str, db: Session) -> dict:
    """Options saisies sur la page, nettoyees ; telecharge la piste musicale choisie dans le dossier du montage."""
    claude_generation.definir_regles_montage(regles_montage.textes(db))
    brut = brut if isinstance(brut, dict) else {}
    modele = next((m for m in styles_montage.lister(db) if m["id"] == str(brut.get("modele") or "")), None)
    if modele:      # un modele de style (par son identifiant) fournit les reglages par defaut ; ce qui est precise explicitement l'emporte
        r = modele["reglages"]
        brut = {**{cle: r[cle] for cle in ("style", "bruitages", "pastille", "alterne", "transition", "editorial", "partage", "habillage") if cle in r},
                "effets": {cle: r[cle] for cle in montage_parole.EFFETS_DEFAUT if cle in r}, **brut}
    options = {
        "libelle": " ".join(str(brut.get("libelle") or "").split())[:120],
        "silences": bool(brut.get("silences", True)),
        "hesitations": bool(brut.get("hesitations", True)),
        "sous_titres": bool(brut.get("sous_titres", True)),
        "format": brut.get("format") if brut.get("format") in ("vertical", "horizontal") else "vertical",
        "mode": brut.get("mode") if brut.get("mode") in ("montage", "shorts") else "montage",
        "consignes": " ".join(str(brut.get("consignes") or "").split())[:1000],
        "musique": None,
        "style": "sobre" if brut.get("style") == "sobre" else "tendance",
        "effets": {cle: bool((brut.get("effets") or {}).get(cle, True)) for cle in montage_parole.EFFETS_DEFAUT},
        "bruitages": bool(brut.get("bruitages", brut.get("style") != "sobre")),
        "pastille": bool(brut.get("pastille", brut.get("style") != "sobre")),
        "charte": charte_montage.lire(db),
        "alterne": bool(brut.get("alterne", False)),
        "script": str(brut.get("script") or "").strip()[:12000],
        "cartes_auto": bool(brut.get("cartes_auto", False)),
        "editorial": bool(brut.get("editorial", False)),
        "partage": bool(brut.get("partage", False)),
        "traits": bool(brut.get("traits", False)),
        "titre_derriere": bool(brut.get("titre_derriere", False)),
        "transition": brut.get("transition") if brut.get("transition") in styles_montage.TRANSITIONS_VALIDES else ("aucune" if brut.get("style") == "sobre" else "melange"),
        "nettoyage": bool(brut.get("nettoyage", False)),
        "st_position": brut.get("st_position") if brut.get("st_position") in montage_parole.POSITIONS_SOUS_TITRES else "bas",
        "st_taille": brut.get("st_taille") if brut.get("st_taille") in montage_parole.TAILLES_SOUS_TITRES else "normal",
    }
    options["habillage"] = brut.get("habillage") if brut.get("habillage") in styles_montage.HABILLAGES else ""
    if options["habillage"]:            # « Vitrine » et « Preuve » n'existent qu'au format vertical, avec la fiche Google choisie
        options["format"] = "vertical"
        options["fiche"] = _fiche_pour_habillage(db, brut.get("fiche_client_id"), dossier)
    try:
        options["nb_shorts"] = max(1, min(int(brut.get("nb_shorts") or 3), 10))
        options["duree_max_short"] = max(30, min(int(brut.get("duree_max_short") or 90), 180))
    except (TypeError, ValueError):
        options["nb_shorts"], options["duree_max_short"] = 3, 90
    client = _client_marque_personnelle(db)
    secondaires = couleurs_secondaires_client(client) if client else []
    if secondaires:
        options["accent"] = titre_photo._couleur_accent((0, 0, 0), secondaires)
    else:
        options["accent"] = charte_montage.rgb(options["charte"]["secondaire"])
    try:
        piste = db.get(models.PisteMusicale, int(brut.get("musique_id") or 0))
    except (TypeError, ValueError):
        piste = None
    if piste and piste.fichier_url:
        extension = piste.fichier_url.rsplit(".", 1)[-1].lower()[:4]
        chemin = os.path.join(dossier, f"musique.{extension if extension.isalnum() else 'mp3'}")
        try:
            reponse = requests.get(piste.fichier_url, timeout=60)
            reponse.raise_for_status()
            with open(chemin, "wb") as fichier:
                fichier.write(reponse.content)
            options["musique"] = chemin
        except Exception:
            options["musique"] = None
    return options


def _choisir_retouches(phrases, consignes):
    return claude_generation.retouches_depuis_consignes(phrases, consignes)


def _choisir_extraits(phrases, nombre, duree_min, duree_max):
    return claude_generation.choisir_extraits_shorts(phrases, nombre, duree_min, duree_max)


def _choisir_tendance(phrases):
    return claude_generation.tendance_depuis_transcription(phrases)


def _relire_montage(images, duree):
    return claude_generation.relire_montage(images, duree)


def _interpreter_annotations(notes, phrases, duree):
    return claude_generation.actions_depuis_annotations(notes, phrases, duree)


def _aligner_script(phrases, script):
    return claude_generation.aligner_sur_script(phrases, script)


def _preparer_sortie_auto(montage, sortie):
    """Montage a partir d'un script : l'IA propose des cartes (etapes, chiffres, listes, appels a l'action) a partir de ce qui est dit, ajoutees avant le rendu."""
    phrases_montage = montage_parole.phrases_sur_montage(sortie["phrases"], sortie["segments"])
    cartes = _cartes_depuis_transcription(phrases_montage, montage_parole.duree_montee(sortie["segments"]))
    for carte in cartes:
        debut_source = montage_parole.montage_vers_source(carte["debut"], sortie["segments"])
        try:
            montage_editeur.ajouter_carte(montage, sortie, carte["type"], carte["textes"], debut_source, carte["duree"], "haut")
        except montage_editeur.ErreurEditeur:
            continue


@app.get("/montage-video/recents")
def montage_video_recents(request: Request):
    """Montages en memoire du plus recent au plus ancien (pour enchainer plusieurs videos et revenir sur chacune)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    lignes = sorted(montage_parole.MONTAGES.items(), key=lambda x: x[1].get("cree", 0), reverse=True)[:12]
    return JSONResponse({"montages": [
        {"id": i, "libelle": m.get("libelle") or "Montage sans titre", "etat": m.get("etat"), "etape": m.get("etape"), "progression": round(m.get("progression") or 0.0, 2),
         "erreur": m.get("erreur") or "", "cree": m.get("cree"), "nb_sorties": len(m.get("sorties") or [])}
        for i, m in lignes]})


@app.post("/montage-video/lancer")
async def montage_video_lancer(
    request: Request, fichier: list[UploadFile] = File(...), options: str = Form("{}"), db: Session = Depends(obtenir_session),
):
    """
    Recoit la video (ecrite par morceaux sur le disque, jamais entiere en memoire) et demarre le montage en tache de fond.
    Plusieurs fichiers = plusieurs prises, assemblees dans l'ordre d'envoi avant le montage.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    if len(fichier) > montage_parole.NB_PRISES_MAX:
        return JSONResponse({"erreur": f"{montage_parole.NB_PRISES_MAX} prises au maximum."}, status_code=400)
    extensions = [f.filename.rsplit(".", 1)[-1].lower() if f.filename and "." in f.filename else "" for f in fichier]
    if any(e not in EXTENSIONS_VIDEO_MONTAGE for e in extensions):
        return JSONResponse({"erreur": "Format non pris en charge (MP4, MOV, M4V, WEBM ou MKV)."}, status_code=400)
    try:
        brut = json.loads(options)
    except ValueError:
        brut = {}

    identifiant, dossier = montage_parole.nouveau_dossier_montage()
    plusieurs = len(fichier) > 1

    def abandonner(message: str):
        shutil.rmtree(dossier, ignore_errors=True)
        return JSONResponse({"erreur": message}, status_code=400)

    taille, duree, chemins = 0, 0.0, []
    for numero, (envoi, extension) in enumerate(zip(fichier, extensions)):
        chemin = os.path.join(dossier, f"prise-envoyee-{numero:02d}.{extension}" if plusieurs else f"source.{extension}")
        nom = f"La prise n° {numero + 1} : " if plusieurs else ""
        with open(chemin, "wb") as sortie:
            while True:
                morceau = await envoi.read(1024 * 1024)
                if not morceau:
                    break
                taille += len(morceau)
                if taille > montage_parole.TAILLE_MAX_SOURCE:
                    break
                sortie.write(morceau)
        if taille > montage_parole.TAILLE_MAX_SOURCE:
            return abandonner(f"Vidéo trop lourde ({montage_parole.TAILLE_MAX_SOURCE // (1024 * 1024)} Mo maximum"
                              + (" pour l'ensemble des prises" if plusieurs else "") + ") : compressez-la avant l'envoi.")
        if extension != "webm":         # un enregistrement du navigateur (webm) est converti puis verifie dans la tache de fond
            try:
                infos = await run_in_threadpool(montage_parole.sonde, chemin)
            except montage_parole.ErreurMontage as erreur:
                return abandonner(nom + str(erreur))
            duree += infos["duree"]
            if plusieurs and not infos["audio"]:
                return abandonner(nom + "elle n'a pas de son. Pour montrer une image pendant que vous parlez, ajoutez-la ensuite dans l'éditeur.")
        chemins.append(chemin)
    if plusieurs and duree > montage_parole.DUREE_MAX_SOURCE:
        return abandonner(f"Les prises durent {int(duree // 60)} min en tout ({montage_parole.DUREE_MAX_SOURCE // 60} min maximum).")

    opts = await run_in_threadpool(_options_montage, brut, dossier, db)
    # Plusieurs prises : la video unique est assemblee dans la tache de fond (source.mp4 n'existe pas encore).
    source = os.path.join(dossier, "source.mp4") if plusieurs else chemins[0]
    montage_parole.lancer_montage(identifiant, dossier, source, opts, _choisir_retouches, _choisir_extraits, _choisir_tendance, _aligner_script, _preparer_sortie_auto,
                                  prises=chemins if plusieurs else None, relire=_relire_montage)
    return JSONResponse({"id": identifiant})


@app.post("/montage-video/{identifiant}/relancer")
async def montage_video_relancer(identifiant: str, request: Request, db: Session = Depends(obtenir_session)):
    """Nouveau montage de la meme video avec d'autres reglages ou consignes : sans renvoyer la video ni la retranscrire."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage = montage_parole.MONTAGES.get(identifiant)
    if not montage or not os.path.exists(montage["source"]):
        return JSONResponse({"erreur": "Cette vidéo n'est plus disponible : renvoyez-la."}, status_code=404)
    if montage["etat"] == "en_cours":
        return JSONResponse({"erreur": "Un montage est déjà en cours pour cette vidéo."}, status_code=409)
    try:
        brut = await request.json()
    except ValueError:
        brut = {}
    opts = await run_in_threadpool(_options_montage, brut, montage["dossier"], db)
    montage_parole.lancer_montage(identifiant, montage["dossier"], montage["source"], opts, _choisir_retouches, _choisir_extraits, _choisir_tendance, _aligner_script, _preparer_sortie_auto, relire=_relire_montage)
    return JSONResponse({"id": identifiant})


# --- Modeles de style et bruitages (voir styles_montage.py, sons.py) ------------------------------------------------

@app.get("/montage-video/styles")
def montage_styles_liste(request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    return JSONResponse({"styles": styles_montage.lister(db)})


@app.post("/montage-video/styles")
async def montage_styles_enregistrer(request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        corps = await request.json()
        styles_montage.enregistrer(db, corps.get("nom"), corps.get("reglages"))
    except (ValueError, AttributeError) as erreur:
        return JSONResponse({"erreur": str(erreur) or "Requête invalide."}, status_code=400)
    return JSONResponse({"styles": styles_montage.lister(db)})


@app.post("/montage-video/styles/{identifiant}/supprimer")
def montage_styles_supprimer(identifiant: str, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    if not styles_montage.supprimer(db, identifiant):
        return JSONResponse({"erreur": "Style introuvable (les modèles prêts à l'emploi ne se suppriment pas)."}, status_code=404)
    return JSONResponse({"styles": styles_montage.lister(db)})


@app.post("/montage-video/styles/depuis-video")
async def montage_style_depuis_video(request: Request, fichier: UploadFile = File(...), nom: str = Form(""), db: Session = Depends(obtenir_session)):
    """
    Copie le style d'une video de reference : mesure de son rythme, description par l'IA (sous-titres, pastilles, cartes, palette), puis
    enregistrement d'un modele de style. Renvoie aussi les couleurs de charte proposees (non appliquees).
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    extension = fichier.filename.rsplit(".", 1)[-1].lower() if fichier.filename and "." in fichier.filename else ""
    if extension not in style_reference.EXTENSIONS:
        return JSONResponse({"erreur": "Format non pris en charge (MP4, MOV, M4V, WEBM ou MKV)."}, status_code=400)
    nom = " ".join(nom.split())[:60] or "Style copié"
    dossier = tempfile.mkdtemp(prefix="style_ref_")
    chemin = os.path.join(dossier, f"reference.{extension}")
    try:
        taille = 0
        with open(chemin, "wb") as sortie:
            while True:
                morceau = await fichier.read(1024 * 1024)
                if not morceau:
                    break
                taille += len(morceau)
                if taille > style_reference.TAILLE_MAX:
                    return JSONResponse({"erreur": f"Vidéo trop lourde ({style_reference.TAILLE_MAX // (1024 * 1024)} Mo maximum)."}, status_code=400)
                sortie.write(morceau)
        try:
            resultat = await run_in_threadpool(style_reference.analyser, chemin, _decrire_style_reference)
        except (style_reference.ErreurStyle, montage_parole.ErreurMontage) as erreur:
            return JSONResponse({"erreur": str(erreur)}, status_code=400)
        except Exception as erreur:
            return JSONResponse({"erreur": f"Analyse impossible : {str(erreur)[:200]}"}, status_code=502)
    finally:
        shutil.rmtree(dossier, ignore_errors=True)
    try:
        styles_montage.enregistrer(db, nom, resultat["reglages"])
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    liste = styles_montage.lister(db)
    cree = next(x for x in liste if x["perso"] and x["nom"] == nom)
    return JSONResponse({"styles": liste, "style": cree, "charte": resultat["charte"], "resume": resultat["resume"], "rythme": resultat["rythme"], "cartes": resultat["cartes"]})


@app.post("/montage-video/styles/defaut")
async def montage_style_par_defaut(request: Request, db: Session = Depends(obtenir_session)):
    """Choisit le modele de style preselectionne a chaque nouveau montage (vide : le premier modele)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        identifiant = str((await request.json()).get("id") or "")
    except (ValueError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    if identifiant and identifiant not in {s["id"] for s in styles_montage.lister(db)}:
        return JSONResponse({"erreur": "Style introuvable."}, status_code=404)
    regles_montage.definir_style_par_defaut(db, identifiant)
    return JSONResponse({"defaut": identifiant})


@app.get("/montage-video/regles")
def montage_regles_liste(request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    return JSONResponse({"regles": regles_montage.lister(db)})


@app.post("/montage-video/regles")
async def montage_regles_ajouter(request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        regles_montage.ajouter(db, (await request.json()).get("texte"))
    except (ValueError, AttributeError) as erreur:
        return JSONResponse({"erreur": str(erreur) or "Requête invalide."}, status_code=400)
    return JSONResponse({"regles": regles_montage.lister(db)})


@app.post("/montage-video/regles/{identifiant}/supprimer")
def montage_regles_supprimer(identifiant: int, request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    if not regles_montage.supprimer(db, identifiant):
        return JSONResponse({"erreur": "Préférence introuvable."}, status_code=404)
    return JSONResponse({"regles": regles_montage.lister(db)})


@app.get("/montage-video/sons/{nom}.wav")
def montage_son(nom: str, request: Request):
    """Bruitage utilise par l'apercu de l'editeur (memes sons que le rendu)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    if nom not in sons.GENERATEURS:
        return JSONResponse({"erreur": "Son introuvable."}, status_code=404)
    return FileResponse(sons.chemin_son(nom), media_type="audio/wav")


# --- Editeur de montage (voir montage_editeur.py) ---------------------------------------------------------------

def _generer_image_illustration(prompt: str, vertical: bool, plein: bool) -> bytes:
    ratio = ("9:16" if vertical else "16:9") if plein else "4:3"
    return gemini_images.generer_image(prompt, aspect_ratio=ratio)


def _decrire_style_reference(images, rythme):
    return claude_generation.decrire_style_reference(images, rythme)


def _cartes_depuis_transcription(phrases, duree):
    return claude_generation.cartes_depuis_transcription(phrases, duree)


def _generer_plan_video(prompt: str, qualite: str, vertical: bool) -> bytes:
    return veo_video.generer_video(prompt, qualite, None, "9:16" if vertical else "16:9")


def _commande_editeur(commande, phrases, segments, duree):
    return claude_generation.commande_editeur(commande, phrases, segments, duree)


def _montage_et_sortie(identifiant: str, numero: int):
    montage = montage_parole.MONTAGES.get(identifiant)
    if not montage or not montage.get("sorties") or not 0 <= numero < len(montage["sorties"]) or not os.path.exists(montage["source"]):
        return None, None
    return montage, montage["sorties"][numero]


def _reponse_editeur(identifiant: str, montage: dict, sortie: dict, **supplements):
    return JSONResponse({"etat": montage_editeur.etat_editeur(identifiant, montage, sortie), **supplements})


@app.get("/montage-video/{identifiant}/editeur/{numero}", response_class=HTMLResponse)
def montage_editeur_page(identifiant: str, numero: int, request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return RedirectResponse("/montage-video", status_code=303)
    montage_editeur.preparer_apercu(montage)
    return templates.TemplateResponse(request, "montage_editeur.html", {"page_actuelle": "montage_video", "identifiant": identifiant, "numero": numero, "titre": sortie["titre"]})


@app.get("/montage-video/{identifiant}/editeur/{numero}/etat")
def montage_editeur_etat(identifiant: str, numero: int, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable (le serveur a peut-être redémarré) : relancez-le."}, status_code=404)
    return _reponse_editeur(identifiant, montage, sortie, rendu=montage_parole.etat_montage(identifiant))


@app.post("/montage-video/{identifiant}/editeur/{numero}/operations")
async def montage_editeur_operations(identifiant: str, numero: int, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    if montage["etat"] == "en_cours":
        return JSONResponse({"erreur": "Un rendu est en cours : attendez qu'il se termine."}, status_code=409)
    try:
        operations = [o for o in (await request.json()).get("operations", []) if isinstance(o, dict)]
    except (ValueError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    if not 1 <= len(operations) <= 200:
        return JSONResponse({"erreur": "Aucune opération."}, status_code=400)
    resume, refus = montage_editeur.appliquer_operations(montage, sortie, operations)
    return _reponse_editeur(identifiant, montage, sortie, resume=resume, refus=refus)


@app.post("/montage-video/{identifiant}/editeur/{numero}/annuler")
def montage_editeur_annuler(identifiant: str, numero: int, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    if montage["etat"] == "en_cours" or not montage_editeur.annuler(sortie):
        return JSONResponse({"erreur": "Rien à annuler."}, status_code=409)
    return _reponse_editeur(identifiant, montage, sortie, resume=["Dernière modification annulée"], refus=[])


def _lire_plage_illustration(debut, fin, mode):
    try:
        debut, fin = float(debut), float(fin)
    except (TypeError, ValueError):
        return None
    return debut, max(fin, debut + 0.5), mode if mode in montage_editeur.MODES_ILLUSTRATION else "incrust"


@app.post("/montage-video/{identifiant}/editeur/{numero}/illustrations/importer")
async def montage_editeur_importer_illustration(
    identifiant: str, numero: int, request: Request, fichier: UploadFile = File(...), debut: float = Form(0.0), fin: float = Form(3.0), mode: str = Form("incrust"),
    depart: float = Form(0.0),
):
    """Image ou video de l'utilisateur affichee par-dessus le montage (la video sert de plan de coupe, sans son)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    if montage["etat"] == "en_cours":
        return JSONResponse({"erreur": "Un rendu est en cours : attendez qu'il se termine."}, status_code=409)
    plage = _lire_plage_illustration(debut, fin, mode)
    extension = fichier.filename.rsplit(".", 1)[-1].lower() if fichier.filename and "." in fichier.filename else ""
    try:
        if extension in montage_editeur.EXTENSIONS_VIDEO:
            recu = os.path.join(montage["dossier"], f"import-{uuid.uuid4().hex[:8]}.{extension}")
            taille = 0
            with open(recu, "wb") as sortie_fichier:
                while taille <= montage_editeur.TAILLE_MAX_VIDEO:
                    morceau = await fichier.read(1024 * 1024)
                    if not morceau:
                        break
                    taille += len(morceau)
                    sortie_fichier.write(morceau)
            if taille > montage_editeur.TAILLE_MAX_VIDEO:
                os.remove(recu)
                raise montage_editeur.ErreurEditeur(f"Vidéo trop lourde ({montage_editeur.TAILLE_MAX_VIDEO // (1024 * 1024)} Mo maximum).")
            await run_in_threadpool(montage_editeur.ajouter_video, montage, sortie, recu, plage[0], plage[1] - plage[0], plage[2], depart)
        else:
            octets = await fichier.read(montage_editeur.TAILLE_MAX_IMAGE + 1)
            montage_editeur.ajouter_illustration(montage, sortie, octets, plage[0], plage[1], plage[2], "import")
    except montage_editeur.ErreurEditeur as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    return _reponse_editeur(identifiant, montage, sortie, resume=["Illustration ajoutée"], refus=[])


@app.post("/montage-video/{identifiant}/editeur/{numero}/illustrations/generer")
async def montage_editeur_generer_illustration(identifiant: str, numero: int, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    if montage["etat"] == "en_cours":
        return JSONResponse({"erreur": "Un rendu est en cours : attendez qu'il se termine."}, status_code=409)
    try:
        corps = await request.json()
        prompt = " ".join(str(corps.get("prompt") or "").split())[:400]
    except (ValueError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    plage = _lire_plage_illustration(corps.get("debut"), corps.get("fin"), corps.get("mode"))
    if not prompt or not plage:
        return JSONResponse({"erreur": "Décrivez l'image à créer."}, status_code=400)
    try:
        octets = await run_in_threadpool(_generer_image_illustration, prompt, sortie["format"] == "vertical", plage[2] == "plein")
        montage_editeur.ajouter_illustration(montage, sortie, octets, plage[0], plage[1], plage[2], "ia", prompt)
    except montage_editeur.ErreurEditeur as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Image non générée : {str(erreur)[:200]}"}, status_code=502)
    return _reponse_editeur(identifiant, montage, sortie, resume=["Illustration créée par l'IA"], refus=[])


@app.get("/montage-video/charte")
def montage_charte_lire(request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    return JSONResponse({"charte": charte_montage.lire(db), "polices": list(charte_montage.POLICES), "arrondis": list(charte_montage.ARRONDIS)})


@app.post("/montage-video/charte")
async def montage_charte_enregistrer(request: Request, db: Session = Depends(obtenir_session)):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        brut = await request.json()
    except ValueError:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    return JSONResponse({"charte": charte_montage.enregistrer(db, brut)})


@app.post("/montage-video/{identifiant}/editeur/{numero}/cartes/ajouter")
async def montage_editeur_ajouter_carte(identifiant: str, numero: int, request: Request):
    """Dessine une carte (etape, info, chiffre, citation, titre) aux couleurs de la charte et l'ajoute a la position demandee."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    if montage["etat"] == "en_cours":
        return JSONResponse({"erreur": "Un rendu est en cours : attendez qu'il se termine."}, status_code=409)
    try:
        corps = await request.json()
        debut, duree = float(corps.get("debut") or 0), float(corps.get("duree") or 3.5)
        montage_editeur.ajouter_carte(montage, sortie, str(corps.get("type")), corps.get("textes"), debut, duree, str(corps.get("place") or "haut"), bool(corps.get("anime", True)))
    except montage_editeur.ErreurEditeur as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    return _reponse_editeur(identifiant, montage, sortie, resume=["Carte ajoutée"], refus=[])


@app.post("/montage-video/{identifiant}/editeur/{numero}/cartes/proposer")
async def montage_editeur_proposer_cartes(identifiant: str, numero: int, request: Request, db: Session = Depends(obtenir_session)):
    """L'IA propose des cartes a partir de ce qui est dit (etape, chiffre, citation...), les dessine et les place."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    if montage["etat"] == "en_cours":
        return JSONResponse({"erreur": "Un rendu est en cours : attendez qu'il se termine."}, status_code=409)
    claude_generation.definir_regles_montage(regles_montage.textes(db))
    phrases_montage = montage_parole.phrases_sur_montage(sortie["phrases"], sortie["segments"])
    try:
        cartes = await run_in_threadpool(_cartes_depuis_transcription, phrases_montage, montage_parole.duree_montee(sortie["segments"]))
    except Exception as erreur:
        return JSONResponse({"erreur": f"L'IA n'a pas pu proposer de cartes : {str(erreur)[:200]}"}, status_code=502)
    resume, refus = [], []
    for carte in cartes:
        # La transcription fournie est celle du montage : on revient aux temps de la video d'origine, qui sont ceux de l'etat.
        debut_source = montage_parole.montage_vers_source(carte["debut"], sortie["segments"])
        try:
            montage_editeur.ajouter_carte(montage, sortie, carte["type"], carte["textes"], debut_source, carte["duree"], "haut")
            resume.append(f"Carte « {montage_parole._mmss(carte['debut'])} » : " + (carte["textes"].get("titre") or carte["textes"].get("valeur") or carte["textes"].get("texte") or "")[:50])
        except montage_editeur.ErreurEditeur as erreur:
            refus.append(str(erreur))
    if not cartes:
        refus.append("Aucun moment de la vidéo ne s'y prêtait : ajoutez une carte à la main.")
    return _reponse_editeur(identifiant, montage, sortie, resume=resume, refus=refus)


@app.post("/montage-video/{identifiant}/editeur/{numero}/plans-video/generer")
async def montage_editeur_generer_plan_video(identifiant: str, numero: int, request: Request):
    """Cree un court plan video par IA (Veo, avec un cout reel) en tache de fond ; l'avancement est dans l'etat de l'editeur."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    try:
        corps = await request.json()
        debut = float(corps.get("debut") or 0)
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    try:
        montage_editeur.lancer_plan_video(montage, sortie, corps.get("prompt"), debut, corps.get("mode"), corps.get("qualite"), _generer_plan_video)
    except montage_editeur.ErreurEditeur as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    return _reponse_editeur(identifiant, montage, sortie, resume=["Création du plan vidéo lancée (une à quelques minutes)"], refus=[])


@app.get("/montage-video/{identifiant}/editeur/{numero}/illustrations/{illustration_id}/video")
def montage_editeur_video_illustration(identifiant: str, numero: int, illustration_id: str, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    chemin = montage_editeur.fichier_video_illustration(sortie, illustration_id) if sortie else None
    if not chemin:
        return JSONResponse({"erreur": "Plan vidéo introuvable."}, status_code=404)
    return FileResponse(chemin, media_type="video/mp4")


@app.get("/montage-video/{identifiant}/editeur/{numero}/illustrations/{illustration_id}")
def montage_editeur_fichier_illustration(identifiant: str, numero: int, illustration_id: str, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    chemin = montage_editeur.fichier_illustration(sortie, illustration_id) if sortie else None
    if not chemin:
        return JSONResponse({"erreur": "Illustration introuvable."}, status_code=404)
    return FileResponse(chemin, media_type="image/png" if chemin.endswith(".png") else "image/jpeg")


@app.post("/montage-video/{identifiant}/editeur/{numero}/commande")
async def montage_editeur_commande(identifiant: str, numero: int, request: Request, db: Session = Depends(obtenir_session)):
    """Commande en langage naturel (« retire les répétitions », « illustre les idées principales »...) traduite par l'IA en modifications."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    if montage["etat"] == "en_cours":
        return JSONResponse({"erreur": "Un rendu est en cours : attendez qu'il se termine."}, status_code=409)
    try:
        commande = " ".join(str((await request.json()).get("commande") or "").split())[:500]
    except (ValueError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    if not commande:
        return JSONResponse({"erreur": "Écrivez une commande."}, status_code=400)
    claude_generation.definir_regles_montage(regles_montage.textes(db))
    try:
        reponse_ia = await run_in_threadpool(_commande_editeur, commande, sortie["phrases"], sortie["segments"], montage["infos"]["duree"])
    except Exception as erreur:
        return JSONResponse({"erreur": f"L'IA n'a pas pu traiter la commande : {str(erreur)[:200]}"}, status_code=502)

    operations, illustrations = [], []
    for action in reponse_ia["actions"]:
        genre = action["type"]
        if genre == "illustration":
            if action.get("prompt") and len(illustrations) < 4:
                illustrations.append(action)
        elif genre == "alterne":
            operations.append({"type": "reglage", "cle": "alterne", "valeur": bool(action.get("valeur"))})
        elif genre == "mot_en_gros":
            operations.append({"type": "mot_en_gros", "mots": action.get("texte")})
        else:
            operations.append({**action, "type": genre})
    resume, refus = montage_editeur.appliquer_operations(montage, sortie, operations) if operations else ([], [])

    def creer(action):
        plein = action.get("mode") == "plein"
        return action, _generer_image_illustration(action["prompt"], sortie["format"] == "vertical", plein)

    if illustrations:
        resultats = await asyncio.gather(*[run_in_threadpool(creer, a) for a in illustrations], return_exceptions=True)
        for action, resultat in zip(illustrations, resultats):
            if isinstance(resultat, Exception):
                refus.append(f"Illustration non générée : {str(resultat)[:120]}")
                continue
            try:
                montage_editeur.ajouter_illustration(montage, sortie, resultat[1], action["debut"], action["fin"] if action["fin"] > action["debut"] else action["debut"] + 3.0,
                                                     "plein" if action.get("mode") == "plein" else "incrust", "ia", action["prompt"])
                resume.append(f"Illustration créée à {montage_parole._mmss(action['debut'])}")
            except montage_editeur.ErreurEditeur as erreur:
                refus.append(str(erreur))
    return _reponse_editeur(identifiant, montage, sortie, resume=resume, refus=refus, reponse=reponse_ia["reponse"])


def _heberger_video(octets: bytes, nom: str) -> str:
    return ovh_upload.envoyer_octets(octets, nom)


def _kit_publication_montage(phrases, accroche):
    return claude_generation.kit_publication_montage(phrases, accroche)


@app.get("/montage-video/clients")
def montage_liste_clients(request: Request, db: Session = Depends(obtenir_session)):
    """Fiches proposees pour publier une video montee : [{"id", "nom"}]."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    clients = db.query(models.Client).order_by(models.Client.favori_publication_multi.desc(), models.Client.nom).all()
    return JSONResponse({"clients": [{"id": c.id, "nom": c.nom} for c in clients]})


@app.post("/montage-video/{identifiant}/editeur/{numero}/publication/preparer")
def montage_publication_preparer(identifiant: str, numero: int, request: Request):
    """Heberge la video rendue et prepare son texte de publication (en arriere-plan) ; suivi avec .../publication/etat."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    try:
        etat = montage_publication.lancer_preparation(montage, sortie, numero, _heberger_video, _kit_publication_montage)
    except montage_publication.ErreurPublication as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    return JSONResponse({**etat, "non_rendu": montage_publication.non_rendu(sortie)})


@app.get("/montage-video/{identifiant}/editeur/{numero}/publication/etat")
def montage_publication_etat(identifiant: str, numero: int, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    return JSONResponse({**montage_publication.etat_publication(montage, numero, sortie["version"]), "non_rendu": montage_publication.non_rendu(sortie)})


@app.post("/montage-video/{identifiant}/editeur/{numero}/publication/composeur")
async def montage_publication_vers_composeur(identifiant: str, numero: int, request: Request, db: Session = Depends(obtenir_session)):
    """Envoie la video hebergee et son texte au composeur multi-reseaux de la fiche choisie (brouillon garde dans la session)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    try:
        corps = await request.json()
        client = db.get(models.Client, int(corps.get("client_id")))
        texte = str(corps.get("texte") or "")[:3000]
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    if not client:
        return JSONResponse({"erreur": "Choisissez la fiche pour laquelle publier."}, status_code=400)
    etat = montage_publication.etat_publication(montage, numero, sortie["version"])
    if etat["hebergement"] != "pret":
        return JSONResponse({"erreur": "La vidéo n'est pas encore prête à être publiée : lancez la préparation."}, status_code=409)
    request.session["brouillon_vocal"] = {"client_id": client.id, "texte": texte, "video_url": etat["url"]}
    _archiver_creation(db, client.id, "video", sortie["titre"], [etat["url"]], format_video=sortie["format"], duree=sortie["duree"], meta={"legende": texte, "source": "montage"})
    return JSONResponse({"url": f"/publication-multi?client_id={client.id}"})


@app.post("/montage-video/{identifiant}/editeur/{numero}/publication/bibliotheque")
async def montage_publication_vers_bibliotheque(identifiant: str, numero: int, request: Request, db: Session = Depends(obtenir_session)):
    """Garde la video hebergee (et son texte) dans la bibliotheque /videos."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    etat = montage_publication.etat_publication(montage, numero, sortie["version"])
    if etat["hebergement"] != "pret":
        return JSONResponse({"erreur": "La vidéo n'est pas encore hébergée : lancez la préparation."}, status_code=409)
    existante = db.query(models.VideoMontee).filter(models.VideoMontee.url == etat["url"]).first()
    if existante:
        return JSONResponse({"id": existante.id, "deja": True})
    courant = montage["publication"][numero]
    ligne = models.VideoMontee(
        titre=((etat["kit"] or {}).get("titre") or sortie["titre"])[:150], url=etat["url"], nom_distant=courant.get("nom_distant", ""),
        duree=sortie["duree"], format=sortie["format"], kit_json=json.dumps(etat["kit"] or {}, ensure_ascii=False),
    )
    db.add(ligne)
    db.commit()
    _archiver_creation(db, None, "video", ligne.titre, [ligne.url], format_video=sortie["format"], duree=sortie["duree"], meta={"legende": ((etat["kit"] or {}).get("texte") or ""), "source": "montage"})
    return JSONResponse({"id": ligne.id, "deja": False})


@app.get("/videos", response_class=HTMLResponse)
def bibliotheque_videos(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    videos = db.query(models.VideoMontee).order_by(models.VideoMontee.cree_le.desc()).all()
    lignes = []
    for v in videos:
        try:
            kit = json.loads(v.kit_json or "{}")
        except ValueError:
            kit = {}
        lignes.append({"video": v, "kit": kit, "legende": ((kit.get("texte") or "") + ("\n\n" + " ".join("#" + h for h in kit.get("hashtags", [])) if kit.get("hashtags") else "")).strip()})
    return templates.TemplateResponse(request, "videos_montees.html", {"page_actuelle": "videos", "lignes": lignes})


@app.post("/videos/{video_id}/supprimer")
def bibliotheque_supprimer(video_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    video = db.get(models.VideoMontee, video_id)
    if video:
        nom_distant = video.nom_distant
        db.delete(video)
        db.commit()
        if nom_distant:
            try:
                ovh_upload.supprimer_fichier(nom_distant)
            except Exception:
                pass
    return RedirectResponse("/videos", status_code=303)


@app.post("/videos/{video_id}/remonter")
async def bibliotheque_remonter(video_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Reprend une video de la bibliotheque comme nouvelle video source (telechargee depuis l'hebergement), avec les reglages par defaut."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    video = db.get(models.VideoMontee, video_id)
    if not video:
        return RedirectResponse("/videos", status_code=303)
    identifiant, dossier = montage_parole.nouveau_dossier_montage()
    source = os.path.join(dossier, "source.mp4")

    def telecharger():
        taille = 0
        with requests.get(video.url, stream=True, timeout=60) as reponse:
            reponse.raise_for_status()
            with open(source, "wb") as sortie:
                for morceau in reponse.iter_content(1024 * 1024):
                    taille += len(morceau)
                    if taille > montage_parole.TAILLE_MAX_SOURCE:
                        raise RuntimeError("Vidéo trop lourde.")
                    sortie.write(morceau)
        montage_parole.sonde(source)

    try:
        await run_in_threadpool(telecharger)
    except Exception:
        shutil.rmtree(dossier, ignore_errors=True)
        return RedirectResponse("/videos?erreur=1", status_code=303)
    opts = await run_in_threadpool(_options_montage, {}, dossier, db)
    montage_parole.lancer_montage(identifiant, dossier, source, opts, _choisir_retouches, _choisir_extraits, _choisir_tendance)
    return RedirectResponse(f"/montage-video?id={identifiant}", status_code=303)


@app.post("/montage-video/{identifiant}/editeur/{numero}/rendre")
def montage_editeur_rendre(identifiant: str, numero: int, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    if montage["etat"] == "en_cours":
        return JSONResponse({"erreur": "Un rendu est déjà en cours."}, status_code=409)
    montage_editeur.lancer_rendu(identifiant, numero)
    return JSONResponse({"id": identifiant})


@app.post("/montage-video/{identifiant}/editeur/{numero}/apercu-rapide")
def montage_editeur_apercu_rapide(identifiant: str, numero: int, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage, sortie = _montage_et_sortie(identifiant, numero)
    if not sortie:
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    if montage["etat"] == "en_cours":
        return JSONResponse({"erreur": "Un rendu est déjà en cours."}, status_code=409)
    montage_editeur.lancer_apercu_rapide(identifiant, numero)
    return JSONResponse({"id": identifiant})


@app.get("/montage-video/{identifiant}/apercu-rapide/{numero}.mp4")
def montage_editeur_apercu_rapide_fichier(identifiant: str, numero: int, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    montage = montage_parole.MONTAGES.get(identifiant)
    chemin = montage_editeur.fichier_apercu_rapide(montage, numero) if montage else None
    if not chemin:
        return JSONResponse({"erreur": "Aperçu pas encore prêt."}, status_code=404)
    return FileResponse(chemin, media_type="video/mp4")


@app.get("/montage-video/{identifiant}/apercu.mp4")
def montage_editeur_apercu(identifiant: str, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    montage = montage_parole.MONTAGES.get(identifiant)
    chemin = montage_editeur.fichier_apercu(montage) if montage else None
    if not chemin:
        return JSONResponse({"erreur": "Aperçu pas encore prêt."}, status_code=404)
    return FileResponse(chemin, media_type="video/mp4")


@app.post("/montage-video/{identifiant}/reviser")
async def montage_video_reviser(identifiant: str, request: Request, db: Session = Depends(obtenir_session)):
    """
    Relecture : applique les notes de l'utilisateur (« a 0:12, zoom ici », « enleve cette phrase »...) a l'un des montages et le refait
    depuis la video d'origine, sans retranscrire. Corps : {"numero": int, "notes": [{"t": secondes sur le montage, "texte": str}]}.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    montage = montage_parole.MONTAGES.get(identifiant)
    if not montage or not montage.get("sorties") or not os.path.exists(montage["source"]):
        return JSONResponse({"erreur": "Ce montage n'est plus disponible : relancez-le."}, status_code=404)
    if montage["etat"] == "en_cours":
        return JSONResponse({"erreur": "Un montage est déjà en cours pour cette vidéo."}, status_code=409)
    try:
        corps = await request.json()
        numero = int(corps.get("numero"))
        notes = [{"t": float(n["t"]), "texte": " ".join(str(n["texte"]).split())[:300]} for n in corps.get("notes", [])]
    except (ValueError, TypeError, KeyError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    notes = [n for n in notes if n["texte"] and n["t"] >= 0]
    if not 0 <= numero < len(montage["sorties"]):
        return JSONResponse({"erreur": "Montage introuvable."}, status_code=404)
    if not 1 <= len(notes) <= 20:
        return JSONResponse({"erreur": "Écrivez entre 1 et 20 notes."}, status_code=400)
    claude_generation.definir_regles_montage(regles_montage.textes(db))
    montage_parole.lancer_revision(identifiant, numero, notes, _interpreter_annotations)
    return JSONResponse({"id": identifiant})


@app.post("/montage-video/{identifiant}/annuler-revision")
async def montage_video_annuler_revision(identifiant: str, request: Request):
    """Revient a la version precedente d'un montage (annule la derniere relecture). Corps : {"numero": int}."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    try:
        numero = int((await request.json()).get("numero"))
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    if not montage_parole.annuler_revision(identifiant, numero):
        return JSONResponse({"erreur": "Pas de version précédente."}, status_code=404)
    return JSONResponse({"ok": True})


@app.get("/montage-video/{identifiant}/etat")
def montage_video_etat(identifiant: str, request: Request):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    etat = montage_parole.etat_montage(identifiant)
    if etat is None:
        return JSONResponse({"erreur": "Montage introuvable (le serveur a peut-être redémarré) : relancez-le."}, status_code=404)
    return JSONResponse(etat)


@app.get("/montage-video/{identifiant}/fichier/{numero}")
def montage_video_fichier(identifiant: str, numero: int, request: Request, telecharger: int = 0):
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée."}, status_code=401)
    chemin = montage_parole.fichier_sortie(identifiant, numero)
    if not chemin:
        return JSONResponse({"erreur": "Fichier introuvable."}, status_code=404)
    return FileResponse(chemin, media_type="video/mp4", filename=f"montage-{numero + 1}.mp4" if telecharger else None)


# --- Copie des posts d'une fiche vers une autre (fiche ajoutee en cours de mois) ---

STATUTS_POSTS_COPIABLES = ("BROUILLON", "A_PUBLIER")


def _condition_post_copiable():
    """Brouillons, programmes et publies ; jamais un post rejete par Google ni supprime."""
    return (models.Post.statut.in_(STATUTS_POSTS_COPIABLES)) | (
        models.Post.statut.like("PUBLIE\\_%", escape="\\") & (models.Post.statut != "PUBLIE_REJECTED")
    )


def _posts_copiables_du_mois(db: Session, source_id: int, annee: int, mois: int) -> list:
    """Posts d'une fiche rattaches a un mois (date prevue, sinon date de creation) : brouillons, programmes et publies (pas les rejetes)."""
    debut = date(annee, mois, 1)
    fin = date(annee + (mois == 12), mois % 12 + 1, 1)
    posts = (
        db.query(models.Post)
        .filter(models.Post.client_id == source_id)
        .filter(_condition_post_copiable())
        .all()
    )
    retenus = []
    for post in posts:
        jour = post.date_prevue or (post.cree_le.date() if post.cree_le else None)
        if jour and debut <= jour < fin:
            retenus.append((jour, post))
    retenus.sort(key=lambda element: (element[0], element[1].heure_prevue or "", element[1].id))
    return [post for _, post in retenus]


@app.get("/clients/{client_id}/posts-a-copier")
def posts_a_copier(client_id: int, request: Request, source: int, mois: str = "", db: Session = Depends(obtenir_session)):
    """Liste des posts de la fiche `source` pour un mois (AAAA-MM, mois en cours par defaut), avec le repere « date passee » et « deja present »."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    cible, origine = db.get(models.Client, client_id), db.get(models.Client, source)
    if not cible or not origine or origine.id == cible.id:
        return JSONResponse({"erreur": "Choisissez une autre fiche."}, status_code=400)
    maintenant = datetime.now(ZoneInfo("Europe/Brussels")).replace(tzinfo=None)
    try:
        annee, numero_mois = (int(x) for x in mois.split("-")) if mois else (maintenant.year, maintenant.month)
        date(annee, numero_mois, 1)
    except ValueError:
        return JSONResponse({"erreur": "Mois invalide."}, status_code=400)
    textes_existants = {
        (t or "").strip()
        for (t,) in db.query(models.Post.texte).filter(models.Post.client_id == cible.id, models.Post.statut != "SUPPRIME").all()
    }
    libelles = {"BROUILLON": "Brouillon", "A_PUBLIER": "Programmé"}
    posts = []
    for post in _posts_copiables_du_mois(db, origine.id, annee, numero_mois):
        passe = bool(post.date_prevue) and _heure_prevue_atteinte(post.date_prevue, post.heure_prevue, maintenant)
        posts.append({
            "id": post.id, "titre": post.titre or "", "texte": post.texte or "", "image_url": post.image_url or "",
            "date": post.date_prevue.isoformat() if post.date_prevue else "", "heure": post.heure_prevue or "",
            "statut": libelles.get(post.statut, "Publié"), "passe": passe or post.statut.startswith("PUBLIE_"),
            "deja_present": (post.texte or "").strip() in textes_existants,
        })
    return JSONResponse({"posts": posts, "source": origine.nom})


def _remplacements_saisis(brut: str) -> list:
    """Lignes « ancien => nouveau » (ou → / ->) : 10 remplacements au plus ; une ligne sans separateur est ignoree."""
    paires = []
    for ligne in (brut or "").splitlines()[:10]:
        for separateur in ("=>", "\u2192", "->"):
            if separateur in ligne:
                ancien, nouveau = (x.strip() for x in ligne.split(separateur, 1))
                if ancien:
                    paires.append((ancien, nouveau))
                break
    return paires


@app.post("/clients/{client_id}/posts/copier")
async def copier_posts_depuis_une_fiche(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Copie des posts d'une autre fiche vers celle-ci, sans rien reecrire : memes textes, images, boutons et dates (une date
    deja passee est retiree : le post arrive en brouillon a reprogrammer). Brouillons a valider par defaut ; avec
    programmer_direct, les posts qui etaient programmes (date a venir) le sont aussi ici. remplacements : « ancien => nouveau »
    applique aux titres et textes (nom de ville, d'agence...).
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    cible = db.get(models.Client, client_id)
    donnees = await request.json()
    try:
        origine = db.get(models.Client, int(donnees.get("source_id") or 0))
        identifiants = [int(i) for i in (donnees.get("post_ids") or [])][:60]
    except (TypeError, ValueError):
        origine, identifiants = None, []
    if not cible or not origine or origine.id == cible.id:
        return JSONResponse({"erreur": "Choisissez une autre fiche."}, status_code=400)
    if not identifiants:
        return JSONResponse({"erreur": "Cochez au moins un post."}, status_code=400)
    remplacements = _remplacements_saisis(donnees.get("remplacements"))
    programmer_direct = bool(donnees.get("programmer_direct"))
    maintenant = datetime.now(ZoneInfo("Europe/Brussels")).replace(tzinfo=None)

    def adapter(texte):
        for ancien, nouveau in remplacements:
            texte = (texte or "").replace(ancien, nouveau)
        return texte

    sources = {
        p.id: p for p in db.query(models.Post)
        .filter(models.Post.id.in_(identifiants), models.Post.client_id == origine.id, _condition_post_copiable()).all()
    }
    copies = programmes = sans_date = 0
    for identifiant in identifiants:
        post = sources.get(identifiant)
        if not post:
            continue
        passee = bool(post.date_prevue) and _heure_prevue_atteinte(post.date_prevue, post.heure_prevue, maintenant)
        garder_date = bool(post.date_prevue) and not passee
        direct = programmer_direct and garder_date
        db.add(models.Post(
            client_id=cible.id, titre=adapter(post.titre), texte=adapter(post.texte), image_url=post.image_url,
            prompt_image=post.prompt_image, type_appel_action=post.type_appel_action, url_appel_action=post.url_appel_action,
            type_post=post.type_post, evenement_titre=adapter(post.evenement_titre),
            evenement_date_debut=post.evenement_date_debut, evenement_heure_debut=post.evenement_heure_debut,
            evenement_date_fin=post.evenement_date_fin, evenement_heure_fin=post.evenement_heure_fin,
            offre_code=post.offre_code, offre_url=post.offre_url, offre_conditions=adapter(post.offre_conditions),
            statut="A_PUBLIER" if direct else "BROUILLON",
            date_prevue=post.date_prevue if garder_date else None, heure_prevue=post.heure_prevue if garder_date else None,
        ))
        copies += 1
        programmes += direct
        sans_date += not garder_date
    db.commit()
    return JSONResponse({"copies": copies, "programmes": programmes, "sans_date": sans_date})


# --- Publication multi-reseaux (Google + Facebook + Instagram) ---


def _suggestions_du_jour_json(db: Session, client_id: int) -> str:
    """
    Sujets tendance deja generes ce matin par le planificateur (voir
    planificateur.generer_suggestions_quotidiennes), en JSON - permet au
    composeur de les afficher directement a l'ouverture, sans appel IA en
    direct via le bouton "Sujets tendance du jour" (qui reste disponible en
    repli si le lot du jour est vide ou perime). Meme forme que la reponse
    de /publication-multi/{client_id}/sujets_tendance pour reutiliser le
    meme code JS de rendu.
    """
    suggestions = (
        db.query(models.SuggestionSujetJour)
        .filter_by(client_id=client_id)
        .order_by(models.SuggestionSujetJour.id)
        .all()
    )
    return json.dumps([
        {
            "sujet": s.sujet, "titre_article": s.titre_article,
            "source": s.source, "url": s.url, "extrait": s.extrait,
        }
        for s in suggestions
    ])


def _reseaux_disponibles_client(client: "models.Client") -> dict:
    """
    LinkedIn : le profil personnel et la page entreprise sont deux reseaux
    distincts (voir /linkedin/comptes et linkedin_pages.py).
    """
    return {
        "google": bool(client.account_id and client.location_id),
        "facebook": bool(client.page_id_meta and client.token_page_meta),
        "instagram": bool(client.instagram_id_meta and client.token_instagram),
        "linkedin": bool(client.compte_linkedin_id),
        "linkedin_page": bool(client.compte_linkedin_page_id),
        "wordpress": bool(client.wordpress_url and client.wordpress_utilisateur and client.wordpress_mot_de_passe),
        "youtube": bool(client.compte_youtube_id),
    }


def _posts_multi_programmes(db: Session, client: "models.Client") -> dict:
    return {
        "google": (
            db.query(models.Post)
            .filter_by(client_id=client.id, statut="A_PUBLIER")
            .order_by(models.Post.date_prevue)
            .all()
        ),
        "facebook": (
            db.query(models.PostMetaProgramme)
            .filter_by(client_id=client.id, etat="EN_ATTENTE")
            .order_by(models.PostMetaProgramme.publier_le)
            .all()
        ),
        "instagram": (
            db.query(models.PostInstagramProgramme)
            .filter_by(client_id=client.id, etat="EN_ATTENTE")
            .order_by(models.PostInstagramProgramme.publier_le)
            .all()
        ),
        "linkedin": (
            db.query(models.PostLinkedInProgramme)
            .filter_by(compte_linkedin_id=client.compte_linkedin_id, etat="EN_ATTENTE")
            .order_by(models.PostLinkedInProgramme.publier_le)
            .all()
            if client.compte_linkedin_id else []
        ),
        "linkedin_page": (
            db.query(models.PostLinkedInProgramme)
            .filter_by(compte_linkedin_id=client.compte_linkedin_page_id, etat="EN_ATTENTE")
            .order_by(models.PostLinkedInProgramme.publier_le)
            .all()
            if client.compte_linkedin_page_id else []
        ),
    }


def _fiches_source_avis(db: Session, client: "models.Client") -> list:
    """
    Fiches Google dont on peut tirer un avis pour ce client : sa propre fiche, ou (client cree pour gerer des
    reseaux sociaux, sans fiche, ou dont l'entreprise a plusieurs fiches) celle d'un autre client. Celles dont le nom
    commence comme le sien viennent en premier (« Nico Serrurerie - Ath » pour « Nico Serrurerie - Reseaux »).
    """
    fiches = db.query(models.Client).filter(models.Client.account_id != "", models.Client.location_id != "").all()
    fiches = [f for f in fiches if f.account_id and f.location_id]
    debut = ((client.nom or "").replace("-", " ").split() or [""])[0].lower()
    fiches.sort(key=lambda f: (f.id != client.id, not (debut and (f.nom or "").lower().startswith(debut)), (f.nom or "").lower()))
    return [{"id": f.id, "nom": f.nom} for f in fiches]


def _message_resultat_publication(reseaux: list, publier_le_par_reseau: dict) -> str:
    """
    Phrase de confirmation affichee apres /publier : distingue les reseaux publies tout de suite de ceux
    programmes (chacun pouvant avoir sa propre date/heure, voir la case "Utiliser un horaire different selon le
    reseau"), plutot qu'un simple "publie"/"programme" qui ne refletait pas un envoi a heures differentes.
    """
    immediats = [r for r in reseaux if not publier_le_par_reseau.get(r)]
    programmes = [r for r in reseaux if publier_le_par_reseau.get(r)]
    noms = lambda rs: ", ".join(claude_generation.NOMS_RESEAUX.get(r, r) for r in rs)  # noqa: E731
    if not programmes:
        return "Publication publiée avec succès sur les réseaux sélectionnés."
    if not immediats:
        horaires = {publier_le_par_reseau[r] for r in programmes}
        if len(horaires) == 1:
            return f"Publication programmée avec succès pour le {next(iter(horaires)).strftime('%d/%m/%Y à %H:%M')}."
        return "Publication programmée avec succès, avec un horaire différent selon le réseau."
    return f"Publication publiée immédiatement sur {noms(immediats)}, et programmée sur {noms(programmes)}."


def _images_deja_utilisees(db: Session, client: "models.Client", limite: int = NB_POSTS_RECENTS_PHOTO) -> set:
    """
    URLs d'images utilisees dans les publications les plus recentes de ce client, tous reseaux confondus (voir
    _publications_multi_reseaux) - pour avertir si on s'apprete a reutiliser la meme photo dans le composeur
    (meme principe que client_detail.html, mais limite a Google jusqu'ici). Comparaison par URL exacte : une
    publication hors plateforme (avec_externes=False ici, pour rester rapide) ou dont l'hebergement a change
    d'URL entre temps ne sera pas detectee - ne se trompe jamais dans l'autre sens.
    """
    lignes = _publications_multi_reseaux(db, client, limite=limite, avec_externes=False)
    return {url for ligne in lignes for url in (ligne.get("images") or []) if url and url.startswith("http")}


def _contexte_publication_multi(
    db: Session, client: "models.Client", texte_base: str = "", reseaux_coches: list = None,
    variantes: dict = None, erreur: str = None, resultat: str = None,
    prompt_image_initial: str = "", origine_vocale: bool = False, image_url_initial: str = "", video_url_initial: str = "",
    faits_client: str = "", question_client: str = "",
) -> dict:
    reponses_client = [
        {"id": r.id, "question": r.question or "", "date": r.cree_le.strftime("%d/%m/%Y") if r.cree_le else "", "texte": (r.reponse_transcrite or "")[:4000]}
        for r in _reponses_interview_recentes(client, 10)
    ]
    return {
        "client": client,
        "faits_client": faits_client, "question_client": question_client,
        "reponses_client_json": json.dumps(reponses_client, ensure_ascii=False).replace("</", "<\\/"),
        "reseaux_disponibles": _reseaux_disponibles_client(client),
        "texte_base": texte_base,
        "reseaux_coches": reseaux_coches or [],
        "variantes": variantes or {},
        "erreur": erreur,
        "resultat": resultat,
        "posts_programmes": _posts_multi_programmes(db, client),
        "publications_programmees": sorted(
            [l for l in _publications_multi_reseaux(db, client, limite=200, avec_externes=False) if l["a_venir"]],
            key=lambda l: (l["date"], l.get("heure") or "00:00"),
        ),
        "suggestions_du_jour_json": _suggestions_du_jour_json(db, client.id),
        "modele_titre": _reglages_titre_client(client),
        "veille_type": client.veille_type or ("seo" if client.nom == "Jonathan Hauet Marketing" else ""),
        "themes_actualite_texte": client.themes_actualite or "",
        "prompt_image_initial": prompt_image_initial,
        "options_appel_action": google_publish.OPTIONS_APPEL_ACTION,
        "origine_vocale": origine_vocale,
        "image_url_initial": image_url_initial,
        "video_url_initial": video_url_initial,
        "modeles_visuels_json": json.dumps(modeles_visuels.description_pour_page()).replace("</", "<\\/"),
        "fiches_source_avis": _fiches_source_avis(db, client),
        "brouillons_whatsapp_en_attente": (
            db.query(models.BrouillonWhatsApp).filter_by(client_id=client.id).order_by(models.BrouillonWhatsApp.id).all()
        ),
        "pistes_musicales": db.query(models.PisteMusicale).order_by(models.PisteMusicale.nom).all(),
        "images_deja_utilisees_json": json.dumps(sorted(_images_deja_utilisees(db, client))),
    }


@app.post("/publication-multi/{client_id}/favori/basculer")
def publication_multi_basculer_favori(
    client_id: int, request: Request, retour: str = Form("multi"), db: Session = Depends(obtenir_session)
):
    """
    Bascule le statut favori (etoile) d'un client - meme champ (favori_publication_multi)
    utilise sur la liste de choix de /publication-multi ET sur la liste principale des
    clients (retour="liste") : un favori se veut le meme partout, pas specifique a un ecran.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if client:
        client.favori_publication_multi = not client.favori_publication_multi
        db.commit()

    return RedirectResponse("/" if retour == "liste" else "/publication-multi", status_code=303)


@app.post("/clients/{client_id}/alerte-posts/basculer")
def basculer_alerte_posts_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Active/desactive l'alerte « aucun post programme le mois prochain » d'une fiche (liste des clients)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client introuvable")
    client.alerte_posts_desactivee = not client.alerte_posts_desactivee
    db.commit()
    return {"alerte_posts_desactivee": bool(client.alerte_posts_desactivee)}


@app.get("/publication-multi", response_class=HTMLResponse)
def publication_multi_choix_client(request: Request, client_id: int = None, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    if not client_id:
        clients = (
            db.query(models.Client)
            .order_by(models.Client.favori_publication_multi.desc(), models.Client.nom)
            .all()
        )
        return templates.TemplateResponse(request, "publication_multi_choix.html", {"clients": clients})

    client = db.get(models.Client, client_id)
    if not client:
        return RedirectResponse("/publication-multi", status_code=303)

    # Brouillon issu de la capture vocale (voir /publication-multi/{id}/vocal) :
    # laisse dans la session le temps d'une redirection plutot que via un
    # query param (texte potentiellement long) ou une table dediee.
    brouillon_vocal = request.session.pop("brouillon_vocal", None)
    if brouillon_vocal and brouillon_vocal.get("client_id") == client.id:
        return templates.TemplateResponse(
            request, "publication_multi.html",
            _contexte_publication_multi(
                db, client, texte_base=brouillon_vocal.get("texte", ""),
                prompt_image_initial=brouillon_vocal.get("prompt_image", ""), origine_vocale=True,
                image_url_initial=brouillon_vocal.get("image_url") or "", video_url_initial=brouillon_vocal.get("video_url") or "",
                faits_client=brouillon_vocal.get("transcription") or "", question_client=brouillon_vocal.get("question") or "",
            ),
        )

    return templates.TemplateResponse(
        request, "publication_multi.html", _contexte_publication_multi(db, client),
    )


@app.post("/publication-multi/{client_id}/adapter")
async def publication_multi_adapter(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Appelee en JS (fetch) depuis publication_multi.html, pas en navigation
    complete : un envoi de formulaire classique reinitialiserait le champ
    fichier image deja selectionne (les navigateurs ne permettent pas de le
    re-remplir apres un rechargement de page), ce qui obligerait a le
    rejoindre une seconde fois avant de publier. Renvoie du JSON, pas du HTML.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    donnees = await request.json()
    texte_base = (donnees.get("texte_base") or "").strip()
    reseaux = donnees.get("reseaux") or []
    marque = bool(donnees.get("marque"))

    if not texte_base:
        return JSONResponse({"erreur": "Le texte de base est obligatoire."}, status_code=400)
    if not reseaux:
        return JSONResponse({"erreur": "Selectionnez au moins un reseau."}, status_code=400)

    try:
        # Contenu de marque : les hashtags fixes de cette agence (souvent locaux) ne sont pas ajoutes.
        prevue = _date_publication_demandee(donnees)
        variantes = claude_generation.adapter_post_multi_reseaux(
            texte_base, reseaux, _contexte_ia_client(client, marque=marque), "" if marque else client.hashtags_fixes,
            voix_reseaux=None if marque else linkedin_pages.voix_du_client(db, client), nom_entreprise=client.nom_affiche_carrousel or client.nom,
            **({"date_publication": prevue} if prevue else {}),
        )
    except Exception as e:
        return JSONResponse({"erreur": f"Echec de l'adaptation IA : {e}"}, status_code=500)

    return JSONResponse({"variantes": variantes})


@app.post("/publication-multi/{client_id}/generer_article")
async def publication_multi_generer_article(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Redige un article de blog (markdown) a partir du texte de base, pour le bloc WordPress du composeur (voir claude_generation.generer_article_blog)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    donnees = await request.json()
    sujet = (donnees.get("texte_base") or "").strip()
    if not sujet:
        return JSONResponse({"erreur": "Écrivez d'abord le sujet ou le texte de base."}, status_code=400)

    mot_cle = " ".join(str(donnees.get("mot_cle") or "").split())[:120]
    ville = " ".join(str(donnees.get("ville") or "").split())[:80] or (client.localisation_ville or "")
    faits = str(donnees.get("faits") or "").strip()[:6000]
    options_faits = {"faits": faits} if faits else {}
    # Pages du site recuperees automatiquement (API WordPress, sinon plan du site) : les seules adresses autorisees pour les liens internes.
    pages = await run_in_threadpool(seo_article.pages_du_site, client.wordpress_url) if client.wordpress_url else []
    try:
        article = claude_generation.generer_article_blog(
            sujet, _contexte_ia_client(client), client.wordpress_lien_cta, bool(client.wordpress_texte_cta),
            mot_cle=mot_cle, ville=ville, pages=pages, date_publication=_date_publication_demandee(donnees), **options_faits,
        )
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec de la génération de l'article : {erreur}"}, status_code=500)
    article, liens = seo_article.liens_internes_valides(article, pages)
    # Bouton d'appel a l'action final vers la page contact / devis du client : texte choisi par
    # l'IA selon l'entreprise (ou impose par le reglage), lien toujours celui du client.
    article = wordpress_publish.assurer_bouton(article, client.wordpress_lien_cta, client.wordpress_texte_cta)
    article = seo_article.inserer_avant_bouton(article, await run_in_threadpool(_bloc_local_client, db, client))
    controle = seo_article.controle_seo(article, mot_cle, ville, client.wordpress_url, bool(donnees.get("avec_image")))
    return JSONResponse({"article": article, "controle": controle, "liens": liens, "nb_pages": len(pages),
                         "doublons": seo_article.sujets_proches(mot_cle or sujet, pages)})


def _bloc_local_client(db: Session, client) -> str:
    """Section « Ou nous trouver » a partir de la fiche Google reliee du client (adresse, telephone, lien de la fiche) ; vide si indisponible."""
    if not (client.compte_google_id and client.location_id):
        return ""
    try:
        identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
        if not identifiants:
            return ""
        infos = google_location.obtenir_infos_fiche(identifiants, client.location_id)
        return seo_article.bloc_local(infos.get("title") or client.nom, infos)
    except Exception:
        return ""


def _identifiants_wordpress(db: Session, client_id: int, request: Request):
    """(client, reponse d'erreur) : le client doit exister et avoir son WordPress configure."""
    if not utilisateur_connecte(request):
        return None, JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return None, JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    if not (client.wordpress_url and client.wordpress_utilisateur and client.wordpress_mot_de_passe):
        return client, JSONResponse({"erreur": "WordPress n'est pas configuré pour ce client."}, status_code=400)
    return client, None


@app.get("/publication-multi/{client_id}/categories_wordpress")
async def publication_multi_categories_wordpress(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Categories qui existent deja sur le WordPress du client (pour classer l'article publie)."""
    client, erreur = _identifiants_wordpress(db, client_id, request)
    if erreur:
        return erreur
    try:
        categories = await run_in_threadpool(wordpress_publish.lister_categories, client.wordpress_url, client.wordpress_utilisateur, client.wordpress_mot_de_passe)
    except Exception as e:
        return JSONResponse({"erreur": str(e)}, status_code=502)
    return JSONResponse({"categories": [c for c in categories if not c["defaut"]]})


@app.post("/publication-multi/{client_id}/idees_articles")
async def publication_multi_idees_articles(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Idees d'articles qui comblent les categories peu fournies du WordPress du client, sans repeter ses articles existants."""
    client, erreur = _identifiants_wordpress(db, client_id, request)
    if erreur:
        return erreur
    try:
        categories = [c for c in await run_in_threadpool(wordpress_publish.lister_categories, client.wordpress_url, client.wordpress_utilisateur, client.wordpress_mot_de_passe) if not c["defaut"]]
        articles = await run_in_threadpool(wordpress_publish.lister_articles, client.wordpress_url, client.wordpress_utilisateur, client.wordpress_mot_de_passe)
        try:
            corps_idees = await request.json()
        except Exception:
            corps_idees = {}
        idees = await run_in_threadpool(claude_generation.suggerer_articles_par_categorie, _contexte_ia_client(client), client.localisation_ville or "", categories, articles,
                                        date_publication=_date_publication_demandee(corps_idees))
    except Exception as e:
        return JSONResponse({"erreur": str(e)}, status_code=502)
    resume = sorted(({"id": c["id"], "nom": c["nom"], "nombre": c["nombre"], "faible": c["nombre"] <= 2} for c in categories), key=lambda c: (c["nombre"], c["nom"]))
    return JSONResponse({"idees": idees, "categories": resume, "nb_articles": len(articles)})


@app.post("/publication-multi/{client_id}/categorie_wordpress/suggerer")
async def publication_multi_suggerer_categorie(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """L'IA choisit, parmi les categories existantes du site, celle qui convient a l'article. Corps : texte (markdown, 1re ligne « # Titre »)."""
    client, erreur = _identifiants_wordpress(db, client_id, request)
    if erreur:
        return erreur
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    texte = str((donnees if isinstance(donnees, dict) else {}).get("texte") or "").strip()
    if not texte:
        return JSONResponse({"erreur": "Rédigez d'abord l'article."}, status_code=400)
    titre, corps = wordpress_publish.decouper_titre(texte)
    try:
        categories = await run_in_threadpool(wordpress_publish.lister_categories, client.wordpress_url, client.wordpress_utilisateur, client.wordpress_mot_de_passe)
        identifiant = await run_in_threadpool(claude_generation.choisir_categorie_wordpress, titre or texte[:120], corps or texte, categories)
    except Exception as e:
        return JSONResponse({"erreur": str(e)}, status_code=502)
    nom = next((c["nom"] for c in categories if c["id"] == identifiant), "")
    return JSONResponse({"id": identifiant, "nom": nom})


@app.post("/publication-multi/{client_id}/controle_seo")
async def publication_multi_controle_seo(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Verifications SEO de l'article tel qu'il est dans le composeur (a relancer apres chaque modification)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    try:
        donnees = await request.json()
    except ValueError:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    texte = str(donnees.get("texte") or "")
    if not texte.strip():
        return JSONResponse({"erreur": "Rédigez ou collez d'abord l'article."}, status_code=400)
    return JSONResponse(seo_article.controle_seo(
        texte, " ".join(str(donnees.get("mot_cle") or "").split())[:120], " ".join(str(donnees.get("ville") or "").split())[:80],
        client.wordpress_url, bool(donnees.get("avec_image")),
    ))


@app.post("/clients/{client_id}/wordpress/articles-programmes")
async def rattacher_articles_wordpress(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Rattache a la plateforme des articles deja programmes directement dans WordPress (site qui bloque notre serveur, 28/12/2026) : ils apparaissent alors
    dans l'historique et sur la page de suivi du client. Rien n'est envoye au site. Un article deja connu (meme wp_id) est mis a jour, jamais double.
    JSON : {"articles": [{"wp_id", "titre", "texte" (markdown), "image_url", "lien", "publier_le" (AAAA-MM-JJTHH:MM, heure locale)}]}.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"ok": False, "message": "Non connecté."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client or not client.wordpress_url:
        return JSONResponse({"ok": False, "message": "Connectez d'abord le blog WordPress de ce client."}, status_code=400)
    base = wordpress_publish.normaliser_url(client.wordpress_url)
    try:
        prets = []
        for a in (await request.json())["articles"]:
            a = {"wp_id": int(a["wp_id"]), "titre": str(a["titre"]).strip()[:200], "texte": str(a["texte"]).strip(), "image_url": str(a.get("image_url") or "").strip() or None,
                 "lien": str(a["lien"]).strip(), "publier_le": datetime.strptime(str(a["publier_le"])[:16], "%Y-%m-%dT%H:%M")}
            if not (a["wp_id"] > 0 and a["titre"] and a["texte"]) or any(u and not u.startswith(base + "/") for u in (a["lien"] or "?", a["image_url"])):
                raise ValueError
            prets.append(a)
    except (KeyError, TypeError, ValueError, AttributeError):
        return JSONResponse({"ok": False, "message": "Article incomplet, ou adresse qui n'est pas celle du site du client."}, status_code=400)
    maintenant = datetime.now(ZoneInfo("Europe/Brussels")).replace(tzinfo=None)
    for a in prets:
        ligne = db.query(models.PostWordPress).filter_by(client_id=client.id, wp_id=a["wp_id"]).first()
        if not ligne:
            ligne = models.PostWordPress(client_id=client.id, wp_id=a["wp_id"])
            db.add(ligne)
        ligne.titre, ligne.texte, ligne.image_url, ligne.lien, ligne.publier_le = a["titre"], a["texte"], a["image_url"], a["lien"], a["publier_le"]
        ligne.programme = a["publier_le"] > maintenant
        ligne.lien_edition = f"{base}/wp-admin/post.php?post={a['wp_id']}&action=edit"
    db.commit()
    return JSONResponse({"ok": True, "nb": len(prets)})


@app.get("/clients/{client_id}/wordpress/seo")
def wordpress_seo_statut(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Le site accepte-t-il que la plateforme renseigne la description et le mot-cle SEO (Yoast / Rank Math) ? Sinon, le code a y ajouter."""
    if not utilisateur_connecte(request):
        return JSONResponse({"ok": False, "message": "Non connecté."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client or not client.wordpress_url:
        return JSONResponse({"ok": False, "message": "Connectez d'abord le blog WordPress de ce client."}, status_code=400)
    return JSONResponse({"ok": True, "exposees": seo_article.meta_exposee(client.wordpress_url), "snippet": seo_article.SNIPPET_META})


# ---------------------------------------------------------------------------
# Carrousels : l'IA redige les slides, carrousel_visuel.py les dessine (1080x1350) aux couleurs du client.
# ---------------------------------------------------------------------------
COULEUR_CARROUSEL_DEFAUT = "#1f4e8c"


REGEX_COULEUR = re.compile(r"#[0-9a-fA-F]{6}")


def couleur_marque_client(client) -> str:
    """Couleur principale enregistree pour ce client (charte), sinon celle detectee sur son WordPress, sinon ''."""
    for valeur in (getattr(client, "couleur_marque", ""), getattr(client, "wordpress_couleur", "")):
        if valeur and REGEX_COULEUR.fullmatch(valeur.strip()):
            return valeur.strip().lower()
    return ""


def couleurs_secondaires_client(client) -> list:
    """Couleurs secondaires enregistrees (0 a 2), au format #rrggbb."""
    brut = getattr(client, "couleurs_secondaires", "") or ""
    return [c.strip().lower() for c in brut.split(",") if REGEX_COULEUR.fullmatch(c.strip())][:2]


def style_decor_client(client) -> str:
    """Style de decor enregistre pour ce client ("auto" si aucun)."""
    valeur = (getattr(client, "style_decor", "") or "").strip()
    return valeur if valeur in carrousel_visuel.STYLES_DECOR else "auto"


def _decor_demande(donnees: dict, client) -> str:
    valeur = donnees.get("decor")
    return valeur if valeur in carrousel_visuel.STYLES_DECOR or valeur == "auto" else style_decor_client(client)


def logo_position_client(client) -> str:
    """Position du logo enregistree pour ce client ("haut_droite" par defaut)."""
    valeur = (getattr(client, "logo_position", "") or "").strip()
    return valeur if valeur in carrousel_visuel.POSITIONS_LOGO else "haut_droite"


def logo_style_client(client) -> str:
    """Style de fond du logo enregistre pour ce client ("pastille" par defaut)."""
    valeur = (getattr(client, "logo_style", "") or "").strip()
    return valeur if valeur in carrousel_visuel.STYLES_LOGO else "pastille"


def _logo_position_demandee(donnees: dict, client) -> str:
    valeur = donnees.get("logo_position")
    return valeur if valeur in carrousel_visuel.POSITIONS_LOGO else logo_position_client(client)


def _logo_style_demandee(donnees: dict, client) -> str:
    valeur = donnees.get("logo_style")
    return valeur if valeur in carrousel_visuel.STYLES_LOGO else logo_style_client(client)


def logo_couleur_fond_client(client) -> str:
    """Couleur du fond derriere le logo enregistree pour ce client (blanc, c-a-d vide, par defaut)."""
    valeur = (getattr(client, "logo_couleur_fond", "") or "").strip().lower()
    return valeur if REGEX_COULEUR.fullmatch(valeur) else ""


def _logo_couleur_fond_demandee(donnees: dict, client) -> str:
    valeur = str(donnees.get("logo_couleur_fond") or "").strip().lower()
    return valeur if REGEX_COULEUR.fullmatch(valeur) else logo_couleur_fond_client(client)


REGEX_URL_PHOTO_GOOGLE = re.compile(r"https://lh\d*\.googleusercontent\.com/")


def _image_depuis_url_autorisee(url: str):
    """Image hebergee chez nous (OVH) ou photo d'une fiche Google (googleusercontent) ; jamais une URL arbitraire."""
    if url and REGEX_URL_PHOTO_GOOGLE.match(url):
        try:
            reponse = requests.get(url, timeout=20)
            return Image.open(io.BytesIO(reponse.content)) if reponse.status_code == 200 else None
        except Exception:
            return None
    return _image_depuis_url_publique(url)


def _couleurs_demandees(donnees: dict, client) -> tuple:
    """Couleur principale et secondaires d'une requete de rendu : celles envoyees si valides, sinon celles du client."""
    principale = (donnees.get("couleur") or "").strip()
    if not REGEX_COULEUR.fullmatch(principale):
        principale = couleur_marque_client(client) or COULEUR_CARROUSEL_DEFAUT
    secondaires = donnees.get("couleurs_secondaires")
    if isinstance(secondaires, list):
        secondaires = [c.strip() for c in secondaires if isinstance(c, str) and REGEX_COULEUR.fullmatch(c.strip())][:2]
    else:
        secondaires = couleurs_secondaires_client(client)
    return principale, secondaires


def nom_affiche_carrousel(client) -> str:
    """
    Nom imprime sur les slides : celui que l'utilisateur a choisi, sinon le nom de la fiche sans un
    suffixe interne du type « - Reseaux » (fiche creee seulement pour gerer les reseaux sociaux).
    """
    if (client.nom_affiche_carrousel or "").strip():
        return client.nom_affiche_carrousel.strip()
    nom = re.sub(r"\s*[-–—(]\s*r[ée]seaux(\s+sociaux)?\s*\)?\s*$", "", client.nom or "", flags=re.IGNORECASE).strip()
    return nom or (client.nom or "")


templates.env.globals["nom_affiche_carrousel"] = nom_affiche_carrousel
templates.env.globals["couleur_marque_client"] = couleur_marque_client
templates.env.globals["style_decor_client"] = style_decor_client
templates.env.globals["logo_position_client"] = logo_position_client
templates.env.globals["logo_style_client"] = logo_style_client
templates.env.globals["logo_couleur_fond_client"] = logo_couleur_fond_client
templates.env.globals["titre_styles"] = titre_photo.STYLES
templates.env.globals["titre_polices"] = titre_photo.POLICES
templates.env.globals["titre_pictos"] = titre_photo.PICTOS
templates.env.globals["titre_cadres"] = titre_photo.CADRES
templates.env.globals["libelles_decor"] = carrousel_visuel.LIBELLES_DECOR
templates.env.globals["libelles_transitions"] = motion_video.LIBELLES_TRANSITIONS
templates.env.globals["libelles_directions"] = motion_video.LIBELLES_DIRECTIONS
templates.env.globals["libelles_rythmes"] = motion_video.LIBELLES_RYTHMES
templates.env.globals["libelles_anims_texte"] = motion_video.LIBELLES_ANIMS_TEXTE
templates.env.globals["modes_illustrations"] = illustrations_catalogue.MODES
templates.env.globals["modeles_youtube"] = {k: v["libelle"] for k, v in claude_generation.MODELES_YOUTUBE.items()}
templates.env.globals["illustrations_json"] = json.dumps({"choix": illustrations.choix_pour_page(), "avec_emoji": [k for k, v in illustrations_catalogue.CATALOGUE.items() if v[2]],
                                                          "credit": illustrations_catalogue.CREDIT_EMOJI}, ensure_ascii=False).replace("</", "<\\/")
templates.env.globals["libelles_position_logo"] = carrousel_visuel.POSITIONS_LOGO
templates.env.globals["libelles_style_logo"] = carrousel_visuel.STYLES_LOGO
templates.env.globals["couleurs_secondaires_client"] = couleurs_secondaires_client
templates.env.globals["horaires_recommandes"] = horaires_publication.HORAIRES_RECOMMANDES
templates.env.globals["noms_reseaux"] = claude_generation.NOMS_RESEAUX


def _slides_valides(brut) -> dict:
    """Nettoie les textes de slides recus du navigateur (ValueError si la structure est inutilisable)."""
    def texte(valeur, maxi):
        return " ".join(str(valeur or "").split())[:maxi]

    if not isinstance(brut, dict) or not isinstance(brut.get("points"), list) or not brut["points"]:
        raise ValueError("Aucune slide a dessiner.")
    couverture, cta = brut.get("couverture") or {}, brut.get("cta") or {}
    points = [
        {"titre": texte(pt.get("titre"), 90), "texte": texte(pt.get("texte"), 260)}
        for pt in brut["points"][:8] if isinstance(pt, dict)
    ]
    if not points:
        raise ValueError("Aucune slide a dessiner.")
    return {
        "couverture": {"titre": texte(couverture.get("titre"), 110) or "Carrousel", "sous_titre": texte(couverture.get("sous_titre"), 140)},
        "points": points,
        "cta": {"titre": texte(cta.get("titre"), 110), "texte": texte(cta.get("texte"), 180), "bouton": texte(cta.get("bouton"), 30) or wordpress_publish.TEXTE_BOUTON_NEUTRE},
    }


def _image_depuis_url_publique(url: str):
    """Image hebergee sur notre OVH (jamais une URL arbitraire) ; None si indisponible."""
    base = ovh_upload.URL_PUBLIQUE_BASE
    if not url or not base or not url.startswith(base + "/"):
        return None
    try:
        return Image.open(io.BytesIO(requests.get(url, timeout=20).content))
    except Exception:
        return None


def _hex_valide(valeur) -> str:
    v = str(valeur or "").strip().lower()
    return v if REGEX_COULEUR.fullmatch(v) else ""


def _client_meme_marque_avec_charte(db: Session, client):
    """
    Autre fiche de la MEME marque qui a une couleur de charte enregistree, ou None. La marque est le debut du nom avant « - » : « Nico Serrurerie - Ath »,
    « Nico Serrurerie - Réseaux »... On prefere la fiche « Réseaux » (ou « Marque »), sinon la plus ancienne.
    """
    if " - " not in (client.nom or ""):
        return None
    marque = client.nom.split(" - ")[0].strip()
    if len(marque) < 3:
        return None
    candidates = [c for c in db.query(models.Client).filter(models.Client.nom.like(marque + " - %"), models.Client.id != client.id).order_by(models.Client.id).all()
                  if _hex_valide(c.couleur_marque)]
    candidates.sort(key=lambda c: 0 if re.search(r"r[ée]seaux|marque", c.nom.split(" - ", 1)[1], re.IGNORECASE) else 1)
    return candidates[0] if candidates else None


def _charte_client(db: Session, client) -> dict:
    """
    Charte graphique d'un client, rassemblee depuis tout ce qui a deja ete regle : identite visuelle (couleurs, logo, nom, decor), couleur d'accent WordPress et reglages des
    videos motion design. Les valeurs de la charte enregistree priment ; a defaut, on reprend celles des autres outils (listees dans « reprises », a valider par un enregistrement).
    « ecarts » signale les couleurs principales differentes d'un outil a l'autre.
    """
    profil = db.query(models.ProfilVideoClient).filter_by(client_id=client.id).first()
    enregistree, wordpress = _hex_valide(client.couleur_marque), _hex_valide(client.wordpress_couleur)
    video1, video2 = (_hex_valide(profil.couleur_principale), _hex_valide(profil.couleur_secondaire)) if profil else ("", "")
    secondaires = couleurs_secondaires_client(client)
    reprises, principale = [], enregistree
    if not principale and wordpress:
        principale = wordpress
        reprises.append(f"Couleur principale {wordpress} : reprise de la couleur d'accent du WordPress.")
    if not principale and video1:
        principale = video1
        reprises.append(f"Couleur principale {video1} : reprise des réglages des vidéos motion design.")
    if not secondaires and video2:
        secondaires = [video2]
        reprises.append(f"Couleur secondaire {video2} : reprise des réglages des vidéos motion design.")
    soeur = _client_meme_marque_avec_charte(db, client) if not principale else None
    if soeur:                                    # agence d'une marque (« Nico Serrurerie - Ath ») : la charte de la marque, enregistree sur une autre fiche
        principale = _hex_valide(soeur.couleur_marque)
        reprises.append(f"Couleur principale {principale} : reprise de la charte de « {soeur.nom} » (même marque).")
        if not secondaires:
            secondaires = couleurs_secondaires_client(soeur)
    nom = nom_affiche_carrousel(client)
    if not (client.nom_affiche_carrousel or "").strip() and profil and (profil.nom_affiche or "").strip() and profil.nom_affiche.strip() != nom:
        nom = profil.nom_affiche.strip()
        reprises.append(f"Nom « {nom} » : repris des réglages des vidéos motion design.")
    sources = [(libelle, valeur) for libelle, valeur in (("charte", enregistree), ("WordPress", wordpress), ("vidéos motion design", video1)) if valeur]
    ecarts = []
    if len({valeur for _, valeur in sources}) > 1:
        ecarts.append("Couleur principale : " + ", ".join(f"{libelle} {valeur}" for libelle, valeur in sources) + ".")
    if secondaires and video2 and video2 != secondaires[0] and not reprises:
        ecarts.append(f"Couleur secondaire : charte {secondaires[0]}, vidéos motion design {video2}.")
    return {
        "principale": principale, "secondaires": secondaires, "nom": nom, "logo_envoye": client.logo_url or "", "logo_google": client.logo_google_url or "",
        "logo_position": logo_position_client(client), "logo_style": logo_style_client(client), "logo_fond": logo_couleur_fond_client(client), "decor": style_decor_client(client),
        "wordpress": wordpress, "reprises": reprises, "ecarts": ecarts, "profil_video": bool(video1 or video2),
        "personne": client.personne_ecriture or "", "genre": client.genre_ecriture or "", "voix_reseaux": claude_generation.lire_voix_reseaux(client.voix_reseaux),
        "police_titres": client.police_titres or "", "police_texte": client.police_texte or "", "cms": client.cms_site or "", "site": client.site_web or client.wordpress_url or "",
    }


@app.get("/clients/{client_id}/charte", response_class=HTMLResponse)
def charte_client_page(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = db.get(models.Client, client_id)
    if not client:
        return HTMLResponse("Client introuvable.", status_code=404)
    return templates.TemplateResponse(request, "client_charte.html", {"client": client, "charte": _charte_client(db, client), "site_url": client.wordpress_url or client.site_web or ""})


def _date_publication_demandee(donnees) -> date:
    """Date de publication prevue envoyee par le composeur (ISO), ou None : future d'au moins 2 jours et dans les 2 ans, sinon ignoree (le contenu est alors ecrit pour aujourd'hui)."""
    try:
        jour = date.fromisoformat(str((donnees if isinstance(donnees, dict) else {}).get("date_publication") or "").strip())
    except ValueError:
        return None
    aujourdhui = datetime.now(ZoneInfo("Europe/Brussels")).date()
    return jour if aujourdhui + timedelta(days=2) <= jour <= aujourdhui + timedelta(days=730) else None


def _avec_polices_client(client, fonction):
    """Enveloppe une fonction de rendu de visuel pour qu'elle utilise les polices de la charte du client (voir carrousel_visuel.polices_du_client)."""
    titres, texte = client.police_titres or "", client.police_texte or ""

    def enveloppe(*args, **kwargs):
        with carrousel_visuel.polices_du_client(titres, texte):
            return fonction(*args, **kwargs)
    return enveloppe


@app.get("/polices/verifier")
async def polices_verifier(request: Request, nom: str = ""):
    """La police est-elle disponible sur Google Fonts (donc utilisable dans les visuels) ? Telecharge au passage les fichiers pour les rendus suivants."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    return JSONResponse(await run_in_threadpool(polices_client.verifier, nom))


@app.post("/clients/{client_id}/charte/analyser-site")
async def charte_analyser_site(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Lit le site du client (couleurs, polices, logo, nom, CMS, reseaux) pour pre-remplir sa charte : propositions a valider, rien n'est enregistre sauf l'adresse et le CMS detecte."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    donnees = donnees if isinstance(donnees, dict) else {}
    saisie = str(donnees.get("url") or "").strip()
    try:
        resultat = await run_in_threadpool(analyse_site.analyser, saisie or client.site_web or client.wordpress_url or "")
    except RuntimeError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    if saisie and analyse_site._url(saisie):
        client.site_web = analyse_site._url(saisie)
    client.cms_site = resultat["cms"]["nom"]
    db.commit()
    return JSONResponse({"ok": True, **resultat})


@app.post("/clients/{client_id}/charte/logo-depuis-site")
async def charte_logo_depuis_site(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Importe comme logo du client une image trouvee sur son site (meme traitement qu'un logo televerse : PNG, transparence conservee)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    adresse = str((donnees if isinstance(donnees, dict) else {}).get("url") or "").strip()
    try:
        octets = await run_in_threadpool(analyse_site.telecharger_image, adresse)
        logo = Image.open(io.BytesIO(octets))
        logo.load()
        logo.thumbnail((700, 400))
        tampon = io.BytesIO()
        logo.convert("RGBA").save(tampon, format="PNG")
        url = await run_in_threadpool(ovh_upload.envoyer_octets, tampon.getvalue(), f"logo-{client_id}-{uuid.uuid4().hex[:8]}.png")
    except RuntimeError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Image refusée : {str(erreur)[:120]}"}, status_code=400)
    client.logo_url = url
    db.commit()
    return JSONResponse({"ok": True, "url": url})


@app.post("/clients/{client_id}/charte/aligner")
async def charte_aligner(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Aligne les autres outils sur la charte enregistree : couleur d'accent WordPress (wordpress) et couleurs propres des videos motion design effacees (videos)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    try:
        donnees = await request.json()
    except Exception:
        donnees = {}
    donnees = donnees if isinstance(donnees, dict) else {}
    principale = _hex_valide(client.couleur_marque)
    if not principale:
        return JSONResponse({"erreur": "Enregistre d'abord la charte (couleur principale)."}, status_code=400)
    if donnees.get("wordpress"):
        client.wordpress_couleur = principale
    if donnees.get("videos"):
        profil = db.query(models.ProfilVideoClient).filter_by(client_id=client_id).first()
        if profil:
            profil.couleur_principale, profil.couleur_secondaire = "", ""
    db.commit()
    return JSONResponse({"ok": True})


@app.post("/clients/{client_id}/identite-visuelle")
async def enregistrer_identite_visuelle(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Charte du client : couleur principale, jusqu'a 2 couleurs secondaires (facultatives) et nom imprime sur les
    visuels. Enregistree automatiquement depuis le composeur, reutilisee par les carrousels, les avis mis en avant
    et les visuels IA. Une couleur vide efface la valeur.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    donnees = await request.json()
    if "principale" in donnees:
        principale = str(donnees.get("principale") or "").strip().lower()
        client.couleur_marque = principale if REGEX_COULEUR.fullmatch(principale) else ""
    if "secondaires" in donnees and isinstance(donnees["secondaires"], list):
        valides = [str(c).strip().lower() for c in donnees["secondaires"] if REGEX_COULEUR.fullmatch(str(c).strip())]
        client.couleurs_secondaires = ",".join(valides[:2])
    if isinstance(donnees.get("nom_affiche"), str):
        nouveau_nom = " ".join(donnees["nom_affiche"].split())[:60]
        if nouveau_nom == nom_affiche_carrousel(SimpleNamespace(nom=client.nom, nom_affiche_carrousel="")):
            nouveau_nom = ""
        client.nom_affiche_carrousel = nouveau_nom
    if "style_decor" in donnees:
        style = str(donnees.get("style_decor") or "")
        client.style_decor = style if style in carrousel_visuel.STYLES_DECOR else ""
    if "logo_position" in donnees:
        position = str(donnees.get("logo_position") or "")
        client.logo_position = position if position in carrousel_visuel.POSITIONS_LOGO else ""
    if "logo_style" in donnees:
        style_logo = str(donnees.get("logo_style") or "")
        client.logo_style = style_logo if style_logo in carrousel_visuel.STYLES_LOGO else ""
    if "logo_couleur_fond" in donnees:
        couleur_fond = str(donnees.get("logo_couleur_fond") or "").strip().lower()
        client.logo_couleur_fond = couleur_fond if REGEX_COULEUR.fullmatch(couleur_fond) else ""
    if "wordpress_couleur" in donnees:
        couleur_wp = str(donnees.get("wordpress_couleur") or "").strip().lower()
        client.wordpress_couleur = couleur_wp if REGEX_COULEUR.fullmatch(couleur_wp) else ""
    for champ_police in ("police_titres", "police_texte"):      # polices du site, utilisees dans les visuels (carrousels, avis, titres sur photo) quand elles sont sur Google Fonts
        if champ_police in donnees:
            setattr(client, champ_police, " ".join(str(donnees.get(champ_police) or "").split())[:60])
    if "police_titres" in donnees or "police_texte" in donnees:
        threading.Thread(target=polices_client.preparer, args=(client.police_titres, client.police_texte), daemon=True).start()          # telechargement d'avance, sans faire attendre
    if "personne_ecriture" in donnees:                          # voix des textes generes (voir claude_generation.formater_bloc_style)
        client.personne_ecriture = donnees["personne_ecriture"] if donnees["personne_ecriture"] in ("je", "nous") else ""
    if "genre_ecriture" in donnees:
        client.genre_ecriture = donnees["genre_ecriture"] if donnees["genre_ecriture"] in ("feminin", "masculin") else ""
    if "voix_reseaux" in donnees:                               # qui parle sur chaque reseau (fondateur ou entreprise)
        client.voix_reseaux = claude_generation.normaliser_voix_reseaux(donnees.get("voix_reseaux"))
    db.commit()
    return JSONResponse({"ok": True})


@app.post("/publication-multi/{client_id}/carrousel/textes")
async def publication_multi_carrousel_textes(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Redige les textes d'un carrousel a partir du texte de base (voir claude_generation.generer_carrousel)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    donnees = await request.json()
    sujet = (donnees.get("texte_base") or "").strip()
    if not sujet:
        return JSONResponse({"erreur": "Écrivez d'abord le sujet ou le texte de base."}, status_code=400)
    try:
        slides = await run_in_threadpool(
            claude_generation.generer_carrousel, sujet, _contexte_ia_client(client), donnees.get("nb_points") or 4, date_publication=_date_publication_demandee(donnees),
        )
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec de la rédaction du carrousel : {erreur}"}, status_code=500)
    return JSONResponse({"slides": slides})


def _contenu_modele_visuel(modele, texte_base, contexte, nb):
    return claude_generation.contenu_modele_visuel(modele, texte_base, contexte, nb)


def _completer_site_annonce(element: dict, client) -> None:
    """Le site du client, a defaut de celui trouve par l'IA."""
    adresse = (client.site_web or client.wordpress_url or "").strip()
    if adresse and not element.get("site"):
        element["site"] = re.sub(r"^(https?://)?(www\.)?", "", adresse, flags=re.IGNORECASE).split("/")[0][:40]


def _rediger_affiche_client(client, texte: str) -> dict:
    """Contenu d'une affiche de marque (« Programmer une periode ») d'apres le texte de la publication."""
    brut = _contenu_modele_visuel("annonce", " ".join(texte.split()), _contexte_ia_client(client), 1)
    element = modeles_visuels.valider_contenu("annonce", brut)["elements"][0]
    _completer_site_annonce(element, client)
    return element


def _dessiner_affiche_client(client, affiche: dict, photo: bytes, format_voulu: str) -> bytes:
    """Affiche de marque aux couleurs, polices, logo et decor de la charte du client, en JPEG."""
    couleur, secondaires = _couleurs_demandees({}, client)

    def fabriquer():
        image = affiche_visuel.dessiner(
            affiche["contenu"], affiche["fond"], couleur, secondaires, style_decor_client(client), client.id, _image_depuis_url_publique(client.logo_url),
            ImageOps.exif_transpose(Image.open(io.BytesIO(photo))) if photo else None, format_voulu, logo_style_client(client), logo_couleur_fond_client(client))
        tampon = io.BytesIO()
        image.save(tampon, "JPEG", quality=92, subsampling=0)
        return tampon.getvalue()

    return _avec_polices_client(client, fabriquer)()


def _lister_avis_rotation(db: Session, client) -> list:
    """Avis de la fiche Google du client pour la rotation de « Programmer une periode » (le tri, les 4-5 etoiles et l'historique sont faits par serie_rotation)."""
    if not (client.account_id and client.location_id and client.compte_google_id):
        raise RuntimeError("aucune fiche Google n'est reliée à ce client")
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        raise RuntimeError("compte Google à reconnecter (Comptes Google)")
    return [{"review_id": a["review_id"], "auteur": _nom_court_avis(a["auteur"]), "note": a["note"], "texte": (a["commentaire"] or "").strip(), "date": (a["date_avis"] or "")[:19]}
            for a in google_reviews.lister_avis_complet_client(identifiants, client)]


def _dessiner_avis_client(client, avis: dict, fond: str = "plein") -> bytes:
    """Visuel d'un avis (portrait 4:5) aux couleurs, polices, logo et decor de la charte du client, en JPEG ; fond : « clair » ou « plein » (couleur de la marque)."""
    dessiner, _auteur, _note, _texte = _preparer_visuel_avis(client, {"texte": avis["texte"], "auteur": avis["auteur"], "note": avis["note"], "layout": fond})

    def encoder():
        tampon = io.BytesIO()
        dessiner().save(tampon, format="JPEG", quality=92, subsampling=0)
        return tampon.getvalue()

    return _avec_polices_client(client, encoder)()


def _rediger_carrousel_client(client, texte: str, quand) -> dict:
    """Diapositives d'un carrousel d'apres le texte de la publication (voir claude_generation.generer_carrousel)."""
    slides = claude_generation.generer_carrousel(texte, _contexte_ia_client(client), 4, date_publication=quand.date() if hasattr(quand, "date") else quand)
    return _slides_valides(slides)


def _dessiner_carrousel_client(client, slides: dict, fond: str = "plein") -> list:
    """Les images (JPEG, 1080x1350) d'un carrousel, avec la charte du client ; fond : « clair » ou « plein » (couleur de la marque)."""
    slides = _slides_valides(slides)
    couleur, secondaires = _couleurs_demandees({}, client)

    def fabriquer():
        images = carrousel_visuel.construire_carrousel(
            slides, fond if fond in carrousel_visuel.LAYOUTS else "plein", couleur, nom_affiche_carrousel(client), _image_depuis_url_publique(client.logo_url), None, secondaires, _decor_demande({}, client), client.id,
            _logo_position_demandee({}, client), _logo_style_demandee({}, client), _logo_couleur_fond_demandee({}, client), [])
        sorties = []
        for image in images:
            tampon = io.BytesIO()
            image.save(tampon, format="JPEG", quality=92, subsampling=0)
            sorties.append(tampon.getvalue())
        return sorties

    return _avec_polices_client(client, fabriquer)()


@app.post("/publication-multi/{client_id}/modeles/remplir")
async def publication_multi_modele_remplir(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Redige le contenu d'un modele de visuel (mythe ou realite, avant / apres, pas a pas...) a partir du texte de base."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    try:
        donnees = await request.json()
        modele = str(donnees.get("modele") or "")
        texte_base = " ".join(str(donnees.get("texte_base") or "").split())
    except (ValueError, AttributeError):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    if modele not in modeles_visuels.MODELES:
        return JSONResponse({"erreur": "Modèle inconnu."}, status_code=400)
    if not texte_base:
        return JSONResponse({"erreur": "Écrivez d'abord le texte de base (le sujet du visuel)."}, status_code=400)
    definition = modeles_visuels.MODELES[modele]
    try:
        nb = max(definition["nb"][0], min(int(donnees.get("nb") or definition["nb"][0] + 1), definition["nb"][1]))
    except (TypeError, ValueError):
        nb = definition["nb"][0]
    try:
        brut = await run_in_threadpool(_contenu_modele_visuel, modele, texte_base, _contexte_ia_client(client), nb)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec de la rédaction : {str(erreur)[:200]}"}, status_code=500)
    try:
        contenu = modeles_visuels.valider_contenu(modele, brut)
    except ValueError:
        explication = {
            "chiffre_cle": "Aucun chiffre réel dans votre texte de base : ajoutez les chiffres à mettre en avant (rien n'est inventé).",
            "temoignage": "Aucun avis client dans votre texte de base : collez un vrai avis, ou utilisez le panneau « Avis ». Rien n'est inventé.",
        }.get(modele, "L'IA n'a pas trouvé de quoi remplir ce modèle : précisez le sujet dans le texte de base.")
        return JSONResponse({"erreur": explication}, status_code=422)
    if modele == "annonce":
        _completer_site_annonce(contenu["elements"][0], client)
    return JSONResponse({"contenu": contenu})


@app.post("/publication-multi/{client_id}/modeles/rendu")
async def publication_multi_modele_rendu(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Dessine un modele de visuel aux couleurs du client. mode "apercu" : images en base64 (rien n'est heberge) ; mode "final" : images JPEG hebergees
    sur OVH (URLs renvoyees) ou, avec sortie "video", petite video animee verticale hebergee (URL renvoyee).
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    try:
        donnees = await request.json()
        modele = str(donnees.get("modele") or "")
        contenu = modeles_visuels.valider_contenu(modele, donnees.get("contenu"))
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except AttributeError:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    couleur, secondaires = _couleurs_demandees(donnees, client)
    decor, graine_decor = _decor_demande(donnees, client), client.id
    logo_position, logo_style = _logo_position_demandee(donnees, client), _logo_style_demandee(donnees, client)
    logo_couleur_fond = _logo_couleur_fond_demandee(donnees, client)
    layout = donnees.get("layout") if donnees.get("layout") in carrousel_visuel.LAYOUTS else "plein"
    final, en_video = donnees.get("mode") == "final", donnees.get("sortie") == "video"
    nom_client = " ".join(str(donnees.get("nom_affiche") or "").split())[:60] or nom_affiche_carrousel(client)
    logo_url, sans_logo = client.logo_url, bool(donnees.get("sans_logo"))

    def fabriquer():
        logo = None if sans_logo else _image_depuis_url_publique(logo_url)
        images = modeles_visuels.construire(modele, contenu, layout, couleur, nom_client, logo, None, secondaires, decor, graine_decor, logo_position, logo_style, logo_couleur_fond)
        if not final:
            apercus = []
            for image in images:
                tampon = io.BytesIO()
                image.resize((720, 900), Image.LANCZOS).save(tampon, format="JPEG", quality=80, subsampling=2)
                apercus.append("data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode())
            return {"images": apercus}
        lot = uuid.uuid4().hex[:8]
        if en_video:
            octets = modeles_visuels.en_video(images, modeles_visuels.couleur_du_fond(layout, couleur))
            return {"video": ovh_upload.envoyer_octets(octets, f"visuel-{lot}.mp4")}
        sorties = []
        for image in images:
            tampon = io.BytesIO()
            image.save(tampon, format="JPEG", quality=92, subsampling=0)
            sorties.append(tampon.getvalue())
        with ThreadPoolExecutor(max_workers=4) as pool:
            return {"images": list(pool.map(lambda ot: ovh_upload.envoyer_octets(ot[1], f"visuel-{lot}-{ot[0] + 1}.jpg"), enumerate(sorties)))}

    try:
        resultat = await run_in_threadpool(_avec_polices_client(client, fabriquer))
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec du dessin du visuel : {str(erreur)[:250]}"}, status_code=500)
    if final:
        _archiver_creation(db, client_id, "video" if en_video else "visuel", f"Visuel {modele}".strip(), [resultat["video"]] if en_video else list(resultat.get("images") or []),
                           format_video="vertical" if en_video else "", meta={"modele": modele, "source": "modele_visuel"})
    return JSONResponse(resultat)


@app.post("/publication-multi/{client_id}/affiche")
async def publication_multi_affiche(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    « Affiche de marque » du composeur (demande de Jonathan, 04/12/2026) : meme mise en page que dans « Programmer une periode ». Formulaire : contenu (JSON ;
    absent = redige par l'IA d'apres texte_base), fond, format, photo facultative (fichier « image » ou adresse « url »), mode « apercu » | « final ».
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    formulaire = await request.form()
    fond = formulaire.get("fond") if formulaire.get("fond") in affiche_visuel.FONDS else "clair"
    format_voulu = "1:1" if formulaire.get("format") == "1:1" else "4:5"
    final = formulaire.get("mode") == "final"
    fichier, url, octets_fichier = formulaire.get("image"), str(formulaire.get("url") or "").strip(), b""
    if fichier is not None and getattr(fichier, "filename", ""):
        octets_fichier = await fichier.read()
        if not octets_fichier or len(octets_fichier) > 25 * 1024 * 1024:
            return JSONResponse({"erreur": "La photo est vide ou trop lourde (25 Mo maximum)."}, status_code=400)
    try:
        contenu = json.loads(formulaire.get("contenu") or "null")
    except ValueError:
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    texte_base = str(formulaire.get("texte_base") or "").strip()
    if contenu is None:
        if not texte_base:
            return JSONResponse({"erreur": "Écrivez d'abord le texte de base (étape 1) : l'affiche en est tirée."}, status_code=400)
        try:
            contenu = await run_in_threadpool(_rediger_affiche_client, client, texte_base)
        except Exception as erreur:
            return JSONResponse({"erreur": f"L'IA n'a pas pu rédiger l'affiche : {str(erreur)[:200]}"}, status_code=502)
    elif not isinstance(contenu, dict) or not str(contenu.get("titre") or "").strip():
        return JSONResponse({"erreur": "L'affiche a besoin d'un titre."}, status_code=400)
    else:
        contenu = modeles_visuels.valider_contenu("annonce", {"elements": [contenu]})["elements"][0]

    def fabriquer():
        photo = b""
        if octets_fichier or url:
            try:
                image = Image.open(io.BytesIO(octets_fichier)) if octets_fichier else _image_depuis_url_autorisee(url)
                image = ImageOps.exif_transpose(image).convert("RGB")
            except Exception:
                raise ValueError("La photo n'a pas pu être lue (JPG ou PNG).")
            image.thumbnail((COTE_MAX_IMAGE_PUBLICATION, COTE_MAX_IMAGE_PUBLICATION))
            tampon = io.BytesIO()
            image.save(tampon, "JPEG", quality=95, subsampling=0)
            photo = tampon.getvalue()
        octets = _dessiner_affiche_client(client, {"contenu": contenu, "fond": fond}, photo, format_voulu)
        if final:
            return ovh_upload.envoyer_octets(octets, f"affiche-{client.id}-{uuid.uuid4().hex[:8]}.jpg")
        image = Image.open(io.BytesIO(octets))
        image.thumbnail((720, 900))
        tampon = io.BytesIO()
        image.save(tampon, "JPEG", quality=82)
        return "data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode()

    try:
        image = await run_in_threadpool(fabriquer)
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec du dessin de l'affiche : {str(erreur)[:250]}"}, status_code=500)
    if final:
        _archiver_creation(db, client_id, "visuel", "Affiche de marque", [image], meta={"source": "affiche_marque"})
    mots = sorted({m.group(0).lower() for valeur in contenu.values() for m in stories._MOTS_A_RISQUE.finditer(str(valeur or ""))})
    return JSONResponse({"contenu": contenu, "image": image, "mots": mots})


@app.post("/publication-multi/{client_id}/carrousel/media")
async def publication_multi_carrousel_media(
    client_id: int, request: Request, type_media: str = Form(...), fichier: UploadFile = File(None),
    db: Session = Depends(obtenir_session),
):
    """
    Logo du client (enregistre une fois pour toutes, reutilise sur chaque carrousel) ou photo de fond de
    couverture (valable pour ce carrousel seulement). type_media : "logo", "retirer_logo" ou "photo".
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    if type_media == "retirer_logo":
        client.logo_url = ""
        db.commit()
        return JSONResponse({"ok": True, "url": ""})
    if type_media not in ("logo", "photo") or fichier is None or not fichier.filename:
        return JSONResponse({"erreur": "Choisissez un fichier image."}, status_code=400)
    octets = await fichier.read()
    if len(octets) > 12 * 1024 * 1024:
        return JSONResponse({"erreur": "Image trop lourde (12 Mo maximum)."}, status_code=400)
    try:
        if type_media == "photo":
            url = _televerser_image_publication(octets, "carrousel-fond")
        else:
            logo = Image.open(io.BytesIO(octets))
            logo.load()
            logo.thumbnail((700, 400))
            tampon = io.BytesIO()
            logo.convert("RGBA").save(tampon, format="PNG")  # PNG : garde la transparence
            url = ovh_upload.envoyer_octets(tampon.getvalue(), f"logo-{client_id}-{uuid.uuid4().hex[:8]}.png")
            client.logo_url = url
            db.commit()
    except Exception as erreur:
        return JSONResponse({"erreur": f"Image refusée : {erreur}"}, status_code=400)
    return JSONResponse({"ok": True, "url": url})


def _image_depuis_data_url_jpeg(valeur):
    """Personne detouree de reaction renvoyee par la page (data URL WebP/PNG, 800 Ko maximum) ; None si absente ou invalide."""
    if not isinstance(valeur, str) or len(valeur) > 1_100_000:
        return None
    for prefixe in ("data:image/webp;base64,", "data:image/png;base64,"):
        if valeur.startswith(prefixe):
            try:
                image = Image.open(io.BytesIO(base64.b64decode(valeur[len(prefixe):])))
                image.load()
                return image.convert("RGBA")
            except Exception:
                return None
    return None


INSTRUCTION_CAMEO = (
    "The attached photos show one real person (the author) from several angles. Create a photorealistic waist-up shot of "
    "THIS SAME PERSON, with a recognizable face faithful to the reference photos (facial features, hair, skin tone, age, "
    "build, glasses if any), turned slightly toward the left of the frame, ON A FLAT PURE BRIGHT GREEN (#00FF00) "
    "BACKGROUND with uniform lighting, no shadows, no floor, nothing else in the frame, and no green on the person. The body "
    "fills the lower part of the frame and is cut by the bottom edge of the image. No text anywhere. Reaction to depict: "
)


@app.post("/publication-multi/{client_id}/carrousel/reactions")
async def publication_multi_carrousel_reactions(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Cameos « reaction » d'un carrousel : la personne des photos de reference, detouree, une fois par slide, avec une
    expression adaptee a ce que dit la slide (voir claude_generation.generer_reactions_carrousel), detouree (detourage.py).
    Renvoie des data URL WebP avec transparence (une par slide, null si une image a echoue), que la page retransmet au rendu : l'aperçu ne regenere jamais d'image.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    if not client.photos_reference:
        return JSONResponse({"erreur": "Aucune photo de référence enregistrée sur cette fiche."}, status_code=400)
    donnees = await request.json()
    textes = [" ".join(str(t or "").split())[:300] for t in (donnees.get("textes") or [])][:10]
    if not textes:
        return JSONResponse({"erreur": "Rédigez d'abord les slides."}, status_code=400)

    images_reference = []
    for photo in client.photos_reference:
        try:
            images_reference.append(_jpeg_normalise(requests.get(photo.image_url, timeout=20).content, 1536))
        except Exception:
            continue
    if not images_reference:
        return JSONResponse({"erreur": "Impossible de récupérer les photos de référence."}, status_code=500)

    try:
        reactions = await run_in_threadpool(claude_generation.generer_reactions_carrousel, textes)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Impossible de préparer les réactions : {erreur}"}, status_code=500)

    def fabriquer(reaction):
        octets = gemini_images.generer_image(reaction, "4:5", images_reference, False, instruction_personne=INSTRUCTION_CAMEO)
        personne = detourage.detourer_fond_vert(Image.open(io.BytesIO(octets)))
        hauteur = 640  # un peu plus grand que l'affichage final (470 px) : reste net une fois colle sur la slide
        personne = personne.resize((max(1, round(personne.width * hauteur / personne.height)), hauteur), Image.LANCZOS)
        tampon = io.BytesIO()
        personne.save(tampon, format="WEBP", quality=88, method=4)
        return "data:image/webp;base64," + base64.b64encode(tampon.getvalue()).decode()

    resultats = await asyncio.gather(*(run_in_threadpool(fabriquer, r) for r in reactions), return_exceptions=True)
    cameos = [None if isinstance(r, Exception) else r for r in resultats]
    if not any(cameos):
        return JSONResponse({"erreur": f"Échec de la génération : {resultats[0]}"}, status_code=500)
    return JSONResponse({"cameos": cameos})


@app.post("/publication-multi/{client_id}/carrousel/rendu")
async def publication_multi_carrousel_rendu(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Dessine le carrousel. mode "apercu" : petites images renvoyees en base64 (rien n'est heberge) ;
    mode "final" : images JPEG hebergees sur OVH (Instagram n'accepte pas le PNG), URLs renvoyees.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    donnees = await request.json()
    try:
        slides = _slides_valides(donnees.get("slides"))
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    couleur, secondaires = _couleurs_demandees(donnees, client)
    decor, graine_decor = _decor_demande(donnees, client), client.id
    logo_position, logo_style = _logo_position_demandee(donnees, client), _logo_style_demandee(donnees, client)
    logo_couleur_fond = _logo_couleur_fond_demandee(donnees, client)
    layout = donnees.get("layout") if donnees.get("layout") in carrousel_visuel.LAYOUTS else "plein"
    final = donnees.get("mode") == "final"
    logo_url, sans_logo = client.logo_url, bool(donnees.get("sans_logo"))
    if isinstance(donnees.get("nom_affiche"), str):
        # Nom choisi dans le panneau : memorise pour ce client (vide = retour au nom par defaut).
        nouveau_nom = " ".join(donnees["nom_affiche"].split())[:60]
        if nouveau_nom == nom_affiche_carrousel(SimpleNamespace(nom=client.nom, nom_affiche_carrousel="")):
            nouveau_nom = ""  # identique au nom par defaut : rien a memoriser
        if nouveau_nom != (client.nom_affiche_carrousel or ""):
            client.nom_affiche_carrousel = nouveau_nom
            db.commit()
    photo_url, nom_client = (donnees.get("photo_url") or "").strip(), nom_affiche_carrousel(client)

    def fabriquer():
        logo = None if sans_logo else _image_depuis_url_publique(logo_url)
        photo = _image_depuis_url_autorisee(photo_url)
        images = carrousel_visuel.construire_carrousel(
            slides, layout, couleur, nom_client, logo, photo, secondaires, decor, graine_decor, logo_position, logo_style,
            logo_couleur_fond, [_image_depuis_data_url_jpeg(c) for c in (donnees.get("cameos") if isinstance(donnees.get("cameos"), list) else [])[:10]],
        )
        sorties = []
        for image in images:
            if not final:
                image = image.resize((720, 900), Image.LANCZOS)
            tampon = io.BytesIO()
            image.save(tampon, format="JPEG", quality=92 if final else 80, subsampling=0 if final else 2)
            sorties.append(tampon.getvalue())
        if not final:
            return ["data:image/jpeg;base64," + base64.b64encode(o).decode() for o in sorties]
        lot = uuid.uuid4().hex[:8]
        with ThreadPoolExecutor(max_workers=4) as pool:
            return list(pool.map(
                lambda ot: ovh_upload.envoyer_octets(ot[1], f"carrousel-{lot}-{ot[0] + 1}.jpg"), enumerate(sorties),
            ))

    try:
        resultat = await run_in_threadpool(_avec_polices_client(client, fabriquer))
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec du dessin du carrousel : {erreur}"}, status_code=500)
    if final:
        _archiver_creation(db, client_id, "carrousel", "Carrousel", list(resultat), meta={"slides": len(resultat), "source": "carrousel"})
    return JSONResponse({"images": resultat})


# ---------------------------------------------------------------------------
# Mise en avant d'un avis Google : liste des avis positifs (avec repere "deja utilise"), visuel a la
# couleur du client, texte du post. L'avis est memorise a la publication (voir publication_multi_publier).
# ---------------------------------------------------------------------------
LONGUEUR_MIN_AVIS_MIS_EN_AVANT = 25


def _nom_court_avis(auteur: str) -> str:
    """« Marie Dupont » -> « Marie D. » : prenom + initiale, pour ne pas afficher le nom complet d'un client."""
    mots = (auteur or "").split()
    if len(mots) >= 2:
        return f"{mots[0]} {mots[-1][0].upper()}."
    return mots[0] if mots else "Un client"


@app.get("/publication-multi/{client_id}/avis")
def publication_multi_avis(client_id: int, request: Request, source: int = None, db: Session = Depends(obtenir_session)):
    """
    Avis 4 et 5 etoiles avec commentaire d'une fiche (jamais les autres : contenu montre au client, positif
    uniquement). source : client dont on lit la fiche (par defaut le client lui-meme) - permet a un client cree
    pour ses seuls reseaux sociaux, ou a une entreprise a plusieurs fiches, d'utiliser les avis d'une autre fiche.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    if not db.get(models.Client, client_id):
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    client = db.get(models.Client, source or client_id)
    if not client or not client.account_id or not client.location_id:
        return JSONResponse({"erreur": "Choisissez une fiche Google."}, status_code=400)
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return JSONResponse({"erreur": "Compte Google non valide (a reconnecter depuis Comptes Google)."}, status_code=400)
    try:
        avis = google_reviews.lister_avis_complet_client(identifiants, client)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Impossible de lire les avis : {erreur}"}, status_code=500)

    deja = {a.review_id: a.utilise_le for a in db.query(models.AvisMisEnAvant).filter_by(client_id=client.id).all()}
    sortie = []
    for a in avis:
        texte = (a["commentaire"] or "").strip()
        if a["note"] < 4 or len(texte) < LONGUEUR_MIN_AVIS_MIS_EN_AVANT:
            continue
        utilise = deja.get(a["review_id"])
        sortie.append({
            "review_id": a["review_id"], "auteur": _nom_court_avis(a["auteur"]), "note": a["note"], "texte": texte,
            "date": (a["date_avis"] or "")[:10], "deja_utilise": utilise.strftime("%d/%m/%Y") if utilise else "",
        })
    # Jamais utilises d'abord, puis les plus recents.
    sortie.sort(key=lambda a: a["date"], reverse=True)
    sortie.sort(key=lambda a: bool(a["deja_utilise"]))
    return JSONResponse({"avis": sortie})


@app.post("/publication-multi/{client_id}/titre-photo/suggestion")
async def publication_multi_titre_photo_suggestion(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Propose un titre et une etiquette a imprimer sur la photo, a partir du texte de base."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    donnees = await request.json()
    try:
        proposition = await run_in_threadpool(
            claude_generation.suggerer_titre_photo, str(donnees.get("texte") or ""), nom_affiche_carrousel(client), _contexte_ia_client(client),
        )
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec de la proposition : {erreur}"}, status_code=500)
    return JSONResponse(proposition)


def _reglages_titre_client(client) -> dict:
    """Reglages memorises du titre sur photo (JSON en base) ; {} si rien n'est enregistre."""
    try:
        return json.loads(client.modele_titre) if (client.modele_titre or "").strip() else {}
    except ValueError:
        return {}


@app.post("/clients/{client_id}/modele-titre")
async def enregistrer_modele_titre(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Memorise (ou efface) le style de titre sur photo d'un client : style, position, police, ajouts... (pas le texte)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    donnees = await request.json()
    if donnees.get("effacer"):
        client.modele_titre = ""
    else:
        reglages = titre_photo.normaliser_reglages(donnees.get("reglages"))
        reglages["mots"] = []          # les mots en couleur dependent du titre du moment : jamais memorises
        reglages["pastille"] = ""      # idem pour la pastille (« 1/5 », « Nouveau »...)
        client.modele_titre = json.dumps(reglages)
    db.commit()
    return JSONResponse({"ok": True})


def _preparer_titre_photo(client, donnees: dict) -> dict:
    """Champs communs des routes de rendu du titre sur photo (ValueError si le titre est vide)."""
    titre = " ".join(str(donnees.get("titre") or "").split())[:120]
    if not titre:
        raise ValueError("Écrivez le titre à imprimer sur la photo.")
    couleur, secondaires = _couleurs_demandees(donnees, client)
    return {
        "titre": titre, "sous_titre": " ".join(str(donnees.get("sous_titre") or "").split())[:40],
        "couleur": couleur, "secondaires": secondaires, "reglages": titre_photo.normaliser_reglages(donnees.get("reglages")),
        "logo_url": client.logo_url, "sans_logo": bool(donnees.get("sans_logo")), "nom": nom_affiche_carrousel(client),
        "logo_position": _logo_position_demandee(donnees, client), "logo_style": _logo_style_demandee(donnees, client),
        "logo_couleur_fond": _logo_couleur_fond_demandee(donnees, client),
    }


@app.post("/publication-multi/{client_id}/titre-photo")
async def publication_multi_titre_photo(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Dessine le titre sur une ou plusieurs photos (jusqu'a 10). mode "apercu" : la photo d'index `index`, en base64 ;
    mode "final" : toutes les photos, JPEG heberges (liste d'URL renvoyee). Chaque photo peut avoir son propre titre.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    donnees = await request.json()
    photos = donnees.get("photos")
    if not isinstance(photos, list):  # ancien format : une seule photo_url
        photos = [{"url": donnees.get("photo_url")}]
    photos = [p for p in photos if isinstance(p, dict) and str(p.get("url") or "").strip()][:NB_MAX_IMAGES_PUBLICATION]
    if not photos:
        return JSONResponse({"erreur": "Choisissez d'abord une photo."}, status_code=400)
    try:
        commun = _preparer_titre_photo(client, donnees)
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    final = donnees.get("mode") == "final"
    try:
        index = max(0, min(len(photos) - 1, int(donnees.get("index") or 0)))
    except (TypeError, ValueError):
        index = 0
    a_dessiner = list(enumerate(photos)) if final else [(index, photos[index])]

    def fabriquer():
        logo = None if commun["sans_logo"] else _image_depuis_url_publique(commun["logo_url"])
        sorties = []
        for i, photo_infos in a_dessiner:
            photo = _image_depuis_url_autorisee(str(photo_infos["url"]).strip())
            if photo is None:
                raise ValueError(f"La photo {i + 1} n'a pas pu être lue.")
            titre_photo_i = " ".join(str(photo_infos.get("titre") or "").split())[:120] or commun["titre"]
            image = titre_photo.dessiner(
                photo, titre_photo_i, commun["sous_titre"], commun["couleur"], logo, commun["secondaires"], commun["reglages"],
                commun["nom"], i + 1, len(photos), commun["logo_position"], commun["logo_style"], commun["logo_couleur_fond"],
            )
            if not final:
                image = image.resize((720, round(720 * image.height / image.width)), Image.LANCZOS)
            tampon = io.BytesIO()
            image.save(tampon, format="JPEG", quality=92 if final else 80, subsampling=0 if final else 2)
            sorties.append(tampon.getvalue())
        if not final:
            return "data:image/jpeg;base64," + base64.b64encode(sorties[0]).decode()
        lot = uuid.uuid4().hex[:8]
        with ThreadPoolExecutor(max_workers=4) as pool:
            return list(pool.map(lambda ot: ovh_upload.envoyer_octets(ot[1], f"titre-{lot}-{ot[0] + 1}.jpg"), enumerate(sorties)))

    try:
        resultat = await run_in_threadpool(_avec_polices_client(client, fabriquer))
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec du dessin de l'image : {erreur}"}, status_code=500)
    if final:
        _archiver_creation(db, client_id, "carrousel" if len(resultat) > 1 else "visuel", "Titre sur photo", list(resultat), meta={"titre": str(donnees.get("titre") or "")[:200], "source": "titre_photo"})
        _enregistrer_recettes_titre(db, client_id, list(resultat), commun, [
            {"photo_url": str(p["url"]).strip(), "titre": " ".join(str(p.get("titre") or "").split())[:120] or commun["titre"], "numero": i + 1, "total": len(photos)} for i, p in a_dessiner
        ])
    return JSONResponse({"images": resultat} if final else {"image": resultat})


def _enregistrer_recettes_titre(db: Session, client_id: int, urls: list, commun: dict, images: list) -> None:
    """Garde la recette de chaque image « titre sur photo » finale (photo d'origine + reglages) pour pouvoir en changer le titre ou le logo plus tard. Jamais bloquant."""
    try:
        for url, infos in zip(urls, images):
            if not db.query(models.RecetteTitrePhoto).filter(models.RecetteTitrePhoto.url_image == url).first():
                db.add(models.RecetteTitrePhoto(url_image=url, client_id=client_id, recette_json=json.dumps({"commun": commun, **infos}, ensure_ascii=False, default=str)))
        db.commit()
    except Exception:
        db.rollback()


def _recette_titre_de(db: Session, url: str):
    """(ligne, recette) du visuel « titre sur photo » dont l'image finale est `url`, ou (None, None)."""
    ligne = db.query(models.RecetteTitrePhoto).filter(models.RecetteTitrePhoto.url_image == (url or "").strip()).first() if (url or "").strip() else None
    if not ligne:
        return None, None
    try:
        return ligne, json.loads(ligne.recette_json or "{}")
    except ValueError:
        return None, None


def _urls_titre_modifiable(db: Session, urls) -> set:
    """Parmi ces adresses d'images, celles dont on a gardé la recette : le titre et le logo peuvent encore être changés."""
    urls = [u for u in set(urls) if u]
    return {r.url_image for r in db.query(models.RecetteTitrePhoto.url_image).filter(models.RecetteTitrePhoto.url_image.in_(urls)).all()} if urls else set()


@app.get("/titre-photo/recette")
def lire_recette_titre_photo(request: Request, url: str = "", db: Session = Depends(obtenir_session)):
    """Titre, sous-titre et logo actuels d'un visuel « titre sur photo » dont la recette est gardée (pour préremplir la fenêtre de modification)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    ligne, recette = _recette_titre_de(db, url)
    if not ligne:
        return JSONResponse({"erreur": "Ce visuel a été créé avant que les réglages soient gardés : il ne peut pas être modifié, recréez-le depuis le composeur."}, status_code=404)
    commun = recette.get("commun") or {}
    client = db.get(models.Client, ligne.client_id) if ligne.client_id else None
    return JSONResponse({"titre": recette.get("titre", ""), "sous_titre": commun.get("sous_titre", ""), "sans_logo": bool(commun.get("sans_logo")), "client_a_logo": bool(client and client.logo_url)})


@app.post("/titre-photo/modifier")
async def modifier_titre_photo(request: Request, db: Session = Depends(obtenir_session)):
    """
    Redessine un visuel « titre sur photo » avec un autre titre, sous-titre ou avec/sans logo, a partir de la photo d'origine et des reglages gardes.
    mode « apercu » : image en base64 ; mode « final » : nouveau JPEG heberge, et l'image du post `post_id` (si fourni et si c'etait l'ancienne) est remplacee.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    donnees = await request.json()
    url = str(donnees.get("url") or "").strip()
    ligne, recette = _recette_titre_de(db, url)
    if not ligne:
        return JSONResponse({"erreur": "Réglages introuvables pour ce visuel : recréez-le depuis le composeur."}, status_code=404)
    client = db.get(models.Client, ligne.client_id) if ligne.client_id else None
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    titre = " ".join(str(donnees.get("titre") or "").split())[:120]
    if not titre:
        return JSONResponse({"erreur": "Écrivez le titre à imprimer sur la photo."}, status_code=400)
    sous_titre = " ".join(str(donnees.get("sous_titre") or "").split())[:40]
    commun = {**(recette.get("commun") or {}), "sous_titre": sous_titre, "sans_logo": bool(donnees.get("sans_logo"))}
    final = donnees.get("mode") == "final"

    def fabriquer():
        photo = _image_depuis_url_autorisee(str(recette.get("photo_url") or ""))
        if photo is None:
            raise ValueError("La photo d'origine n'est plus accessible : recréez le visuel depuis le composeur.")
        logo = None if commun.get("sans_logo") else _image_depuis_url_publique(commun.get("logo_url") or "")
        image = titre_photo.dessiner(
            photo, titre, commun.get("sous_titre", ""), commun.get("couleur"), logo, commun.get("secondaires"), commun.get("reglages"), commun.get("nom", ""),
            int(recette.get("numero") or 1), int(recette.get("total") or 1), commun.get("logo_position"), commun.get("logo_style"), commun.get("logo_couleur_fond"),
        )
        if not final:
            image = image.resize((720, round(720 * image.height / image.width)), Image.LANCZOS)
        tampon = io.BytesIO()
        image.save(tampon, format="JPEG", quality=92 if final else 80, subsampling=0 if final else 2)
        if not final:
            return "data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode()
        return ovh_upload.envoyer_octets(tampon.getvalue(), f"titre-{uuid.uuid4().hex[:8]}-{int(recette.get('numero') or 1)}.jpg")

    try:
        resultat = await run_in_threadpool(_avec_polices_client(client, fabriquer))
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec du dessin de l'image : {erreur}"}, status_code=500)
    if not final:
        return JSONResponse({"image": resultat})
    _enregistrer_recettes_titre(db, client.id, [resultat], commun, [{"photo_url": recette.get("photo_url"), "titre": titre, "numero": recette.get("numero", 1), "total": recette.get("total", 1)}])
    _archiver_creation(db, client.id, "visuel", "Titre sur photo (modifié)", [resultat], meta={"titre": titre, "source": "titre_photo"})
    try:
        post = db.get(models.Post, int(donnees.get("post_id"))) if donnees.get("post_id") else None
    except (TypeError, ValueError):
        post = None
    if post and post.client_id == client.id and post.image_url == url and post.statut == "BROUILLON":
        post.image_url = resultat
        db.commit()
    return JSONResponse({"image": resultat, "post_mis_a_jour": bool(post and post.image_url == resultat)})


@app.post("/publication-multi/{client_id}/pastilles-avant-apres")
async def publication_multi_pastilles_avant_apres(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Pastilles « Avant » / « Apres » sur deux photos, aux couleurs du client (voir pastilles_photo). Les photos arrivent en fichiers (image_1, image_2)
    ou en adresses deja hebergees (url_1, url_2). mode « apercu » : deux images en base64 (720 px) ; mode « final » : deux JPEG heberges, URL renvoyees.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    formulaire = await request.form()
    sources = []
    for i in (1, 2):
        fichier = formulaire.get(f"image_{i}")
        if fichier is not None and getattr(fichier, "filename", ""):
            octets = await fichier.read()
            if not octets or len(octets) > 25 * 1024 * 1024:
                return JSONResponse({"erreur": f"La photo {i} est vide ou trop lourde (25 Mo maximum)."}, status_code=400)
            sources.append(("fichier", octets))
        elif str(formulaire.get(f"url_{i}") or "").strip():
            sources.append(("url", str(formulaire.get(f"url_{i}")).strip()))
    if len(sources) != 2:
        return JSONResponse({"erreur": "Il faut exactement 2 photos : la 1re est l'avant, la 2e l'après."}, status_code=400)
    try:
        secondaires_brutes = json.loads(formulaire.get("couleurs_secondaires") or "null")
    except ValueError:
        secondaires_brutes = None
    couleur, secondaires = _couleurs_demandees({"couleur": formulaire.get("couleur"), "couleurs_secondaires": secondaires_brutes}, client)
    textes = (formulaire.get("texte_1") or "", formulaire.get("texte_2") or "")
    position = str(formulaire.get("position") or "")
    final = formulaire.get("mode") == "final"

    def fabriquer():
        images = []
        for numero, (genre, valeur) in enumerate(sources, 1):
            if genre == "fichier":
                try:
                    image = Image.open(io.BytesIO(valeur))
                    image.load()
                except Exception:
                    raise ValueError(f"La photo {numero} est illisible ou dans un format non pris en charge (JPG ou PNG).")
            else:
                image = _image_depuis_url_autorisee(valeur)
                if image is None:
                    raise ValueError(f"La photo {numero} n'a pas pu être lue.")
            image = ImageOps.exif_transpose(image)
            image.thumbnail((COTE_MAX_IMAGE_PUBLICATION, COTE_MAX_IMAGE_PUBLICATION) if final else (900, 900))
            images.append(image)
        rendues = pastilles_photo.avant_apres(images, textes, couleur, secondaires, position)
        sorties = []
        for image in rendues:
            if not final:
                image = image.resize((720, max(1, round(720 * image.height / image.width))), Image.LANCZOS)
            tampon = io.BytesIO()
            image.save(tampon, format="JPEG", quality=92 if final else 80, subsampling=0 if final else 2)
            sorties.append(tampon.getvalue())
        if not final:
            return ["data:image/jpeg;base64," + base64.b64encode(o).decode() for o in sorties]
        lot = uuid.uuid4().hex[:8]
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(lambda ot: ovh_upload.envoyer_octets(ot[1], f"avant-apres-{lot}-{ot[0] + 1}.jpg"), enumerate(sorties)))

    try:
        resultat = await run_in_threadpool(_avec_polices_client(client, fabriquer))
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec de l'ajout des pastilles : {erreur}"}, status_code=500)
    if final:
        _archiver_creation(db, client_id, "carrousel", "Avant / Après", list(resultat), meta={"source": "pastilles_avant_apres"})
    return JSONResponse({"images": resultat})


@app.post("/publication-multi/{client_id}/titre-photo/styles")
async def publication_multi_titre_photo_styles(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Un petit apercu par style (avec les autres reglages en cours) sur la photo choisie, pour comparer d'un coup d'oeil."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    donnees = await request.json()
    try:
        commun = _preparer_titre_photo(client, donnees)
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    photo_url = str(donnees.get("photo_url") or "").strip()

    def fabriquer():
        photo = _image_depuis_url_autorisee(photo_url)
        if photo is None:
            raise ValueError("Choisissez d'abord une photo.")
        logo = None if commun["sans_logo"] else _image_depuis_url_publique(commun["logo_url"])
        resultats = []
        for cle, libelle, image in titre_photo.apercus_styles(
            photo, commun["titre"], commun["sous_titre"], commun["couleur"], logo, commun["secondaires"], commun["reglages"], commun["nom"],
            logo_position=commun["logo_position"], logo_style=commun["logo_style"], logo_couleur_fond=commun["logo_couleur_fond"],
        ):
            tampon = io.BytesIO()
            image.save(tampon, format="JPEG", quality=72)
            resultats.append({"style": cle, "libelle": libelle, "image": "data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode()})
        return resultats

    try:
        resultat = await run_in_threadpool(_avec_polices_client(client, fabriquer))
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec des aperçus : {erreur}"}, status_code=500)
    return JSONResponse({"styles": resultat})


@app.get("/publication-multi/{client_id}/avis/photos")
def publication_multi_avis_photos(client_id: int, request: Request, source: int = None, db: Session = Depends(obtenir_session)):
    """Photos deja presentes sur la fiche Google (du client ou de la fiche source choisie), pour servir de fond a un visuel."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    if not db.get(models.Client, client_id):
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    client = db.get(models.Client, source or client_id)
    if not client or not client.account_id or not client.location_id:
        return JSONResponse({"erreur": "Choisissez une fiche Google."}, status_code=400)
    try:
        photos = _photos_pour_client(db, client)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Impossible de lire les photos : {erreur}"}, status_code=500)
    utiles = [p for p in photos if p.get("categorie") != "LOGO"][:300]
    return JSONResponse({"photos": [{"url": p["url"], "miniature": p.get("miniature") or p["url"], "categorie": p.get("categorie", "")} for p in utiles]})


@app.get("/publication-multi/{client_id}/photos-whatsapp")
def publication_multi_photos_whatsapp(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Photos recues par WhatsApp pour ce client (voir models.PhotoWhatsAppRecue), les plus recentes d'abord."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    if not db.get(models.Client, client_id):
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    photos = (
        db.query(models.PhotoWhatsAppRecue).filter_by(client_id=client_id)
        .order_by(models.PhotoWhatsAppRecue.cree_le.desc()).limit(40).all()
    )
    return JSONResponse({"photos": [{"url": p.image_url, "miniature": p.image_url} for p in photos]})


def _preparer_visuel_avis(client, donnees: dict):
    """
    Parametres du visuel d'un avis a partir d'une requete (composeur multi-reseaux ou page « Mettre en forme un avis ») : renvoie
    (dessiner, auteur, note, texte) ; dessiner() renvoie l'image 1080x1350 et doit s'executer dans _avec_polices_client (polices du client).
    ValueError si le texte de l'avis est vide.
    """
    texte = " ".join(str(donnees.get("texte") or "").split())[:900]
    if not texte:
        raise ValueError("Le texte de l'avis est vide.")
    auteur = " ".join(str(donnees.get("auteur") or "").split())[:40]
    try:
        note = max(1, min(5, int(donnees.get("note") or 5)))
    except (TypeError, ValueError):
        note = 5
    couleur, secondaires = _couleurs_demandees(donnees, client)
    decor, graine_decor = _decor_demande(donnees, client), client.id
    logo_position, logo_style = _logo_position_demandee(donnees, client), _logo_style_demandee(donnees, client)
    logo_couleur_fond = _logo_couleur_fond_demandee(donnees, client)
    layout = donnees.get("layout") if donnees.get("layout") in carrousel_visuel.LAYOUTS else "plein"
    logo_url, sans_logo = client.logo_url, bool(donnees.get("sans_logo"))
    photo_url = str(donnees.get("photo_url") or "").strip()
    try:
        voile = max(40, min(90, int(donnees.get("voile") or 68)))
    except (TypeError, ValueError):
        voile = 68
    nom_client = " ".join(str(donnees.get("nom_affiche") or "").split())[:60] or nom_affiche_carrousel(client)
    try:
        echelle_texte = max(60, min(140, int(donnees.get("taille_texte") or 100))) / 100
    except (TypeError, ValueError):
        echelle_texte = 1.0
    # Portrait 1080x1350 (composeur, Instagram/LinkedIn) par defaut ; « google » : 1200x900 (4:3), le format d'une publication de fiche Google.
    fonction_dessin = carrousel_visuel.dessiner_avis_google if donnees.get("format") == "google" else carrousel_visuel.dessiner_avis
    # Surlignage : seulement si la page le demande (les mots entre *asterisques* sont surlignes) ; ailleurs, un asterisque d'un avis reste un asterisque.
    surlignage = {}
    if donnees.get("surligner") is True:
        couleur_surlignage = str(donnees.get("couleur_surlignage") or "").strip()
        surlignage = {"surligner": True, "couleur_surlignage": couleur_surlignage if REGEX_COULEUR.fullmatch(couleur_surlignage) else ""}

    def dessiner():
        logo = None if sans_logo else _image_depuis_url_publique(logo_url)
        photo = _image_depuis_url_autorisee(photo_url)
        return fonction_dessin(
            texte, auteur, note, layout, couleur, nom_client, logo, secondaires, photo, voile, decor, graine_decor,
            logo_position, logo_style, logo_couleur_fond, echelle_texte=echelle_texte, **surlignage,
        )

    return dessiner, auteur, note, texte


@app.post("/publication-multi/{client_id}/avis/visuel")
async def publication_multi_avis_visuel(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Dessine le visuel de l'avis. mode "apercu" : image en base64 ; mode "final" : JPEG heberge sur OVH (URL renvoyee)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    donnees = await request.json()
    final = donnees.get("mode") == "final"
    try:
        dessiner, auteur, note, _texte = _preparer_visuel_avis(client, donnees)
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)

    def fabriquer():
        image = dessiner()
        if not final:
            image = image.resize((720, round(720 * image.height / image.width)), Image.LANCZOS)      # 720x900 en portrait, 720x540 au format Google
        tampon = io.BytesIO()
        image.save(tampon, format="JPEG", quality=92 if final else 80, subsampling=0 if final else 2)
        if not final:
            return "data:image/jpeg;base64," + base64.b64encode(tampon.getvalue()).decode()
        return ovh_upload.envoyer_octets(tampon.getvalue(), f"avis-{uuid.uuid4().hex[:10]}.jpg")

    try:
        resultat = await run_in_threadpool(_avec_polices_client(client, fabriquer))
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec du dessin du visuel : {erreur}"}, status_code=500)
    if final:
        _archiver_creation(db, client_id, "visuel", "Visuel avis Google", [resultat], meta={"auteur": auteur, "note": note, "source": "avis"})
    return JSONResponse({"image": resultat})


def _clients_par_espace(clients: list) -> tuple:
    """(clients sans espace isole, [(nom de l'espace, clients)]) : les clients d'un espace isole sont proposes sous le nom de leur espace."""
    libres, espaces = [], {}
    for c in clients:
        isolee = next((e for e in sorted(c.etiquettes, key=lambda e: e.nom) if e.isolee), None)
        if isolee:
            espaces.setdefault(isolee.nom, []).append(c)
        else:
            libres.append(c)
    return libres, [(nom, espaces[nom]) for nom in sorted(espaces, key=str.lower)]


@app.get("/avis/mise-en-forme", response_class=HTMLResponse)
def page_avis_mise_en_forme(request: Request, client_id: int = None, db: Session = Depends(obtenir_session)):
    """Page « Mettre en forme un avis » : choisir un avis d'une fiche, le mettre en forme comme dans le composeur, puis telecharger l'image."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    tous = db.query(models.Client).filter(models.Client.account_id != "", models.Client.location_id != "").order_by(models.Client.nom).all()
    ids_avec_logo = [c.id for c in tous if (c.logo_url or "").strip()]
    # Les clients rangés dans un espace isolé (voir /espaces) sont absents des vues générales : ici on les propose aussi, regroupés par espace.
    clients, groupes = _clients_par_espace(tous)
    return templates.TemplateResponse(request, "avis_mise_en_forme.html", {"clients": tous, "clients_libres": clients, "groupes_espaces": groupes, "client_id": client_id, "ids_avec_logo": ids_avec_logo})


@app.post("/avis/mise-en-forme/{client_id}/telecharger")
async def avis_mise_en_forme_telecharger(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Visuel de l'avis en JPEG 1080x1350, a telecharger (meme dessin que le composeur, voir _preparer_visuel_avis). Corps : comme /publication-multi/{id}/avis/visuel,
    plus review_id : l'avis est alors marque « deja mis en avant » dans la liste des avis du composeur.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    try:
        donnees = await request.json()
    except Exception:
        donnees = None
    if not isinstance(donnees, dict):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    try:
        dessiner, auteur, note, texte = _preparer_visuel_avis(client, donnees)
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)

    def encoder():
        tampon = io.BytesIO()
        dessiner().save(tampon, format="JPEG", quality=95, subsampling=0)
        return tampon.getvalue()

    try:
        octets = await run_in_threadpool(_avec_polices_client(client, encoder))
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec du dessin du visuel : {erreur}"}, status_code=500)
    review_id = str(donnees.get("review_id") or "").strip()[:200]
    if review_id and not db.query(models.AvisMisEnAvant).filter_by(client_id=client.id, review_id=review_id).first():
        try:
            db.add(models.AvisMisEnAvant(client_id=client.id, review_id=review_id, auteur=auteur[:80], extrait=texte.replace("*", "")[:200]))
            db.commit()
        except Exception:
            db.rollback()
    base = unicodedata.normalize("NFKD", f"avis {nom_affiche_carrousel(client)} {auteur}{' google' if donnees.get('format') == 'google' else ''}").encode("ascii", "ignore").decode()
    nom_fichier = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:80] or "avis"
    return Response(content=octets, media_type="image/jpeg", headers={"Content-Disposition": f'attachment; filename="{nom_fichier}.jpg"', "Cache-Control": "no-store"})


@app.post("/publication-multi/{client_id}/avis/texte")
async def publication_multi_avis_texte(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Texte du post qui accompagne l'avis mis en avant."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    donnees = await request.json()
    try:
        note = int(donnees.get("note") or 5)
    except (TypeError, ValueError):
        note = 5
    try:
        texte = await run_in_threadpool(
            claude_generation.generer_post_avis, str(donnees.get("texte") or ""), str(donnees.get("auteur") or ""),
            note, nom_affiche_carrousel(client), _contexte_ia_client(client), date_publication=_date_publication_demandee(donnees),
        )
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec de la rédaction : {erreur}"}, status_code=500)
    return JSONResponse({"texte": texte})


@app.post("/clients/{client_id}/wordpress")
def reglages_wordpress(
    client_id: int, request: Request, action: str = Form("enregistrer"), url: str = Form(""),
    utilisateur: str = Form(""), mot_de_passe: str = Form(""), couleur: str = Form(""), lien_cta: str = Form(""),
    texte_cta: str = Form(""), db: Session = Depends(obtenir_session),
):
    """
    Connecte (apres un test reel de la connexion) ou deconnecte le blog WordPress
    d'un client. Un champ vide garde la valeur deja enregistree (le mot de passe
    n'est jamais renvoye a la page).
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"ok": False, "message": "Non connecté."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"ok": False, "message": "Client introuvable."}, status_code=404)

    if action == "retirer":
        client.wordpress_url = client.wordpress_utilisateur = client.wordpress_mot_de_passe = ""
        db.commit()
        return JSONResponse({"ok": True, "message": "Blog WordPress déconnecté."})

    url_finale = wordpress_publish.normaliser_url(url) or client.wordpress_url
    utilisateur_final = utilisateur.strip() or client.wordpress_utilisateur
    mot_de_passe_final = mot_de_passe.strip() or client.wordpress_mot_de_passe
    if not (url_finale and utilisateur_final and mot_de_passe_final):
        return JSONResponse({"ok": False, "message": "Renseignez l'adresse du site, l'identifiant et le mot de passe d'application."}, status_code=400)
    try:
        nom = wordpress_publish.tester_connexion(url_finale, utilisateur_final, mot_de_passe_final)
    except Exception as erreur:
        return JSONResponse({"ok": False, "message": str(erreur)}, status_code=400)

    client.wordpress_url, client.wordpress_utilisateur, client.wordpress_mot_de_passe = (
        url_finale, utilisateur_final, mot_de_passe_final,
    )
    client.wordpress_couleur = wordpress_style.normaliser_couleur(couleur) or ""
    if client.wordpress_couleur and not (client.couleur_marque or "").strip():
        client.couleur_marque = client.wordpress_couleur  # la 1re couleur choisie devient celle de la charte
    lien_cta = lien_cta.strip()
    client.wordpress_lien_cta = lien_cta if re.match(r"^https?://\S+$", lien_cta) else ""
    client.wordpress_texte_cta = wordpress_publish.nettoyer_texte_bouton(texte_cta)
    db.commit()
    return JSONResponse({"ok": True, "message": f"Connecté en tant que {nom}. Réglages enregistrés."})


@app.post("/clients/{client_id}/wordpress/detecter-style")
def detecter_style_wordpress(client_id: int, request: Request, url: str = Form(""), db: Session = Depends(obtenir_session)):
    """Propose la couleur d'accent du site (voir wordpress_style) : a valider par une personne, jamais enregistree ici."""
    if not utilisateur_connecte(request):
        return JSONResponse({"ok": False, "message": "Non connecté."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"ok": False, "message": "Client introuvable."}, status_code=404)
    url_finale = wordpress_publish.normaliser_url(url) or client.wordpress_url
    if not url_finale:
        return JSONResponse({"ok": False, "message": "Renseignez d'abord l'adresse du site."}, status_code=400)
    try:
        resultat = wordpress_style.detecter_style_site(url_finale)
    except Exception as erreur:
        return JSONResponse({"ok": False, "message": str(erreur)}, status_code=400)
    return JSONResponse({"ok": True, **resultat})


def _url_publique(request: Request) -> str:
    """Adresse publique de la plateforme (derriere le proxy Railway, le schema vu par l'application est http)."""
    hote = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    if hote.startswith("localhost") or hote.startswith("127.0.0.1"):
        return f"http://{hote}"
    return f"https://{hote}"


@app.post("/clients/{client_id}/wordpress/autoriser")
def autoriser_wordpress(client_id: int, request: Request, url: str = Form(""), db: Session = Depends(obtenir_session)):
    """
    Connexion en un clic : renvoie l'adresse de l'ecran officiel WordPress
    "autoriser cette application" (wp-admin/authorize-application.php). WordPress
    y renvoie ensuite le mot de passe d'application a wordpress/retour, sans
    copier-coller. Un jeton a usage unique (stocke en session) lie le retour a
    cette demande : sans lui, un lien piege pourrait faire enregistrer sur un
    client les identifiants d'un autre site.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"ok": False, "message": "Non connecté."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"ok": False, "message": "Client introuvable."}, status_code=404)
    url_finale = wordpress_publish.normaliser_url(url) or client.wordpress_url
    if not url_finale:
        return JSONResponse({"ok": False, "message": "Renseignez d'abord l'adresse du site."}, status_code=400)

    jeton = uuid.uuid4().hex
    request.session["wordpress_autorisation"] = {"client_id": client_id, "jeton": jeton, "url": url_finale}
    retour = f"{_url_publique(request)}/clients/{client_id}/wordpress/retour"
    parametres = urlencode({
        "app_name": "Fiche Locale", "app_id": WORDPRESS_APP_ID,
        "success_url": f"{retour}?etat={jeton}", "reject_url": f"{retour}?etat={jeton}&refuse=1",
    })
    return JSONResponse({"ok": True, "url": f"{url_finale}/wp-admin/authorize-application.php?{parametres}"})


@app.get("/clients/{client_id}/wordpress/retour")
def retour_autorisation_wordpress(
    client_id: int, request: Request, etat: str = "", refuse: str = "", user_login: str = "", password: str = "",
    db: Session = Depends(obtenir_session),
):
    """Retour de l'ecran d'autorisation WordPress (voir autoriser_wordpress) : verifie, teste puis enregistre les identifiants."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    client = db.get(models.Client, client_id)
    if not client:
        return RedirectResponse("/", status_code=303)

    attendu = request.session.pop("wordpress_autorisation", None)
    if not attendu or attendu.get("client_id") != client_id or not etat or attendu.get("jeton") != etat:
        request.session["message_wordpress"] = "Autorisation WordPress non reconnue (lien périmé ou déjà utilisé) : recommencez."
    elif refuse:
        request.session["message_wordpress"] = "Autorisation refusée sur le site WordPress."
    elif not user_login or not password:
        request.session["message_wordpress"] = "WordPress n'a renvoyé aucun mot de passe d'application : recommencez."
    else:
        try:
            nom = wordpress_publish.tester_connexion(attendu["url"], user_login, password)
            client.wordpress_url, client.wordpress_utilisateur, client.wordpress_mot_de_passe = (
                attendu["url"], user_login, password,
            )
            db.commit()
            request.session["message_wordpress"] = f"Connecté en tant que {nom} en un clic. Réglages enregistrés."
        except Exception as erreur:
            request.session["message_wordpress"] = str(erreur)
    return RedirectResponse(f"/clients/{client_id}#blog-wordpress", status_code=303)


def _photos_pour_ia(brutes) -> list:
    """
    Photos envoyees par le composeur pour que l'IA les regarde : adresses (images deja hebergees, photos de fiche) ou images en base64 (« data:image/... »).
    Renvoie des JPEG de 1024 px au plus, dans l'ordre ; les photos illisibles sont ignorees. 6 photos au plus.
    """
    sorties = []
    for brute in (brutes if isinstance(brutes, list) else [])[:claude_generation.NB_MAX_PHOTOS_TEXTE]:
        brute = str(brute or "").strip()
        try:
            if brute.startswith("data:image/") and "," in brute:
                donnees = base64.b64decode(brute.split(",", 1)[1], validate=False)
                if len(donnees) > 8 * 1024 * 1024:
                    continue
                image = Image.open(io.BytesIO(donnees))
            elif brute.startswith(("http://", "https://")):
                image = _image_depuis_url_autorisee(brute)
            else:
                continue
            if image is None:
                continue
            image = ImageOps.exif_transpose(image)
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGBA")
                fond = Image.new("RGB", image.size, "white")
                fond.paste(image, mask=image.split()[-1])
                image = fond
            else:
                image = image.convert("RGB")
            image.thumbnail((1024, 1024))
            tampon = io.BytesIO()
            image.save(tampon, format="JPEG", quality=82)
            sorties.append(tampon.getvalue())
        except Exception:
            continue
    return sorties


@app.post("/publication-multi/{client_id}/generer_texte")
async def publication_multi_generer_texte(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Genere le texte de base via claude_generation.generer_post_expert (voix
    a la premiere personne, prise de position affirmee) plutot que le
    generateur generique utilise sur /posts (volontairement neutre, pense
    pour un post publiable tel quel sur n'importe quelle fiche cliente) -
    pertinent ici car la fiche EST l'auteur (ex : Jonathan sur sa propre
    fiche), pas un post generique a dupliquer sur d'autres clients.
    contenu_article (optionnel) : extrait reel transmis par le navigateur
    quand le theme vient d'une suggestion de /sujets_tendance, pour ancrer
    la redaction sur les faits reels plutot que de laisser l'IA deviner a
    partir du seul titre (voir generer_post_expert).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    donnees = await request.json()
    theme = (donnees.get("theme") or "").strip()
    contenu_article = (donnees.get("contenu_article") or "").strip()
    texte_actuel = (donnees.get("texte_actuel") or "").strip()
    marque = bool(donnees.get("marque"))
    photos_demandees = donnees.get("photos") if isinstance(donnees.get("photos"), list) else []

    try:
        photos = await run_in_threadpool(_photos_pour_ia, photos_demandees) if photos_demandees else []
        if photos_demandees and not photos:
            return JSONResponse({"erreur": "Les photos n'ont pas pu être lues : essayez avec des images JPG ou PNG, ou décochez « L'IA regarde les photos »."}, status_code=400)
        if photos:
            # Texte a partir des photos : l'indication est le sujet ecrit, ou a defaut un texte de base court (« Avant et apres ») ; un texte de base long est l'ancien texte a ne pas reprendre.
            indication, exclu = theme, texte_actuel
            if not indication and 0 < len(texte_actuel) <= 300:
                indication, exclu = texte_actuel, ""
            post_genere = await run_in_threadpool(
                claude_generation.generer_post_depuis_photos, photos, indication, _contexte_ia_client(client, marque=marque), client.nom,
                _sujets_deja_traites_client(db, client.id, limite=claude_generation.NB_DEJA_TRAITES_PROMPT), exclu, _date_publication_demandee(donnees),
            )
            return JSONResponse(post_genere)
        post_genere = claude_generation.generer_post_expert(
            theme, _contexte_ia_client(client, marque=marque), contenu_article, client.nom,
            _sujets_deja_traites_client(db, client.id, limite=claude_generation.NB_DEJA_TRAITES_PROMPT), texte_actuel, date_publication=_date_publication_demandee(donnees),
        )
    except Exception as e:
        return JSONResponse({"erreur": f"Echec de la generation : {e}"}, status_code=500)

    return JSONResponse(post_genere)


def _themes_actualite_client(client) -> list:
    return [t.strip() for t in (client.themes_actualite or "").split("\n") if t.strip()]


def _determiner_veille_client(db: Session, client: "models.Client") -> None:
    """
    Fixe une fois pour toutes (modifiable ensuite depuis le composeur) la veille d'un client : SEO local (veille
    habituelle) ou actualite de son metier, avec ses requetes de recherche. La fiche « Jonathan Hauet Marketing »
    reste sur la veille SEO (c'est aussi celle du planificateur du matin).
    """
    if client.veille_type in ("seo", "metier"):
        return
    if client.nom == "Jonathan Hauet Marketing":
        client.veille_type = "seo"
    else:
        configuration = claude_generation.definir_veille_client(client.nom, _contexte_ia_client(client))
        client.veille_type = configuration["type"]
        client.themes_actualite = "\n".join(configuration["requetes"])
    db.commit()


@app.post("/publication-multi/{client_id}/veille")
async def publication_multi_reglages_veille(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Reglage de l'actualite suivie pour ce client : type (SEO local ou metier) et themes de recherche (un par ligne)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)
    donnees = await request.json()
    type_veille = donnees.get("type")
    if type_veille not in ("seo", "metier"):
        return JSONResponse({"erreur": "Type de veille invalide."}, status_code=400)
    themes = [" ".join(str(t).split())[:80] for t in str(donnees.get("themes") or "").split("\n") if t.strip()][:4]
    if type_veille == "metier" and not themes:
        return JSONResponse({"erreur": "Indiquez au moins un thème à suivre."}, status_code=400)
    client.veille_type, client.themes_actualite = type_veille, "\n".join(themes)
    # Les sujets deja affiches venaient de l'ancienne veille : on les retire.
    db.query(models.SuggestionSujetJour).filter_by(client_id=client.id).delete()
    db.commit()
    return JSONResponse({"ok": True})


@app.post("/publication-multi/{client_id}/sujets_tendance")
def publication_multi_sujets_tendance(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Propose 5 sujets a commenter, bases sur une veille d'actualite gratuite
    (flux RSS Google Actualites, voir veille_actualite.py) reformulee par
    l'IA en angles de post concrets (voir claude_generation.
    suggerer_sujets_actualite) - pas de Google Trends (pas d'API officielle
    gratuite, et les tendances generiques du jour n'ont de toute facon aucun
    rapport avec le SEO local). Tient compte des sujets deja traites sur
    cette fiche (voir _sujets_deja_traites_client) ET du lot actuellement
    affiche (pour qu'un "Actualiser" repete ne reproduise pas les memes
    suggestions), et remplace ce lot par le nouveau une fois genere, pour
    qu'un rechargement de page reste coherent avec ce qui vient d'etre
    affiche plutot que de revenir au lot du matin.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    try:
        _determiner_veille_client(db, client)
        suggestions_actuelles = db.query(models.SuggestionSujetJour).filter_by(client_id=client.id).all()
        sujets_deja_traites = (
            _sujets_deja_traites_client(db, client.id, limite=15)
            + [s.sujet for s in suggestions_actuelles]
        )
        if client.veille_type == "metier":
            articles = veille_actualite.rechercher_actualites_metier(_themes_actualite_client(client))
            suggestions = claude_generation.suggerer_sujets_actualite(
                articles, nombre=5, sujets_deja_traites=sujets_deja_traites, nom_client_metier=client.nom,
            )
            veille_actualite.enrichir_suggestions(suggestions, articles)
        else:
            articles = veille_actualite.rechercher_actualites()
            suggestions = claude_generation.suggerer_sujets_actualite(articles, nombre=5, sujets_deja_traites=sujets_deja_traites)
    except Exception as e:
        return JSONResponse({"erreur": f"Echec de la veille : {e}"}, status_code=500)

    db.query(models.SuggestionSujetJour).filter_by(client_id=client.id).delete()
    for suggestion in suggestions:
        db.add(models.SuggestionSujetJour(
            client_id=client.id,
            sujet=suggestion["sujet"],
            titre_article=suggestion["titre_article"],
            source=suggestion["source"],
            url=suggestion["url"],
            extrait=suggestion["extrait"],
        ))
    db.commit()

    return JSONResponse({"suggestions": suggestions})


@app.post("/publication-multi/{client_id}/sujets_evergreen")
async def publication_multi_sujets_evergreen(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Propose 5 sujets independants de l'actualite du jour (voir
    claude_generation.suggerer_sujets_evergreen) - complement aux sujets
    tendance quand la veille manque de matiere fraiche, pour garder un
    rythme de publication regulier. Pas de persistance (contrairement aux
    sujets tendance) : ces sujets ne perimeent pas d'un jour sur l'autre,
    pas besoin de les precalculer chaque matin.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    try:
        sujets_deja_traites = _sujets_deja_traites_client(db, client.id, limite=15)
        try:
            corps_evergreen = await request.json()
        except Exception:
            corps_evergreen = {}
        suggestions = await run_in_threadpool(
            claude_generation.suggerer_sujets_evergreen, _contexte_ia_client(client), sujets_deja_traites, 5, client.nom, date_publication=_date_publication_demandee(corps_evergreen),
        )
    except Exception as e:
        return JSONResponse({"erreur": f"Echec de la generation : {e}"}, status_code=500)

    return JSONResponse({"suggestions": suggestions})


@app.get("/publication-multi/{client_id}/vocal", response_class=HTMLResponse)
def publication_multi_vocal(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Capture rapide au telephone : 5 questions -> reponse dictee a la voix ->
    post genere automatiquement (voir claude_generation.
    generer_post_depuis_reponse), avant de rejoindre le composeur classique
    (reseaux, image, programmation) deja pret a publier. Page volontairement
    separee et minimaliste plutot qu'integree au composeur complet, pense
    mobile en premier.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return RedirectResponse("/publication-multi", status_code=303)

    return templates.TemplateResponse(request, "capture_vocale.html", {"client": client})


# --- Idees vocales : dictees a l'oral (telephone), gardees puis transformees en post multi-reseaux ---

EXTENSIONS_VOCAL_IMPORT = {"m4a", "mp3", "wav", "ogg", "oga", "opus", "webm", "mp4", "aac", "caf", "mpeg", "mpga"}
TAILLE_MAX_VOCAL = 100 * 1024 * 1024
SEUIL_COMPRESSION_VOCAL = 20 * 1024 * 1024     # Whisper refuse au-dela de 25 Mo : un fichier plus lourd est converti en audio leger (mono 16 kHz) avant l'envoi


def _extraire_voix(source: str, dossier: str) -> bytes:
    """Piste audio seule, mono 16 kHz, 32 kb/s (largement suffisant pour la parole) : une heure ne pese qu'environ 14 Mo."""
    sortie = os.path.join(dossier, "voix.mp3")
    resultat = subprocess.run([montage_video.FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", source, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", sortie],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    if resultat.returncode != 0 or not os.path.exists(sortie):
        raise RuntimeError("le fichier n'a pas pu être converti en audio : " + (resultat.stderr or "")[-150:].strip())
    with open(sortie, "rb") as f:
        comprime = f.read()
    if len(comprime) > 24 * 1024 * 1024:
        raise RuntimeError("enregistrement trop long pour la transcription (plus d'une heure et demie) : découpez-le en deux.")
    return comprime


def _compresser_vocal(octets: bytes, extension: str) -> bytes:
    """Gros fichier audio : converti en audio leger avant l'envoi."""
    with tempfile.TemporaryDirectory() as dossier:
        source = os.path.join(dossier, "source." + (extension or "bin"))
        with open(source, "wb") as f:
            f.write(octets)
        return _extraire_voix(source, dossier)


# Videos deposees sur la page Transcription vocale : « webm » et « mpeg » existent en audio comme en video, c'est alors le type annonce qui tranche.
EXTENSIONS_VIDEO_VOCALE = {"mp4", "mov", "m4v", "mkv", "avi", "3gp", "wmv", "mpg", "mts", "m2ts"}
EXTENSIONS_AUDIO_VOCALE = {"m4a", "mp3", "wav", "ogg", "oga", "opus", "aac", "caf", "mpga"}
TAILLE_MAX_VIDEO_VOCALE = 800 * 1024 * 1024


def _est_video_deposee(extension: str, mime: str) -> bool:
    if extension in EXTENSIONS_AUDIO_VOCALE:                  # un .ogg annonce « video/ogg » par certains navigateurs reste un vocal
        return False
    return extension in EXTENSIONS_VIDEO_VOCALE or mime.startswith("video/")


def _son_de_video(flux, extension: str) -> bytes:
    """Video : ecrite sur le disque par blocs (jamais entiere en memoire), seule sa piste audio part a la transcription."""
    with tempfile.TemporaryDirectory() as dossier:
        source = os.path.join(dossier, "video." + (extension if extension in EXTENSIONS_VIDEO_VOCALE else "bin"))
        flux.seek(0)
        with open(source, "wb") as f:
            shutil.copyfileobj(flux, f, 1024 * 1024)
        infos = montage_video.sonde_ffmpeg(source)
        if not infos["audio"]:
            if infos["largeur"]:
                raise ValueError("Cette vidéo n'a pas de son : il n'y a rien à transcrire.")
            raise ValueError("Cette vidéo est illisible (fichier incomplet ou format inconnu).")
        return _extraire_voix(source, dossier)


def _normaliser_nom(texte: str) -> str:
    sans_accents = "".join(c for c in unicodedata.normalize("NFKD", texte or "") if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", sans_accents.lower())


def _client_cite_dans_texte(clients: list, texte: str):
    """Fiche dont le nom est prononce dans l'idee (accents, ponctuation et casse ignores) ; la plus precise l'emporte."""
    cible = _normaliser_nom(texte)
    trouves = []
    for client in clients:
        for variante in {client.nom, client.nom.split(" - ")[0]}:
            nom = _normaliser_nom(variante)
            if len(nom) >= 4 and nom in cible:
                trouves.append((len(nom), client))
    return max(trouves, key=lambda t: t[0])[1] if trouves else None


@app.get("/idees-vocales", response_class=HTMLResponse)
def page_idees_vocales(request: Request, client_id: int = None, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    clients = db.query(models.Client).order_by(models.Client.nom).all()
    nouvelles = db.query(models.IdeeVocale).filter_by(statut="NOUVELLE").order_by(models.IdeeVocale.cree_le.desc()).all()
    deja_utilisees = db.query(models.IdeeVocale).filter_by(statut="UTILISEE").order_by(models.IdeeVocale.cree_le.desc()).limit(10).all()
    noms = {c.id: c.nom for c in clients}
    idees = [{
        "id": i.id, "texte": i.texte, "source": i.source, "date": i.cree_le.strftime("%d/%m/%Y à %H:%M"),
        "client_id": i.client_id or (_client_cite_dans_texte(clients, i.texte).id if _client_cite_dans_texte(clients, i.texte) else None),
    } for i in nouvelles]
    return templates.TemplateResponse(request, "idees_vocales.html", {
        "clients": clients, "idees": idees, "client_choisi": client_id,
        "deja_utilisees": [{"texte": i.texte, "client": noms.get(i.client_id, ""), "date": i.cree_le.strftime("%d/%m/%Y")} for i in deja_utilisees],
        "transcription_configuree": bool(whatsapp_business.CLE_OPENAI),
    })


@app.post("/idees-vocales/importer")
async def importer_idee_vocale(request: Request, fichier: UploadFile = File(...), client_id: str = Form(""), db: Session = Depends(obtenir_session)):
    """Enregistrement fait dans le navigateur du telephone, ou fichier audio importe : transcrit puis garde comme idee."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, rechargez la page."}, status_code=401)
    octets = await fichier.read()
    if not octets:
        return JSONResponse({"erreur": "Le fichier est vide."}, status_code=400)
    if len(octets) > TAILLE_MAX_VOCAL:
        return JSONResponse({"erreur": f"Fichier trop volumineux ({len(octets) // (1024 * 1024)} Mo, {TAILLE_MAX_VOCAL // (1024 * 1024)} Mo maximum)."}, status_code=400)
    extension = os.path.splitext(fichier.filename or "")[1].lstrip(".").lower()
    mime = fichier.content_type or ""
    if extension and extension not in EXTENSIONS_VOCAL_IMPORT and not mime.startswith("audio/") and not mime.startswith("video/"):
        return JSONResponse({"erreur": "Format non pris en charge (m4a, mp3, wav, ogg, webm, aac)."}, status_code=400)
    if not mime or mime == "application/octet-stream":
        mime = {"m4a": "audio/m4a", "mp4": "audio/mp4", "wav": "audio/wav", "ogg": "audio/ogg", "webm": "audio/webm", "aac": "audio/aac"}.get(extension, "audio/mpeg")
    try:
        if len(octets) > SEUIL_COMPRESSION_VOCAL:
            octets, mime = await asyncio.to_thread(_compresser_vocal, octets, extension), "audio/mpeg"
        transcription = (await asyncio.to_thread(whatsapp_business.transcrire_audio, octets, mime)).strip()
    except Exception as erreur:
        return JSONResponse({"erreur": f"Transcription impossible : {erreur}"}, status_code=502)
    if not transcription:
        return JSONResponse({"erreur": "Aucune parole détectée dans cet enregistrement."}, status_code=422)
    choisi = db.get(models.Client, int(client_id)) if client_id.strip().isdigit() else None
    idee = models.IdeeVocale(texte=transcription, source="web", client_id=choisi.id if choisi else None)
    db.add(idee)
    db.commit()
    return JSONResponse({"id": idee.id, "texte": transcription})


@app.get("/transcription-vocale", response_class=HTMLResponse)
def page_transcription_vocale(request: Request):
    """Vocaux recus (WhatsApp...) : on les depose, la transcription s'affiche pour etre copiee. Rien n'est conserve."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    return templates.TemplateResponse(request, "transcription_vocale.html", {
        "transcription_configuree": bool(whatsapp_business.CLE_OPENAI), "taille_max_mo": TAILLE_MAX_VOCAL // (1024 * 1024),
        "taille_max_video_mo": TAILLE_MAX_VIDEO_VOCALE // (1024 * 1024), "extensions_video": sorted(EXTENSIONS_VIDEO_VOCALE),
    })


@app.post("/transcription-vocale/transcrire")
async def transcrire_vocal_depose(request: Request, fichier: UploadFile = File(...)):
    """Transcrit un audio (vocal WhatsApp .ogg/.opus, m4a, mp3...) ou le son d'une video et renvoie le texte. Le fichier et le texte ne sont pas enregistres."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, rechargez la page."}, status_code=401)
    extension = os.path.splitext(fichier.filename or "")[1].lstrip(".").lower()
    mime = (fichier.content_type or "").lower()
    video = _est_video_deposee(extension, mime)
    fichier.file.seek(0, os.SEEK_END)
    taille = fichier.file.tell()
    fichier.file.seek(0)
    maximum = TAILLE_MAX_VIDEO_VOCALE if video else TAILLE_MAX_VOCAL
    if not taille:
        return JSONResponse({"erreur": "Le fichier est vide."}, status_code=400)
    if taille > maximum:
        return JSONResponse({"erreur": f"Fichier trop volumineux ({taille // (1024 * 1024)} Mo, {maximum // (1024 * 1024)} Mo maximum)."}, status_code=400)
    if extension and not video and extension not in EXTENSIONS_VOCAL_IMPORT and not mime.startswith("audio/"):
        return JSONResponse({"erreur": "Format non pris en charge (audio : ogg, opus, m4a, mp3, wav, aac ; vidéo : mp4, mov, webm, mkv, avi)."}, status_code=400)
    octets = b"" if video else await fichier.read()
    mime_extension = {"m4a": "audio/m4a", "mp4": "audio/mp4", "wav": "audio/wav", "ogg": "audio/ogg", "oga": "audio/ogg", "opus": "audio/ogg", "webm": "audio/webm", "aac": "audio/aac", "caf": "audio/x-caf"}
    if extension in ("ogg", "oga", "opus") or not mime or mime == "application/octet-stream":     # un vocal WhatsApp .opus est un ogg : Whisper ne connait que « ogg »
        mime = mime_extension.get(extension, "audio/mpeg")
    try:
        if video:
            octets, mime = await asyncio.to_thread(_son_de_video, fichier.file, extension), "audio/mpeg"
        elif len(octets) > SEUIL_COMPRESSION_VOCAL:
            octets, mime = await asyncio.to_thread(_compresser_vocal, octets, extension), "audio/mpeg"
        texte = (await asyncio.to_thread(whatsapp_business.transcrire_audio, octets, mime)).strip()
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=422)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Transcription impossible : {erreur}"}, status_code=502)
    if not texte:
        return JSONResponse({"erreur": "Aucune parole détectée dans cet enregistrement."}, status_code=422)
    return JSONResponse({"texte": texte})


@app.post("/idees-vocales/{idee_id}/creer-post")
def creer_post_depuis_idee_vocale(
    idee_id: int, request: Request, client_id: int = Form(...), texte: str = Form(...), db: Session = Depends(obtenir_session),
):
    """Transforme l'idee en post (voix de l'auteur, rien d'invente) puis ouvre le composeur multi-reseaux de la fiche."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, rechargez la page."}, status_code=401)
    idee = db.get(models.IdeeVocale, idee_id)
    client = db.get(models.Client, client_id)
    texte = texte.strip()
    if not idee or not client or not texte:
        return JSONResponse({"erreur": "Idée, fiche ou texte manquant."}, status_code=400)
    try:
        post = claude_generation.generer_post_depuis_reponse(claude_generation.QUESTION_SUJET_LIBRE, texte, _contexte_ia_client(client))
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec de la génération : {erreur}"}, status_code=500)
    idee.texte, idee.client_id, idee.statut = texte, client.id, "UTILISEE"
    db.commit()
    request.session["brouillon_vocal"] = {"client_id": client.id, "texte": post["texte"], "prompt_image": post.get("prompt_image", "")}
    return JSONResponse({"url": f"/publication-multi?client_id={client.id}"})


@app.post("/idees-vocales/{idee_id}/supprimer")
def supprimer_idee_vocale(idee_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection
    idee = db.get(models.IdeeVocale, idee_id)
    if idee:
        db.delete(idee)
        db.commit()
    return RedirectResponse("/idees-vocales", status_code=303)


@app.post("/publication-multi/{client_id}/questions_interview")
def publication_multi_questions_interview(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Propose 5 questions pensees pour etre repondues a l'oral (voir claude_generation.generer_questions_interview)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    try:
        sujets_deja_traites = _sujets_deja_traites_client(db, client.id, limite=15)
        questions = claude_generation.generer_questions_interview(
            _contexte_ia_client(client), sujets_deja_traites, nombre=5, nom_client=client.nom, avec_sujet_libre=True,
        )
    except Exception as e:
        return JSONResponse({"erreur": f"Echec de la generation : {e}"}, status_code=500)

    return JSONResponse({"questions": questions})


@app.post("/publication-multi/{client_id}/generer_depuis_reponse")
async def publication_multi_generer_depuis_reponse(
    client_id: int, request: Request, question: str = Form(...), reponse: str = Form(...),
    db: Session = Depends(obtenir_session),
):
    """
    Transforme la reponse dictee (voir claude_generation.
    generer_post_depuis_reponse) en post, puis redirige vers le composeur
    complet avec le texte deja pret (voir le brouillon_vocal en session,
    consomme par publication_multi_choix_client) - reutilise tout le
    parcours existant (reseaux, image, programmation) plutot que de
    dupliquer cette logique ici.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return RedirectResponse("/publication-multi", status_code=303)

    try:
        post = claude_generation.generer_post_depuis_reponse(question, reponse, _contexte_ia_client(client))
    except Exception as e:
        return templates.TemplateResponse(
            request, "capture_vocale.html",
            {"client": client, "erreur": f"Echec de la generation : {e}", "question": question, "reponse": reponse},
            status_code=500,
        )

    request.session["brouillon_vocal"] = {
        "client_id": client.id, "texte": post["texte"], "prompt_image": post.get("prompt_image", ""),
    }
    return RedirectResponse(f"/publication-multi?client_id={client.id}", status_code=303)


# --- Mode rapide vocal par WhatsApp -----------------------------------------


@app.get("/whatsapp/webhook")
def whatsapp_webhook_verification(request: Request):
    """Poignee de main exigee par Meta au moment de configurer le webhook (voir Business Settings)."""
    mode = request.query_params.get("hub.mode")
    token = request.query_params.get("hub.verify_token")
    challenge = request.query_params.get("hub.challenge", "")
    if mode == "subscribe" and whatsapp_business.VERIFY_TOKEN and token == whatsapp_business.VERIFY_TOKEN:
        return PlainTextResponse(challenge)
    return PlainTextResponse("Verification token invalide.", status_code=403)


def _traiter_message_whatsapp(db: Session, message: dict) -> None:
    """
    Machine a etats minimale (voir models.EtatConversationWhatsApp) pour une
    conversation WhatsApp : texte "1" a "5" -> choisit la question, photo ->
    memorisee, vocal -> transcrit et poste genere (voir
    claude_generation.generer_post_depuis_reponse). Chaque erreur est
    avalee : un webhook qui repond une erreur HTTP a Meta declenche des
    reessais automatiques repetes, pire que de simplement ignorer un
    message qu'on n'a pas su traiter.

    Deduplication (voir models.MessageWhatsAppTraite) : Meta relivre le meme webhook si notre traitement prend du
    temps (transcription + generation IA d'un vocal), et sans elle, le second passage tombe sur un etat de
    conversation deja consomme par le premier (question_choisie remis a zero) et redemande la question a l'infini.
    """
    numero = message.get("from", "")
    type_message = message.get("type")
    id_message = message.get("id", "")
    if not numero or not type_message:
        return

    if id_message:
        if db.get(models.MessageWhatsAppTraite, id_message):
            return  # deja traite (webhook relivre par Meta) : on ignore, la reponse est deja partie
        db.add(models.MessageWhatsAppTraite(id=id_message))
        try:
            db.commit()
        except Exception:
            # Deux passages concurrents sur le meme message (rare) : l'autre l'a pris en charge en premier.
            db.rollback()
            return

    client = db.query(models.Client).filter(models.Client.numero_whatsapp == numero).first()
    if not client:
        return

    etat = db.query(models.EtatConversationWhatsApp).filter_by(numero=numero).first()
    if not etat:
        etat = models.EtatConversationWhatsApp(client_id=client.id, numero=numero)
        db.add(etat)
        db.commit()
        db.refresh(etat)

    if type_message in ("button", "interactive"):
        # Clic sur un bouton de reponse rapide du modele (type "button") ou d'un message interactif : le chiffre de la
        # question (1 a 5) vaut une reponse tapee. Un bouton sans chiffre est ignore.
        if type_message == "button":
            reponse_bouton = message.get("button", {})
        else:
            interactif = message.get("interactive", {})
            reponse_bouton = interactif.get("button_reply") or interactif.get("list_reply") or {}
        chiffre = None
        for champ in ("payload", "id", "text", "title"):
            chiffre = re.search(r"(?<!\d)[1-5](?!\d)", str(reponse_bouton.get(champ) or ""))
            if chiffre:
                break
        if not chiffre:
            return
        type_message, message = "text", {"text": {"body": chiffre.group(0)}}

    if type_message == "text":
        texte = (message.get("text", {}).get("body") or "").strip()
        numero_choisi = whatsapp_business.numero_question_depuis_texte(texte)
        if numero_choisi:
            questions = json.loads(etat.questions_json or "[]")
            index = numero_choisi - 1
            if 0 <= index < len(questions):
                etat.question_choisie = questions[index]
                etat.maj_le = datetime.utcnow()
                db.commit()
                try:
                    whatsapp_business.envoyer_message_texte(
                        numero,
                        f"Parfait, tu as choisi la question {index + 1} 👇\n\n« {questions[index]} »\n\n"
                        "Envoie-moi maintenant ton message vocal 🎙️ (1 à 2 minutes), et une photo pour illustrer la publication si tu veux 📸",
                    )
                except Exception:
                    pass
        return

    if type_message == "image":
        try:
            media_id = message["image"]["id"]
            octets, mime = whatsapp_business.telecharger_media(media_id)
            extension = ".png" if "png" in mime else ".jpg"
            nom_fichier = f"whatsapp_{client.id}_{uuid.uuid4().hex[:10]}{extension}"
            url_image = ovh_upload.envoyer_octets(octets, nom_fichier)
            # Conservee independamment de l'etat de conversation (voir models.PhotoWhatsAppRecue) : plusieurs
            # photos envoyees a la suite (chantier, avant/apres...) restent toutes disponibles dans le composeur,
            # meme si une seule sert au post genere automatiquement ci-dessous.
            db.add(models.PhotoWhatsAppRecue(client_id=client.id, image_url=url_image))
            etat.image_url = url_image
            etat.maj_le = datetime.utcnow()
            # Photo envoyee APRES le vocal (l'etat a deja ete supprime puis
            # recree vide par le vocal) : on la rattache au dernier brouillon
            # WhatsApp de ce client pas encore charge dans le composeur,
            # sinon elle serait perdue (stockee sur un etat orphelin que plus
            # rien ne relit).
            if not etat.question_choisie:
                dernier_brouillon = (
                    db.query(models.BrouillonWhatsApp)
                    .filter(models.BrouillonWhatsApp.client_id == client.id, models.BrouillonWhatsApp.image_url.is_(None))
                    .order_by(models.BrouillonWhatsApp.cree_le.desc())
                    .first()
                )
                if dernier_brouillon:
                    dernier_brouillon.image_url = url_image
            db.commit()
            try:
                whatsapp_business.envoyer_message_texte(
                    numero,
                    "Photo bien reçue 📸 (utilisée pour le prochain post ; les précédentes restent disponibles "
                    "dans le composeur pour vos carrousels).",
                )
            except Exception:
                pass
        except Exception as erreur:
            notifications.notifier("Echec photo WhatsApp", f"Photo de {numero} non enregistree : {erreur}")
        return

    if type_message == "audio":
        if not etat.question_choisie and _est_marque_personnelle(client.nom):
            # Idee libre de Jonathan lui-meme (aucune question en cours) : transcrite et gardee dans « Idees vocales ».
            try:
                octets, mime = whatsapp_business.telecharger_media(message["audio"]["id"])
                transcription = whatsapp_business.transcrire_audio(octets, mime).strip()
                if not transcription:
                    raise RuntimeError("Transcription vide.")
                db.add(models.IdeeVocale(texte=transcription, source="whatsapp"))
                db.commit()
                whatsapp_business.envoyer_message_texte(numero, "Idée enregistrée ✅ Retrouvez-la dans « Idées vocales » pour en faire un post.")
                notifications.notifier(
                    "Nouvelle idée vocale", transcription[:120], url="https://web-production-bf59a.up.railway.app/idees-vocales",
                )
            except Exception:
                try:
                    whatsapp_business.envoyer_message_texte(numero, "Je n'ai pas pu enregistrer ce vocal, réessayez dans un instant.")
                except Exception:
                    pass
            return
        if not etat.question_choisie:
            try:
                whatsapp_business.envoyer_message_texte(
                    numero, "Répondez d'abord avec le numéro (1 à 5) de la question choisie, puis renvoyez votre vocal.",
                )
            except Exception:
                pass
            return
        try:
            media_id = message["audio"]["id"]
            octets, mime = whatsapp_business.telecharger_media(media_id)
            transcription = whatsapp_business.transcrire_audio(octets, mime)
            post = claude_generation.generer_post_depuis_reponse(
                etat.question_choisie, transcription, _contexte_ia_client(client),
            )
            db.add(models.BrouillonWhatsApp(
                client_id=client.id, texte=post["texte"], prompt_image=post.get("prompt_image", ""),
                image_url=etat.image_url, transcription=transcription, question=etat.question_choisie,
            ))
            db.add(models.ReponseInterviewClient(
                client_id=client.id, question=etat.question_choisie, reponse_transcrite=transcription,
            ))
            db.delete(etat)
            db.commit()
            # Le lien vers le composeur (acces reserve a la plateforme) part
            # uniquement via la notification push, jamais par WhatsApp : le
            # numero qui repond ici peut etre celui d'un client, qui ne doit
            # pas recevoir de lien d'administration.
            whatsapp_business.envoyer_message_texte(numero, "Merci, c'est bien reçu ! Votre contenu est en cours de préparation.")
            lien_composeur = f"https://web-production-bf59a.up.railway.app/publication-multi/{client.id}"
            notifications.notifier(
                "Post pret a valider",
                f"{client.nom} : un post genere depuis WhatsApp attend votre relecture.",
                url=lien_composeur,
            )
            # Apres avoir repondu au client : l'analyse de sa voix prend quelques secondes.
            try:
                _mettre_a_jour_profil_voix(db, client)
            except Exception:
                pass
        except Exception:
            try:
                whatsapp_business.envoyer_message_texte(numero, "Un souci est survenu pendant la génération, réessayez dans un instant.")
            except Exception:
                pass
        return


RANG_STATUT_WHATSAPP = {"failed": 0, "sent": 1, "delivered": 2, "read": 3}


def _traiter_statut_whatsapp(statut: dict, db: Session = None) -> None:
    """
    Suit l'evolution d'un message business-initie (envoye, distribue, lu, echec) : Meta renvoie ces mises a jour sur le
    meme webhook que les messages recus. Le statut du tuto est memorise sur la fiche du client (visible sans notification),
    et seul un ECHEC declenche une notification : un envoi qui se passe bien n'a pas a deranger.
    """
    etat = statut.get("status")
    destinataire = statut.get("recipient_id", "")
    if db is not None and statut.get("id") and etat in RANG_STATUT_WHATSAPP:
        client = db.query(models.Client).filter(models.Client.whatsapp_tuto_message_id == statut["id"]).first()
        if client:
            actuel = RANG_STATUT_WHATSAPP.get(client.whatsapp_tuto_statut or "", 0)
            if etat == "failed" or RANG_STATUT_WHATSAPP[etat] > actuel:
                client.whatsapp_tuto_statut = etat
                db.commit()
    if etat == "failed":
        erreurs = statut.get("errors", [])
        detail = "; ".join(e.get("title", "erreur inconnue") for e in erreurs) or "erreur inconnue"
        notifications.notifier("Echec envoi WhatsApp", f"Message vers {destinataire} : {detail}")


def _traiter_donnees_whatsapp(donnees: dict) -> None:
    """
    Contenu d'un webhook WhatsApp, traite en tache de fond (voir whatsapp_webhook_reception) : la transcription et
    la generation IA d'un vocal peuvent prendre plusieurs secondes, largement plus que le delai que Meta accorde
    avant de relivrer le meme webhook - on accuse reception tout de suite et on traite ensuite, avec sa propre
    session DB (celle de la requete est deja fermee une fois la reponse envoyee).
    """
    db = SessionLocal()
    try:
        for entree in donnees.get("entry", []):
            for changement in entree.get("changes", []):
                valeur = changement.get("value", {})
                for message in valeur.get("messages", []):
                    _traiter_message_whatsapp(db, message)
                for statut in valeur.get("statuses", []):
                    _traiter_statut_whatsapp(statut, db)
    except Exception:
        pass
    finally:
        db.close()


@app.post("/whatsapp/webhook")
async def whatsapp_webhook_reception(request: Request, taches_fond: BackgroundTasks):
    donnees = await request.json()
    taches_fond.add_task(_traiter_donnees_whatsapp, donnees)
    return JSONResponse({"status": "ok"})


@app.post("/publication-multi/{client_id}/charger_brouillon_whatsapp/{brouillon_id}")
def publication_multi_charger_brouillon_whatsapp(
    client_id: int, brouillon_id: int, request: Request, db: Session = Depends(obtenir_session),
):
    """Charge un brouillon genere depuis une reponse WhatsApp (voir models.BrouillonWhatsApp) dans le composeur, puis le supprime (usage unique)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    brouillon = db.get(models.BrouillonWhatsApp, brouillon_id)
    if brouillon and brouillon.client_id == client_id:
        request.session["brouillon_vocal"] = {
            "client_id": client_id, "texte": brouillon.texte, "prompt_image": brouillon.prompt_image,
            "image_url": brouillon.image_url, "transcription": brouillon.transcription or "", "question": brouillon.question or "",
        }
        db.delete(brouillon)
        db.commit()

    return RedirectResponse(f"/publication-multi?client_id={client_id}", status_code=303)


def _logo_charte_octets(client):
    """Logo de la charte graphique du client (celui enregistre dans l'identite visuelle, sinon celui de la fiche Google) en JPEG sur fond blanc, ou None.
    Sert de seul logo que l'IA a le droit de montrer dans une image : sans lui, elle ne dessine aucun logo."""
    for url in (getattr(client, "logo_url", ""), getattr(client, "logo_google_url", "")):
        if not url or not str(url).startswith("http"):
            continue
        try:
            reponse = requests.get(url, timeout=15)
            if getattr(reponse, "status_code", 200) >= 400:
                continue
            return _jpeg_normalise(reponse.content, 800)
        except Exception:
            continue
    return None


async def _generer_image_ia_pour_client(db: Session, client, donnees: dict, format_image: str, prefixe_fichier: str, references: list = None, agences: bool = False,
                                        securite: str = "defaut"):
    """
    Image IA avec les options du visuel (type, cadrage, decor, lumiere, personnes, texte en francais, varier, couleurs de marque), partagee par le
    composeur multi-reseaux (carre 1:1), les posts de la fiche client (4:3, le format d'un post Google) et les posts en masse. donnees : prompt_image,
    texte_post, inclure_reference, options. Renvoie (charge utile, code HTTP) ; rien n'est enregistre sur un post : c'est a l'appelant de le faire.
    references : photos de reference deja pretes (JPEG), a la place de celles du client. agences : elles montrent plusieurs agences d'une meme marque.
    securite : « defaut » (composeur : comportement d'origine, aucun controle), « libre » (texte, logos et enseignes permis, l'IA ne cherche pas a les eviter,
    aucun controle : c'est a vous de verifier) ou « prudent » (aucun texte ni logo : la scene est composee pour n'en montrer aucun, chaque image est controlee
    par l'IA et refaite 2 fois au plus). Dans tous les cas, les vraies personnes des photos de reference d'agences ne sont jamais reproduites.
    """
    libre, prudent = securite == "libre", securite == "prudent"
    logo_charte = _logo_charte_octets(client) if libre else None          # mode libre : logos permis seulement s'ils sont celui de la charte du client ; sans logo enregistre, aucun logo n'est dessine
    prompt_image = (donnees.get("prompt_image") or "").strip()
    a_references = bool(references) if references is not None else bool(client.photos_reference)
    inclure_reference = bool(donnees.get("inclure_reference")) or bool(agences and references)
    texte_post = (donnees.get("texte_post") or "").strip()
    options_recues = donnees.get("options") if isinstance(donnees.get("options"), dict) else {}
    varier = bool(options_recues.get("varier"))
    texte_fr = bool(options_recues.get("texte_fr")) and not agences           # images d'agences : pas de « mots voulus » ; le texte est soit permis (libre), soit interdit (prudent)
    couleur_marque = bool(options_recues.get("couleur_marque")) and bool(couleur_marque_client(client)) and not agences
    choix = claude_generation.choisir_options_visuel(options_recues, varier=varier)
    avec_options = claude_generation.options_visuel_actives(choix, couleur_marque, varier) or texte_fr
    avertissement = ""
    if avec_options:
        if choix["personnes"] in claude_generation.REFERENCE_LIEU:
            # Photos de reference d'un lieu/batiment (pas un visage) : jamais soumises aux limites ci-dessous,
            # qui n'existent que pour eviter de gaspiller une photo de visage sur un cadrage qui ne le montrerait pas.
            inclure_reference = a_references
        else:
            # Un type sans visage (detail, lieu, schema dessine) ou "qui apparait" sans moi : pas de photos de reference.
            # Les autres styles d'illustration (BD, humour...) peuvent tres bien mettre en scene la personne.
            type_sans_visage = (
                choix["type"] in claude_generation.TYPES_SANS_VISAGE
                or (choix["type"] == "illustration" and choix.get("illustration") in claude_generation.ILLUSTRATIONS_SANS_VISAGE)
            )
            if type_sans_visage or choix["personnes"] in claude_generation.PERSONNES_SANS_REFERENCE:
                if inclure_reference:
                    avertissement = "Ce choix de visuel n'affiche pas de visage : vos photos de reference n'ont pas ete utilisees."
                inclure_reference = False
            elif choix["personnes"] in claude_generation.PERSONNES_AVEC_REFERENCE:
                inclure_reference = a_references

    # Texte saisi a la main : pas de prompt d'image fourni par un generateur,
    # on le deduit du texte (et le navigateur l'affiche pour qu'on puisse l'ajuster).
    prompt_genere = ""
    options_appliquees = False
    if avec_options:
        # Options cochees : l'IA ecrit le prompt en appliquant ces consignes (a partir de l'idee saisie,
        # sinon du texte du post). Sans aucune option, on garde le chemin d'origine ci-dessous.
        if not prompt_image and not texte_post:
            return {"erreur": "Ecrivez le texte de base ou decrivez l'image souhaitee."}, 400
        recents = []
        if varier:
            recents = [
                r.prompt for r in db.query(models.PromptImageGenere)
                .filter(models.PromptImageGenere.client_id == client.id)
                .order_by(models.PromptImageGenere.id.desc()).limit(6).all()
            ]
        try:
            prompt_image = prompt_genere = claude_generation.prompt_image_avec_options(
                prompt_image, texte_post, choix, bool(inclure_reference and a_references), recents,
                couleur_marque_client(client) if couleur_marque else "", couleurs_secondaires_client(client) if couleur_marque else [],
                texte_fr, agences=agences, marques_libres=bool(libre and logo_charte),
            )
            options_appliquees = True
        except Exception as e:
            return {"erreur": f"Impossible de preparer la description de l'image : {e}"}, 500
    elif not prompt_image:
        if not texte_post:
            return {"erreur": "Ecrivez le texte de base ou decrivez l'image souhaitee."}, 400
        try:
            prompt_image = prompt_genere = claude_generation.prompt_image_depuis_texte(texte_post)
        except Exception as e:
            return {"erreur": f"Impossible de deduire la description de l'image du texte : {e}"}, 500

    images_reference = None
    if inclure_reference and references:
        images_reference = list(references)
    elif inclure_reference and client.photos_reference and references is None:
        images_reference = []
        for photo in client.photos_reference:
            try:
                # JPEG reduit : alleger l'envoi a Gemini et garantir un format lisible
                # (les photos de reference sont stockees telles que televersees).
                images_reference.append(_jpeg_normalise(requests.get(photo.image_url, timeout=20).content, 1536))
            except Exception:
                continue
        if not images_reference:
            return {"erreur": "Impossible de recuperer les photos de reference."}, 500

        # Les prompts de post decrivent des scenes sans personne : on les reecrit
        # pour que l'auteur soit le sujet (sinon Gemini ignore les photos).
        if not options_appliquees and not agences:  # avec options, le prompt met deja l'auteur en scene ; pour des agences, personne n'est l'auteur
            try:
                prompt_image = claude_generation.prompt_image_avec_auteur(prompt_image, texte_post)
            except Exception:
                pass  # repli : prompt d'origine, complete par la consigne de gemini_images

    def produire():
        """Generation puis controle automatique : tant que l'image montre un texte, un logo ou un rectangle vide, on la refait (2 fois au plus)."""
        controle_actif = prudent and not texte_fr             # mode prudent : l'image est controlee ; sinon (libre, composeur, mots voulus) elle est livree telle quelle
        consigne_en_plus, controle, problemes = "", "non_verifie" if controle_actif else "non_applicable", []
        instruction = gemini_images.INSTRUCTION_AGENCES_LIBRE if libre else gemini_images.INSTRUCTION_AGENCES
        for tentative in range(1 + NB_RETENTATIVES_CONTROLE_IMAGE if controle_actif else 1):
            octets = gemini_images.generer_image(
                prompt_image + consigne_en_plus, aspect_ratio=format_image, images_reference=images_reference, texte_autorise=texte_fr or libre, sans_logo=prudent or (libre and not logo_charte), logo=logo_charte,
                **({"instruction_personne": instruction, "nettoyer_interdictions_visage": False} if agences else {}),
            )
            if not controle_actif:
                break
            try:
                resultat = claude_generation.controler_image(octets)
            except Exception:
                controle, problemes = "non_verifie", []     # controle indisponible : l'image est montee telle quelle, a verifier a l'oeil
                break
            if not resultat["probleme"]:
                controle, problemes = "ok", []
                break
            controle, problemes = "attention", resultat["elements"]
            consigne_en_plus = (
                "\n\nIMPORTANT: the previous attempt was rejected because it showed: " + "; ".join(problemes[:4]) + ". Compose the shot differently "
                "so that none of this is visible (another angle, a tighter crop, screens off, no vehicle front or rear in view)."
            )
        nom_fichier = f"{prefixe_fichier}-{uuid.uuid4().hex[:10]}.png"
        return ovh_upload.envoyer_octets(octets, nom_fichier), controle, problemes

    try:
        url_image, controle, problemes_controle = await run_in_threadpool(produire)
    except Exception as e:
        return {"erreur": f"Echec de la generation de l'image : {e}"}, 500
    if controle == "attention":
        avertissement = (avertissement + " " if avertissement else "") + "Contrôle automatique : " + ", ".join(problemes_controle) + " : vérifiez cette image avant de l'utiliser, ou régénérez-la."

    _archiver_creation(db, client.id, "visuel", "Image IA", [url_image], format_video=format_image, meta={"prompt": prompt_image[:1500], "source": "image_ia"})
    if varier:
        try:
            db.add(models.PromptImageGenere(client_id=client.id, prompt=prompt_image[:1500]))
            db.commit()
        except Exception:
            db.rollback()

    return {
        "url": url_image, "prompt_utilise": prompt_image if (images_reference or options_appliquees) else "",
        "prompt_genere": prompt_genere, "avertissement": avertissement, "controle": controle, "problemes": problemes_controle,
        "choix_aleatoires": claude_generation.libelles_choix_aleatoires(choix) if varier else [],
    }, 200


@app.post("/publication-multi/{client_id}/generer_image")
async def publication_multi_generer_image(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Genere une image via Gemini a partir d'un prompt (voir gemini_images.py -
    meme mecanisme que la generation d'image sur un post deja cree, mais ici
    rien n'est encore enregistre en base : la composition multi-reseaux n'est
    qu'un formulaire tant qu'elle n'est pas publiee/programmee). Renvoie
    l'URL hebergee sur OVH, prete a servir d'image partagee du formulaire.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    donnees = await request.json()
    # Carre plutot que paysage : reste correct sur Google/Facebook/LinkedIn et evite le format mal adapte a Instagram
    # (bandes noires) qui resulterait du format paysage par defaut.
    charge, code = await _generer_image_ia_pour_client(db, client, donnees, "1:1", "multi-ia")
    return JSONResponse(charge, status_code=code)


async def _image_ia_selon_choix(db: Session, client, recu: dict, texte_post: str, format_image: str, prefixe: str, securite_sans_bibliotheque: str = None):
    """
    Image IA d'apres le panneau « Options de l'image IA » (recu : options, inclure_reference, utiliser_bibliotheque, prompt_image).
    Renvoie (charge utile, code HTTP). securite_sans_bibliotheque : reglage hors photos de la fiche (par defaut celui des posts Google).
    """
    options = recu.get("options") if isinstance(recu.get("options"), dict) else {}
    donnees = {"prompt_image": str(recu.get("prompt_image") or "")[:800], "texte_post": texte_post,
               "inclure_reference": bool(recu.get("inclure_reference")), "options": options}
    references, agences = None, False
    if recu.get("utiliser_bibliotheque") is True:      # s'inspirer des photos de la fiche : memes garde-fous que les posts en masse (ambiance seulement, rien d'ecrit)
        references = await run_in_threadpool(_references_ambiance, client)
        if not references:
            return {"erreur": "Cette fiche n'a pas de photos d'ambiance ni de photos de reference : chargez-les dans sa page."}, 400
        agences = True
        donnees["inclure_reference"] = True
        donnees["options"] = {**{cle: valeur for cle, valeur in options.items() if cle in CLES_OPTIONS_AMBIANCE}, "personnes": "lieu_reference"}
    securite = _securite_image(donnees["options"])
    if securite == "libre" and not agences and securite_sans_bibliotheque:
        securite = securite_sans_bibliotheque
    return await _generer_image_ia_pour_client(db, client, donnees, format_image, prefixe, references=references, agences=agences, securite=securite)


@app.post("/posts/{post_id}/generer_image_ia")
async def generer_image_post_ia(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Image IA d'un post de la fiche client, avec les memes options que le composeur multi-reseaux. Corps : options, inclure_reference, et
    facultativement prompt_image (sinon celui du post). Le texte du post sert de base si aucune description n'existe. Format 4:3 (celui d'un
    post Google). En cas de succes, l'image devient celle du post.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)
    post = db.get(models.Post, post_id)
    if not post:
        return JSONResponse({"erreur": "Post introuvable."}, status_code=404)
    try:
        recu = await request.json()
    except Exception:
        recu = None
    if not isinstance(recu, dict):
        return JSONResponse({"erreur": "Requete invalide."}, status_code=400)
    charge, code = await _image_ia_selon_choix(
        db, post.client, {**recu, "prompt_image": recu.get("prompt_image") or post.prompt_image}, post.texte or "", "4:3", f"post-{post.id}-ia")
    if code == 200:
        post.image_url = charge["url"]
        db.commit()
    return JSONResponse(charge, status_code=code)


# ---------------------------------------------------------------------------- banniere Google (voir banniere_visuel.py, demande du 16/12/2026)

def _recette_banniere(db: Session, client_id: int, url: str) -> dict:
    """Reglages d'une banniere deja creee (contenu, photo d'origine, options), gardes dans l'archive des creations ; {} si l'image n'en est pas une."""
    if not url:
        return {}
    for ligne in (db.query(models.Creation).filter(models.Creation.client_id == client_id, models.Creation.urls_json.contains(url))
                  .order_by(models.Creation.id.desc()).limit(5).all()):
        try:
            meta = json.loads(ligne.meta_json or "{}")
        except ValueError:
            continue
        if meta.get("source") == "banniere":
            return meta
    return {}


def _photo_banniere(url: str, autorisees: set) -> "Image.Image":
    """
    Photo de la banniere : une image hebergee chez nous, ou une adresse lue en base (l'image actuelle du post, ou la photo d'origine de la banniere
    qu'il porte deja), jamais une adresse arbitraire.
    """
    if not url:
        return None
    image = _image_depuis_url_publique(url)
    if image is None and url in autorisees:
        try:
            reponse = requests.get(url, timeout=20)
            image = Image.open(io.BytesIO(reponse.content)) if reponse.status_code < 400 else None
        except Exception:
            image = None
    return ImageOps.exif_transpose(image) if image is not None else None


def _options_banniere(recu: dict) -> dict:
    return {"pictos_barres": bool(recu.get("pictos_barres")), "drapeau": bool(recu.get("drapeau")),
            "cadrage": recu.get("cadrage") if recu.get("cadrage") in banniere_visuel.CADRAGES else "centre"}


@app.post("/posts/{post_id}/banniere/textes")
async def banniere_post_textes(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Ouvre la fenetre « Visuel bannière » d'un post : si l'image actuelle est deja une banniere, ses reglages ; sinon les textes rediges par l'IA
    (sauf corps {"rediger": false}) et l'image actuelle comme photo. Renvoie aussi le catalogue des pictos et les mots a risque trouves.
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    post = db.get(models.Post, post_id)
    if not post:
        return JSONResponse({"erreur": "Post introuvable."}, status_code=404)
    try:
        recu = await request.json()
    except Exception:
        recu = {}
    recu = recu if isinstance(recu, dict) else {}
    recette = {} if recu.get("rediger") else _recette_banniere(db, post.client_id, post.image_url)
    if recette:
        contenu, options, photo_url = banniere_visuel.valider_contenu(recette.get("contenu")), _options_banniere(recette), recette.get("photo") or ""
    else:
        try:
            brut = await run_in_threadpool(claude_generation.contenu_banniere, post.texte or "", _contexte_ia_client(post.client), banniere_visuel.ICONES)
        except Exception as erreur:
            return JSONResponse({"erreur": f"Échec de la rédaction des textes : {erreur}"}, status_code=500)
        contenu, options, photo_url = banniere_visuel.valider_contenu(brut), _options_banniere(brut), post.image_url or ""
    return JSONResponse({
        "contenu": contenu, **options, "photo_url": photo_url, "reprise": bool(recette),
        "icones": banniere_visuel.ICONES, "mots_a_risque": mois_google.mots_a_risque(banniere_visuel.textes(contenu)),
        "a_logo": bool(post.client.logo_url or getattr(post.client, "logo_google_url", "")),
    })


@app.post("/posts/{post_id}/banniere/photo-ia")
async def banniere_post_photo_ia(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Photo IA pour la banniere (portrait 4:5, mode prudent : ni texte ni logo, controlee et refaite si besoin). L'image du post ne change pas."""
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    post = db.get(models.Post, post_id)
    if not post:
        return JSONResponse({"erreur": "Post introuvable."}, status_code=404)
    sujet = (post.prompt_image or "").strip() or f"A realistic photo illustrating this business post: {' '.join((post.texte or '').split())[:500]}"
    donnees = {"prompt_image": sujet + ". Vertical shot, the main subject well framed in the center, natural light, realistic and candid.",
               "texte_post": post.texte or "", "inclure_reference": False, "options": {}}
    charge, code = await _generer_image_ia_pour_client(db, post.client, donnees, "4:5", f"banniere-photo-{post.id}", securite="prudent")
    return JSONResponse(charge, status_code=code)


@app.post("/posts/{post_id}/banniere/rendu")
async def banniere_post_rendu(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Dessine la banniere d'un post. Corps : contenu, photo_url (vide = sans photo), pictos_barres, drapeau, cadrage, final.
    final faux : apercu en base64. final vrai : JPEG heberge, qui devient l'image du post, et reglages gardes dans l'archive (pour la modifier ensuite).
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Session expirée, merci de recharger la page."}, status_code=401)
    post = db.get(models.Post, post_id)
    if not post:
        return JSONResponse({"erreur": "Post introuvable."}, status_code=404)
    try:
        recu = await request.json()
    except Exception:
        recu = None
    if not isinstance(recu, dict):
        return JSONResponse({"erreur": "Requête invalide."}, status_code=400)
    client = post.client
    contenu = banniere_visuel.valider_contenu(recu.get("contenu"))
    if not contenu["accroche"] and not contenu["prestations"]:
        return JSONResponse({"erreur": "Écrivez au moins une accroche ou une prestation."}, status_code=400)
    options = _options_banniere(recu)
    photo_url = str(recu.get("photo_url") or "").strip()
    couleur, _secondaires = _couleurs_demandees({}, client)

    autorisees = {u for u in (post.image_url, _recette_banniere(db, client.id, post.image_url).get("photo")) if u}

    def fabriquer():
        photo = _photo_banniere(photo_url, autorisees)
        if photo_url and photo is None:
            raise ValueError("La photo n'a pas pu être lue : choisissez-en une autre.")
        logo_octets = _logo_charte_octets(client)
        logo = Image.open(io.BytesIO(logo_octets)) if logo_octets else None
        image = banniere_visuel.dessiner(contenu, couleur, logo, photo, nom_affiche_carrousel(client), options["pictos_barres"], options["drapeau"], options["cadrage"])
        tampon = io.BytesIO()
        image.save(tampon, "JPEG", quality=92, subsampling=0)
        return tampon.getvalue()

    try:
        octets = await run_in_threadpool(_avec_polices_client(client, fabriquer))
    except ValueError as erreur:
        return JSONResponse({"erreur": str(erreur)}, status_code=400)
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec du dessin de la bannière : {erreur}"}, status_code=500)
    risques = mois_google.mots_a_risque(banniere_visuel.textes(contenu))
    if not recu.get("final"):
        return JSONResponse({"apercu": "data:image/jpeg;base64," + base64.b64encode(octets).decode("ascii"), "mots_a_risque": risques})
    try:
        url = await run_in_threadpool(ovh_upload.envoyer_octets, octets, f"banniere-{post.id}-{uuid.uuid4().hex[:10]}.jpg")
    except Exception as erreur:
        return JSONResponse({"erreur": f"Échec de l'envoi de l'image : {erreur}"}, status_code=500)
    precedente = post.image_url or ""
    post.image_url = url
    db.commit()
    _archiver_creation(db, client.id, "visuel", "Bannière Google", [url], format_video="4:3",
                       meta={"source": "banniere", "contenu": contenu, "photo": photo_url, **options, "post_id": post.id, "image_precedente": precedente})
    return JSONResponse({"url": url, "mots_a_risque": risques})


@app.post("/publication-multi/{client_id}/generer_carrousel_images_ia")
async def publication_multi_generer_carrousel_images_ia(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Carrousel d'images generees par IA (plusieurs styles possibles, voir claude_generation.STYLES_CARROUSEL_IA et
    storyboard_images_depuis_texte) a partir du texte du post - plusieurs scenes qui racontent une seule histoire,
    au lieu d'une image isolee. Avec reaction : chaque scene inclut en coin un petit cameo de la personne des
    photos de reference, quel que soit le style choisi. Peut prendre une a plusieurs minutes (un appel IA par
    plan) : execute hors du thread principal.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    donnees = await request.json()
    texte_post = (donnees.get("texte_post") or "").strip()
    avec_reaction = bool(donnees.get("avec_reaction")) and bool(client.photos_reference)
    style_consigne = claude_generation.STYLES_CARROUSEL_IA_PAR_ID.get(donnees.get("style") or "", "")
    try:
        nb_slides = max(3, min(int(donnees.get("nb_slides") or 4), 5))
    except (TypeError, ValueError):
        nb_slides = 4

    if not texte_post:
        return JSONResponse({"erreur": "Ecrivez d'abord le texte de base."}, status_code=400)

    try:
        prompts = await run_in_threadpool(
            claude_generation.storyboard_images_depuis_texte, texte_post, nb_slides, avec_reaction, style_consigne,
        )
    except Exception as e:
        return JSONResponse({"erreur": f"Impossible de preparer les plans : {e}"}, status_code=500)

    images_reference = None
    if avec_reaction:
        images_reference = []
        for photo in client.photos_reference:
            try:
                images_reference.append(_jpeg_normalise(requests.get(photo.image_url, timeout=20).content, 1536))
            except Exception:
                continue
        if not images_reference:
            images_reference = None

    try:
        urls = []
        for prompt in prompts:
            octets = await run_in_threadpool(gemini_images.generer_image, prompt, "1:1", images_reference, False)
            urls.append(ovh_upload.envoyer_octets(octets, f"carrousel-ia-{uuid.uuid4().hex[:10]}.png"))
    except Exception as e:
        return JSONResponse({"erreur": f"Echec de la generation : {e}"}, status_code=500)

    _archiver_creation(db, client_id, "carrousel", "Carrousel d'images IA", list(urls), format_video="1:1", meta={"prompts": prompts[:12], "source": "carrousel_ia"})
    return JSONResponse({"urls": urls, "prompts": prompts})


@app.post("/publication-multi/{client_id}/generer_video")
async def publication_multi_generer_video(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Genere une courte video via Veo (voir veo_video.py) a partir d'un prompt (ou du texte de base si le prompt
    est vide, voir claude_generation.prompt_video_depuis_texte), avec en option la premiere photo de reference
    du client comme image de depart. Meme principe que /generer_image : rien n'est encore enregistre en base,
    on renvoie juste l'URL hebergee sur OVH, prete a servir de video partagee du formulaire. Bloque potentiellement
    plusieurs minutes (voir veo_video.ATTENTE_MAX_SECONDES) : execute hors du thread principal (run_in_threadpool).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    donnees = await request.json()
    prompt_video = (donnees.get("prompt_video") or "").strip()
    texte_post = (donnees.get("texte_post") or "").strip()
    qualite = donnees.get("qualite") if donnees.get("qualite") in veo_video.MODELES else veo_video.QUALITE_DEFAUT
    inclure_reference = bool(donnees.get("inclure_reference"))

    prompt_genere = ""
    if not prompt_video:
        if not texte_post:
            return JSONResponse({"erreur": "Ecrivez le texte de base ou decrivez la vidéo souhaitée."}, status_code=400)
        try:
            prompt_video = prompt_genere = claude_generation.prompt_video_depuis_texte(texte_post)
        except Exception as e:
            return JSONResponse({"erreur": f"Impossible de deduire la description de la vidéo du texte : {e}"}, status_code=500)

    image_depart = None
    if inclure_reference and client.photos_reference:
        try:
            image_depart = _jpeg_normalise(requests.get(client.photos_reference[0].image_url, timeout=20).content, 1536)
        except Exception:
            return JSONResponse({"erreur": "Impossible de recuperer la photo de reference."}, status_code=500)

    try:
        octets_video = await run_in_threadpool(veo_video.generer_video, prompt_video, qualite, image_depart)
        url_video = _televerser_video_publication(octets_video, "video.mp4", "multi-ia")
    except Exception as e:
        return JSONResponse({"erreur": f"Echec de la generation de la vidéo : {e}"}, status_code=500)

    _archiver_creation(db, client_id, "video", "Vidéo IA", [url_video], meta={"prompt": prompt_video[:1500], "source": "video_ia"})
    return JSONResponse({"url": url_video, "prompt_utilise": prompt_video if prompt_genere else "", "prompt_genere": prompt_genere})


@app.post("/publication-multi/{client_id}/generer_video_multi")
async def publication_multi_generer_video_multi(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Genere plusieurs plans Veo qui se suivent logiquement (voir claude_generation.storyboard_video_depuis_texte,
    a partir du texte du post) puis les enchaine en un seul montage avec fondus (voir montage_video.py) - pour une
    vraie coherence entre les plans plutot que des clips independants juxtaposes au hasard. Un appel Veo par plan,
    l'un apres l'autre : peut prendre plusieurs minutes au total. Execute hors du thread principal.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    donnees = await request.json()
    texte_post = (donnees.get("texte_post") or "").strip()
    qualite = donnees.get("qualite") if donnees.get("qualite") in veo_video.MODELES else veo_video.QUALITE_DEFAUT
    try:
        nb_scenes = max(2, min(int(donnees.get("nb_scenes") or 3), 4))
    except (TypeError, ValueError):
        nb_scenes = 3

    if not texte_post:
        return JSONResponse({"erreur": "Écrivez d'abord le texte de base."}, status_code=400)

    try:
        prompts = await run_in_threadpool(claude_generation.storyboard_video_depuis_texte, texte_post, nb_scenes)
    except Exception as e:
        return JSONResponse({"erreur": f"Impossible de préparer les plans : {e}"}, status_code=500)

    try:
        clips = [await run_in_threadpool(veo_video.generer_video, prompt, qualite) for prompt in prompts]
        octets_final = await run_in_threadpool(montage_video.monter_video, videos=clips)
        url_finale = _televerser_video_publication(octets_final, "montage.mp4", "multi-montage")
    except Exception as e:
        return JSONResponse({"erreur": f"Échec de la génération : {e}"}, status_code=500)

    return JSONResponse({"url": url_finale, "prompts": prompts})


@app.post("/publication-multi/{client_id}/monter_video")
async def publication_multi_monter_video(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Assemble une courte video (voir montage_video.py) a partir soit de photos televersees (diaporama), soit d'une
    video deja presente dans le formulaire (clip genere par IA ou televerse), avec texte incruste et musique de
    fond facultatifs. Meme principe que /generer_video : rien n'est encore enregistre en base, on renvoie l'URL
    hebergee sur OVH. Bloque le temps de l'encodage : execute hors du thread principal (run_in_threadpool).
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return JSONResponse({"erreur": "Session expiree, merci de recharger la page."}, status_code=401)

    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"erreur": "Client introuvable."}, status_code=404)

    formulaire = await request.form()
    texte = (formulaire.get("texte_montage") or "").strip()
    video_url_depart = (formulaire.get("video_url_depart") or "").strip()
    piste_id = formulaire.get("musique_id") or ""
    fichiers_photos = [f for f in formulaire.getlist("photos_montage") if getattr(f, "filename", "")]

    musique_octets = None
    if piste_id.isdigit():
        piste = db.get(models.PisteMusicale, int(piste_id))
        if piste:
            try:
                musique_octets = requests.get(piste.fichier_url, timeout=30).content
            except Exception:
                return JSONResponse({"erreur": "Impossible de récupérer la musique choisie."}, status_code=500)

    photos_octets = None
    video_octets = None
    try:
        if fichiers_photos:
            photos_octets = [_jpeg_normalise(await f.read(), 1600) for f in fichiers_photos]
        elif video_url_depart:
            video_octets = requests.get(video_url_depart, timeout=30).content
        else:
            return JSONResponse({"erreur": "Ajoutez des photos, ou générez/téléversez d'abord une vidéo à utiliser comme base."}, status_code=400)

        octets_sortie = await run_in_threadpool(
            montage_video.monter_video, photos=photos_octets, video_base=video_octets, texte=texte, musique=musique_octets,
        )
        url_sortie = _televerser_video_publication(octets_sortie, "montage.mp4", "multi-montage")
    except Exception as e:
        return JSONResponse({"erreur": f"Échec du montage : {e}"}, status_code=500)

    return JSONResponse({"url": url_sortie})


@app.post("/publication-multi/{client_id}/publier", response_class=HTMLResponse)
async def publication_multi_publier(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Sans publier_date renseignee : publication immediate sur chaque reseau
    coche. Avec une date (et une heure optionnelle) future : chaque reseau
    coche est mis en attente (statut/etat propre a son modele) et publie
    automatiquement par le planificateur correspondant.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    client = db.get(models.Client, client_id)
    if not client:
        return RedirectResponse("/publication-multi", status_code=303)

    formulaire = await request.form()
    reseaux = formulaire.getlist("reseaux")
    texte_base = (formulaire.get("texte_base") or "").strip()
    variantes_soumises = {r: (formulaire.get(f"texte_{r}") or "").strip() for r in ("google", "facebook", "instagram", "linkedin", "linkedin_page", "wordpress", "youtube")}

    def _erreur(message, code=400):
        return templates.TemplateResponse(
            request, "publication_multi.html",
            _contexte_publication_multi(db, client, texte_base, reseaux, variantes_soumises, message),
            status_code=code,
        )

    if not reseaux:
        return _erreur("Selectionnez au moins un reseau a publier.")

    reseaux_disponibles = _reseaux_disponibles_client(client)
    indisponibles = [r for r in reseaux if not reseaux_disponibles.get(r)]
    if indisponibles:
        noms = ", ".join(claude_generation.NOMS_RESEAUX.get(r, r) for r in indisponibles)
        return _erreur(f"Ce client n'a pas de compte connecte pour : {noms}.")

    publier_le = None
    publier_date = (formulaire.get("publier_date") or "").strip()
    if publier_date:
        try:
            heure = (formulaire.get("publier_heure") or "").strip() or "00:00"
            publier_le = datetime.strptime(f"{publier_date} {heure}", "%Y-%m-%d %H:%M")
        except ValueError:
            return _erreur("Date ou heure de publication invalide.")

    # Horaire different par reseau (facultatif, voir la case "Utiliser un horaire different selon le reseau") :
    # un champ publier_date_{reseau} rempli remplace la date/heure commune pour ce reseau uniquement ; sans lui,
    # le reseau suit la date/heure commune (ou est publie immediatement si elle aussi est vide).
    publier_le_par_reseau = {}
    for reseau in reseaux:
        date_r = (formulaire.get(f"publier_date_{reseau}") or "").strip()
        heure_r = (formulaire.get(f"publier_heure_{reseau}") or "").strip()
        if not date_r:
            publier_le_par_reseau[reseau] = publier_le
            continue
        try:
            publier_le_par_reseau[reseau] = datetime.strptime(f"{date_r} {heure_r or '00:00'}", "%Y-%m-%d %H:%M")
        except ValueError:
            return _erreur(f"Date ou heure de publication invalide pour {claude_generation.NOMS_RESEAUX.get(reseau, reseau)}.")

    # Image partagee (optionnelle), televersee une seule fois sur OVH et
    # reutilisee pour chaque reseau sans image dediee. Un fichier choisi a la
    # main est prioritaire ; sinon on reprend l'image deja generee par IA
    # (deja hebergee sur OVH via /generer_image, pas besoin de la retraiter).
    # Bouton d'appel a l'action Google (voir OPTIONS_APPEL_ACTION) : "Appeler
    # maintenant" par defaut (comme sur /posts), URL obligatoire pour les
    # autres boutons. Valide avant toute publication pour ne rien envoyer a
    # moitie sur les autres reseaux.
    valeur_cta_google = formulaire.get("type_appel_action_google")
    type_cta_google = "CALL" if valeur_cta_google is None else valeur_cta_google.strip()  # "" = aucun bouton, choix explicite
    url_cta_google = (formulaire.get("url_appel_action_google") or "").strip()
    if type_cta_google not in {valeur for valeur, _ in google_publish.OPTIONS_APPEL_ACTION}:
        type_cta_google = "CALL"
    if type_cta_google in ("", "CALL"):
        url_cta_google = ""
    elif "google" in reseaux and not url_cta_google:
        return _erreur("Google : l'adresse (URL) du bouton d'appel à l'action est obligatoire pour ce type de bouton.")

    # Plusieurs images possibles par televersement (carrousel Instagram, post
    # multi-photos Facebook) ; l'image generee par IA reste unique. Google et
    # LinkedIn n'utilisent que la premiere. Une image dediee a un reseau
    # (case "image differente pour ce reseau") reste unique et prioritaire.
    fichiers_partages = [f for f in formulaire.getlist("image") if getattr(f, "filename", "")]
    if len(fichiers_partages) > NB_MAX_IMAGES_PUBLICATION:
        return _erreur(f"{NB_MAX_IMAGES_PUBLICATION} images maximum par publication.")

    urls_partagees = []
    urls_par_reseau = {}
    try:
        if fichiers_partages:
            for fichier in fichiers_partages:
                urls_partagees.append(_televerser_image_publication(await fichier.read(), "multi"))
        else:
            # Une image IA, ou les slides d'un carrousel (URLs separees par "|").
            urls_partagees = [u.strip() for u in (formulaire.get("image_url_ia") or "").split("|") if u.strip()][:NB_MAX_IMAGES_PUBLICATION]

        for reseau in reseaux:
            fichier_reseau = formulaire.get(f"image_{reseau}")
            if fichier_reseau is not None and getattr(fichier_reseau, "filename", ""):
                urls_par_reseau[reseau] = [_televerser_image_publication(await fichier_reseau.read(), f"multi-{reseau}")]
            else:
                urls_par_reseau[reseau] = list(urls_partagees)
                if reseau in RESEAUX_UNE_IMAGE and len(urls_partagees) >= 2:
                    # Reseau qui ne publie qu'une photo : celle choisie dans le composeur (place dans la liste des images), sinon la premiere.
                    try:
                        indice = int(formulaire.get(f"index_image_{reseau}") or 0)
                    except ValueError:
                        indice = 0
                    if 0 <= indice < len(urls_partagees):
                        urls_par_reseau[reseau] = [urls_partagees[indice]]
    except ValueError as erreur_image:
        return _erreur(f"Image refusée : {erreur_image}")

    est_carrousel_ia = formulaire.get("est_carrousel") == "1" and not fichiers_partages and len(urls_partagees) >= 2
    titre_carrousel = (formulaire.get("titre_carrousel") or "").strip()[:200]

    # Video partagee (optionnelle, mutuellement exclusive avec les images pour
    # un reseau donne) : un seul fichier pour Facebook/Instagram/LinkedIn, pas
    # de video dediee par reseau contrairement aux images - Google n'est pas
    # concerne (Post ne gere que des images). Televersee sur OVH seulement si
    # Facebook ou Instagram sont coches (LinkedIn televerse directement les
    # octets a son API, voir plus bas).
    fichier_video = formulaire.get("video")
    video_url_ia = (formulaire.get("video_url_ia") or "").strip()
    octets_video_partagee = None
    video_url_partagee = None
    if fichier_video is not None and getattr(fichier_video, "filename", ""):
        octets_video_partagee = await fichier_video.read()
        try:
            if "facebook" in reseaux or "instagram" in reseaux:
                video_url_partagee = _televerser_video_publication(octets_video_partagee, fichier_video.filename, "multi-video")
            else:
                _valider_video(octets_video_partagee, fichier_video.filename)
        except ValueError as erreur_video:
            return _erreur(f"Vidéo refusée : {erreur_video}")
    elif video_url_ia:
        # Video generee par IA (voir /generer_video, Veo) : deja hebergee sur OVH, pas de nouveau televersement.
        video_url_partagee = video_url_ia
        octets_video_partagee = requests.get(video_url_ia, timeout=30).content

    if "instagram" in reseaux and not video_url_partagee and not urls_par_reseau.get("instagram"):
        return _erreur("Instagram necessite une image ou une vidéo (partagee ou dediee).")

    # Couverture de la video (Facebook / Instagram) : sans elle, Meta prend la 1re image, souvent un fond blanc ou noir.
    couverture_url_partagee = None
    if video_url_partagee and ("facebook" in reseaux or "instagram" in reseaux):
        try:
            couverture_url_partagee = await run_in_threadpool(
                _heberger_couverture_video, octets_video_partagee, await _lire_image_couverture(formulaire), formulaire.get("couverture_temps"),
            )
        except ValueError as erreur_couverture:
            return _erreur(f"Couverture refusée : {erreur_couverture}")
    if "youtube" in reseaux and not octets_video_partagee:
        return _erreur("YouTube necessite une vidéo (televersee ou generee par IA).")

    echecs = []
    for reseau in reseaux:
        texte = variantes_soumises.get(reseau) or texte_base
        if not texte:
            echecs.append(f"{claude_generation.NOMS_RESEAUX.get(reseau, reseau)} : texte manquant.")
            continue
        publier_le_reseau = publier_le_par_reseau[reseau]
        try:
            if reseau == "google":
                post = models.Post(
                    client_id=client.id, titre=texte[:60], texte=texte, image_url=(urls_par_reseau.get("google") or [""])[0],
                    type_appel_action=type_cta_google, url_appel_action=url_cta_google,
                    statut="A_PUBLIER" if publier_le_reseau else "BROUILLON",
                    date_prevue=publier_le_reseau.date() if publier_le_reseau else None,
                    heure_prevue=publier_le_reseau.strftime("%H:%M") if publier_le_reseau else None,
                )
                db.add(post)
                db.commit()
                db.refresh(post)
                if not publier_le_reseau:
                    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
                    if not identifiants:
                        raise RuntimeError("Google n'est pas connecte pour ce client.")
                    google_publish.publier_et_verifier(db, identifiants, post)

            elif reseau == "facebook":
                if publier_le_reseau:
                    db.add(models.PostMetaProgramme(
                        client_id=client.id, texte=texte,
                        image_url=None if video_url_partagee else meta_publish.champ_depuis_urls(urls_par_reseau.get("facebook")),
                        video_url=video_url_partagee, couverture_url=couverture_url_partagee,
                        publier_le=publier_le_reseau,
                    ))
                    db.commit()
                elif video_url_partagee:
                    meta_publish.publier_video_page(client.token_page_meta, client.page_id_meta, video_url_partagee, texte, couverture_url=couverture_url_partagee)
                    _journaliser_publication_meta(db, models.PostMetaProgramme, client.id, texte, None, video_url=video_url_partagee, couverture_url=couverture_url_partagee)
                else:
                    meta_publish.publier_post_page(
                        client.token_page_meta, client.page_id_meta, texte, urls_par_reseau.get("facebook"),
                    )
                    _journaliser_publication_meta(db, models.PostMetaProgramme, client.id, texte, urls_par_reseau.get("facebook"))

            elif reseau == "instagram":
                if publier_le_reseau:
                    db.add(models.PostInstagramProgramme(
                        client_id=client.id, texte=texte,
                        image_url=None if video_url_partagee else meta_publish.champ_depuis_urls(urls_par_reseau.get("instagram")),
                        video_url=video_url_partagee, couverture_url=couverture_url_partagee,
                        publier_le=publier_le_reseau,
                    ))
                    db.commit()
                elif video_url_partagee:
                    instagram_publish.publier_reel(client.token_instagram, client.instagram_id_meta, video_url_partagee, texte, couverture_url=couverture_url_partagee,
                                                       convertir=video_instagram.copie_conforme)
                    _journaliser_publication_meta(db, models.PostInstagramProgramme, client.id, texte, None, video_url=video_url_partagee, couverture_url=couverture_url_partagee)
                else:
                    instagram_publish.publier_medias(
                        client.token_instagram, client.instagram_id_meta, urls_par_reseau["instagram"], texte,
                    )
                    _journaliser_publication_meta(db, models.PostInstagramProgramme, client.id, texte, urls_par_reseau["instagram"])

            elif reseau in linkedin_pages.RESEAUX_LINKEDIN:
                compte_linkedin = db.get(models.CompteLinkedIn, linkedin_pages.compte_id(client, reseau))
                if not compte_linkedin:
                    raise RuntimeError("LinkedIn n'est pas connecte pour ce client.")
                octets_document_linkedin, octets_images_linkedin = None, None
                if octets_video_partagee:
                    octets_image_linkedin, octets_video_linkedin = None, octets_video_partagee
                else:
                    # linkedin_publish attend les octets de l'image (televersement
                    # direct a l'API LinkedIn), contrairement aux autres reseaux qui
                    # n'ont besoin que d'une URL publique - on retelecharge donc
                    # depuis l'hebergement OVH ou l'image vient d'etre envoyee.
                    urls_linkedin = urls_par_reseau.get(reseau) or []
                    octets_image_linkedin = requests.get(urls_linkedin[0], timeout=30).content if urls_linkedin else None
                    octets_video_linkedin = None
                    if len(urls_linkedin) >= 2:
                        # Carrousel IA : PDF a faire glisser (vrai carrousel LinkedIn). Photos multiples
                        # televersees a la main : grille de photos (pas de PDF).
                        telechargees = [requests.get(u, timeout=30).content for u in urls_linkedin]
                        if est_carrousel_ia:
                            octets_document_linkedin = carrousel_visuel.en_pdf(
                                [Image.open(io.BytesIO(o)) for o in telechargees]
                            )
                        if not publier_le_reseau:  # pour un post programme, seul le PDF (ou la 1re image) est stocke
                            octets_images_linkedin = telechargees  # repli si LinkedIn refuse le PDF
                if publier_le_reseau:
                    db.add(models.PostLinkedInProgramme(
                        compte_linkedin_id=compte_linkedin.id, texte=texte,
                        image_donnees=octets_image_linkedin, video_donnees=octets_video_linkedin, publier_le=publier_le_reseau,
                        document_donnees=octets_document_linkedin, document_titre=titre_carrousel if octets_document_linkedin else "",
                    ))
                    db.commit()
                else:
                    linkedin_publish.publier_post(
                        compte_linkedin.access_token, compte_linkedin.identifiant_membre, texte,
                        octets_image=octets_image_linkedin, octets_video=octets_video_linkedin,
                        octets_document=octets_document_linkedin, titre_document=titre_carrousel,
                        octets_images=octets_images_linkedin,
                    )
                    _journaliser_publication_linkedin(db, compte_linkedin.id, texte)

            elif reseau == "wordpress":
                # Article de blog : le texte du reseau est du markdown dont la
                # premiere ligne "# Titre" devient le titre. Publie tout de suite,
                # ou programme par WordPress lui-meme (statut "future") - pas de
                # table locale de suivi ici. L'image (la premiere) devient l'image
                # mise en avant ; une video n'est pas utilisee sur ce reseau.
                titre_article, corps_article = wordpress_publish.decouper_titre(texte)
                if not titre_article or not corps_article:
                    raise RuntimeError("L'article doit avoir un titre (première ligne « # Titre ») et un contenu.")
                urls_wordpress = urls_par_reseau.get("wordpress") or []
                image_id = None
                if urls_wordpress:
                    image_id = wordpress_publish.envoyer_image(
                        client.wordpress_url, client.wordpress_utilisateur, client.wordpress_mot_de_passe,
                        requests.get(urls_wordpress[0], headers=wordpress_style.EN_TETES, timeout=30).content,
                        alt_text=seo_article.texte_alternatif(titre_article, client.nom),
                    )
                extrait_article = wordpress_publish.extrait_depuis_corps(corps_article)
                mot_cle_seo = " ".join(str(formulaire.get("mot_cle_wordpress") or "").split())[:120]
                categorie_choisie = str(formulaire.get("categorie_wordpress") or "").strip()
                article_cree = wordpress_publish.creer_article(
                    client.wordpress_url, client.wordpress_utilisateur, client.wordpress_mot_de_passe,
                    titre_article, wordpress_publish.markdown_vers_html(corps_article, couleur_marque_client(client)),
                    publier_le_reseau, image_id, extrait_article,
                    meta=seo_article.meta_seo(client.wordpress_url, extrait_article, mot_cle_seo) or None,
                    categories=[int(categorie_choisie)] if categorie_choisie.isdigit() and int(categorie_choisie) > 0 else None,
                )
                # Trace locale, pour que l'article apparaisse dans le resume et l'historique des publications.
                try:
                    db.add(models.PostWordPress(
                        client_id=client.id, titre=titre_article[:200], texte=corps_article,
                        image_url=urls_wordpress[0] if urls_wordpress else None,
                        publier_le=publier_le_reseau or datetime.now(ZoneInfo("Europe/Brussels")).replace(tzinfo=None, second=0, microsecond=0),
                        wp_id=article_cree.get("id"), lien=article_cree.get("lien") or "", programme=bool(publier_le_reseau),
                        lien_edition=(
                            f"{wordpress_publish.normaliser_url(client.wordpress_url)}/wp-admin/post.php?post={article_cree['id']}&action=edit"
                            if article_cree.get("id") else ""
                        ),
                    ))
                    db.commit()
                except Exception:
                    db.rollback()

            elif reseau == "youtube":
                # Publication video (Short ou video classique) : la premiere ligne du texte devient le titre
                # YouTube (95 caracteres max, marge sous la limite de 100 de l'API), le reste sert de description.
                compte_youtube = db.get(models.CompteYouTube, client.compte_youtube_id)
                if not compte_youtube:
                    raise RuntimeError("YouTube n'est pas connecte pour ce client.")
                identifiants_youtube = youtube_oauth.obtenir_identifiants(db, compte_youtube.id)
                if not identifiants_youtube:
                    raise RuntimeError("Acces YouTube expire ou revoque : reconnectez la chaîne depuis /youtube/comptes.")
                titre_video = (texte.splitlines()[0].strip() if texte.strip() else "Vidéo")[:95]
                resultat_youtube = youtube_publish.publier_video(
                    identifiants_youtube.token, octets_video_partagee, titre_video, texte, publier_le_reseau,
                )
                db.add(models.PostYouTube(
                    client_id=client.id, titre=titre_video[:200], texte=texte,
                    video_id=resultat_youtube.get("id", ""), lien=resultat_youtube.get("lien", ""),
                    publier_le=publier_le_reseau or datetime.now(ZoneInfo("Europe/Brussels")).replace(tzinfo=None, second=0, microsecond=0),
                    programme=bool(publier_le_reseau),
                ))
                db.commit()
        except Exception as e:
            echecs.append(f"{claude_generation.NOMS_RESEAUX.get(reseau, reseau)} : {e}")

    # Avis mis en avant : memorise des qu'au moins un reseau a reussi, pour ne pas le remettre en avant plus tard.
    id_avis = (formulaire.get("avis_mis_en_avant") or "").strip()
    if id_avis and len(echecs) < len(reseaux):
        try:
            source_avis = str(formulaire.get("avis_source") or "")
            id_source = int(source_avis) if source_avis.isdigit() and db.get(models.Client, int(source_avis)) else client.id
            if not db.query(models.AvisMisEnAvant).filter_by(client_id=id_source, review_id=id_avis).first():
                db.add(models.AvisMisEnAvant(
                    client_id=id_source, review_id=id_avis,
                    auteur=(formulaire.get("avis_auteur") or "")[:80], extrait=(formulaire.get("avis_extrait") or "")[:200],
                ))
                db.commit()
        except Exception:
            db.rollback()

    if echecs:
        return templates.TemplateResponse(
            request, "publication_multi.html",
            _contexte_publication_multi(db, client, texte_base, reseaux, variantes_soumises, " / ".join(echecs)),
            status_code=207,
        )

    return templates.TemplateResponse(
        request, "publication_multi.html",
        _contexte_publication_multi(
            db, client, resultat=_message_resultat_publication(reseaux, publier_le_par_reseau),
        ),
    )


def _retour_apres_annulation(retour: str, client_id: int) -> str:
    """Depuis le resume de la fiche client (retour="client") on revient sur la fiche ; depuis le composeur, sur le composeur."""
    return f"/clients/{client_id}" if retour == "client" else f"/publication-multi?client_id={client_id}"


MODELES_POSTS_PROGRAMMES = {
    "facebook": models.PostMetaProgramme,
    "instagram": models.PostInstagramProgramme,
    "linkedin": models.PostLinkedInProgramme,
}
NOMS_RESEAUX_PROGRAMMES = {"facebook": "Facebook", "instagram": "Instagram", "linkedin": "LinkedIn"}


def _post_programme_modifiable(db: Session, reseau: str, post_id: int):
    """Renvoie (post, client) d'un post programme en attente ou en echec (reprogrammable), sinon (None, None)."""
    modele = MODELES_POSTS_PROGRAMMES.get(reseau)
    post = db.get(modele, post_id) if modele else None
    if not post or post.etat not in ("EN_ATTENTE", "EN_PAUSE", "ECHEC"):
        return None, None
    if reseau == "linkedin":
        client = linkedin_pages.clients_du_compte(db, post.compte_linkedin_id).first()
    else:
        client = db.get(models.Client, post.client_id)
    return post, client


def _reponse_modifier_post_programme(request: Request, reseau: str, post, client, erreur: str = None, code: int = 200):
    a_video = bool(getattr(post, "video_url", None) or getattr(post, "video_donnees", None))
    images = meta_publish.urls_depuis_champ(getattr(post, "image_url", "")) if reseau != "linkedin" and not a_video else []
    return templates.TemplateResponse(
        request, "publication_programmee_modifier.html",
        {
            "reseau": reseau, "nom_reseau": NOMS_RESEAUX_PROGRAMMES[reseau], "post": post, "client": client,
            "date_iso": post.publier_le.strftime("%Y-%m-%d"), "heure": post.publier_le.strftime("%H:%M"),
            "images": images,
            "a_video": a_video,
            "image_linkedin_uri": (
                "data:image/jpeg;base64," + base64.b64encode(post.image_donnees).decode()
                if reseau == "linkedin" and not a_video and post.image_donnees else ""
            ),
            "nb_max_images": NB_MAX_IMAGES_PUBLICATION,
            "erreur": erreur,
        },
        status_code=code,
    )


@app.post("/publication-multi/{reseau}/{post_id}/reprogrammer")
async def publication_multi_reprogrammer(reseau: str, post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Change la date et l'heure d'un post programme (Google, Facebook, Instagram ou LinkedIn) sans rouvrir sa page de
    modification. avec_jumelles : deplace aussi les autres posts programmes du meme client au meme moment
    (typiquement le meme contenu sur Facebook et Instagram).
    """
    if not utilisateur_connecte(request):
        return JSONResponse({"erreur": "Non connecte."}, status_code=401)
    donnees = await request.json()
    try:
        nouveau = datetime.strptime(f"{str(donnees.get('date') or '').strip()} {str(donnees.get('heure') or '').strip() or '08:30'}", "%Y-%m-%d %H:%M")
    except ValueError:
        return JSONResponse({"erreur": "Date ou heure invalide."}, status_code=400)
    if nouveau < datetime.now(ZoneInfo("Europe/Brussels")).replace(tzinfo=None) - timedelta(minutes=1):
        return JSONResponse({"erreur": "Cette date est déjà passée."}, status_code=400)

    def moment(post, reseau_post):
        if reseau_post == "google":
            return datetime.combine(post.date_prevue, datetime.strptime(post.heure_prevue or "08:30", "%H:%M").time()) if post.date_prevue else None
        return post.publier_le

    if reseau == "google":
        post = db.get(models.Post, post_id)
        client = db.get(models.Client, post.client_id) if post else None
        if not post or post.statut != "A_PUBLIER":
            return JSONResponse({"erreur": "Post introuvable ou déjà traité."}, status_code=404)
    else:
        post, client = _post_programme_modifiable(db, reseau, post_id)
        if not post or not client:
            return JSONResponse({"erreur": "Post introuvable ou déjà traité."}, status_code=404)

    ancien = moment(post, reseau)
    a_deplacer = [(reseau, post)]
    if donnees.get("avec_jumelles") and ancien:
        candidats = [("google", p) for p in db.query(models.Post).filter_by(client_id=client.id, statut="A_PUBLIER").all()]
        candidats += [("facebook", p) for p in db.query(models.PostMetaProgramme).filter_by(client_id=client.id, etat="EN_ATTENTE").all()]
        candidats += [("instagram", p) for p in db.query(models.PostInstagramProgramme).filter_by(client_id=client.id, etat="EN_ATTENTE").all()]
        if linkedin_pages.comptes_du_client(client):
            candidats += [("linkedin", p) for p in db.query(models.PostLinkedInProgramme).filter(
                models.PostLinkedInProgramme.compte_linkedin_id.in_(linkedin_pages.comptes_du_client(client)), models.PostLinkedInProgramme.etat == "EN_ATTENTE").all()]
        for r, p in candidats:
            if (r, p.id) != (reseau, post.id) and moment(p, r) and moment(p, r).replace(second=0, microsecond=0) == ancien.replace(second=0, microsecond=0):
                a_deplacer.append((r, p))

    for r, p in a_deplacer:
        if r == "google":
            p.date_prevue, p.heure_prevue = nouveau.date(), nouveau.strftime("%H:%M")
        else:
            p.publier_le = nouveau
            if getattr(p, "etat", "") == "ECHEC":
                p.etat, p.erreur = "EN_ATTENTE", None      # un post en echec reprogramme repart a la file de publication
    db.commit()
    return JSONResponse({
        "ok": True, "deplaces": [{"reseau": r, "id": p.id} for r, p in a_deplacer],
        "date_iso": nouveau.strftime("%Y-%m-%d"), "heure": nouveau.strftime("%H:%M"),
        "date_affichee": nouveau.strftime("%d/%m/%Y à %H:%M"),
    })


@app.get("/publication-multi/{reseau}/{post_id}/modifier", response_class=HTMLResponse)
def publication_multi_modifier_formulaire(reseau: str, post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post, client = _post_programme_modifiable(db, reseau, post_id)
    if not post or not client:
        return RedirectResponse("/publication-multi", status_code=303)
    return _reponse_modifier_post_programme(request, reseau, post, client)


@app.post("/publication-multi/{reseau}/{post_id}/modifier")
async def publication_multi_modifier(reseau: str, post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Modifie le texte, la date/heure et les images d'un post programme.
    Images Facebook/Instagram : on coche celles a garder ("garder_image", parmi
    les URL actuelles uniquement) et on peut en ajouter (fichiers "image") ;
    LinkedIn n'a qu'une image (octets en base) : remplacer ou supprimer.
    Les images ne sont touchees que si le formulaire porte "images_gerees" :
    une page ouverte avant cette fonctionnalite ne doit pas tout effacer.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post, client = _post_programme_modifiable(db, reseau, post_id)
    if not post or not client:
        return RedirectResponse("/publication-multi", status_code=303)

    formulaire = await request.form()
    texte = (formulaire.get("texte") or "").strip()
    if not texte:
        return _reponse_modifier_post_programme(request, reseau, post, client, erreur="Le texte du post est obligatoire.", code=400)
    try:
        publier_le = datetime.strptime(
            f"{(formulaire.get('publier_date') or '').strip()} {(formulaire.get('publier_heure') or '').strip() or '00:00'}",
            "%Y-%m-%d %H:%M",
        )
    except ValueError:
        return _reponse_modifier_post_programme(request, reseau, post, client, erreur="Date ou heure de publication invalide.", code=400)

    a_video = bool(getattr(post, "video_url", None) or getattr(post, "video_donnees", None))
    nouveaux_fichiers = [f for f in formulaire.getlist("image") if getattr(f, "filename", "")]
    base_hebergement = (ovh_upload.URL_PUBLIQUE_BASE or "").rstrip("/")
    images_ia = [u for u in dict.fromkeys(formulaire.getlist("garder_image_ia")) if base_hebergement and str(u).startswith(base_hebergement + "/")]    # images generees depuis cette page : seulement celles de NOTRE hebergement
    gerer_images = bool(formulaire.get("images_gerees"))
    images_finales = None        # Facebook / Instagram : liste d'URL
    nouvelle_image_linkedin = "inchangee"   # LinkedIn : octets, None (supprimer) ou "inchangee"
    nouvelle_video_url = "inchangee"        # Facebook / Instagram : URL, None (supprimer) ou "inchangee"
    nouvelle_video_linkedin = "inchangee"   # LinkedIn : octets, None (supprimer) ou "inchangee"
    octets_video = None                     # nouvelle video televersee (sert aussi a en tirer la couverture)

    if gerer_images and a_video:
        fichier_video = formulaire.get("video")
        nouveau_fichier_video = fichier_video if fichier_video is not None and getattr(fichier_video, "filename", "") else None
        try:
            if nouveau_fichier_video:
                octets_video = await nouveau_fichier_video.read()
                if reseau == "linkedin":
                    _valider_video(octets_video, nouveau_fichier_video.filename)
                    nouvelle_video_linkedin = octets_video
                else:
                    nouvelle_video_url = _televerser_video_publication(octets_video, nouveau_fichier_video.filename, "multi-video")
            elif formulaire.get("supprimer_video"):
                if reseau == "instagram":
                    return _reponse_modifier_post_programme(
                        request, reseau, post, client,
                        erreur="Instagram nécessite une image ou une vidéo : remplacez-la plutôt que de la supprimer.", code=400,
                    )
                if reseau == "linkedin":
                    nouvelle_video_linkedin = None
                else:
                    nouvelle_video_url = None
        except ValueError as erreur_video:
            return _reponse_modifier_post_programme(request, reseau, post, client, erreur=f"Vidéo refusée : {erreur_video}", code=400)
    elif gerer_images and reseau == "linkedin":
        try:
            if nouveaux_fichiers:
                nouvelle_image_linkedin = _jpeg_normalise(await nouveaux_fichiers[0].read())
            elif images_ia:                                      # LinkedIn n'a qu'une image : la premiere image IA gardee remplace l'actuelle
                nouvelle_image_linkedin = _jpeg_normalise(await run_in_threadpool(lambda: requests.get(images_ia[0], timeout=30).content))
            elif formulaire.get("supprimer_image"):
                nouvelle_image_linkedin = None
        except ValueError as erreur_image:
            return _reponse_modifier_post_programme(request, reseau, post, client, erreur=f"Image refusée : {erreur_image}", code=400)
    elif gerer_images:
        a_garder = set(formulaire.getlist("garder_image"))
        gardees = [url for url in meta_publish.urls_depuis_champ(post.image_url) if url in a_garder]
        if len(gardees) + len(images_ia) + len(nouveaux_fichiers) > NB_MAX_IMAGES_PUBLICATION:
            return _reponse_modifier_post_programme(
                request, reseau, post, client, erreur=f"{NB_MAX_IMAGES_PUBLICATION} images maximum par publication.", code=400,
            )
        if reseau == "instagram" and not gardees and not images_ia and not nouveaux_fichiers:
            return _reponse_modifier_post_programme(request, reseau, post, client, erreur="Instagram nécessite au moins une image.", code=400)
        try:
            ajoutees = [_televerser_image_publication(await f.read(), "multi") for f in nouveaux_fichiers]
        except ValueError as erreur_image:
            return _reponse_modifier_post_programme(request, reseau, post, client, erreur=f"Image refusée : {erreur_image}", code=400)
        images_finales = gardees + images_ia + ajoutees

    post.texte = texte
    post.publier_le = publier_le
    if post.etat == "ECHEC":
        post.etat, post.erreur = "EN_ATTENTE", None        # modifie apres un echec : il sera republie a la date choisie
    if images_finales is not None:
        post.image_url = meta_publish.champ_depuis_urls(images_finales)
    if nouvelle_image_linkedin != "inchangee":
        post.image_donnees = nouvelle_image_linkedin
        if hasattr(post, "document_donnees"):
            post.document_donnees = None  # l'image remplace le carrousel PDF
    if nouvelle_video_url != "inchangee":
        post.video_url = nouvelle_video_url
        post.couverture_url = None
    # Couverture (Facebook / Instagram) : recalculee si la video change ou si l'utilisateur l'a choisie dans le bloc « Couverture ».
    if reseau in ("facebook", "instagram") and post.video_url and (nouvelle_video_url != "inchangee" or formulaire.get("couverture_modifiee") == "1"):
        try:
            octets_image_couverture = await _lire_image_couverture(formulaire)
            if octets_video is None and not octets_image_couverture:
                octets_video = await run_in_threadpool(lambda: requests.get(post.video_url, timeout=60).content)
            post.couverture_url = await run_in_threadpool(
                _heberger_couverture_video, octets_video, octets_image_couverture, formulaire.get("couverture_temps"),
            ) or post.couverture_url
        except ValueError as erreur_couverture:
            db.rollback()
            return _reponse_modifier_post_programme(request, reseau, post, client, erreur=f"Couverture refusée : {erreur_couverture}", code=400)
        except requests.RequestException:
            db.rollback()
            return _reponse_modifier_post_programme(request, reseau, post, client, erreur="Vidéo injoignable : impossible d'en tirer la couverture, réessayez.", code=400)
    if nouvelle_video_linkedin != "inchangee":
        post.video_donnees = nouvelle_video_linkedin
    db.commit()
    return RedirectResponse(f"/clients/{client.id}", status_code=303)


@app.post("/publication-multi/facebook/{post_id}/annuler")
def publication_multi_annuler_facebook(post_id: int, request: Request, retour: str = Form(""), db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.PostMetaProgramme, post_id)
    if post and post.etat in ("EN_ATTENTE", "EN_PAUSE"):
        client_id = post.client_id
        db.delete(post)
        db.commit()
        return RedirectResponse(_retour_apres_annulation(retour, client_id), status_code=303)

    return RedirectResponse("/publication-multi", status_code=303)


@app.post("/publication-multi/instagram/{post_id}/annuler")
def publication_multi_annuler_instagram(post_id: int, request: Request, retour: str = Form(""), db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.PostInstagramProgramme, post_id)
    if post and post.etat in ("EN_ATTENTE", "EN_PAUSE"):
        client_id = post.client_id
        db.delete(post)
        db.commit()
        return RedirectResponse(_retour_apres_annulation(retour, client_id), status_code=303)

    return RedirectResponse("/publication-multi", status_code=303)


@app.post("/publication-multi/linkedin/{post_id}/annuler")
def publication_multi_annuler_linkedin(post_id: int, request: Request, retour: str = Form(""), db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.PostLinkedInProgramme, post_id)
    if post and post.etat in ("EN_ATTENTE", "EN_PAUSE"):
        client = linkedin_pages.clients_du_compte(db, post.compte_linkedin_id).first()
        db.delete(post)
        db.commit()
        if client:
            return RedirectResponse(_retour_apres_annulation(retour, client.id), status_code=303)

    return RedirectResponse("/publication-multi", status_code=303)


# --- Connexion Instagram (Business Login for Instagram, OAuth separe) -----


def _contexte_demo_meta(access_token: str, identifiant_instagram: str, **supplement) -> dict:
    contexte = {
        "access_token": access_token, "instagram_id": identifiant_instagram,
        "nom_utilisateur": instagram_oauth._recuperer_libelle(access_token),
        "erreur": None, "erreur_publication": None, "resultat_publication": None,
        **supplement,
    }
    try:
        contexte["medias"] = instagram_engagement.lister_medias_avec_commentaires(access_token, identifiant_instagram, limite=5)
    except Exception as erreur:
        contexte["medias"] = []
        contexte["erreur_medias"] = str(erreur)
    try:
        contexte["insights"] = instagram_engagement.obtenir_insights(access_token, identifiant_instagram)
    except Exception as erreur:
        contexte["insights"] = []
        contexte["erreur_insights"] = str(erreur)
    return contexte


@app.post("/demo-meta/instagram/publier", response_class=HTMLResponse)
async def demo_meta_instagram_publier(
    request: Request, access_token: str = Form(...), instagram_id: str = Form(...),
    legende: str = Form(""), image: UploadFile = File(...),
):
    resultat = {}
    try:
        octets = await image.read()
        extension = os.path.splitext(image.filename or "")[1] or ".jpg"
        url_image = ovh_upload.envoyer_octets(octets, f"demo-meta-{uuid.uuid4().hex}{extension}")
        resultat["resultat_publication"] = instagram_publish.publier_photo(access_token, instagram_id, url_image, legende)
    except Exception as erreur:
        resultat["erreur_publication"] = str(erreur)

    # Lu APRES la publication : la nouvelle photo doit apparaitre dans la liste des publications (video montree a Meta).
    return templates.TemplateResponse(request, "demo_meta_resultat.html", _contexte_demo_meta(access_token, instagram_id, **resultat))


@app.get("/instagram/connecter")
def instagram_connecter(request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    redirect_uri = str(request.url_for("instagram_callback"))
    state = uuid.uuid4().hex
    request.session["instagram_oauth_state"] = state
    request.session.pop("instagram_demo", None)
    return RedirectResponse(instagram_oauth.construire_url_autorisation(redirect_uri, state))


@app.get("/demo-meta", response_class=HTMLResponse)
def demo_meta(request: Request):
    """
    Page publique et isolee (aucune donnee client, aucune connexion a Fiche
    Locale requise) destinee aux revieweurs Meta pour tester en autonomie le
    flux "Business Login for Instagram" - voir instagram_callback ci-dessous
    pour la branche "demo" qui n'enregistre rien en base.
    """
    return templates.TemplateResponse(request, "demo_meta.html", {})


@app.get("/demo-meta/instagram/connecter")
def demo_meta_instagram_connecter(request: Request):
    redirect_uri = str(request.url_for("instagram_callback"))
    state = uuid.uuid4().hex
    request.session["instagram_oauth_state"] = state
    request.session["instagram_demo"] = "1"
    # Pas de force_reauth : avec lui, Instagram revient a l'ecran de connexion apres l'identification (boucle constatee le 21/12/2026).
    return RedirectResponse(instagram_oauth.construire_url_autorisation(redirect_uri, state))


@app.get("/instagram/callback", name="instagram_callback")
def instagram_callback(request: Request, db: Session = Depends(obtenir_session)):
    mode_demo = bool(request.session.pop("instagram_demo", None))

    if not mode_demo:
        redirection = rediriger_si_non_connecte(request)
        if redirection:
            return redirection

    if request.query_params.get("error"):
        message_erreur = f"Instagram connection cancelled or refused: {request.query_params.get('error_description', '')}" if mode_demo else f"Connexion Instagram annulée ou refusée : {request.query_params.get('error_description', '')}"
        if mode_demo:
            return templates.TemplateResponse(request, "demo_meta.html", {"erreur": message_erreur}, status_code=400)
        return HTMLResponse(message_erreur, status_code=400)

    state_attendu = request.session.get("instagram_oauth_state")
    if state_attendu and request.query_params.get("state") != state_attendu:
        message_erreur = "Etat OAuth invalide, merci de reessayer depuis le debut."
        if mode_demo:
            return templates.TemplateResponse(request, "demo_meta.html", {"erreur": message_erreur}, status_code=400)
        return HTMLResponse(message_erreur, status_code=400)

    code = request.query_params.get("code")
    if not code:
        message_erreur = "Code d'autorisation manquant."
        if mode_demo:
            return templates.TemplateResponse(request, "demo_meta.html", {"erreur": message_erreur}, status_code=400)
        return HTMLResponse(message_erreur, status_code=400)

    redirect_uri = str(request.url_for("instagram_callback"))
    try:
        access_token, identifiant_instagram = instagram_oauth.echanger_code(code, redirect_uri)
    except Exception as erreur:
        if mode_demo:
            return templates.TemplateResponse(
                request, "demo_meta.html", {"erreur": f"Echec de la connexion Instagram : {erreur}"}, status_code=400,
            )
        return HTMLResponse(f"Echec de la connexion Instagram : {erreur}", status_code=400)

    if mode_demo:
        # Rien n'est enregistre en base : le token n'est utilise que pour cet
        # affichage, puis oublie - la demo ne doit laisser aucune trace liee
        # au compte Instagram du revieweur.
        return templates.TemplateResponse(request, "demo_meta_resultat.html", _contexte_demo_meta(access_token, identifiant_instagram))

    instagram_oauth.enregistrer_compte(db, access_token, identifiant_instagram)
    return RedirectResponse("/instagram/comptes", status_code=303)


@app.get("/instagram/comptes", response_class=HTMLResponse)
def instagram_comptes(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    comptes = instagram_oauth.lister_comptes(db)
    clients = db.query(models.Client).order_by(models.Client.nom).all()
    clients_par_compte_id = _grouper_clients_par(clients, "compte_instagram_id")
    return templates.TemplateResponse(
        request, "instagram_comptes.html",
        {"comptes": comptes, "clients": clients, "clients_par_compte_id": clients_par_compte_id, "a_reconnecter": {c.id for c in _comptes_instagram_a_reconnecter(db)}, "erreur": None},
    )


@app.post("/instagram/comptes/{compte_id}/lier")
def instagram_lier_compte(compte_id: int, request: Request, client_id: int = Form(...), db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte = db.get(models.CompteInstagram, compte_id)
    client = db.get(models.Client, client_id)
    if compte and client:
        client.compte_instagram_id = compte.id
        client.instagram_id_meta = compte.identifiant_instagram
        client.instagram_nom_meta = compte.libelle
        client.token_instagram = compte.access_token
        db.commit()

    return RedirectResponse("/instagram/comptes", status_code=303)


@app.post("/instagram/comptes/{compte_id}/delier")
def instagram_delier_compte(compte_id: int, request: Request, client_id: int = Form(...), db: Session = Depends(obtenir_session)):
    """Detache le compte Instagram d'UNE fiche (les autres fiches liees au meme compte ne sont pas touchees)."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte = db.get(models.CompteInstagram, compte_id)
    client = db.get(models.Client, client_id)
    if compte and client and client.compte_instagram_id == compte_id:
        client.compte_instagram_id = None
        client.token_instagram = ""
        if client.instagram_id_meta == compte.identifiant_instagram:
            client.instagram_id_meta = ""
            client.instagram_nom_meta = ""
        db.commit()
    return RedirectResponse("/instagram/comptes", status_code=303)


@app.post("/instagram/comptes/{compte_id}/deconnecter")
def instagram_deconnecter_compte(compte_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte = db.get(models.CompteInstagram, compte_id)
    if compte:
        clients_lies = db.query(models.Client).filter_by(compte_instagram_id=compte_id).count()
        if clients_lies:
            comptes = instagram_oauth.lister_comptes(db)
            clients = db.query(models.Client).order_by(models.Client.nom).all()
            clients_par_compte_id = _grouper_clients_par(clients, "compte_instagram_id")
            return templates.TemplateResponse(
                request, "instagram_comptes.html",
                {
                    "comptes": comptes, "clients": clients, "clients_par_compte_id": clients_par_compte_id, "a_reconnecter": {c.id for c in _comptes_instagram_a_reconnecter(db)},
                    "erreur": (
                        f"Impossible de deconnecter ce compte : {clients_lies} client(s) y sont "
                        "encore rattaches. Reassignez-les d'abord a un autre compte."
                    ),
                },
                status_code=400,
            )
        db.delete(compte)
        db.commit()

    return RedirectResponse("/instagram/comptes", status_code=303)


@app.post("/google-ads/parametres")
def enregistrer_parametres_ads(
    request: Request, developer_token: str = Form(...), customer_id: str = Form(...),
    db: Session = Depends(obtenir_session),
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    google_oauth.enregistrer_identifiants_ads(db, developer_token, customer_id)
    return RedirectResponse("/google/comptes", status_code=303)


@app.get("/google-ads/connecter")
def google_ads_connecter(request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    redirect_uri = str(request.url_for("google_ads_callback"))
    flow = google_oauth.construire_flow_ads(redirect_uri)
    url_autorisation, state = flow.authorization_url(access_type="offline", prompt="consent")
    request.session["oauth_ads_state"] = state
    request.session["oauth_ads_code_verifier"] = flow.code_verifier
    return RedirectResponse(url_autorisation)


@app.get("/google-ads/callback", name="google_ads_callback")
def google_ads_callback(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    state_attendu = request.session.get("oauth_ads_state")
    if state_attendu and request.query_params.get("state") != state_attendu:
        return HTMLResponse("Etat OAuth invalide, merci de reessayer depuis /google-ads/connecter.", status_code=400)

    redirect_uri = str(request.url_for("google_ads_callback"))
    code_verifier = request.session.get("oauth_ads_code_verifier")
    flow = google_oauth.construire_flow_ads(redirect_uri, code_verifier=code_verifier)
    flow.fetch_token(authorization_response=str(request.url))

    google_oauth.enregistrer_refresh_token_ads(db, flow.credentials.refresh_token)
    return RedirectResponse("/google/comptes", status_code=303)


@app.get("/search-console/connecter")
def search_console_connecter(request: Request):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    redirect_uri = str(request.url_for("search_console_callback"))
    flow = google_oauth.construire_flow_search_console(redirect_uri)
    url_autorisation, state = flow.authorization_url(access_type="offline", prompt="consent")
    request.session["oauth_sc_state"] = state
    request.session["oauth_sc_code_verifier"] = flow.code_verifier
    request.session.pop("oauth_sc_cible", None)
    return RedirectResponse(url_autorisation)


@app.get("/search-console/callback", name="search_console_callback")
def search_console_callback(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    state_attendu = request.session.get("oauth_sc_state")
    if state_attendu and request.query_params.get("state") != state_attendu:
        return HTMLResponse("Etat OAuth invalide, merci de reessayer depuis /search-console/connecter.", status_code=400)
    if request.query_params.get("error"):
        return HTMLResponse(f"Connexion refusee : {request.query_params.get('error')}. Retour a /google/comptes.", status_code=400)

    redirect_uri = str(request.url_for("search_console_callback"))
    flow = google_oauth.construire_flow_search_console(
        redirect_uri, code_verifier=request.session.get("oauth_sc_code_verifier"),
    )
    flow.fetch_token(authorization_response=str(request.url))
    if not flow.credentials.refresh_token:
        return HTMLResponse("Google n'a pas renvoye de jeton durable : recommencez depuis /search-console/connecter.", status_code=400)

    if request.session.pop("oauth_sc_cible", None) == "salveo":            # connexion propre a Salvéo : ne remplace pas celle de l'agence
        return stats_salveo.retour_connexion(request, db, flow.credentials.refresh_token)
    google_oauth.enregistrer_refresh_token_search_console(db, flow.credentials.refresh_token)
    return RedirectResponse("/google/comptes", status_code=303)


@app.post("/search-console/deconnecter")
def search_console_deconnecter(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    db.query(models.ParametreSearchConsole).delete()
    db.commit()
    return RedirectResponse("/google/comptes", status_code=303)


def _identifiants_sc_ou_erreur(db: Session):
    identifiants = google_oauth.obtenir_identifiants_search_console(db)
    if identifiants:
        return identifiants, None
    return None, JSONResponse(
        {"ok": False, "message": "Search Console non connectée (ou accès révoqué) : reconnecte-la depuis Comptes Google."},
        status_code=400,
    )


@app.get("/clients/{client_id}/search-console/sites")
def search_console_sites_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Proprietes Search Console accessibles + celle qui correspond au site du client (suggestion)."""
    if not utilisateur_connecte(request):
        return JSONResponse({"ok": False, "message": "Non connecté."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"ok": False, "message": "Client introuvable."}, status_code=404)
    identifiants, erreur = _identifiants_sc_ou_erreur(db)
    if erreur:
        return erreur
    try:
        sites = search_console.lister_sites(identifiants)
    except Exception as e:
        return JSONResponse({"ok": False, "message": str(e)}, status_code=400)

    adresses = [client.wordpress_url]
    identifiants_fiche = google_oauth.obtenir_identifiants(db, client.compte_google_id) if client.compte_google_id else None
    if identifiants_fiche and client.location_id:
        try:
            adresses.append(google_location.obtenir_infos_fiche(identifiants_fiche, client.location_id).get("websiteUri", ""))
        except Exception:
            pass
    suggestion = next((s for s in (search_console.suggerer_site(sites, a) for a in adresses) if s), "")
    return JSONResponse({"ok": True, "sites": sites, "suggestion": suggestion, "actuel": client.search_console_site})


@app.post("/clients/{client_id}/search-console")
def enregistrer_site_search_console(
    client_id: int, request: Request, site: str = Form(""), db: Session = Depends(obtenir_session),
):
    if not utilisateur_connecte(request):
        return JSONResponse({"ok": False, "message": "Non connecté."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client:
        return JSONResponse({"ok": False, "message": "Client introuvable."}, status_code=404)
    site = site.strip()
    if site:
        identifiants, erreur = _identifiants_sc_ou_erreur(db)
        if erreur:
            return erreur
        try:
            autorises = {s["site"] for s in search_console.lister_sites(identifiants)}
        except Exception as e:
            return JSONResponse({"ok": False, "message": str(e)}, status_code=400)
        if site not in autorises:
            return JSONResponse({"ok": False, "message": "Ce site n'est pas accessible avec le compte Search Console connecté."}, status_code=400)
    client.search_console_site = site
    db.commit()
    return JSONResponse({"ok": True, "message": "Site enregistré." if site else "Site retiré."})


@app.get("/clients/{client_id}/search-console/donnees")
def donnees_search_console_client(client_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """Vue interne (complete, y compris les baisses) des 28 derniers jours ; le recap client, lui, n'affiche que le positif."""
    if not utilisateur_connecte(request):
        return JSONResponse({"ok": False, "message": "Non connecté."}, status_code=401)
    client = db.get(models.Client, client_id)
    if not client or not client.search_console_site:
        return JSONResponse({"ok": False, "message": "Aucun site Search Console enregistré pour ce client."}, status_code=400)
    identifiants, erreur = _identifiants_sc_ou_erreur(db)
    if erreur:
        return erreur
    try:
        return JSONResponse({"ok": True, **search_console.derniers_jours(identifiants, client.search_console_site)})
    except Exception as e:
        return JSONResponse({"ok": False, "message": str(e)}, status_code=400)


@app.post("/google/comptes/{compte_id}/deconnecter")
def google_deconnecter_compte(compte_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    compte = db.get(models.CompteGoogle, compte_id)
    if compte:
        clients_lies = db.query(models.Client).filter_by(compte_google_id=compte_id).count()
        if clients_lies:
            comptes = google_oauth.lister_comptes(db)
            return templates.TemplateResponse(
                request,
                "google_comptes.html",
                {
                    "comptes": comptes,
                    "erreur": (
                        f"Impossible de deconnecter ce compte : {clients_lies} client(s) y sont "
                        "encore rattaches. Reassignez-les d'abord a un autre compte."
                    ),
                },
                status_code=400,
            )
        db.delete(compte)
        db.commit()

    return RedirectResponse("/google/comptes", status_code=303)


# --- Espaces (etiquettes isolees des vues generales) ------------------------


@app.get("/espaces", response_class=HTMLResponse)
def liste_espaces(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    etiquettes_isolees = (
        db.query(models.Etiquette).filter_by(isolee=True).order_by(models.Etiquette.nom).all()
    )
    espaces = [{"etiquette": e, "nb_clients": len(e.clients)} for e in etiquettes_isolees]

    return templates.TemplateResponse(request, "espaces.html", {"espaces": espaces})


# --- Etiquettes --------------------------------------------------------------


@app.get("/etiquettes", response_class=HTMLResponse)
def liste_etiquettes(request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
    return templates.TemplateResponse(request, "etiquettes.html", {"etiquettes": etiquettes, "erreur": None})


@app.post("/etiquettes")
def creer_etiquette(
    request: Request, nom: str = Form(...), isolee: bool = Form(False), db: Session = Depends(obtenir_session)
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    nom = nom.strip()
    erreur = None
    if not nom:
        erreur = "Le nom de l'étiquette ne peut pas être vide."
    elif db.query(models.Etiquette).filter_by(nom=nom).first():
        erreur = f"L'étiquette « {nom} » existe déjà."
    else:
        db.add(models.Etiquette(nom=nom, isolee=isolee))
        db.commit()

    if erreur:
        etiquettes = db.query(models.Etiquette).order_by(models.Etiquette.nom).all()
        return templates.TemplateResponse(
            request, "etiquettes.html", {"etiquettes": etiquettes, "erreur": erreur}, status_code=400
        )
    return RedirectResponse("/etiquettes", status_code=303)


@app.post("/etiquettes/{etiquette_id}/isoler")
def basculer_isolement_etiquette(etiquette_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Active/desactive l'isolement d'une etiquette (voir _query_clients_non_isoles
    et /espaces) : ses clients sortent des vues generales (accueil, avis,
    alertes) pour n'apparaitre que dans leur propre espace.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    etiquette = db.get(models.Etiquette, etiquette_id)
    if etiquette:
        etiquette.isolee = not etiquette.isolee
        db.commit()
    return RedirectResponse("/etiquettes", status_code=303)


@app.post("/etiquettes/{etiquette_id}/supprimer")
def supprimer_etiquette(etiquette_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    etiquette = db.get(models.Etiquette, etiquette_id)
    if etiquette:
        etiquette.clients = []
        db.delete(etiquette)
        db.commit()
    return RedirectResponse("/etiquettes", status_code=303)


# --- Relecture d'un post ----------------------------------------------------


def _photos_pour_client(db: Session, client: models.Client):
    if not client.account_id or not client.location_id:
        return []
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return []

    photos = google_business.lister_photos(identifiants, client.account_id, client.location_id)
    for photo in photos:
        try:
            photo["date_publication_affichee"] = (
                datetime.fromisoformat(photo["date_publication"].replace("Z", "+00:00")).strftime("%d/%m/%Y")
            )
        except (ValueError, KeyError):
            photo["date_publication_affichee"] = ""
    return photos


def _posts_en_ligne_pour_client(db: Session, client: models.Client, limite: int = None) -> list:
    """
    Les posts reellement presents sur la fiche Google (lecture directe, pas
    seulement ceux publies via cette plateforme - voir google_business.lister_posts).
    Google fait expirer ces posts de son API au bout d'environ 7 jours : cette
    liste ne remonte donc pas plus loin, meme sans limite explicite.
    """
    if not client.account_id or not client.location_id:
        return []
    identifiants = google_oauth.obtenir_identifiants(db, client.compte_google_id)
    if not identifiants:
        return []
    try:
        posts = google_business.lister_posts(identifiants, client.account_id, client.location_id)
    except Exception:
        return []
    posts.sort(key=lambda p: p.get("date_creation_brute", ""), reverse=True)
    return posts[:limite] if limite else posts


def _photos_pour_post(db: Session, post: models.Post):
    return _photos_pour_client(db, post.client)


def _reponse_post_detail(request: Request, db: Session, post: models.Post, erreur: str = None, code: int = 200):
    return templates.TemplateResponse(
        request,
        "post_detail.html",
        {
            "post": post,
            "photos": _photos_pour_post(db, post),
            "options_appel_action": google_publish.OPTIONS_APPEL_ACTION,
            "types_post": google_publish.TYPES_POST,
            "erreur": erreur,
            "jours_occupes_json": _jours_occupes_client(db, post.client_id, posts_en_ligne=_posts_en_ligne_pour_client(db, post.client)),
            "titres_modifiables": _urls_titre_modifiable(db, [post.image_url]),
        },
        status_code=code,
    )


@app.get("/posts/{post_id}", response_class=HTMLResponse)
def detail_post(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.Post, post_id)
    if not post:
        return HTMLResponse("Post introuvable.", status_code=404)

    return _reponse_post_detail(request, db, post)


def _appliquer_formulaire_post(post: models.Post, formulaire) -> None:
    """
    Applique au post les champs du formulaire de relecture (post_detail.html).
    Partage entre modifier_post et publier_post_route pour que "Publier
    maintenant" tienne compte des modifications non explicitement enregistrees
    (ex. une photo choisie sur la fiche) plutot que de les perdre.
    """
    post.titre = formulaire.get("titre", "").strip()
    post.texte = formulaire.get("texte", "")
    post.statut = formulaire.get("statut", post.statut)
    post.image_url = formulaire.get("image_url", "").strip()
    post.prompt_image = formulaire.get("prompt_image", "")
    post.type_appel_action = formulaire.get("type_appel_action", "")
    post.url_appel_action = formulaire.get("url_appel_action", "").strip()

    date_prevue = formulaire.get("date_prevue", "")
    post.date_prevue = date.fromisoformat(date_prevue) if date_prevue.strip() else None
    post.heure_prevue = _heure_depuis_formulaire(formulaire)

    post.type_post = formulaire.get("type_post", "STANDARD")
    post.evenement_titre = formulaire.get("evenement_titre", "").strip()
    evenement_date_debut = formulaire.get("evenement_date_debut", "")
    post.evenement_date_debut = date.fromisoformat(evenement_date_debut) if evenement_date_debut.strip() else None
    post.evenement_heure_debut = formulaire.get("evenement_heure_debut", "").strip() or None
    evenement_date_fin = formulaire.get("evenement_date_fin", "")
    post.evenement_date_fin = date.fromisoformat(evenement_date_fin) if evenement_date_fin.strip() else None
    post.evenement_heure_fin = formulaire.get("evenement_heure_fin", "").strip() or None
    post.offre_code = formulaire.get("offre_code", "").strip()
    post.offre_url = formulaire.get("offre_url", "").strip()
    post.offre_conditions = formulaire.get("offre_conditions", "")


@app.post("/posts/{post_id}/modifier")
async def modifier_post(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.Post, post_id)
    if not post:
        return HTMLResponse("Post introuvable.", status_code=404)

    formulaire = await request.form()
    _appliquer_formulaire_post(post, formulaire)
    db.commit()

    return RedirectResponse(f"/posts/{post_id}", status_code=303)


@app.post("/posts/{post_id}/statut_rapide")
async def modifier_statut_rapide_post(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Validation/rejet/suppression rapide depuis la liste des posts d'une fiche
    (sans passer par la page de detail) : ne touche qu'au statut, et si
    valide, a la date de publication et au bouton d'appel a l'action - laisse
    tous les autres champs du post (texte, image...) intacts. SUPPRIME est un
    retrait logique (le post reste en base mais disparait de partout ou ca
    compte - calendrier, contexte IA...), jamais un post deja PUBLIE_LIVE.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.Post, post_id)
    if not post:
        return HTMLResponse("Post introuvable.", status_code=404)

    formulaire = await request.form()
    statut = formulaire.get("statut", "")
    if statut not in ("A_PUBLIER", "IGNORE", "SUPPRIME"):
        return HTMLResponse("Statut invalide.", status_code=400)
    if statut == "SUPPRIME" and post.statut == "PUBLIE_LIVE":
        return HTMLResponse("Un post deja publie ne peut pas etre supprime.", status_code=400)

    post.statut = statut
    if statut == "A_PUBLIER":
        date_prevue = formulaire.get("date_prevue", "")
        post.date_prevue = date.fromisoformat(date_prevue) if date_prevue.strip() else None
        post.heure_prevue = _heure_depuis_formulaire(formulaire)
        type_appel_action = formulaire.get("type_appel_action", "")
        post.type_appel_action = type_appel_action
        post.url_appel_action = (
            formulaire.get("url_appel_action", "").strip()
            if type_appel_action and type_appel_action != "CALL"
            else ""
        )
    db.commit()

    return RedirectResponse(f"/clients/{post.client_id}#post-{post_id}", status_code=303)


HOTES_IMAGES_AUTORISES_PROXY = {"lh3.googleusercontent.com"}
_hote_ovh = urlparse(ovh_upload.URL_PUBLIQUE_BASE).hostname if ovh_upload.URL_PUBLIQUE_BASE else None
if _hote_ovh:
    HOTES_IMAGES_AUTORISES_PROXY.add(_hote_ovh)


@app.get("/image_proxy")
def image_proxy(request: Request, url: str):
    """
    Relaie une image (fiche Google ou stockage OVH) en meme origine que la
    plateforme, pour permettre son dessin sur un <canvas> (outil de recadrage)
    sans etre bloque par les CORS du domaine d'origine.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    url_analysee = urlparse(url)
    if url_analysee.scheme not in ("http", "https") or url_analysee.hostname not in HOTES_IMAGES_AUTORISES_PROXY:
        return Response(status_code=400)

    try:
        reponse = requests.get(url, timeout=10)
        reponse.raise_for_status()
    except Exception:
        return Response(status_code=404)

    return Response(content=reponse.content, media_type=reponse.headers.get("Content-Type", "image/jpeg"))


def _redirection_apres_image_post(post: "models.Post", retour: str) -> RedirectResponse:
    """retour="client" : reste sur la fiche client (workflow de generation en masse) plutot que d'ouvrir le post."""
    if retour == "client":
        return RedirectResponse(f"/clients/{post.client_id}#post-{post.id}", status_code=303)
    return RedirectResponse(f"/posts/{post.id}", status_code=303)


@app.post("/posts/{post_id}/choisir_image_fiche")
def choisir_image_fiche_post(
    post_id: int, request: Request, image_url: str = Form(...), retour: str = Form("post"),
    db: Session = Depends(obtenir_session),
):
    """Reprend directement une photo deja presente sur la fiche Google du client, sans televersement ni generation IA."""
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.Post, post_id)
    if not post:
        return HTMLResponse("Post introuvable.", status_code=404)

    post.image_url = image_url
    db.commit()

    return _redirection_apres_image_post(post, retour)


@app.post("/posts/{post_id}/generer_image")
def generer_image_post(post_id: int, request: Request, retour: str = Form("post"), db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.Post, post_id)
    if not post:
        return HTMLResponse("Post introuvable.", status_code=404)

    if not post.prompt_image.strip():
        return _reponse_post_detail(request, db, post, erreur="Aucun prompt image renseigne pour ce post.", code=400)

    try:
        octets_image = gemini_images.generer_image(post.prompt_image)
        horodatage = datetime.now().strftime("%Y%m%d_%H%M%S")
        nom_fichier = f"post_{post.id}_{horodatage}.png"
        url_publique = ovh_upload.envoyer_octets(octets_image, nom_fichier)
    except Exception as erreur:
        return _reponse_post_detail(
            request, db, post, erreur=f"Erreur lors de la generation de l'image : {erreur}", code=500
        )

    post.image_url = url_publique
    db.commit()

    return _redirection_apres_image_post(post, retour)


@app.post("/posts/{post_id}/televerser_image")
def televerser_image_post(
    post_id: int, request: Request, fichier: UploadFile = File(...), retour: str = Form("post"),
    db: Session = Depends(obtenir_session),
):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.Post, post_id)
    if not post:
        return HTMLResponse("Post introuvable.", status_code=404)

    try:
        octets = fichier.file.read()
        extension = os.path.splitext(fichier.filename or "")[1] or ".jpg"
        horodatage = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        nom_fichier = f"post_{post.id}_{horodatage}{extension}"
        url_publique = ovh_upload.envoyer_octets(octets, nom_fichier)
    except Exception as erreur:
        return _reponse_post_detail(request, db, post, erreur=f"Erreur lors du televersement : {erreur}", code=500)

    post.image_url = url_publique
    db.commit()

    return _redirection_apres_image_post(post, retour)


@app.post("/posts/{post_id}/publier")
async def publier_post_route(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.Post, post_id)
    if not post:
        return HTMLResponse("Post introuvable.", status_code=404)

    # Le bouton "Publier maintenant" fait partie du meme formulaire que
    # "Enregistrer les modifications" (voir post_detail.html) : on applique
    # d'abord les champs du formulaire (ex. une photo choisie sur la fiche
    # mais pas encore enregistree) pour ne jamais publier un etat perime.
    # Le bouton « Publier maintenant sur toutes les fiches » d'un lot (posts_lot.html) appelle cette route SANS formulaire : appliquer un formulaire
    # vide effacait le titre, le texte, le type (Offre, Evenement), ses details et l'image de chaque post, que Google refusait ensuite.
    formulaire = await request.form()
    if "texte" in formulaire:
        _appliquer_formulaire_post(post, formulaire)
        db.commit()

    if not (post.texte or "").strip():
        return _reponse_post_detail(request, db, post, erreur="Le texte du post est vide : écrivez-le avant de publier.", code=400)
    if not post.client.account_id or not post.client.location_id:
        return _reponse_post_detail(request, db, post, erreur="Ce client n'a pas de fiche Google associee.", code=400)

    identifiants = google_oauth.obtenir_identifiants(db, post.client.compte_google_id)
    if not identifiants:
        return _reponse_post_detail(request, db, post, erreur="Google n'est pas connecte.", code=400)

    try:
        google_publish.publier_et_verifier(db, identifiants, post)
    except Exception as erreur:
        return _reponse_post_detail(request, db, post, erreur=f"Erreur lors de la publication : {erreur}", code=500)

    return RedirectResponse(f"/clients/{post.client_id}#post-{post_id}", status_code=303)


@app.post("/posts/{post_id}/programmer")
async def programmer_post_route(post_id: int, request: Request, db: Session = Depends(obtenir_session)):
    """
    Enregistre le formulaire de relecture et programme le post (statut
    A_PUBLIER) pour la date/heure choisies - aucun appel a Google ici, c'est
    la tache planifiee qui publiera reellement au moment venu (voir
    planificateur.verifier_et_publier_posts_programmes). Evite l'etape
    supplementaire de "valider" a nouveau depuis la liste des posts.
    """
    redirection = rediriger_si_non_connecte(request)
    if redirection:
        return redirection

    post = db.get(models.Post, post_id)
    if not post:
        return HTMLResponse("Post introuvable.", status_code=404)

    formulaire = await request.form()
    _appliquer_formulaire_post(post, formulaire)

    if not post.date_prevue:
        return _reponse_post_detail(
            request, db, post, erreur="Choisissez une date pour programmer ce post.", code=400
        )

    post.statut = "A_PUBLIER"
    db.commit()

    return RedirectResponse(f"/clients/{post.client_id}#post-{post_id}", status_code=303)
