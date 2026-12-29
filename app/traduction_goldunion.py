"""
Versions italienne et espagnole de la page des responsables GoldUnion (espaces Italie et Espagne) : la page est rendue en francais puis traduite a l'envoi,
morceau par morceau, avec un dictionnaire par langue : l'italien ci-dessous, l'espagnol dans traduction_goldunion_es, memes cles (aucun appel a une IA, aucun cout, toujours la meme traduction).

On ne traduit que ce qui s'affiche : le texte entre les balises, quelques attributs (title, placeholder, aria-label, alt, value des boutons) et, dans les
scripts, les chaines qui contiennent une phrase (jamais un identifiant seul comme "avis", qui sert de code). Les morceaux les plus longs passent en premier
et un mot n'est remplace qu'entier (pas au milieu d'un autre mot ni d'un nom de classe CSS comme « gu-avis »).
"""

import re

from .traduction_goldunion_es import CODE_JS_ES, MOTIFS_ES, TRADUCTIONS_ES

# Phrases et mots : francais -> italien. Les morceaux correspondent au decoupage de la page (le texte coupe par les valeurs inserees).
TRADUCTIONS_IT = {
    # ---------------------------------------------------------------- en-tete, onglets, tuiles
    "Suivi des agences GoldUnion": "Monitoraggio delle agenzie GoldUnion",
    "Italie": "Italia",
    "Espagne": "Spagna",
    "État de la fiche Google de chaque agence, coordonnées, horaires, fermetures prévues, page agence du site, avis et positionnement sur Google.":
        "Stato della scheda Google di ogni agenzia, recapiti, orari, chiusure previste, pagina dell'agenzia sul sito, recensioni e posizionamento su Google.",
    "Fiches et avis relus le": "Schede e recensioni aggiornate il",
    "positions mesurées le": "posizioni misurate il",
    "🔒 Se déconnecter": "🔒 Esci",
    "📍 Visibilité": "📍 Visibilità",
    "★ Avis": "★ Recensioni",
    "📉 Évolution": "📉 Andamento",
    "Toutes les infos": "Tutte le informazioni",
    "agences suivies": "agenzie monitorate",
    "agences à surveiller": "agenzie da tenere d'occhio",
    "avec des avis sans réponse": "con recensioni senza risposta",
    "visibilité en baisse": "visibilità in calo",
    "fiches Google validées": "schede Google verificate",
    "pages agence à vérifier": "pagine agenzia da controllare",
    "Visibilité sur Google : répartition des agences": "Visibilità su Google: distribuzione delle agenzie",
    "Part des points mesurés autour de l'agence où elle figure dans le top 3. Cliquez sur un palier pour ne voir que ces agences.":
        "Quota dei punti misurati intorno all'agenzia in cui compare nei primi 3 risultati. Clicca su una fascia per vedere solo quelle agenzie.",
    "Pas mesurées": "Non misurate",
    "agence": "agenzia",
    "agences": "agenzie",
    # ---------------------------------------------------------------- avis
    "Avis : répartition des agences par moyenne sur la période": "Recensioni: distribuzione delle agenzie per media nel periodo",
    "Moyenne des notes reçues pendant la période choisie. Cliquez sur un palier pour ne voir que ces agences.":
        "Media dei voti ricevuti nel periodo scelto. Clicca su una fascia per vedere solo quelle agenzie.",
    "Les chiffres tiennent compte des filtres. Avis négatifs : 1 à 3 étoiles. Période précédente : même durée, juste avant.":
        "I numeri tengono conto dei filtri. Recensioni negative: da 1 a 3 stelle. Periodo precedente: stessa durata, subito prima.",
    "Avis au total (tout historique)": "Recensioni totali (da sempre)",
    "Moyenne globale (tout historique)": "Media complessiva (da sempre)",
    "Avis reçus (période)": "Recensioni ricevute (periodo)",
    "Avis négatifs (1-3 étoiles)": "Recensioni negative (1-3 stelle)",
    "Avis positifs (4-5 étoiles)": "Recensioni positive (4-5 stelle)",
    "Avis (période)": "Recensioni (periodo)",
    "Moyenne (période)": "Media (periodo)",
    "Réponses (état actuel)": "Risposte (situazione attuale)",
    "Total (historique)": "Totale (da sempre)",
    "Note globale": "Voto complessivo",
    "Sur la période": "Nel periodo",
    "Aucun avis sur la période": "Nessuna recensione nel periodo",
    "Aucun avis reçu": "Nessuna recensione ricevuta",
    "Aucun avis": "Nessuna recensione",
    "Avis négatifs": "Recensioni negative",
    "Négatifs": "Negative",
    "Positifs": "Positive",
    "Sans réponse": "Senza risposta",
    "sans réponse": "senza risposta",
    "Tout est répondu": "Tutte con risposta",
    "Avis sans réponse (60 j)": "Recensioni senza risposta (60 g)",
    "Avis négatif sans réponse (90 j)": "Recensione negativa senza risposta (90 g)",
    "Avis négatif sans réponse": "Recensione negativa senza risposta",
    "avis sans réponse": "recensioni senza risposta",
    "avis négatifs": "recensioni negative",
    "avis négatif": "recensione negativa",
    "Note en baisse vs période précédente": "Voto in calo rispetto al periodo precedente",
    "Note en baisse": "Voto in calo",
    "Sous la moyenne du réseau (−0,5)": "Sotto la media della rete (−0,5)",
    "À surveiller (avis)": "Da tenere d'occhio (recensioni)",
    "4,8 et plus": "4,8 e oltre",
    "Moins de 4,0": "Meno di 4,0",
    "Évolution du nombre d'avis par": "Andamento del numero di recensioni per",
    "Évolution du nombre d'avis": "Andamento del numero di recensioni",
    "⭐ Évolution de la note": "⭐ Andamento del voto",
    "Pas de comparaison possible (aucun avis sur la période précédente).": "Nessun confronto possibile (nessuna recensione nel periodo precedente).",
    "🏆 Top 3 — meilleure note": "🏆 Top 3 — voto migliore",
    "🔥 Top 3 — plus actives": "🔥 Top 3 — più attive",
    "Aucune agence avec le détail des avis pour l'instant.": "Per ora nessuna agenzia con il dettaglio delle recensioni.",
    "nettement sous la moyenne :": "nettamente sotto la media:",
    "sans avis sur la période :": "senza recensioni nel periodo:",
    "sans réponse sur la période.": "senza risposta nel periodo.",
    "période précédente : du": "periodo precedente: dal",
    "sera disponible après la prochaine relecture des fiches (chaque nuit, ou depuis la page de gestion).":
        "sarà disponibile dopo il prossimo aggiornamento delle schede (ogni notte, o dalla pagina di gestione).",
    "nouveau": "nuova",
    "nouveaux": "nuove",
    "avis": "recensioni",
    "Avis": "Recensioni",
    "12 mois": "12 mesi",
    "3 mois": "3 mesi",
    "30 jours": "30 giorni",
    "Analyse": "Analisi",
    # ---------------------------------------------------------------- filtres, tri, recherche
    "Filtres": "Filtri",
    "Fiche Google": "Scheda Google",
    "Ouverture": "Apertura",
    "Ouverte depuis moins de": "Aperta da meno di",
    "Groupe :": "Gruppo:",
    "Effacer les filtres": "Cancella i filtri",
    "Plusieurs cases d'une même rubrique : l'une": "Più caselle della stessa sezione: l'una",
    "l'autre. Cases de rubriques différentes :": "l'altra. Caselle di sezioni diverse:",
    "les conditions à la fois.": "le condizioni insieme.",
    "Rechercher une agence ou une ville…": "Cerca un'agenzia o una città…",
    "Trier : à surveiller d'abord": "Ordina: prima quelle da tenere d'occhio",
    "Trier : visibilité la plus faible": "Ordina: visibilità più bassa",
    "Trier : plus forte baisse de visibilité": "Ordina: calo di visibilità più forte",
    "Trier : ordre alphabétique": "Ordina: ordine alfabetico",
    "Trier : avis sans réponse": "Ordina: recensioni senza risposta",
    "Trier : moyenne de la période la plus basse": "Ordina: media del periodo più bassa",
    "Trier : note globale la plus basse": "Ordina: voto complessivo più basso",
    "Trier : plus d'avis au total": "Ordina: più recensioni in totale",
    "Trier : plus d'avis négatifs (période)": "Ordina: più recensioni negative (periodo)",
    "Trier : plus d'avis sur la période": "Ordina: più recensioni nel periodo",
    "Trier : plus forte baisse de la note": "Ordina: calo del voto più forte",
    "Trier : plus forte baisse d'abord": "Ordina: prima il calo più forte",
    "Trier : plus forte hausse d'abord": "Ordina: prima l'aumento più forte",
    "Trier : baisse la plus ancienne": "Ordina: calo più vecchio",
    "Trier : plus gros volume": "Ordina: volume maggiore",
    "Trier": "Ordina",
    "Vue": "Vista",
    "⬇ Télécharger en Excel": "⬇ Scarica in Excel",
    "Aucune agence à afficher pour l'instant.": "Per ora nessuna agenzia da mostrare.",
    "toutes": "tutte",
    # ---------------------------------------------------------------- tableau
    "Agence": "Agenzia",
    "Alertes": "Avvisi",
    "Coordonnées et horaires": "Recapiti e orari",
    "Fiche Google et site": "Scheda Google e sito",
    "Ouverture et fermetures": "Apertura e chiusure",
    "Positionnement naturel": "Posizionamento organico",
    "Visibilité (top 3)": "Visibilità (top 3)",
    "Maps · mois dernier": "Maps · mese scorso",
    "Mois dernier": "Mese scorso",
    "Classement par agence": "Classifica per agenzia",
    "Dernière relecture de la fiche, des avis et du site": "Ultimo aggiornamento della scheda, delle recensioni e del sito",
    "Relue le": "Aggiornata il",
    "Pas encore lue": "Non ancora letta",
    "Pas encore mesuré": "Non ancora misurato",
    "Non mesuré (autre pays)": "Non misurato (altro paese)",
    "Non mesurée": "Non misurata",
    "Non mesuré": "Non misurato",
    "Première mesure : l'évolution apparaîtra le mois prochain": "Prima misurazione: l'andamento comparirà il mese prossimo",
    "Depuis le mois dernier :": "Rispetto al mese scorso:",
    "＝ stable": "＝ stabile",
    "Rien à signaler": "Niente da segnalare",
    "À surveiller": "Da tenere d'occhio",
    "À vérifier à la main": "Da verificare a mano",
    "Certaines données n'ont pas pu être relues cette nuit.": "Alcuni dati non sono stati aggiornati stanotte.",
    "La fiche n'a pas pu être lue lors de la dernière relecture (accès Google à vérifier).":
        "La scheda non è stata letta durante l'ultimo aggiornamento (accesso Google da verificare).",
    "Pas de téléphone sur la fiche": "Nessun telefono sulla scheda",
    "Horaires non renseignés": "Orari non indicati",
    "Aucune fermeture prévue": "Nessuna chiusura prevista",
    "Date d'ouverture non renseignée": "Data di apertura non indicata",
    "Date d'ouverture inconnue": "Data di apertura sconosciuta",
    "Date d'ouverture": "Data di apertura",
    "Ouverte depuis le": "Aperta dal",
    "Ouverte le": "Aperta il",
    "Récente": "Recente",
    "Plus de 2 ans": "Più di 2 anni",
    "mois : il est normal qu'elle soit encore peu positionnée": "mesi: è normale che sia ancora poco posizionata",
    "Page agence :": "Pagina agenzia:",
    "Aucun site": "Nessun sito",
    "En ligne": "Online",
    "En erreur": "In errore",
    "Sans la ville": "Senza la città",
    "Illisible": "Illeggibile",
    "Créée": "Creata",
    "Validée": "Verificata",
    "Non validée": "Non verificata",
    "Non reliée": "Non collegata",
    "Voir sur Google Maps": "Vedi su Google Maps",
    "Voir les cartes": "Vedi le mappe",
    # plan d'action, carte des agences, « Qui domine la zone » (29/12/2026)
    "Plan d'action du réseau": "Piano d'azione della rete",
    "Plan d'action": "Piano d'azione",
    "Nombre d'agences concernées par chaque action. Cliquez sur une action pour voir ces agences.": "Numero di agenzie interessate da ogni azione. Clicca su un'azione per vedere queste agenzie.",
    "Répondre aux avis négatifs": "Rispondere alle recensioni negative",
    "1 ou 2 étoiles, reçus depuis moins de 90 jours": "1 o 2 stelle, ricevute da meno di 90 giorni",
    "Répondre aux avis récents": "Rispondere alle recensioni recenti",
    "Sans réponse, reçus depuis moins de 60 jours": "Senza risposta, ricevute da meno di 60 giorni",
    "Comprendre une baisse de visibilité": "Capire un calo di visibilità",
    "10 points de moins ou plus en un mois": "Almeno 10 punti in meno in un mese",
    "Renforcer la visibilité": "Rafforzare la visibilità",
    "25 % des points ou moins dans le top 3": "Al massimo il 25 % dei punti nei primi 3",
    "Surveiller une note en baisse": "Tenere d'occhio un voto in calo",
    "Note plus basse que le mois dernier": "Voto più basso rispetto al mese scorso",
    "Relancer la demande d'avis": "Rilanciare la richiesta di recensioni",
    "Aucun nouvel avis depuis 30 jours": "Nessuna nuova recensione da 30 giorni",
    "Corriger la page de l'agence": "Correggere la pagina dell'agenzia",
    "Page en erreur, sans la ville ou absente de la fiche": "Pagina in errore, senza la città o assente dalla scheda",
    "Compléter la fiche": "Completare la scheda",
    "Horaires ou téléphone manquants": "Orari o telefono mancanti",
    "Relier ou valider la fiche": "Collegare o verificare la scheda",
    "Fiche non reliée, illisible ou non validée": "Scheda non collegata, illeggibile o non verificata",
    "Confirmer la réouverture": "Confermare la riapertura",
    "Agences fermées temporairement sur Google, mises à part": "Agenzie chiuse temporaneamente su Google, considerate a parte",
    "Carte des agences": "Mappa delle agenzie",
    "Chaque point est une agence, colorée selon sa présence dans le top 3. Cliquez sur un point pour ouvrir son détail. La carte suit les filtres.": "Ogni punto è un'agenzia, colorata secondo la sua presenza nei primi 3. Clicca su un punto per aprire il dettaglio. La mappa segue i filtri.",
    "Voir les cartes et les concurrents": "Vedi le mappe e i concorrenti",
    "Qui domine la zone": "Chi domina la zona",
    "Le classement n'a pas pu être chargé. Refermez puis rouvrez ce détail.": "Non è stato possibile caricare la classifica. Chiudi e riapri questo dettaglio.",
    "Le classement des concurrents arrivera avec la prochaine mesure des positions.": "La classifica dei concorrenti arriverà con la prossima misurazione delle posizioni.",
    "Part des points mesurés où chaque fiche est dans le top 3 de Google Maps, toutes recherches confondues.": "Quota dei punti misurati in cui ogni scheda è nei primi 3 di Google Maps, per tutte le ricerche insieme.",
    "Sous chaque nom : la note, puis le nombre d'avis Google.": "Sotto ogni nome: il voto, poi il numero di recensioni Google.",
    "Voir aussi :": "Vedi anche:",
    "Revenir à la vue d'ensemble": "Torna alla vista generale",
    "Visibilité non mesurée": "Visibilità non misurata",
    "Fermée temporairement sur Google": "Chiusa temporaneamente su Google",
    "Voir le détail": "Vedi il dettaglio",
    "Survolez pour agrandir": "Passa sopra per ingrandire",
    "Recherche affichée sur la carte": "Ricerca mostrata sulla mappa",
    "des points dans le top 3": "dei punti nel top 3",
    "en top 3": "nel top 3",
    "Top 10 :": "Top 10:",
    "points,": "punti,",
    "km d'écart": "km di distanza",
    "dernière mesure des positions": "ultima misurazione delle posizioni",
    "dernière mesure en erreur :": "ultima misurazione in errore:",
    "positions le": "posizioni il",
    "note": "voto",
    "appels": "chiamate",
    "itinéraires": "indicazioni stradali",
    "vues": "visualizzazioni",
    "sur 30 jours": "su 30 giorni",
    "Cliquez sur une brique (ou un chiffre de la carte) pour voir les concurrents classés devant l'agence · Nord en haut ·":
        "Clicca su un riquadro (o su un numero della mappa) per vedere i concorrenti posizionati davanti all'agenzia · Nord in alto ·",
    "Concurrents classés devant l'agence,": "Concorrenti posizionati davanti all'agenzia,",
    "Aucun concurrent relevé à ce point.": "Nessun concorrente rilevato in questo punto.",
    "Aucune fiche devant l'agence : elle est première à cet endroit. 🎉": "Nessuna scheda davanti all'agenzia: è prima in questo punto. 🎉",
    "Les concurrents ne sont pas encore enregistrés pour cette agence : ils seront disponibles après la prochaine mesure des positions.":
        "I concorrenti non sono ancora registrati per questa agenzia: saranno disponibili dopo la prossima misurazione delle posizioni.",
    "Le détail n'a pas pu être chargé. Réessayez dans un instant.": "Impossibile caricare il dettaglio. Riprova tra un momento.",
    "Ouvrir la fiche Google de ce concurrent": "Apri la scheda Google di questo concorrente",
    "Fiche sans nom": "Scheda senza nome",
    "(l'agence)": "(l'agenzia)",
    "au centre (adresse de l'agence)": "al centro (indirizzo dell'agenzia)",
    "à l'adresse de l'agence": "all'indirizzo dell'agenzia",
    "hors des premiers résultats": "fuori dai primi risultati",
    "» : l'agence est": "»: l'agenzia è",
    "affichée": "mostrata",
    "Positionnement : pour chaque recherche suivie (": "Posizionamento: per ogni ricerca monitorata (",
    ") complétée par la ville de l'agence, la position de l'agence dans Google Maps est relevée en plusieurs points autour d'elle. La visibilité est la part de ces points où l'agence figure parmi les 3 premières fiches ; elle est remesurée une fois par mois et comparée au mois précédent. Avis : les nouveaux avis et ceux sans réponse sont comptés sur les 50 avis les plus récents. Les indicateurs Maps couvrent le dernier mois complet. Les pubs Google et Meta ne figurent pas ici.":
        ") completata con la città dell'agenzia, la posizione dell'agenzia su Google Maps viene rilevata in più punti intorno a essa. La visibilità è la quota di questi punti in cui l'agenzia compare tra le prime 3 schede; viene rimisurata una volta al mese e confrontata con il mese precedente. Recensioni: le nuove recensioni e quelle senza risposta sono contate sulle 50 recensioni più recenti. Gli indicatori Maps coprono l'ultimo mese completo. Gli annunci Google e Meta non compaiono qui.",
    # ---------------------------------------------------------------- statuts et alertes calcules
    "Fiche validée": "Scheda verificata",
    "Fiche non validée (pas de contrôle du propriétaire)": "Scheda non verificata (nessun controllo del proprietario)",
    "Fiche non validée": "Scheda non verificata",
    "Fiche non reliée": "Scheda non collegata",
    "Fiche illisible": "Scheda illeggibile",
    "Ouverte": "Aperta",
    "Fermée temporairement": "Chiusa temporaneamente",
    "Fermée définitivement": "Chiusa definitivamente",
    "Statut d'ouverture non renseigné": "Stato di apertura non indicato",
    "Statut non renseigné": "Stato non indicato",
    "Fermé": "Chiuso",
    "Absente du top 10": "Assente dalla top 10",
    "Hors du bon groupe": "Fuori dal gruppo corretto",
    "Page agence en erreur": "Pagina agenzia in errore",
    "Page agence sans la ville": "Pagina agenzia senza la città",
    "Pas de site sur la fiche": "Nessun sito sulla scheda",
    "Visibilité en baisse": "Visibilità in calo",
    "Adresse non publique": "Indirizzo non pubblico",
    "Aucun site renseigné sur la fiche": "Nessun sito indicato sulla scheda",
    "Page construite par JavaScript : à vérifier à la main": "Pagina costruita con JavaScript: da verificare a mano",
    "Site injoignable": "Sito irraggiungibile",
    "Trop de redirections": "Troppi reindirizzamenti",
    "La page ne mentionne pas": "La pagina non menziona",
    "La page répond": "La pagina risponde",
    "Doublon signalé par Google": "Duplicato segnalato da Google",
    "Fiche fermée temporairement": "Scheda chiusa temporaneamente",
    "Fiche marquée définitivement fermée": "Scheda segnata come chiusa definitivamente",
    "Fiche suspendue (non conforme aux règles de Google)": "Scheda sospesa (non conforme alle regole di Google)",
    "Informations modifiées par Google": "Informazioni modificate da Google",
    "Modifications en attente de validation": "Modifiche in attesa di convalida",
    # ---------------------------------------------------------------- onglet Evolution
    "Comment lire cet onglet ?": "Come leggere questa scheda?",
    "Chaque ligne est une fiche Google. La courbe montre ses": "Ogni riga è una scheda Google. La curva mostra le sue",
    "= fois où la fiche s'est affichée sur Google (Recherche et Maps, ordinateur et mobile).": "= volte in cui la scheda è comparsa su Google (Ricerca e Maps, computer e mobile).",
    "= actions faites depuis la fiche.": "= azioni compiute dalla scheda.",
    "La colonne « Baisse depuis » donne la": "La colonna « Calo dal » indica la",
    "semaine où la baisse commence probablement": "settimana in cui il calo inizia probabilmente",
    "(estimation à vérifier sur la courbe). Un pourcentage calculé sur trop peu de vues est grisé : il ne veut rien dire.":
        "(stima da verificare sulla curva). Una percentuale calcolata su troppe poche visualizzazioni è in grigio: non significa nulla.",
    "Cliquez sur une ligne pour voir la courbe en grand, le détail des chiffres, le rang sur « rachat or / compro oro / compra oro », et les alertes ou modifications de la fiche.":
        "Clicca su una riga per vedere la curva in grande, il dettaglio dei numeri, la posizione su « rachat or / compro oro / compra oro » e gli avvisi o le modifiche della scheda.",
    "Les statistiques de Google ont quelques jours de retard : la dernière semaine affichée est la dernière semaine complète.":
        "Le statistiche di Google hanno qualche giorno di ritardo: l'ultima settimana mostrata è l'ultima settimana completa.",
    "13 dernières semaines": "ultime 13 settimane",
    "13 semaines précédentes": "13 settimane precedenti",
    "13 précédentes": "13 precedenti",
    "(environ 3 mois), comparées aux": "(circa 3 mesi), confrontate con le",
    "; la zone bleutée marque les": "; la zona azzurra indica le",
    "dernières semaines": "ultime settimane",
    "Seulement les fiches en baisse de": "Solo le schede in calo di",
    "% ou plus": "% o più",
    "Tous les pays": "Tutti i paesi",
    "Pays": "Paese",
    "Indicateur : vues": "Indicatore: visualizzazioni",
    "Indicateur : appels": "Indicatore: chiamate",
    "Indicateur : itinéraires": "Indicatore: indicazioni stradali",
    "Indicateur : clics vers le site": "Indicatore: clic verso il sito",
    "Indicateur": "Indicatore",
    "Baisse depuis": "Calo dal",
    "Courbe (hebdomadaire)": "Curva (settimanale)",
    "Rang · alertes": "Posizione · avvisi",
    "Vues": "Visualizzazioni",
    "Appels": "Chiamate",
    "Itinéraires": "Indicazioni stradali",
    "Clics site": "Clic sul sito",
    "clics site": "clic sul sito",
    "Évolution": "Andamento",
    "Passez la souris sur la courbe pour lire une semaine.": "Passa il mouse sulla curva per leggere una settimana.",
    "Semaine du": "Settimana del",
    "semaine du": "settimana del",
    "par semaine · zone bleutée : les 13 dernières semaines": "a settimana · zona azzurra: le ultime 13 settimane",
    "Trop peu de données pour que ce pourcentage ait un sens": "Troppo pochi dati perché questa percentuale abbia senso",
    "fiche(s) affichée(s)": "scheda/e mostrata/e",
    "fiches affichées": "schede mostrate",
    "fiches avec une alerte (suspension, validation, modification…)": "schede con un avviso (sospensione, verifica, modifica…)",
    "fiches en baisse de": "schede in calo di",
    "cumulées, 13 dernières semaines contre les 13 précédentes": "cumulate, ultime 13 settimane contro le 13 precedenti",
    "% de vues en moins en moyenne depuis).": "% di visualizzazioni in meno in media da allora).",
    "agence(s) suivie(s) n'ont pas encore de statistiques (relevé à lancer dans l'analyse de la baisse) ; elles ne figurent pas ici.":
        "agenzia/e monitorata/e non hanno ancora statistiche (rilevazione da avviare nell'analisi del calo); non compaiono qui.",
    "État de la fiche": "Stato della scheda",
    "Rang sur les requêtes clés": "Posizione sulle ricerche chiave",
    "Modifications constatées": "Modifiche rilevate",
    "Réponses des IA": "Risposte delle IA",
    "Statistiques des fiches": "Statistiche delle schede",
    "État des fiches": "Stato delle schede",
    "Mode IA de Google": "Modalità IA di Google",
    "hors des résultats": "fuori dai risultati",
    "hors résultats": "fuori risultati",
    "hors top 3": "fuori top 3",
    # ---------------------------------------------------------------- page du mot de passe
    "Accès réservé. Saisissez le mot de passe qui vous a été communiqué.": "Accesso riservato. Inserisci la password che ti è stata comunicata.",
    "Mot de passe": "Password",
    "Accéder à la page": "Accedi alla pagina",
    "Trop de tentatives. Réessayez dans quelques minutes.": "Troppi tentativi. Riprova tra qualche minuto.",
    "Mot de passe incorrect.": "Password errata.",
    # ---------------------------------------------------------------- jours (horaires)
    "Lun": "Lun", "Mar": "Mar", "Mer": "Mer", "Jeu": "Gio", "Ven": "Ven", "Sam": "Sab", "Dim": "Dom",
    "mois": "mesi",
    "jusqu'au": "fino al",
}

