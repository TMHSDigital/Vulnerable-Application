(function () {
  'use strict';
  var form = document.getElementById('checkout-form');
  if (!form) return;
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var lines = Array.prototype.map.call(document.querySelectorAll('#checkout-lines tr[data-product]'), function (row) {
      return {
        product_id: Number(row.getAttribute('data-product')),
        qty: Number(row.getAttribute('data-qty')),
        unit_price: Number(row.getAttribute('data-price')),
      };
    });
    var credit = form.querySelector('input[name=use_credit]');
    var body = { lines: lines, note: form.note.value, use_credit: Boolean(credit && credit.checked) };
    fetch('/api/checkout', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then(function (res) {
      return res.json().then(function (data) { return { ok: res.ok, data: data }; });
    }).then(function (r) {
      if (r.ok) {
        window.location = '/account?notice=' + encodeURIComponent('Thank you! Order #' + r.data.id + ' is confirmed.');
      } else {
        var err = document.getElementById('checkout-error');
        err.textContent = r.data.error || 'Checkout failed.';
        err.hidden = false;
      }
    });
  });
}());
