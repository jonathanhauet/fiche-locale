/* Ponçage Parquet Grenoble — interactions (sans dépendance) */
(function () {
  var doc = document.documentElement;

  // Mesure des visites, sans cookie (page de suivi de Stéphane) ; seulement sur le vrai site
  (function () {
    var n = navigator, moi = false;
    try { moi = localStorage.getItem('suivi_moi') === '1'; } catch (e) {}
    if (location.hostname !== 'www.poncageparquetgrenoble.fr' || moi || n.webdriver || n.doNotTrack === '1' || n.globalPrivacyControl || !n.sendBeacon) return;
    function noter(action) {
      var q = new URLSearchParams(location.search), r = '';
      try { r = document.referrer ? new URL(document.referrer) : ''; r = r && r.hostname !== location.hostname ? r.hostname + (r.pathname.indexOf('/maps') === 0 ? '/maps' : '') : ''; } catch (e) {}
      n.sendBeacon('/suivi/compter.php', JSON.stringify({ e: action, p: location.pathname, r: r, u: q.get('utm_source') || '', g: q.has('gclid') || q.has('gbraid') || q.has('wbraid') }));
    }
    if (document.prerendering) document.addEventListener('prerenderingchange', function () { noter('page'); }, { once: true });
    else noter('page');
    document.addEventListener('click', function (e) {
      var a = e.target.closest && e.target.closest('a[href]'), h = a ? a.getAttribute('href') : '';
      if (h.indexOf('tel:') === 0) noter('appel');
      else if (h.indexOf('mailto:') === 0) noter('email');
      else if (/whatsapp\.com|wa\.me/.test(h)) noter('whatsapp');
    }, true);
  })();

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
  doc.classList.add('js'); // en premier : les effets qui suivent sont facultatifs

  // ------------------------------------------------------------------ Effets
  var calme = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  var souris = window.matchMedia && matchMedia('(hover: hover) and (pointer: fine)').matches;
  function quandVisible(el, part, action) {
    if (!('IntersectionObserver' in window)) { action(); return; }
    var o = new IntersectionObserver(function (l) { if (l[0].isIntersecting) { o.disconnect(); action(); } }, { threshold: part });
    o.observe(el);
  }

  // Cartes et étapes : elles arrivent l'une après l'autre
  if (!calme) document.querySelectorAll('.cartes, .etapes').forEach(function (g) {
    g.querySelectorAll('.apparait').forEach(function (el, n) {
      el.style.transitionDelay = (n % 4) * 90 + 'ms';
      quandVisible(el, 0, function () { setTimeout(function () { el.style.transitionDelay = ''; }, 1100); });
    });
  });

  // Chiffres qui défilent (le vrai texte reste dans la page)
  if (!calme) document.querySelectorAll('.chiffres strong, .pastille.exp strong').forEach(function (el) {
    var texte = el.textContent, m = texte.match(/^(\d+)(?:,(\d+))?/);
    if (!m) return;
    var but = parseFloat(m[0].replace(',', '.')), dec = m[2] ? m[2].length : 0, suite = texte.slice(m[0].length);
    quandVisible(el, .6, function () {
      var t0 = performance.now();
      (function pas(t) {
        var a = Math.max(0, Math.min(1, (t - t0) / 1300)), v = but * (1 - Math.pow(1 - a, 3));
        el.textContent = a < 1 ? v.toFixed(dec).replace('.', ',') + suite : texte;
        if (a < 1) requestAnimationFrame(pas);
      })(t0);
    });
  });

  // Photo d'accueil : légère profondeur, et la lumière glisse sur le parquet
  var visuel = document.querySelector('.heros-visuel');
  if (visuel && souris && !calme) {
    visuel.addEventListener('pointermove', function (e) {
      var r = visuel.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height, s = visuel.style;
      s.setProperty('--sx', x * 100 + '%'); s.setProperty('--sy', y * 100 + '%');
      s.setProperty('--rx', (x - .5) * 5 + 'deg'); s.setProperty('--ry', (.5 - y) * 4 + 'deg');
      s.setProperty('--dx', (x - .5) * 16 + 'px'); s.setProperty('--dy', (y - .5) * 12 + 'px');
      visuel.classList.add('suit');
    });
    visuel.addEventListener('pointerleave', function () {
      ['--rx', '--ry', '--dx', '--dy'].forEach(function (n) { visuel.style.removeProperty(n); });
      visuel.classList.remove('suit');
    });
  }

  // Schémas de pose : les lames se posent une à une
  if (!calme && 'IntersectionObserver' in window) document.querySelectorAll('.schema-pose:not(.coupe)').forEach(function (svg) {
    svg.classList.add('attente');
    quandVisible(svg, .3, function () {
      var c = svg.getBoundingClientRect(), fin = 0;
      var visibles = Array.prototype.map.call(svg.querySelectorAll('g rect, g polygon'), function (f) { return [f, f.getBoundingClientRect()]; })
        .filter(function (v) { var r = v[1]; return r.right > c.left && r.left < c.right && r.bottom > c.top && r.top < c.bottom; });
      visibles.forEach(function (v) {
        var d = Math.max(0, ((v[1].left - c.left) / c.width * .4 + (v[1].top - c.top) / c.height) * 900);
        fin = Math.max(fin, d); v[0].style.animationDelay = d + 'ms'; v[0].classList.add('lame-posee');
      });
      svg.classList.remove('attente'); svg.classList.add('pose');
      setTimeout(function () { svg.classList.remove('pose'); visibles.forEach(function (v) { v[0].classList.remove('lame-posee'); v[0].style.animationDelay = ''; }); }, fin + 700);
    });
  });

  // Curseur avant / après : un petit aller-retour montre qu'il se déplace
  if (!calme) document.querySelectorAll('.comparateur').forEach(function (c) {
    var r = c.querySelector('input'), touche = false;
    ['pointerdown', 'keydown'].forEach(function (n) { r.addEventListener(n, function () { touche = true; }); });
    quandVisible(c, .5, function () {
      var t0 = performance.now();
      (function pas(t) {
        if (touche) return;
        var a = Math.max(0, Math.min(1, (t - t0) / 2200));
        r.value = 50 + 28 * Math.sin(a * Math.PI * 2); c.style.setProperty('--pos', r.value + '%');
        if (a < 1) requestAnimationFrame(pas);
      })(t0);
    });
  });

  // Ponceuse : le visiteur ponce le parquet, la vraie photo « après » apparaît dessous
  document.querySelectorAll('[data-ponceuse]').forEach(function (bloc) {
    var cadre = bloc.querySelector('.ponceuse-cadre'), avant = cadre.querySelector('.avant'), invite = cadre.querySelector('.invite');
    var grains = bloc.querySelectorAll('.grains span'), statut = bloc.querySelector('[role=status]');
    var bAuto = bloc.querySelector('[data-auto]'), bRe = bloc.querySelector('[data-recommencer]');
    var usure = document.createElement('canvas'), dessus = document.createElement('canvas');
    usure.className = 'usure';
    var cu = usure.getContext('2d'), cd = dessus.getContext('2d');
    if (!cu || !cd) return;
    var COLS = 20, RANGS = 16, SOL = .5;             // le sol occupe la moitié basse de la photo
    var L = 0, H = 0, ech = 1, R = 40, faits = {}, nb = 0, total = COLS * RANGS * (1 - SOL);
    var pos = null, dernier = null, visible = 0, angle = 0, poussiere = [], trajet = null, boucle = false, fini = false, avantT = 0;

    function taille() {
      var r = cadre.getBoundingClientRect(), d = Math.min(2, window.devicePixelRatio || 1);
      L = cadre.clientWidth; H = cadre.clientHeight; R = Math.max(34, L * .085);
      dessus.width = L * d; dessus.height = H * d; cd.setTransform(d, 0, 0, d, 0, 0);
      ech = usure.width / L;
    }
    function remettre() {
      cu.globalCompositeOperation = 'source-over';
      cu.drawImage(avant, 0, 0, usure.width, usure.height);
      faits = {}; nb = 0; fini = false; dernier = null; trajet = null; pos = null; visible = 0;
      cadre.classList.remove('fini', 'commence'); bRe.hidden = true; bAuto.hidden = false; jauge();
    }
    function jauge() {
      var a = fini ? 1 : Math.min(1, nb / total / .74);
      grains.forEach(function (g, n) {
        var v = Math.max(0, Math.min(1, a * 3 - n));
        g.style.setProperty('--plein', v); g.classList.toggle('actif', v > 0);
      });
    }
    function tampon(x, y) {
      var r = R * ech, g = cu.createRadialGradient(x * ech, y * ech, r * .35, x * ech, y * ech, r);
      g.addColorStop(0, 'rgba(0,0,0,.75)'); g.addColorStop(1, 'rgba(0,0,0,0)');
      cu.globalCompositeOperation = 'destination-out'; cu.fillStyle = g;
      cu.beginPath(); cu.arc(x * ech, y * ech, r, 0, 7); cu.fill();
      var cl = L / COLS, ch = H / RANGS;
      for (var j = Math.max(RANGS * SOL, Math.floor((y - R) / ch)); j < RANGS && j * ch < y + R; j++)
        for (var i = Math.max(0, Math.floor((x - R) / cl)); i < COLS && i * cl < x + R; i++) {
          if (faits[j * COLS + i]) continue;
          var dx = (i + .5) * cl - x, dy = (j + .5) * ch - y;
          if (dx * dx + dy * dy < R * R * .72) { faits[j * COLS + i] = 1; nb++; }
        }
    }
    function poncer(x, y) {
      if (fini) return;
      var a = dernier || { x: x, y: y }, dist = Math.hypot(x - a.x, y - a.y), n = Math.max(1, Math.ceil(dist / (R * .22)));
      for (var k = 1; k <= n; k++) tampon(a.x + (x - a.x) * k / n, a.y + (y - a.y) * k / n);
      dernier = pos = { x: x, y: y };
      if (!calme && dist > 1 && poussiere.length < 90) for (k = 0; k < 4; k++) {
        var t = Math.random() * 6.3, q = R * (1.05 + Math.random() * .7);
        poussiere.push({ x: x + Math.cos(t) * q, y: y + Math.sin(t) * q, v: 0, g: 1 + Math.random() * 1.8 });
      }
      jauge();
      if (nb / total > .74 && !trajet) terminer();
      lancer();
    }
    function terminer() {
      fini = true; trajet = null; dernier = null; jauge();
      cadre.classList.add('fini', 'commence'); bAuto.hidden = true; bRe.hidden = false;
      statut.textContent = 'Parquet poncé et vitrifié : la photo après travaux est affichée.';
      lancer();
    }
    function dessiner() {
      cd.clearRect(0, 0, L, H);
      if (!pos || visible < .02) return;
      cd.fillStyle = '#f1d9b0';
      poussiere.forEach(function (g) { cd.globalAlpha = visible * .85; cd.beginPath(); cd.arc(g.x, g.y, g.g, 0, 7); cd.fill(); });
      cd.save(); cd.globalAlpha = visible;
      // tuyau d'aspiration
      cd.lineCap = 'round'; cd.beginPath(); cd.moveTo(pos.x, pos.y); cd.quadraticCurveTo(pos.x + R * 1.6, pos.y - R * 2.6, L + 30, Math.min(pos.y - R, H * .3));
      cd.strokeStyle = '#14110e'; cd.lineWidth = R * .34; cd.stroke();
      cd.setLineDash([3, 6]); cd.lineCap = 'butt'; cd.strokeStyle = 'rgba(246,240,231,.28)'; cd.lineWidth = R * .3; cd.stroke(); cd.setLineDash([]);
      // plateau
      cd.translate(pos.x, pos.y); cd.shadowColor = 'rgba(0,0,0,.5)'; cd.shadowBlur = 16; cd.shadowOffsetY = 6;
      cd.fillStyle = '#d29d64'; cd.beginPath(); cd.arc(0, 0, R * .86, 0, 7); cd.fill(); cd.shadowColor = 'transparent';
      cd.fillStyle = '#1b1713'; cd.beginPath(); cd.arc(0, 0, R * .74, 0, 7); cd.fill();
      cd.save(); cd.rotate(angle); cd.fillStyle = '#d29d64';
      for (var k = 0; k < 8; k++) { cd.rotate(Math.PI / 4); cd.beginPath(); cd.arc(R * .56, 0, R * .07, 0, 7); cd.fill(); }
      cd.restore();
      cd.fillStyle = '#f6f0e7'; cd.beginPath(); cd.arc(0, 0, R * .3, 0, 7); cd.fill();
      cd.fillStyle = '#87531f'; cd.beginPath(); cd.arc(0, 0, R * .14, 0, 7); cd.fill();
      cd.restore(); cd.globalAlpha = 1;
    }
    function lancer() { if (!boucle) { boucle = true; avantT = performance.now(); requestAnimationFrame(image); } }
    function image(t) {
      var dt = Math.min(50, Math.max(0, t - avantT)); avantT = t;
      if (trajet) {
        var a = Math.min(1, (t - trajet.t0) / trajet.duree), p = trajet.chemin(a);
        poncer(p.x * L, p.y * H);
        if (a >= 1) { var f = trajet.fin; trajet = null; dernier = null; f(); }
      }
      angle += dt * .02;
      var cible = pos && !fini && (trajet || pos.garde || dernier) ? 1 : 0;
      visible += (cible - visible) * Math.min(1, dt / 130);
      poussiere = poussiere.filter(function (g) {
        g.v += dt * .0016; var dx = pos.x - g.x, dy = pos.y - g.y;
        g.x += dx * Math.min(1, g.v * dt * .03); g.y += dy * Math.min(1, g.v * dt * .03);
        return dx * dx + dy * dy > R * R * .3;
      });
      dessiner();
      if (trajet || poussiere.length || Math.abs(cible - visible) > .02 || (dernier && !fini)) requestAnimationFrame(image);
      else boucle = false;
    }
    function suivre(chemin, duree, fin) { dernier = null; trajet = { chemin: chemin, duree: duree, fin: fin, t0: performance.now() }; lancer(); }

    function preparer() {
      if (cadre.classList.contains('pret')) return;
      usure.width = avant.naturalWidth; usure.height = avant.naturalHeight;
      var reflet = cadre.querySelector('.reflet');
      cadre.insertBefore(usure, reflet); cadre.insertBefore(dessus, invite);
      if (!souris) invite.textContent = 'Passez le doigt sur le parquet';
      taille(); remettre(); cadre.classList.add('pret');
      if ('ResizeObserver' in window) new ResizeObserver(function () { taille(); lancer(); }).observe(cadre);

      function bouge(e) {
        if (fini || (trajet && trajet.tout)) return;
        trajet = null; cadre.classList.add('commence');
        var r = cadre.getBoundingClientRect(); poncer(e.clientX - r.left, e.clientY - r.top);
      }
      function quitte() { if (trajet) return; dernier = null; lancer(); }
      cadre.addEventListener('pointermove', bouge);
      cadre.addEventListener('pointerdown', function (e) { if (!trajet || !trajet.tout) { trajet = null; dernier = null; } bouge(e); });
      ['pointerleave', 'pointerup', 'pointercancel'].forEach(function (n) { cadre.addEventListener(n, function (e) { if (n !== 'pointerup' || e.pointerType !== 'mouse') quitte(); }); });

      bAuto.addEventListener('click', function () {
        cadre.classList.add('commence');
        if (calme) { terminer(); return; }
        suivre(function (a) {
          var rang = Math.min(5, Math.floor(a * 6)), u = a * 6 - rang;
          return { x: rang % 2 ? 1 - u : u, y: .54 + (rang + u) * .075 };
        }, 4200, terminer);
        trajet.tout = true;
      });
      bRe.addEventListener('click', function () { remettre(); statut.textContent = ''; bAuto.focus(); });

      // Démonstration : un seul passage, puis c'est au visiteur
      if (!calme) quandVisible(cadre, .6, function () {
        if (nb || trajet) return;
        suivre(function (a) { var v = a * a * (3 - 2 * a); return { x: -.08 + v * .66, y: .86 - Math.sin(v * 2.4) * .14 }; }, 1700, function () { if (pos) pos.garde = true; });
      });
    }
    if (avant.complete && avant.naturalWidth) preparer(); else avant.addEventListener('load', preparer);
  });

})();