TRADUCTIONS_IT.update({
    "Du": "Dal", "Au": "Al", "ou": "o",
    "vs période précédente": "rispetto al periodo precedente",
    "📈 Tendance (volume)": "📈 Tendenza (volume)",
    "Toutes les recherches": "Tutte le ricerche",
    "(peu de données)": "(pochi dati)",
    "Rang pas encore mesuré.": "Posizione non ancora misurata.",
    "Aucune modification constatée depuis la première lecture.": "Nessuna modifica rilevata dalla prima lettura.",
    "Les chiffres": "I numeri",
    "13 dernières sem.": "ultime 13 sett.",
    "Statistiques lues le": "Statistiche lette il",
    "Aucune fiche ne correspond.": "Nessuna scheda corrisponde.",
    "Rien à signaler sur la fiche": "Niente da segnalare sulla scheda",
    "Baisse probable depuis la semaine du": "Calo probabile dalla settimana del",
})

# Morceaux exacts du code des scripts ou le francais est accorde par le code (pluriels) : remplaces tels quels, avant la traduction des phrases.
CODE_JS_IT = [
    ('${n} jour${n > 1 ? "s" : ""} · période précédente : du ${', '${n} giorn${n > 1 ? "i" : "o"} · periodo precedente: dal ${'),
    ('")} au ${finPrec', '")} al ${finPrec'),
    ('agence${visibles.length > 1 ? "s" : ""} affichée${visibles.length > 1 ? "s" : ""}', 'agenzi${visibles.length > 1 ? "e" : "a"} mostrat${visibles.length > 1 ? "e" : "a"}'),
    ('avis négatif${negSansRep > 1 ? "s" : ""} sans réponse sur la période.', 'recension${negSansRep > 1 ? "i negative" : "e negativa"} senza risposta nel periodo.'),
    ('agence${sousMoyenne.length > 1 ? "s" : ""} nettement sous la moyenne :', 'agenzi${sousMoyenne.length > 1 ? "e" : "a"} nettamente sotto la media:'),
    ('agence${sansAvis.length > 1 ? "s" : ""} sans avis sur la période :', 'agenzi${sansAvis.length > 1 ? "e" : "a"} senza recensioni nel periodo:'),
    (', et ${sansAvis.length - 10} autre${sansAvis.length - 10 > 1 ? "s" : ""}', ', e altre ${sansAvis.length - 10}'),
    (' (${c.v} avis)', ' (${c.v} recensioni)'),
    (': ${j.total} avis</title>', ': ${j.total} recensioni</title>'),
    ('(${x.total} avis)', '(${x.total} recensioni)'),
    ('`${x.total} avis`', '`${x.total} recensioni`'),
    ('(${prec.length} avis)', '(${prec.length} recensioni)'),
]

