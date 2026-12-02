# Fiche Locale — plateforme de Jonathan Hauët

Application FastAPI (`app/main.py`) déployée sur Railway : push sur `main` = mise en ligne. Clients, publication de posts Google / réseaux sociaux, suivi Google Ads et PagesJaunes (GoldUnion), page de suivi AssoRH pour Franck (`/assorh/<jeton>`, module `app/suivi_assorh.py`).

Maquettes de sites clients (décision de Jonathan, 30/11/2026) : servies en aperçu public non indexé sous `/maquettes/<nom>/` (module `app/maquettes.py`, fichiers statiques dans `app/maquettes/<nom>/`, bandeau « maquette » ajouté au vol). Ne pas modifier ces fichiers à la main : ils sont générés depuis le dépôt racine (`sites_clients/<nom>/construire.py`). Première maquette : `poncage-parquet-grenoble` (Stéphane Alcaraz).

Statistiques de Salvéo (décision de Jonathan, 02/12/2026) : page de chiffres Search Console pour Julien, gérant de Salvéo Forme & Détente (Loubens), sur le modèle de Que faire à Royan. Module `app/stats_salveo.py`, gabarit `stats_salveo.html`. Lien secret sans mot de passe `/salveo/<jeton>` (jeton calculé à partir de SECRET_KEY : changer SECRET_KEY change le lien), `/stats-salveo` pour Jonathan connecté (lien à copier, connexion du compte Google de Salvéo, séparée de celle de l'agence). Le vrai site est `salveo-forme-detente.fr` (avec deux tirets) ; `salveo-formedetente.fr` n'existe pas (vérifié le 02/12/2026). Test : `test_stats_salveo.py`.

## Travailler depuis plusieurs ordinateurs
Jonathan travaille sur son PC fixe, son portable et claude.ai/code. Dépôt privé github.com/jonathanhauet/fiche-locale.
- **Au début** : `git pull origin main`. **À la fin de chaque modification vérifiée** : commit sur `main` et `git push origin main`, sans branche ni pull request, sans demander. Si la session cloud est sur une branche `claude/…`, fusionner dans `main` et pousser `main`.
- Toute nouvelle règle ou décision de Jonathan est ajoutée à ce fichier : c'est la seule mémoire partagée entre les ordinateurs.
- Jamais de secret dans le dépôt (`.env`, clés d'API, mots de passe) : les valeurs de production sont dans les variables Railway.

## Travaux en attente
- Branche `brouillon-onglet-pubs` (non publiée) : onglet « Pubs » de la page GoldUnion des responsables (pubs Google Ads croisées avec la visibilité et la note). À terminer, tester puis fusionner dans `main`.

## Règles de Jonathan
- **Toujours répondre en français**, même pour une réponse courte ou après une capture d'écran.
- Une fois une modification vérifiée, pousser sur `main` (déploiement automatique sur Railway) sans redemander. Prévenir avant seulement si c'est risqué : migration de base, envois réels à des clients.
- Jamais de texte clair sur fond clair : un encart clair dans un bloc sombre fixe sa propre couleur de texte.
- Textes publics : pas de « certifié », « agréé », « officiel » (sauf vraie source d'État), « label », « garanti », superlatifs, promesses absolues, « avis vérifiés ».
- Ne jamais présenter le filtrage d'avis (review gating) comme une bonne pratique.
- **Motion design (décision du 01/12/2026)** : les vidéos ne doivent jamais « faire IA », on doit croire qu'un motion designer les a faites. Donc : montage en coupes franches avec une transition signature aux moments clés (mode « montage » par défaut), texte révélé ligne par ligne, fond en aplat avec une grande forme ton sur ton et un grain léger, ni halo, ni objets qui flottent, ni rebond élastique, ni barre de progression ; mises en valeur et icônes avec parcimonie ; écriture de concepteur-rédacteur (pas de « Découvrez », « Boostez », points d'exclamation ni emoji). Filet de sécurité : `adoucir_codes_ia` dans `claude_generation.py`.
- **Idées de vidéos motion design (décision du 01/12/2026)** : proposées d'après le site ET la fiche Google du client, faites en un clic ; tout sujet fait ou écarté est mémorisé par client (`ProfilVideoClient.sujets_deja`) et n'est plus jamais reproposé.
- **Retours de Jonathan sur la vidéo Nico Serrurerie (01/12/2026)** : le personnage illustré est jugé moche, il n'apparaît que si le modèle « Personnage animé » est choisi (jamais glissé par l'IA ni proposé dans les idées) ; pas de points en orbite autour du logo ; aucun objet ou image ne doit recouvrir un texte ; une agence sans couleurs reprend la charte de sa marque (fiche « Marque - Réseaux », voir `_client_meme_marque_avec_charte`).
- **Photos des posts IA (décision du 01/12/2026)** : chaque post généré par l'IA (une fiche ou plusieurs) reçoit par défaut la photo de SA fiche qui lui correspond le mieux (l'IA regarde les photos), une différente par post, jamais une photo des 10 derniers posts du client (`photos_posts.py`). Dans un brouillon sans image, la photo de la fiche suggérée est dépliée et les options de l'image IA sont repliées.
- **Image des posts générés (01/12/2026)** : choix à la génération sur la fiche client : photo de la fiche (par défaut), image créée par l'IA pour chaque post (fiches avec peu de photos ; créées depuis la page du client, une par une, jamais dans un travail invisible du serveur que les redémarrages couperaient) ou sans image.
- **Années dans les textes IA (01/12/2026)** : un événement du site déjà passé à la date de publication n'est jamais présenté comme à venir ; un post de fin d'année parle de l'année suivante (`consigne_annees` dans `claude_generation.py`).
- **Photos choisies pour une vidéo (02/12/2026)** : l'IA du scénario REGARDE les photos choisies et doit toutes les utiliser ; une photo oubliée est ajoutée automatiquement (`ajouter_photos_oubliees`). Les titres ne doivent jamais être rognés (queues des g, p, q, y) : le masque d'apparition couvre toute la lettre.
- **Recadrage des photos (02/12/2026)** : une photo recadrée ne doit jamais perdre la tête de la personne : l'IA du scénario indique le point du sujet de chaque photo (`focales`), le moteur recadre autour (`recadrer(..., focale=...)`, par défaut un peu au-dessus du centre). Un extrait vidéo importé qui n'est plus sur le serveur (gardé 6 h, perdu à chaque mise à jour) est signalé avant de générer, jamais remplacé en silence par un mot.
- **Musique des vidéos (02/12/2026)** : l'étape 5 du motion design propose trois choix lisibles : pas de musique, une musique de la bibliothèque (liste avec écoute, import d'un fichier MP3/M4A/WAV sans quitter la page via `/musiques/importer`) ou une musique créée par l'IA en 3 étapes numérotées (proposer, composer, utiliser). Une ligne « Musique retenue » dit toujours ce qui sera utilisé ; le tempo est replié en réglage avancé, le volume de la musique n'apparaît que si une musique est choisie.

## Tests
Les tests ne sont **pas** dans ce dépôt : ils sont dans `tests_plateforme/` du dépôt racine jonathanhauet/cc-fiche-locale (dossier `CC Fiche Locale`, dont ce projet est le sous-dossier `plateforme_web`).
- Sur le PC : depuis `tests_plateforme/`, `python suite_ciblee.py "message" fichier1 fichier2…` (tests concernés + fumée, puis commit et push si tout passe). `TOUT=1` pour les gros changements. Ne jamais modifier un fichier suivi pendant qu'une suite tourne.
- En session cloud, ces tests ne sont pas disponibles : se limiter aux petits changements sûrs, vérifier au moins que l'application s'importe (`python -c "import app.main"` avec une SECRET_KEY de test), et le dire à Jonathan.
