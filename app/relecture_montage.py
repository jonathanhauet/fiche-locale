"""
Relecture du montage par l'IA (demande de Jonathan, 14/12/2026) : avant de présenter la vidéo, quelques images du rendu (titres, cartes, traits,
sous-titres) sont regardées par l'IA, qui signale les défauts visibles : texte sur le visage, titre rogné, texte illisible, éléments superposés.
La relecture ne modifie rien : elle propose des notes que Jonathan ajoute (ou non) avant de refaire la vidéo. Une panne n'empêche jamais le montage.
"""

import os
import subprocess
import uuid

NB_IMAGES = 8


def instants(plan: dict, duree: float) -> list:
    """Les moments à regarder : au milieu des titres, cartes, illustrations et traits, complétés par des images réparties dans la vidéo."""
    choisis = []

    def ajouter(t: float):
        t = round(max(0.2, min(t, duree - 0.3)), 2)
        if duree > 0.6 and len(choisis) < NB_IMAGES and all(abs(t - autre) >= 1.2 for autre in choisis):
            choisis.append(t)

    if plan.get("titre"):
        ajouter(1.8)
    for debut, fin, _ in plan.get("titres") or []:
        ajouter((debut + fin) / 2)
    for element in list(plan.get("traits") or []) + list(plan.get("illustrations") or []):
        ajouter((element["debut"] + element["fin"]) / 2 + 0.3)
    for rang in range(NB_IMAGES):
        ajouter(duree * (rang + 0.5) / NB_IMAGES)
    return sorted(choisis)


def extraire(video: str, moments: list, dossier: str, ffmpeg: str) -> list:
    """[(instant, octets JPEG)] des images du rendu, réduites à 640 px de haut."""
    images = []
    for t in moments:
        chemin = os.path.join(dossier, f"relecture-{uuid.uuid4().hex[:8]}.jpg")
        subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1", "-vf", "scale=-2:640", "-q:v", "4", chemin],
                       capture_output=True, timeout=60)
        if os.path.exists(chemin):
            with open(chemin, "rb") as fichier:
                images.append((t, fichier.read()))
            os.remove(chemin)
    return images


def relire(regarder, video: str, duree: float, plan: dict, dossier: str, ffmpeg: str) -> dict:
    """regarder(images, duree) -> [{"t", "probleme", "correction"}] (l'IA). Renvoie {"images", "remarques"} ou {"erreur"}."""
    try:
        images = extraire(video, instants(plan, duree), dossier, ffmpeg)
        if not images:
            return {"erreur": "Aucune image n'a pu être lue dans la vidéo."}
        remarques = []
        for r in regarder(images, duree) or []:
            probleme = " ".join(str(r.get("probleme") or "").split())[:240]
            if probleme:
                remarques.append({"t": round(max(0.0, min(float(r.get("t") or 0), duree)), 1), "probleme": probleme,
                                  "correction": " ".join(str(r.get("correction") or "").split())[:200]})
        return {"images": len(images), "remarques": remarques[:6]}
    except Exception as erreur:
        return {"erreur": str(erreur)[:200] or erreur.__class__.__name__}