# Formules avec un nombre ou une periode variable
MOTIFS_IT = [
    (re.compile(r"(\d{2}/\d{2}/\d{4}) à (\d{1,2}[:h]\d{2})"), r"\1 alle \2"),
    (re.compile(r"Récente \(moins de (\d+) mois\)"), r"Recente (meno di \1 mesi)"),
    (re.compile(r"(\d+) mois à 2 ans"), r"Da \1 mesi a 2 anni"),
    (re.compile(r"Moins de 2 ans"), "Meno di 2 anni"),
    (re.compile(r"(?<![\w:])(\d{1,2})h(\d{2})(?![\w])"), r"\1:\2"),          # 9h30 -> 9:30 (horaires)
    (re.compile(r"(?<![\w:])(\d{1,2})h(?![\w])"), r"\1:00"),                 # 9h -> 9:00
]

_LETTRE = r"[\w\-]"


def _motif(dictionnaire: dict) -> re.Pattern:
    cles = sorted(dictionnaire, key=len, reverse=True)
    return re.compile("|".join(rf"(?<!{_LETTRE}){re.escape(c)}(?!{_LETTRE})" if re.match(r"\w", c[-1]) and re.match(r"\w", c[0])
                               else rf"(?<!{_LETTRE}){re.escape(c)}" if re.match(r"\w", c[0])
                               else rf"{re.escape(c)}(?!{_LETTRE})" if re.match(r"\w", c[-1]) else re.escape(c) for c in cles))


