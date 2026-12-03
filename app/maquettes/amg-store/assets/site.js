/* AMG Store — interactions (sans dépendance) */
(function () {
  var $ = function (s, c) { return Array.prototype.slice.call((c || document).querySelectorAll(s)); };

  // Ouvert / fermé, à l'heure de Paris. Index 0 = dimanche. [ouverture, fermeture] ou null.
  var H = [[8, 23], [8, 23], [8, 23], [8, 23], [8, 23], [8, 17], null];
  var JOURS = ['dimanche', 'lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi'];
  function maintenant() {
    try { return new Date(new Date().toLocaleString('en-US', { timeZone: 'Europe/Paris' })); } catch (e) { return new Date(); }
  }
  function statut() {
    var d = maintenant(), j = d.getDay(), h = d.getHours() + d.getMinutes() / 60, c = H[j], texte, ouvert = false;
    if (c && h >= c[0] && h < c[1]) { ouvert = true; texte = 'Ouvert en ce moment, jusqu’à ' + c[1] + ' h'; }
    else if (c && h < c[0]) texte = 'Ouvre aujourd’hui à ' + c[0] + ' h';
    else {
      var n = 1; while (!H[(j + n) % 7]) n++;
      texte = 'Fermé, ouvre ' + (n === 1 ? 'demain' : JOURS[(j + n) % 7]) + ' à ' + H[(j + n) % 7][0] + ' h';
    }
    $('.statut').forEach(function (s) { s.classList.toggle('ouvert', ouvert); s.querySelector('b').textContent = texte; });
    $('.horaires tr').forEach(function (tr) { tr.classList.toggle('jour', (tr.dataset.jours || '').split(',').indexOf(String(j)) > -1); });
  }
  statut();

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
  });

  // Le volet et sa télécommande
  var fen = document.querySelector('.fenetre');
  if (fen) {
    var tab = fen.querySelector('.tablier'), tel = fen.querySelector('.telecommande');
    var aller = function (pos, duree) { tab.style.setProperty('--duree', duree + 's'); tab.style.setProperty('--h', pos); };
    var position = function () {
      var m = new DOMMatrixReadOnly(getComputedStyle(tab).transform);
      return 100 + m.m42 / tab.offsetHeight * 100;
    };
    setTimeout(function () { if (!tab.dataset.touche) aller(13, 2.8); }, 450);
    tel.addEventListener('click', function (e) {
      var b = e.target.closest('button'); if (!b) return;
      tab.dataset.touche = '1';
      tel.classList.add('actif'); setTimeout(function () { tel.classList.remove('actif'); }, 350);
      if (b.dataset.ordre === 'stop') { var p = position(); tab.style.transition = 'none'; aller(p, 0); void tab.offsetHeight; tab.style.transition = ''; }
      else aller(b.dataset.ordre === 'haut' ? 5 : 100, 2.4);
    });
  }

  // Diagnostic (onglets)
  $('.diagnostic').forEach(function (d) {
    var onglets = $('[role=tab]', d), fiches = $('[role=tabpanel]', d);
    function choisir(i, focus) {
      onglets.forEach(function (o, k) { o.setAttribute('aria-selected', k === i ? 'true' : 'false'); o.tabIndex = k === i ? 0 : -1; });
      fiches.forEach(function (f, k) { f.hidden = k !== i; });
      if (focus) onglets[i].focus();
    }
    onglets.forEach(function (o, i) {
      o.addEventListener('click', function () { choisir(i); });
      o.addEventListener('keydown', function (e) {
        if (e.key === 'ArrowDown' || e.key === 'ArrowRight') { e.preventDefault(); choisir((i + 1) % onglets.length, true); }
        if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') { e.preventDefault(); choisir((i + onglets.length - 1) % onglets.length, true); }
      });
    });
    choisir(0);
  });

  // Présélectionne la panne dans le formulaire (?panne=bloque)
  var panne = new URLSearchParams(location.search).get('panne');
  if (panne) $('select[name=demande]').forEach(function (s) {
    if ($('option', s).some(function (o) { return o.value === panne; })) s.value = panne;
  });

  // Avant / après
  $('.comparateur').forEach(function (c) {
    var r = c.querySelector('input');
    function maj() { c.style.setProperty('--pos', r.value + '%'); }
    r.addEventListener('input', maj); maj();
  });

  // Galerie
  var liens = $('.galerie a');
  $('.filtres button').forEach(function (b) {
    b.addEventListener('click', function () {
      $('.filtres button').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
      liens.forEach(function (a) { a.hidden = !(b.dataset.filtre === 'tout' || a.dataset.cat === b.dataset.filtre); });
    });
  });
  var vis = document.querySelector('.visionneuse');
  if (vis && liens.length) {
    var im = vis.querySelector('img'), leg = vis.querySelector('p'), liste = [], i = 0, retour = null;
    var montrer = function () { im.src = liste[i].href; im.alt = leg.textContent = liste[i].dataset.legende; };
    var fermer = function () { vis.classList.remove('ouverte'); if (retour) retour.focus(); };
    var bouger = function (n) { i = (i + n + liste.length) % liste.length; montrer(); };
    liens.forEach(function (a) {
      a.addEventListener('click', function (e) {
        e.preventDefault();
        liste = liens.filter(function (x) { return !x.hidden; }); i = liste.indexOf(a); retour = a;
        montrer(); vis.classList.add('ouverte'); vis.querySelector('.fermer').focus();
      });
    });
    vis.querySelector('.fermer').addEventListener('click', fermer);
    vis.querySelector('.prec').addEventListener('click', function () { bouger(-1); });
    vis.querySelector('.suiv').addEventListener('click', function () { bouger(1); });
    vis.addEventListener('click', function (e) { if (e.target === vis) fermer(); });
    document.addEventListener('keydown', function (e) {
      if (!vis.classList.contains('ouverte')) return;
      if (e.key === 'Escape') fermer();
      if (e.key === 'ArrowLeft') bouger(-1);
      if (e.key === 'ArrowRight') bouger(1);
    });
  }

  // Formulaire (maquette : aucun envoi tant que l'action n'est pas branchée)
  $('form[data-devis]').forEach(function (f) {
    f.addEventListener('submit', function (e) {
      if (f.getAttribute('action')) return;
      e.preventDefault();
      if (!f.reportValidity()) return;
      var m = f.querySelector('.message-envoi');
      m.textContent = 'Aperçu de la maquette : rien n’a été envoyé. Une fois le site en ligne, cette demande arrivera directement chez AMG Store.';
      m.classList.add('visible');
    });
  });

  // Apparition au défilement
  if ('IntersectionObserver' in window) {
    var obs = new IntersectionObserver(function (es) {
      es.forEach(function (en) { if (en.isIntersecting) { en.target.classList.add('vu'); obs.unobserve(en.target); } });
    }, { rootMargin: '0px 0px -6% 0px' });
    $('.apparait').forEach(function (el) { obs.observe(el); });
  } else $('.apparait').forEach(function (el) { el.classList.add('vu'); });
})();
