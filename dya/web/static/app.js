// 晨报 · 渐进增强：没有这个脚本，所有动作照样能用（表单 POST）。
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const root = document.documentElement;
  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  const smooth = () => (calm.matches ? 'auto' : 'smooth');

  // 夜读 / 日读
  const theme = $('.theme');
  const isDark = () => (root.dataset.theme ? root.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches);
  if (theme) {
    theme.hidden = false;
    const label = () => { theme.textContent = isDark() ? '日读' : '夜读'; };
    label();
    theme.addEventListener('click', () => {
      root.dataset.theme = isDark() ? 'light' : 'dark';
      try { localStorage.setItem('dya-theme', root.dataset.theme); } catch (e) { /* 隐私模式 */ }
      label();
    });
  }

  let cur = null; let io = null; let afterId = null; let focusId = null;
  const items = () => $$('#brief .item');
  const pending = () => items().filter((x) => !x.classList.contains('acted'));

  function setCur(el) {
    cur = el || null;
    items().forEach((x) => x.classList.toggle('focus', x === cur));
    const dock = $('.dock');
    if (dock) dock.classList.toggle('idle', !cur);
  }

  function syncBar() {
    const b = $('#brief'); if (!b) return;
    const total = +b.dataset.total || 0; const done = +b.dataset.done || 0;
    const c = $('#count'); if (c) c.innerHTML = `<b>${done}</b> / ${total}`;
    const p = $('#prog i'); if (p) p.style.width = `${total ? (done / total) * 100 : 0}%`;
  }

  function init() {
    syncBar();
    if (io) io.disconnect();
    const list = items();
    if (!list.length) { setCur(null); return; }
    io = new IntersectionObserver((entries) => {
      entries.forEach((e) => { if (e.isIntersecting && !e.target.classList.contains('acted')) setCur(e.target); });
    }, { rootMargin: '-30% 0px -60% 0px' });
    list.forEach((x) => {
      io.observe(x);
      x.addEventListener('click', (ev) => {
        if (ev.target.closest('a,button,summary,textarea,input,form')) return;
        if (!x.classList.contains('acted')) setCur(x);
      });
      const cancel = $('.sheet-cancel', x);
      if (cancel) cancel.addEventListener('click', () => x.classList.remove('sheet'));
    });

    let target = null;
    if (focusId) target = list.find((x) => x.dataset.id === focusId);
    if (!target && afterId) {
      const i = list.findIndex((x) => x.dataset.id === afterId);
      target = list.slice(i + 1).find((x) => !x.classList.contains('acted')) || pending()[0];
    }
    const moved = Boolean(afterId || focusId);
    if (!target) target = pending()[0];
    setCur(target);
    if (moved && target) target.scrollIntoView({ behavior: smooth(), block: 'start' });
    if (moved && !target) { const d = $('.done'); if (d) d.scrollIntoView({ behavior: smooth(), block: 'center' }); }
    afterId = null; focusId = null;

    const toast = $('.toast');
    if (toast) setTimeout(() => toast.classList.add('gone'), 4500);
  }

  // 「展开 / 收起」对今日简报和找对标结果都适用（事件委托，HTMX 换页后仍有效）
  document.addEventListener('click', (e) => {
    const btn = e.target.closest('.reopen'); if (!btn) return;
    const it = btn.closest('.item'); if (!it) return;
    it.classList.toggle('open');
    btn.textContent = it.classList.contains('open') ? '收起' : '展开';
  });

  // 记住是哪一条触发了提交，换页后据此跳到下一条
  document.addEventListener('submit', (e) => {
    const undo = e.target.closest('[data-undo]');
    if (undo) { focusId = undo.dataset.undo; return; }
    const it = e.target.closest('#brief .item');
    if (it) afterId = it.dataset.id;
  }, true);
  document.body.addEventListener('htmx:afterSettle', init);

  function act(kind) {
    if (!cur) return;
    const form = $(`form[data-act="${kind}"]`, cur);
    if (form) form.requestSubmit();
  }
  function idea() {
    if (!cur) return;
    cur.classList.add('sheet');
    const ta = $('textarea', cur); if (ta) ta.focus();
  }
  const dock = $('.dock');
  if (dock) {
    $('.d-keep', dock).addEventListener('click', () => act('keep'));
    $('.d-skip', dock).addEventListener('click', () => act('skip'));
    $('.d-idea', dock).addEventListener('click', idea);
  }

  // 桌面快捷键：J/K 上下，A 入库，S 跳过，N 记灵感，U 撤销
  document.addEventListener('keydown', (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey || e.target.closest('textarea,input,select')) return;
    const list = pending(); const k = e.key.toLowerCase();
    const move = (d) => {
      if (!list.length) return;
      const i = Math.max(0, list.indexOf(cur));
      const next = list[Math.min(list.length - 1, Math.max(0, i + d))];
      setCur(next); next.scrollIntoView({ behavior: smooth(), block: 'start' });
    };
    if (k === 'j') move(1);
    else if (k === 'k') move(-1);
    else if (k === 'a') act('keep');
    else if (k === 's') act('skip');
    else if (k === 'n') { e.preventDefault(); idea(); }
    else if (k === 'u') { const b = $('.toast:not(.gone) button'); if (b) b.click(); }
    else if (k === 'escape' && cur) cur.classList.remove('sheet');
  });

  init();
})();