# Dans les scripts : seulement les phrases (plusieurs mots, accent ou ponctuation), jamais un mot simple comme "avis" ou "note", qui peut etre du code
# (une valeur comparee, un nom de classe, un attribut data-vue="avis" dans un morceau de HTML).
# Dans le code, la traduction prend l'apostrophe typographique (’) : elle ne ferme jamais une chaine '...' du script. Une phrase ecrite avec \' dans une
# chaine entre apostrophes (« n\'ont pas ») est aussi reconnue.
def _preparer(traductions: dict, code_js: list, motifs: list) -> dict:
    phrases = {fr: t.replace("'", "’") for fr, t in traductions.items() if not re.fullmatch(r"[A-Za-z]+", fr)}
    phrases.update({fr.replace("'", "\\'"): t for fr, t in list(phrases.items()) if "'" in fr})
    return {"traductions": traductions, "motif": _motif(traductions), "phrases": phrases, "motif_phrases": _motif(phrases), "code_js": code_js, "motifs": motifs}


LANGUES = {"it": _preparer(TRADUCTIONS_IT, CODE_JS_IT, MOTIFS_IT), "es": _preparer(TRADUCTIONS_ES, CODE_JS_ES, MOTIFS_ES)}
# Noms des pays dans les donnees de l'onglet Evolution ("ES": "Espagne") : un mot simple, donc hors des phrases ci-dessus.
_MOTIF_NOM_PAYS = re.compile(r'("(?:IT|ES)":\s*")(Italie|Espagne)(")')


