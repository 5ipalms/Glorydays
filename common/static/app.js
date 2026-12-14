// 轻量前端增强：表格即时筛选、确认删除。无外部依赖。
document.addEventListener('DOMContentLoaded', function () {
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
