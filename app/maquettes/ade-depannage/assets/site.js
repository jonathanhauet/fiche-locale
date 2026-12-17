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
    f.addEventListener('submit', function (e) {
      if (f.getAttribute('action')) return;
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
})();
