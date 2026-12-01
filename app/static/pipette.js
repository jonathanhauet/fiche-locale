// Pipette sur tous les selecteurs de couleur de la plateforme : un clic, puis un clic n'importe ou sur l'ecran (meme sur un 2e ecran ou dans une autre fenetre)
// prend la couleur sous le curseur. Chrome, Edge et Opera ont une pipette d'ecran (API EyeDropper). Ailleurs (Firefox, Safari, application Claude...), une petite
// fenetre prend le relais : on capture l'ecran (partage d'ecran du navigateur), ou on colle une capture (Ctrl+V) ou on choisit une image, puis on clique sur la couleur.
// Les pages appellent window.prelevementCouleur() : elle renvoie « #rrggbb » ou null (annule).
(function () {
  const hexDe = (r, v, b) => "#" + [r, v, b].map((x) => x.toString(16).padStart(2, "0")).join("");

  async function pipetteEcran() {
    try { const { sRGBHex } = await new window.EyeDropper().open(); return String(sRGBHex).toLowerCase(); }     // curseur en loupe : un clic prend la couleur
    catch (erreur) { return null; }                                                                              // Echap : rien a faire
  }

  // ---------- repli : prelevement sur une capture d'ecran ou une image
  let styleAjoute = false;
  function ajouterStyle() {
    if (styleAjoute) return; styleAjoute = true;
    const s = document.createElement("style");
    s.textContent = ".pp-fond{position:fixed;inset:0;z-index:3000;background:rgba(0,0,0,.65);display:flex;align-items:center;justify-content:center;padding:1rem}"
      + ".pp-boite{background:var(--carte,#fff);color:var(--texte,#1a1d23);border-radius:14px;width:min(96vw,1100px);max-height:94vh;overflow:auto;padding:1rem 1.2rem;box-shadow:0 10px 40px rgba(0,0,0,.45)}"
      + ".pp-boite h2{margin:0 0 .4rem;font-size:1.1rem}.pp-boite p{margin:.3rem 0}.pp-actions{display:flex;flex-wrap:wrap;gap:.5rem;margin:.6rem 0}"
      + ".pp-zone{position:relative;margin-top:.6rem}.pp-zone canvas{max-width:100%;cursor:crosshair;border:1px solid var(--carte-bordure,#ccc);border-radius:8px;display:block}"
      + ".pp-info{display:flex;align-items:center;gap:.7rem;margin:.5rem 0;font-family:ui-monospace,Consolas,monospace}"
      + ".pp-echantillon{width:2.2rem;height:2.2rem;border-radius:8px;border:1px solid var(--carte-bordure,#999);flex:none}.pp-loupe{border:1px solid var(--carte-bordure,#999);border-radius:8px;image-rendering:pixelated;flex:none}";
    document.head.appendChild(s);
  }

  function pipetteImage() {
    ajouterStyle();
    return new Promise((resoudre) => {
      const fond = document.createElement("div"); fond.className = "pp-fond"; fond.setAttribute("role", "dialog"); fond.setAttribute("aria-label", "Prélever une couleur");
      const boite = document.createElement("div"); boite.className = "pp-boite"; fond.appendChild(boite);
      boite.innerHTML = "<h2>🎯 Prélever une couleur sur l'écran</h2>"
        + "<p>Votre navigateur n'a pas de pipette d'écran directe. Capturez l'écran (ou une fenêtre) en un clic, ou collez une capture d'écran avec <strong>Ctrl + V</strong> "
        + "(Windows : <strong>Win + Maj + S</strong>, puis Ctrl + V ici), puis cliquez sur la couleur voulue.</p>"
        + '<div class="pp-actions"><button type="button" class="bouton-secondaire pp-capturer">📺 Capturer mon écran</button>'
        + '<label class="bouton-secondaire" style="cursor:pointer">📁 Choisir une image<input type="file" accept="image/*" class="pp-fichier" hidden></label>'
        + '<button type="button" class="bouton-secondaire pp-annuler">Annuler</button></div>'
        + '<p class="pp-message texte-discret" role="status"></p>'
        + '<div class="pp-zone" hidden><div class="pp-info"><span class="pp-echantillon"></span><strong class="pp-code">#------</strong><canvas class="pp-loupe" width="9" height="9" style="width:72px;height:72px"></canvas>'
        + '<span class="texte-discret">Cliquez pour prendre cette couleur.</span></div><canvas class="pp-image"></canvas></div>';
      document.body.appendChild(fond);
      const $ = (selecteur) => boite.querySelector(selecteur);
      const image = $(".pp-image"), ctx = image.getContext("2d", { willReadFrequently: true }), loupe = $(".pp-loupe"), lctx = loupe.getContext("2d");
      const message = (texte) => { $(".pp-message").textContent = texte || ""; };
      const fermer = (valeur) => { document.removeEventListener("paste", collage); document.removeEventListener("keydown", touche); fond.remove(); resoudre(valeur); };
      const touche = (e) => { if (e.key === "Escape") fermer(null); };
      function afficher(source, largeur, hauteur) {
        if (!largeur || !hauteur || largeur * hauteur > 80e6) { message("Image illisible ou trop grande."); return; }
        image.width = largeur; image.height = hauteur; ctx.drawImage(source, 0, 0); $(".pp-zone").hidden = false; message("");
      }
      function chargerFichier(fichier) {
        if (!fichier || !/^image\//.test(fichier.type)) { message("Ce n'est pas une image."); return; }
        const url = URL.createObjectURL(fichier), img = new Image();
        img.onload = () => { afficher(img, img.naturalWidth, img.naturalHeight); URL.revokeObjectURL(url); };
        img.onerror = () => { message("Image illisible."); URL.revokeObjectURL(url); };
        img.src = url;
      }
      function collage(e) {
        const element = Array.from((e.clipboardData && e.clipboardData.items) || []).find((i) => /^image\//.test(i.type));
        if (element) { e.preventDefault(); chargerFichier(element.getAsFile()); }
      }
      async function capturer() {
        if (!(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia)) { message("Ce navigateur ne permet pas la capture d'écran : collez une capture (Ctrl + V) ou choisissez une image."); return; }
        let flux;
        try { flux = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false }); }
        catch (e) { message("Capture refusée ou annulée : collez plutôt une capture (Ctrl + V)."); return; }
        fond.style.visibility = "hidden";                                         // la fenetre ne doit pas apparaitre dans la capture
        try {
          const video = document.createElement("video"); video.muted = true; video.srcObject = flux; await video.play();
          await new Promise((ok) => setTimeout(ok, 450));
          afficher(video, video.videoWidth, video.videoHeight);
        } catch (e) { message("Capture impossible : collez une capture (Ctrl + V)."); }
        flux.getTracks().forEach((p) => p.stop());
        fond.style.visibility = "visible";
      }
      function pixel(e) {
        const r = image.getBoundingClientRect();
        const x = Math.max(0, Math.min(image.width - 1, Math.floor((e.clientX - r.left) * image.width / r.width)));
        const y = Math.max(0, Math.min(image.height - 1, Math.floor((e.clientY - r.top) * image.height / r.height)));
        return [x, y];
      }
      image.addEventListener("mousemove", (e) => {
        const [x, y] = pixel(e), d = ctx.getImageData(x, y, 1, 1).data, hex = hexDe(d[0], d[1], d[2]);
        $(".pp-echantillon").style.background = hex; $(".pp-code").textContent = hex;
        lctx.imageSmoothingEnabled = false; lctx.clearRect(0, 0, 9, 9); lctx.drawImage(image, x - 4, y - 4, 9, 9, 0, 0, 9, 9);
      });
      image.addEventListener("click", (e) => { const [x, y] = pixel(e), d = ctx.getImageData(x, y, 1, 1).data; fermer(hexDe(d[0], d[1], d[2])); });
      $(".pp-capturer").addEventListener("click", capturer);
      $(".pp-fichier").addEventListener("change", (e) => chargerFichier(e.target.files && e.target.files[0]));
      $(".pp-annuler").addEventListener("click", () => fermer(null));
      fond.addEventListener("mousedown", (e) => { if (e.target === fond) fermer(null); });
      document.addEventListener("paste", collage); document.addEventListener("keydown", touche);
      $(".pp-capturer").focus();
    });
  }

  window.prelevementCouleur = () => ("EyeDropper" in window ? pipetteEcran() : pipetteImage());

  function dejaEquipe(selecteur) {
    for (let parent = selecteur.parentElement, i = 0; parent && i < 1; parent = parent.parentElement, i++) {
      if (parent.querySelector('[class*="pipette"]:not(.pipette-auto)')) return true;                      // pages qui ont deja leur propre pipette (motion design, charte graphique)
    }
    return false;
  }

  function equiper(selecteur) {
    if (selecteur.dataset.pipette || dejaEquipe(selecteur)) return;
    selecteur.dataset.pipette = "1";
    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = "bouton-secondaire bouton-mini pipette-auto";
    bouton.textContent = "🎯 Pipette";
    bouton.title = "Prélever une couleur n'importe où sur l'écran (même sur ton deuxième écran)";
    bouton.addEventListener("click", async (evenement) => {
      evenement.preventDefault();
      const hex = await window.prelevementCouleur();
      if (!hex) return;
      selecteur.value = hex;
      selecteur.dispatchEvent(new Event("input", { bubbles: true }));            // les pages recopient le code et enregistrent comme pour un choix a la main
      selecteur.dispatchEvent(new Event("change", { bubbles: true }));
    });
    let apres = selecteur;
    const champCode = selecteur.nextElementSibling;
    if (champCode && champCode.tagName === "INPUT" && champCode.type === "text") apres = champCode;   // a droite du code hexadecimal
    apres.insertAdjacentElement("afterend", bouton);
  }

  function equiperTout(racine) {
    if (racine.matches && racine.matches('input[type="color"]')) equiper(racine);
    if (racine.querySelectorAll) racine.querySelectorAll('input[type="color"]').forEach(equiper);
  }

  function demarrer() {
    equiperTout(document);
    new MutationObserver((changements) => {
      changements.forEach((c) => c.addedNodes.forEach((n) => { if (n.nodeType === 1) equiperTout(n); }));
    }).observe(document.body, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", demarrer); else demarrer();
})();
