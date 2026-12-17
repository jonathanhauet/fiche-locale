/* ADE Dépannage — interactions (sans dépendance) */
(function () {
  var $ = function (s, c) { return Array.prototype.slice.call((c || document).querySelectorAll(s)); };

  // Message du bandeau selon l'heure de Bordeaux
  function maintenant() {
    try { return new Date(new Date().toLocaleString('en-US', { timeZone: 'Europe/Paris' })); } catch (e) { return new Date(); }
  }
  var d = maintenant(), h = d.getHours(), j = d.getDay(), texte;
  var heure = h + ' h ' + String(d.getMinutes()).padStart(2, '0');
  if (j === 0 || j === 6) texte = 'Week-end, ' + heure + ' : les urgences sont prises aussi le samedi et le dimanche';
  else if (h >= 20 && h < 23) texte = 'Il est ' + heure + ' : les urgences sont prises aussi le soir';
  else if (h >= 23 || h < 7) texte = 'Il est ' + heure + ' : les urgences sont prises aussi la nuit';
  else texte = 'Il est ' + heure + ' : appelez, Anthony vous dit quand il peut passer';
  $('.statut b').forEach(function (b) { b.textContent = texte; });

  // Menu mobile
  var burger = document.querySelector('.burger'), entete = document.querySelector('.entete');
  if (burger) burger.addEventListener('click', function () {
    document.documentElement.style.setProperty('--bas-entete', Math.round(entete.getBoundingClientRect().bottom) + 'px');
    var o = document.body.classList.toggle('menu-ouvert');
    burger.setAttribute('aria-expanded', o ? 'true' : 'false');
  });
  $('.sous > button').forEach(function (b) {
    b.addEventListener('click', function () {
      var o = b.parentElement.classList.toggle('ouvert'); b.setAttribute('aria-expanded', o ? 'true' : 'false');
    });
  });
  document.addEventListener('click', function (e) {
    $('.sous.ouvert').forEach(function (s) { if (!s.contains(e.target) && innerWidth > 1180) s.classList.remove('ouvert'); });
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    document.body.classList.remove('menu-ouvert'); if (burger) burger.setAttribute('aria-expanded', 'false');
    $('.sous.ouvert').forEach(function (s) { s.classList.remove('ouvert'); });
  });

  // Diagnostic « Que se passe-t-il chez vous ? » (onglets accessibles)
  $('.diag').forEach(function (dg) {
    var onglets = $('[role=tab]', dg), fiches = $('[role=tabpanel]', dg);
    function choisir(i, focus) {
      onglets.forEach(function (o, k) { o.setAttribute('aria-selected', k === i ? 'true' : 'false'); o.tabIndex = k === i ? 0 : -1; });
      fiches.forEach(function (f, k) { f.hidden = k !== i; });
      if (focus) onglets[i].focus();
      $('.maison .point').forEach(function (pt) { pt.classList.toggle('actif', pt.dataset.cle === onglets[i].dataset.cle); });
    }
    onglets.forEach(function (o, i) {
      o.addEventListener('click', function () { choisir(i); if (innerWidth <= 860) fiches[i].scrollIntoView({ block: 'nearest', behavior: 'smooth' }); });
      o.addEventListener('keydown', function (e) {
        var n = onglets.length;
        if (e.key === 'ArrowDown' || e.key === 'ArrowRight') { e.preventDefault(); choisir((i + 1) % n, true); }
        if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') { e.preventDefault(); choisir((i + n - 1) % n, true); }
      });
    });
    var demande = location.hash.replace('#', ''), depart = 0;
    onglets.forEach(function (o, k) { if (o.dataset.cle === demande) depart = k; });
    choisir(depart);
  });

  // Présélectionne le problème dans le formulaire (?probleme=fuite)
  var pb = new URLSearchParams(location.search).get('probleme');
  if (pb) $('select[name=probleme]').forEach(function (s) {
    if ($('option', s).some(function (o) { return o.value === pb; })) s.value = pb;
  });

  // Formulaire (maquette : rien n'est envoyé tant que l'action n'est pas branchée)
  $('form[data-contact]').forEach(function (f) {
    var t = f.querySelector('input[name=t]');
    if (t) setTimeout(function () { t.value = 'ok'; }, 2500);   // anti-robots : un humain met plus de 2 s à remplir
    var etat = new URLSearchParams(location.search), m0 = f.querySelector('.message-envoi');
    if (m0 && etat.get('envoye')) { m0.textContent = 'Merci, votre demande est bien partie chez ADE Dépannage. Anthony vous rappelle au plus vite. Pour une urgence, appelez directement.'; m0.classList.add('visible'); }
    if (m0 && etat.get('erreur')) { m0.textContent = 'Votre demande n’est pas partie : vérifiez votre nom et votre téléphone, ou appelez directement.'; m0.classList.add('visible', 'erreur'); }
    f.addEventListener('submit', function (e) {
      if (f.getAttribute('action')) {
        var b = f.querySelector('button[type=submit]');
        if (b) { b.disabled = true; b.textContent = 'Envoi en cours…'; }
        return;
      }
      e.preventDefault();
      if (!f.reportValidity()) return;
      var m = f.querySelector('.message-envoi');
      m.textContent = 'Aperçu de la maquette : rien n’a été envoyé. Une fois le site en ligne, ce message arrivera directement chez ADE Dépannage.';
      m.classList.add('visible');
    });
  });

  // Note de maquette
  $('.note-maquette button').forEach(function (b) { b.addEventListener('click', function () { b.parentElement.remove(); }); });

  // Apparition au défilement
  if ('IntersectionObserver' in window) {
    var obs = new IntersectionObserver(function (es) {
      es.forEach(function (en) { if (en.isIntersecting) { en.target.classList.add('vu'); obs.unobserve(en.target); } });
    }, { rootMargin: '0px 0px -6% 0px' });
    $('.apparait').forEach(function (el) { obs.observe(el); });
  } else $('.apparait').forEach(function (el) { el.classList.add('vu'); });

  var calme = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

  // Maison interactive : un clic sur un point ouvre les bons gestes correspondants
  $('.maison .point').forEach(function (pt) {
    function ouvrir() {
      var onglet = document.querySelector('.diag [role=tab][data-cle="' + pt.dataset.cle + '"]');
      if (!onglet) return;
      onglet.click();
      var dg = document.querySelector('.diag');
      dg.scrollIntoView({ behavior: calme ? 'auto' : 'smooth', block: 'start' });
    }
    pt.addEventListener('click', ouvrir);
    pt.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); ouvrir(); } });
  });
  var premier = document.querySelector('.diag [role=tab][aria-selected=true]');
  if (premier) $('.maison .point').forEach(function (pt) { pt.classList.toggle('actif', pt.dataset.cle === premier.dataset.cle); });

  // Le problème qui s'écrit tout seul
  $('.defile .mot').forEach(function (el) {
    var mots; try { mots = JSON.parse(el.dataset.mots); } catch (e) { return; }
    if (calme || !mots.length) return;
    var i = 0, n = mots[0].length, efface = true;
    (function pas() {
      var mot = mots[i];
      if (efface) {
        n--; el.textContent = mot.slice(0, n);
        if (n <= 0) { efface = false; i = (i + 1) % mots.length; }
        return setTimeout(pas, 32);
      }
      n++; el.textContent = mots[i].slice(0, n);
      if (n >= mots[i].length) { efface = true; return setTimeout(pas, 1900); }
      setTimeout(pas, 62);
    })();
  });

  // Chiffres qui défilent (4,9)
  function compter(el) {
    var cible = parseFloat(el.dataset.compte), dec = (el.dataset.compte.split('.')[1] || '').length, t0 = null;
    if (calme) return;
    function image(t) {
      if (!t0) t0 = t;
      var k = Math.min(1, (t - t0) / 1400), depart = Math.floor(cible), v = depart + (cible - depart) * (1 - Math.pow(1 - k, 3));
      el.textContent = v.toFixed(dec).replace('.', ',');
      if (k < 1) requestAnimationFrame(image);
    }
    requestAnimationFrame(image);
  }
  if ('IntersectionObserver' in window) {
    var obsC = new IntersectionObserver(function (es) {
      es.forEach(function (en) { if (en.isIntersecting) { compter(en.target); obsC.unobserve(en.target); } });
    }, { threshold: .6 });
    $('[data-compte]').forEach(function (el) { obsC.observe(el); });
  }

  // Halo qui suit la souris sur les fonds sombres
  if (!calme && window.matchMedia && matchMedia('(pointer: fine)').matches) {
    $('.halo').forEach(function (z) {
      z.addEventListener('pointermove', function (e) {
        var r = z.getBoundingClientRect();
        z.style.setProperty('--mx', (e.clientX - r.left) + 'px');
        z.style.setProperty('--my', (e.clientY - r.top) + 'px');
      });
      z.addEventListener('pointerleave', function () { z.style.setProperty('--mx', '-999px'); });
    });
  }

  // Niveau d'eau : progression dans la page
  var niveau = document.querySelector('.niveau'), attente = false;
  function majNiveau() {
    attente = false;
    var h = document.documentElement.scrollHeight - innerHeight;
    if (niveau) niveau.style.setProperty('--prog', h > 0 ? Math.min(1, scrollY / h) : 0);
  }
  addEventListener('scroll', function () { if (!attente) { attente = true; requestAnimationFrame(majNiveau); } }, { passive: true });
  majNiveau();
})();
