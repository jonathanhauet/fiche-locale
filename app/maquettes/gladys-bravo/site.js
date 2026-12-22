// Envoi vers Brevo sans quitter la page. Aperçu (action vide) : rien n'est envoyé.
// Le message de réussite est celui réglé dans Brevo (étape « Messages » du formulaire).
const f = document.getElementById("formulaire");
const r = f.querySelector(".retour");
const b = f.querySelector("button");
const dire = (t) => { r.textContent = t; r.hidden = false; };
const ECHEC = "L'inscription n'a pas pu être envoyée. Réessayez dans un instant ou écrivez à support@gladysbravo.com.";

f.addEventListener("submit", async (e) => {
  e.preventDefault();
  const action = f.getAttribute("action");
  if (!action) return dire("Maquette : le formulaire fonctionne, mais rien n'a été envoyé ni enregistré.");
  b.disabled = true;
  r.hidden = true;
  try {
    const rep = await fetch(action + "?isAjax=1", { method: "POST", body: new FormData(f) });
    const d = await rep.json();
    if (d.success) {
      dire("Merci ! " + (d.message || "Votre inscription est enregistrée."));
      f.reset();
    } else {
      const erreurs = Object.values(d.errors || {}).flat().filter((x) => typeof x === "string");
      dire(erreurs[0] || d.message || ECHEC);
    }
  } catch {
    dire(ECHEC);
  }
  b.disabled = false;
});
