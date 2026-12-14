// 轻量前端增强：主题切换、链接参数保持、表格即时筛选、确认删除。无外部依赖。
document.addEventListener('DOMContentLoaded', function () {
  var url = new URL(window.location.href);
  var theme = url.searchParams.get('theme') === 'dark' ? 'dark' : 'light';

  // 主题切换：只翻转 theme 参数，保留当前页面与其它查询参数
  var toggle = document.querySelector('[data-theme-toggle]');
  if (toggle) {
    toggle.addEventListener('click', function () {
      var next = new URL(window.location.href);
      if (next.searchParams.get('theme') === 'dark') next.searchParams.set('theme', 'light');
      else next.searchParams.set('theme', 'dark');
      window.location.href = next.toString();
    });
  }

  // 站内链接自动带上当前 theme 参数，翻页不丢主题；
  // 跨端口的版本切换链接（绝对 URL 指向其它端口）不动。
  document.querySelectorAll('a[href]').forEach(function (a) {
    var raw = a.getAttribute('href');
    if (!raw || raw.charAt(0) === '#') return;
    var target;
    try { target = new URL(raw, window.location.href); } catch (e) { return; }
    if (target.origin !== window.location.origin) return;
    target.searchParams.set('theme', theme);
    a.setAttribute('href', target.pathname + target.search + target.hash);
  });

  // 表单 POST 后 redirect 会丢查询参数：在表单内注入隐藏字段，由路由回传主题。
  document.querySelectorAll('form[action]').forEach(function (form) {
    if (form.querySelector('input[name="theme"]')) return;
    var hidden = document.createElement('input');
    hidden.type = 'hidden';
    hidden.name = 'theme';
    hidden.value = theme;
    form.appendChild(hidden);
  });

  document.querySelectorAll('[data-filter-input]').forEach(function (input) {
    var target = document.querySelector(input.getAttribute('data-filter-input'));
    if (!target) return;
    input.addEventListener('input', function () {
      var keyword = input.value.trim().toLowerCase();
      target.querySelectorAll('tbody tr').forEach(function (row) {
        row.style.display = row.textContent.toLowerCase().indexOf(keyword) >= 0 ? '' : 'none';
      });
    });
  });

  document.querySelectorAll('form[data-confirm]').forEach(function (form) {
    form.addEventListener('submit', function (event) {
      if (!window.confirm(form.getAttribute('data-confirm'))) event.preventDefault();
    });
  });
});
