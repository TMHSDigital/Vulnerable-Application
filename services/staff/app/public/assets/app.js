(function () {
  'use strict';

  function cookie(name) {
    var m = document.cookie.match(new RegExp('(?:^|;\\s*)' + name + '=([^;]*)'));
    return m ? m[1] : '';
  }

  function csrf() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') : '';
  }

  // Review moderation buttons post in the background and tag the request with the desk reference.
  document.querySelectorAll('[data-review-action]').forEach(function (button) {
    button.addEventListener('click', function () {
      var body = new URLSearchParams({ _token: csrf(), action: button.dataset.reviewAction });
      fetch('/reviews/' + button.dataset.reviewId, {
        method: 'POST',
        headers: { 'X-Desk-Ref': cookie('ng_ref') },
        body: body
      }).then(function (res) {
        if (res.ok) {
          var card = button.closest('.review');
          if (card) { card.remove(); }
        }
      });
    });
  });
}());
