/* 在 Vue 挂载前恢复本地主题与动效偏好，避免刷新时先闪默认配色或动效。与 src/theme.ts、src/motion.ts 保持同步。 */
(function () {
  try {
    var root = document.documentElement;
    var meta = document.querySelector('meta[name="theme-color"]');
    var storage = window.localStorage;
    var mode = storage.getItem('model-checkup-theme');
    var accent = storage.getItem('model-checkup-accent');
    var motion = storage.getItem('model-checkup-motion');
    var size = Number(storage.getItem('model-checkup-font-size'));
    if ([14, 16, 18, 20].indexOf(size) !== -1) root.style.setProperty('--font-scale', String(size / 14));
    var colors = { warm: ['#b9363d', '#171413'], ocean: ['#1f6e9e', '#121b21'], forest: ['#2f7259', '#121a16'], violet: ['#6d50a8', '#18141f'], amber: ['#956013', '#191610'] };
    var dark = mode === 'dark' || (mode !== 'light' && window.matchMedia('(prefers-color-scheme: dark)').matches);
    if (!Object.prototype.hasOwnProperty.call(colors, accent)) accent = 'warm';
    root.dataset.theme = dark ? 'dark' : 'light';
    root.dataset.accent = accent;
    root.dataset.motion = motion === 'on' || motion === 'off' ? motion : 'system';
    if (meta) meta.setAttribute('content', colors[accent][dark ? 1 : 0]);
  } catch (error) { /* 显示偏好不可用时使用 CSS 默认暖色与默认动效，不阻止页面启动。 */ }
})();
