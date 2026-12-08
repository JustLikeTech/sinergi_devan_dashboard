// Classic blocking script, first in <head>: applies saved preferences before first paint (R46).
(function () {
  var html = document.documentElement;
  var scales = [100, 125, 150, 175, 200];
  var cursors = ['normal', 'large', 'xlarge'];
  function get(k) {
    try { return localStorage.getItem(k); } catch { return null; }
  }
  window.sawahkuApplyPrefs = function (p) {
    var scale = scales.indexOf(p.text_scale) >= 0 ? p.text_scale : 100;
    html.style.fontSize = scale + '%';
    html.classList.toggle('hc', p.high_contrast === true);
    html.classList.toggle('reduce-motion', p.reduce_motion === true);
    html.dataset.cursor = cursors.indexOf(p.cursor) >= 0 ? p.cursor : 'normal';
  };
  var saved = {};
  try { saved = JSON.parse(get('sawahku_prefs')) || {}; } catch { saved = {}; }
  window.sawahkuApplyPrefs(saved);
  html.dataset.mode = get('sawahku_mode') === 'professional' ? 'professional' : 'amateur';
})();