def traduire_texte(texte: str, langue: str = "it") -> str:
    """Traduit un morceau de texte affiche (en un seul passage : une traduction n'est jamais retraduite)."""
    if langue not in LANGUES or not texte or not texte.strip():
        return texte
    regles = LANGUES[langue]
    texte = texte.replace("&#39;", "'").replace("&#x27;", "'")             # apostrophes des valeurs inserees par le serveur (sans danger dans du texte)
    texte = re.sub(r"[ \t]*\n\s*", " ", texte)                              # une phrase du gabarit ecrite sur plusieurs lignes (meme rendu dans la page)
    for motif, remplacement in regles["motifs"]:
        texte = motif.sub(remplacement, texte)
    return regles["motif"].sub(lambda m: regles["traductions"][m.group(0)], texte)


def _traduire_script(code: str, langue: str = "it") -> str:
    """
    Script de la page : d'abord les morceaux de code exacts (pluriels), puis les phrases (voir _preparer) partout dans le code, chaines imbriquees comprises
    (une phrase francaise avec espace ou accent n'est jamais un identifiant ; les mots simples comme "avis" ne sont pas touches).
    """
    regles = LANGUES[langue]
    for francais, traduit in regles["code_js"]:
        code = code.replace(francais, traduit.replace("'", "’"))
    code = _MOTIF_NOM_PAYS.sub(lambda x: x.group(1) + regles["traductions"][x.group(2)] + x.group(3), code)
    return regles["motif_phrases"].sub(lambda x: regles["phrases"][x.group(0)], code)


