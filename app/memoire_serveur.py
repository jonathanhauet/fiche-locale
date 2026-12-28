"""
Memoire du serveur : Railway facture tout ce que le conteneur garde en memoire, 24 h sur 24.

Mesure du 28/12/2026 : sur 455 Mo comptes, 268 Mo etaient le cache de fichiers du systeme (pages relues ou
ecrites par les mises a jour), garde indefiniment. Toutes les 5 minutes, ce module :
- rend a Linux la memoire que Python a liberee mais que la bibliotheque C garde en reserve (malloc_trim) ;
- signale au systeme que les fichiers relus ou ecrits n'ont plus besoin de rester en cache (posix_fadvise).
Aucun fichier n'est modifie ; ceux dont le site a besoin sont simplement relus sur le disque.
Sans effet sous Windows. A importer avant tout le reste (reglages a poser avant numpy et les fils d'execution).
"""

import ctypes
import gc
import os
import sys
import threading
import time

INTERVALLE = 300                    # secondes
MARGE = 30 * 1000 * 1000            # on ne reparcourt les fichiers que si le cache a repris 30 Mo
STATISTIQUES = "/sys/fs/cgroup/memory.stat"
M_ARENA_MAX = -8                    # reglage de mallopt (malloc.h) : nombre de reserves de memoire par processus

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # numpy : pas un fil (et sa reserve) par coeur de la machine

etat = {"cache_avant_mo": None, "cache_apres_mo": None, "programme_mo": None, "dernier_nettoyage": None}
_plancher = 0
_libc = None

if sys.platform.startswith("linux"):
    try:
        _libc = ctypes.CDLL("libc.so.6")
        _libc.mallopt(M_ARENA_MAX, 2)
    except (OSError, AttributeError):
        _libc = None


def lire_statistiques():
    """{"anon": octets du programme, "file": octets du cache de fichiers} ; vide si la mesure n'existe pas."""
    try:
        with open(STATISTIQUES, encoding="ascii") as f:
            valeurs = dict(ligne.split() for ligne in f if ligne.strip())
        return {nom: int(valeurs[nom]) for nom in ("anon", "file")}
    except (OSError, ValueError, KeyError):
        return {}


def oublier_fichiers(dossiers):
    """Retire du cache du systeme les fichiers de ces dossiers. Renvoie le nombre de fichiers traites."""
    if not hasattr(os, "posix_fadvise"):
        return 0
    nombre = 0
    for racine in dossiers:
        for dossier, _, fichiers in os.walk(racine):
            for nom in fichiers:
                chemin = os.path.join(dossier, nom)
                try:
                    if os.path.islink(chemin) or not os.path.isfile(chemin):
                        continue
                    descripteur = os.open(chemin, os.O_RDONLY)
                except OSError:
                    continue
                try:
                    os.posix_fadvise(descripteur, 0, 0, os.POSIX_FADV_DONTNEED)
                    nombre += 1
                except OSError:
                    pass
                finally:
                    os.close(descripteur)
    return nombre


def liberer(dossiers):
    global _plancher
    gc.collect()
    if _libc is not None:
        try:
            _libc.malloc_trim(0)
        except AttributeError:
            pass
    mesure = lire_statistiques()
    if mesure and mesure["file"] > _plancher + MARGE:
        etat["cache_avant_mo"] = mesure["file"] // 10 ** 6
        oublier_fichiers(dossiers)
        mesure = lire_statistiques() or mesure
        _plancher = mesure["file"]
        etat["cache_apres_mo"] = mesure["file"] // 10 ** 6
        etat["dernier_nettoyage"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if mesure:
        _plancher = min(_plancher, mesure["file"])
        etat["programme_mo"] = mesure["anon"] // 10 ** 6


def demarrer(dossiers):
    """Lance le nettoyage periodique en arriere-plan (seulement sur le serveur Linux)."""
    if not sys.platform.startswith("linux"):
        return None
    racines = []
    for dossier in dossiers:       # sans doublon ni dossier deja contenu dans un autre
        dossier = os.path.realpath(dossier)
        if os.path.isdir(dossier) and not any(dossier == r or dossier.startswith(r + os.sep) for r in racines):
            racines.append(dossier)

    def boucle():
        while True:
            time.sleep(INTERVALLE)
            try:
                liberer(racines)
            except Exception as erreur:  # ne doit jamais gener le site
                print(f"Memoire : nettoyage impossible ({erreur})", flush=True)

    fil = threading.Thread(target=boucle, daemon=True, name="memoire")
    fil.start()
    return fil
