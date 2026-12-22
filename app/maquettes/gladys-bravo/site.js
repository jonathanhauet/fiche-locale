// Tant que le formulaire Brevo n'est pas relié (action vide), rien n'est envoyé.
const f = document.getElementById("formulaire");
f.addEventListener("submit", (e) => {
  if (f.getAttribute("action")) return;
  e.preventDefault();
  const r = f.querySelector(".retour");
  r.textContent = "Maquette : le formulaire fonctionne, mais rien n'a été envoyé ni enregistré.";
  r.hidden = false;
});
