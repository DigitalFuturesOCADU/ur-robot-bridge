// UR Robot Bridge site: the contents sidebar, step ticks, copy buttons and OS tabs.
// Every page loads this. It needs no other files.
(function () {
  var main = document.querySelector('main');
  var toc = document.querySelector('nav.toc');

  // Menu button on narrow screens.
  var header = document.querySelector('.site-header');
  var menu = header && header.querySelector('.menu-button');
  if (menu) {
    menu.addEventListener('click', function () {
      var open = header.classList.toggle('open');
      menu.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
  }

  // Contents. A page with steps (section.step) gets numbered steps grouped by
  // part, with ticks saved in this browser. Other pages list their h2s.
  var steps = main ? Array.prototype.slice.call(main.querySelectorAll('section.step')) : [];
  var links = {};

  function item(list, id, title, n) {
    var li = document.createElement('li');
    var a = document.createElement('a');
    a.href = '#' + id;
    a.innerHTML = '<span class="n"></span><span></span>';
    a.firstChild.textContent = n || '';
    a.lastChild.textContent = title;
    li.appendChild(a);
    list.appendChild(li);
    links[id] = a;
    return li;
  }

  function group(title) {
    if (title) {
      var h = document.createElement('h2');
      h.textContent = title;
      toc.appendChild(h);
    }
    var ol = document.createElement('ol');
    toc.appendChild(ol);
    return ol;
  }

  function headingText(h) {
    return h.getAttribute('data-toc') || h.textContent.trim();
  }

  if (toc && main) {
    toc.setAttribute('aria-label', 'On this page');
    if (steps.length) {
      var progress = document.createElement('div');
      progress.className = 'progress';
      progress.innerHTML = '<div class="bar"><span></span></div><p></p>';
      toc.appendChild(progress);
      var n = 0;
      main.querySelectorAll('.part').forEach(function (part) {
        var h = part.querySelector('h2');
        var ol = group(h ? headingText(h) : '');
        var own = part.querySelectorAll('section.step');
        if (own.length) {
          own.forEach(function (step) {
            n += 1;
            step.querySelector('.num').textContent = n;
            item(ol, step.id, step.getAttribute('data-title'), String(n));
          });
        } else {
          part.querySelectorAll('h3[id]').forEach(function (h3) { item(ol, h3.id, headingText(h3)); });
        }
      });
    } else {
      var ol = group(toc.getAttribute('data-title') || 'On this page');
      main.querySelectorAll('h2[id]').forEach(function (h2) { item(ol, h2.id, headingText(h2)); });
    }
  }

  // Ticks, saved per page.
  if (steps.length && toc) {
    var KEY = 'urbridge-done-' + (document.body.getAttribute('data-page') || location.pathname);
    var done = {};
    try { done = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) { done = {}; }
    var save = function () { try { localStorage.setItem(KEY, JSON.stringify(done)); } catch (e) {} };
    var bar = toc.querySelector('.progress .bar span');
    var text = toc.querySelector('.progress p');

    var render = function () {
      var count = 0;
      steps.forEach(function (step) {
        var d = !!done[step.id];
        if (d) count++;
        step.classList.toggle('is-done', d);
        step.querySelector('.done-toggle input').checked = d;
        if (links[step.id]) links[step.id].parentNode.classList.toggle('is-done', d);
      });
      bar.style.width = (100 * count / steps.length) + '%';
      text.textContent = count + ' of ' + steps.length + ' steps done';
    };

    steps.forEach(function (step) {
      var label = document.createElement('label');
      label.className = 'done-toggle';
      var box = document.createElement('input');
      box.type = 'checkbox';
      label.appendChild(box);
      label.appendChild(document.createTextNode('I have done this step'));
      step.appendChild(label);
      box.addEventListener('change', function () {
        if (box.checked) { done[step.id] = true; } else { delete done[step.id]; }
        save(); render();
      });
    });

    var reset = document.createElement('button');
    reset.className = 'reset';
    reset.type = 'button';
    reset.textContent = 'Clear my ticks';
    reset.addEventListener('click', function () { done = {}; save(); render(); });
    toc.appendChild(reset);
    render();
  }

  // Highlight the part being read.
  var targets = Object.keys(links).map(function (id) { return document.getElementById(id); }).filter(Boolean);
  function markActive() {
    var line = window.innerHeight * 0.35, current = null;
    targets.forEach(function (t) {
      var box = t.closest('section') || t;
      var r = box.getBoundingClientRect();
      if (r.top < line && r.bottom > 0) current = t.id;
    });
    Object.keys(links).forEach(function (k) { links[k].classList.toggle('active', k === current); });
  }
  if (targets.length) {
    window.addEventListener('scroll', markActive, { passive: true });
    window.addEventListener('resize', markActive);
    markActive();
  }

  // Copy buttons on code blocks.
  document.querySelectorAll('.code').forEach(function (block) {
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = 'Copy';
    btn.addEventListener('click', function () {
      var value = block.querySelector('pre').innerText;
      var ok = function () { btn.textContent = 'Copied'; setTimeout(function () { btn.textContent = 'Copy'; }, 1500); };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(value).then(ok, function () { btn.textContent = 'Select it'; });
      } else { btn.textContent = 'Select it'; }
    });
    block.appendChild(btn);
  });

  // OS tabs. Start on the reader's own system, and keep every tab set on the
  // page, and later pages, on the one they pick.
  var OS_KEY = 'urbridge-os';
  var saved = null;
  try { saved = localStorage.getItem(OS_KEY); } catch (e) {}
  var os = saved || (/Mac/i.test(navigator.platform || navigator.userAgent) ? 'mac' : 'win');
  var sets = document.querySelectorAll('[data-tabs]');
  function pick(value, remember) {
    os = value;
    sets.forEach(function (tabs) {
      tabs.querySelectorAll('[role=tab]').forEach(function (b) { b.setAttribute('aria-selected', b.dataset.os === value ? 'true' : 'false'); });
      tabs.querySelectorAll('[role=tabpanel]').forEach(function (p) { p.hidden = p.dataset.os !== value; });
    });
    if (remember) { try { localStorage.setItem(OS_KEY, value); } catch (e) {} }
  }
  sets.forEach(function (tabs) {
    tabs.querySelectorAll('[role=tab]').forEach(function (b) {
      b.addEventListener('click', function () { pick(b.dataset.os, true); });
    });
  });
  if (sets.length) pick(os, false);
})();
