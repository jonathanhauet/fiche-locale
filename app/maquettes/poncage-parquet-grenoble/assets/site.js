/* Ponçage Parquet Grenoble — interactions (sans dépendance) */
(function () {
  var doc = document.documentElement;

  // En-tête : ombre au défilement
  var entete = document.querySelector('.entete');
  function surDefilement() { if (entete) entete.classList.toggle('defile', window.scrollY > 8); }
  window.addEventListener('scroll', surDefilement, { passive: true }); surDefilement();

  // Menu mobile
  var burger = document.querySelector('.burger');
  if (burger) burger.addEventListener('click', function () {
    var ouvert = document.body.classList.toggle('menu-ouvert');
    burger.setAttribute('aria-expanded', ouvert ? 'true' : 'false');
  });
  document.querySelectorAll('.sous > button').forEach(function (b) {
    b.addEventListener('click', function () {
      var li = b.parentElement, ouvert = li.classList.toggle('ouvert');
      b.setAttribute('aria-expanded', ouvert ? 'true' : 'false');
    });
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { document.body.classList.remove('menu-ouvert'); if (burger) burger.setAttribute('aria-expanded', 'false'); }
  });

  // Comparateur avant / après
  document.querySelectorAll('.comparateur').forEach(function (c) {
    var r = c.querySelector('input');
    function maj() { c.style.setProperty('--pos', r.value + '%'); }
    r.addEventListener('input', maj); maj();
  });

  // Défileur d'avis
  document.querySelectorAll('[data-defileur]').forEach(function (bloc) {
    var piste = bloc.querySelector('.defileur');
    bloc.querySelectorAll('[data-sens]').forEach(function (b) {
      b.addEventListener('click', function () {
        var carte = piste.querySelector('.avis');
        var pas = carte ? carte.getBoundingClientRect().width + 18 : 320;
        piste.scrollBy({ left: pas * Number(b.dataset.sens), behavior: 'smooth' });
      });
    });
  });

  // Galerie : filtres + visionneuse
  var galerie = document.querySelector('.galerie');
  if (galerie) {
    var liens = Array.prototype.slice.call(galerie.querySelectorAll('a'));
    document.querySelectorAll('.filtres button').forEach(function (b) {
      b.addEventListener('click', function () {
        document.querySelectorAll('.filtres button').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
        liens.forEach(function (a) { a.hidden = !(b.dataset.filtre === 'tout' || a.dataset.cat.split(' ').indexOf(b.dataset.filtre) > -1); });
      });
    });
  }
  var vis = document.querySelector('.visionneuse');
  if (vis) {
    var image = vis.querySelector('img'), texte = vis.querySelector('p'), courant = [], i = 0, dernierFocus = null;
    function montrer() { var a = courant[i]; image.src = a.getAttribute('href'); image.alt = a.dataset.legende || ''; texte.textContent = a.dataset.legende || ''; }
    function ouvrir(liste, index) { courant = liste; i = index; montrer(); dernierFocus = document.activeElement; vis.classList.add('ouverte'); vis.querySelector('.fermer').focus(); }
    function fermer() { vis.classList.remove('ouverte'); if (dernierFocus) dernierFocus.focus(); }
    document.querySelectorAll('[data-visionneuse]').forEach(function (groupe) {
      groupe.addEventListener('click', function (e) {
        var a = e.target.closest('a[data-legende]'); if (!a) return;
        e.preventDefault();
        var liste = Array.prototype.filter.call(groupe.querySelectorAll('a[data-legende]'), function (x) { return !x.hidden; });
        ouvrir(liste, liste.indexOf(a));
      });
    });
    vis.querySelector('.fermer').addEventListener('click', fermer);
    vis.querySelector('.prec').addEventListener('click', function () { i = (i - 1 + courant.length) % courant.length; montrer(); });
    vis.querySelector('.suiv').addEventListener('click', function () { i = (i + 1) % courant.length; montrer(); });
    vis.addEventListener('click', function (e) { if (e.target === vis) fermer(); });
    document.addEventListener('keydown', function (e) {
      if (!vis.classList.contains('ouverte')) return;
      if (e.key === 'Escape') fermer();
      if (e.key === 'ArrowLeft') vis.querySelector('.prec').click();
      if (e.key === 'ArrowRight') vis.querySelector('.suiv').click();
    });
  }

  // Formulaire de devis (maquette : aucun envoi réel tant que le site n'est pas branché)
  document.querySelectorAll('form[data-devis]').forEach(function (f) {
    f.addEventListener('submit', function (e) {
      if (f.getAttribute('action')) return; // une fois branché, l'envoi se fait normalement
      e.preventDefault();
      if (!f.reportValidity()) return;
      var m = f.querySelector('.message-envoi');
      m.textContent = "Aperçu de la maquette : à la mise en ligne, cette demande sera envoyée directement par e-mail à Stéphane, qui vous rappelle sous 48 h.";
      m.classList.add('visible');
    });
  });

  // Apparition douce au défilement
  if ('IntersectionObserver' in window) {
    var obs = new IntersectionObserver(function (entrees) {
      entrees.forEach(function (en) { if (en.isIntersecting) { en.target.classList.add('vu'); obs.unobserve(en.target); } });
    }, { rootMargin: '0px 0px -8% 0px' });
    document.querySelectorAll('.apparait').forEach(function (el) { obs.observe(el); });
  } else {
    document.querySelectorAll('.apparait').forEach(function (el) { el.classList.add('vu'); });
  }
  doc.classList.add('js');
})();