_ATTRIBUTS = re.compile(r'(\s(?:title|placeholder|aria-label|alt)=")([^"]*)(")')


def traduire_page(html: str, langue: str = "it") -> str:
    """Page HTML complete -> meme page dans la langue demandee (texte, attributs visibles, chaines des scripts). Le style et le code restent intacts."""
    if langue not in LANGUES:
        return html
    morceaux = re.split(r"(?is)(<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>|<[^>]+>)", html)
    sortie = []
    for morceau in morceaux:
        if not morceau:
            continue
        bas = morceau[:7].lower()
        if bas.startswith("<script"):
            ouverture = morceau.index(">") + 1
            fin = morceau.lower().rindex("</script>")
            sortie.append(morceau[:ouverture] + _traduire_script(morceau[ouverture:fin], langue) + morceau[fin:])
        elif bas.startswith("<style"):
            sortie.append(morceau)
        elif morceau.startswith("<"):
            if morceau.lower().startswith("<html"):
                morceau = re.sub(r'\slang="fr"', f' lang="{langue}"', morceau)
            sortie.append(_ATTRIBUTS.sub(lambda m: m.group(1) + traduire_texte(m.group(2), langue).replace('"', "&quot;") + m.group(3), morceau))
        else:
            sortie.append(traduire_texte(morceau, langue))
    return "".join(sortie)
