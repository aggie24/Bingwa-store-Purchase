(function () {
  // Confirm destructive actions
  document.querySelectorAll('form[data-confirm]').forEach(function (f) {
    f.addEventListener('submit', function (e) {
      if (!window.confirm(f.getAttribute('data-confirm'))) e.preventDefault();
    });
  });
  // Clear a field's error as soon as the person edits it
  document.querySelectorAll('.is-invalid').forEach(function (el) {
    el.addEventListener('input', function () {
      el.classList.remove('is-invalid');
      var fb = el.parentNode.querySelectorAll('.invalid-feedback');
      fb.forEach(function (n) { n.remove(); });
    }, { once: true });
  });
  // Prevent double submits (double STK pushes)
  document.querySelectorAll('form[data-disable-on-submit]').forEach(function (f) {
    f.addEventListener('submit', function () {
      var b = f.querySelector('button[type=submit]');
      if (b) { setTimeout(function () { b.disabled = true; b.textContent = 'Sending…'; }, 0); }
    });
  });
  // Copy tracking link
  document.querySelectorAll('[data-copy]').forEach(function (b) {
    b.addEventListener('click', function () {
      var text = b.getAttribute('data-copy'), label = b.textContent;
      (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject()).then(function () {
        b.textContent = 'Link copied'; setTimeout(function () { b.textContent = label; }, 2000);
      }, function () { window.prompt('Copy this link:', text); });
    });
  });
  // Poll order status while waiting for payment or delivery
  var card = document.getElementById('order-card');
  if (card) {
    var pay = card.dataset.payment, ful = card.dataset.fulfilment;
    var waiting = pay === 'processing' || (pay === 'paid' && ful === 'queued');
    if (waiting) {
      var tries = 0, delay = pay === 'processing' ? 4000 : 15000;
      var tick = function () {
        tries++;
        fetch(card.dataset.pollUrl, { headers: { 'Accept': 'application/json' }, credentials: 'same-origin' })
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (d) {
            if (d && (d.payment_status !== pay || d.fulfilment_status !== ful)) { window.location.reload(); return; }
            if (tries < 90) setTimeout(tick, delay);
          }).catch(function () { if (tries < 90) setTimeout(tick, delay * 2); });
      };
      setTimeout(tick, delay);
    }
  }
})();
