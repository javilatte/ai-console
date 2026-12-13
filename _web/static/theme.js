'use strict';
// Theme: auto (follows the system), light or dark. Loaded in <head> so the page never flashes the wrong one.
// It is a separate file because the page's security policy does not allow inline scripts.
(function () {
  const KEY = 'theme';
  const ORDER = ['auto', 'light', 'dark'];
  const LABEL = { auto: 'Auto', light: 'Claro', dark: 'Oscuro' };
  function stored() {
    try {
      const v = localStorage.getItem(KEY);
      return ORDER.includes(v) ? v : 'auto';
    } catch (e) {
      return 'auto';
    }
  }
  function apply(mode) {
    const root = document.documentElement;
    if (mode === 'auto') root.removeAttribute('data-theme');
    else root.setAttribute('data-theme', mode);
  }
  apply(stored());
  window.themeLabel = () => LABEL[stored()];
  window.cycleTheme = function () {
    const next = ORDER[(ORDER.indexOf(stored()) + 1) % ORDER.length];
    try {
      localStorage.setItem(KEY, next);
    } catch (e) {
      /* private mode: it just will not be remembered */
    }
    apply(next);
    return LABEL[next];
  };
})();
