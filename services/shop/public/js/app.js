// Small progressive enhancements shared by every page.
(function () {
  'use strict';
  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('form[data-confirm]').forEach(function (form) {
      form.addEventListener('submit', function (e) {
        if (!window.confirm(form.getAttribute('data-confirm'))) e.preventDefault();
      });
    });
    var q = document.querySelector('.site-header input[name=q]');
    if (q && window.location.pathname === '/search') {
      q.value = new URLSearchParams(window.location.search).get('q') || '';
    }
  });
}());
