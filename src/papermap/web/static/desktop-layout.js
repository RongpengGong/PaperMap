(() => {
  document.addEventListener('change', event => {
    if (!event.target.matches('.desktop-file-picker input[type=file]')) return;
    const name = document.getElementById(event.target.getAttribute('aria-describedby'));
    name.textContent = event.target.files[0]?.name || name.dataset.empty;
    name.title = event.target.files[0]?.name || '';
  });
  const desktop = matchMedia('(min-width:651px)');
  const navigation = document.querySelector('body.app > .sidebar');
  if (window.pmHasSidebarButton && navigation) {
    const root = document.documentElement;
    const key = 'pm.desktop.sidebar.collapsed';
    try {
      root.toggleAttribute('data-sidebar-collapsed', localStorage.getItem(key) === 'true');
    } catch {}
    const label = () => window.t(root.hasAttribute('data-sidebar-collapsed') ? '展开左侧栏' : '收起左侧栏');
    window.pmDesktopSidebar = {
      label,
      toggle() {
        const hadFocus = navigation.contains(document.activeElement);
        const collapsed = root.toggleAttribute('data-sidebar-collapsed');
        if (collapsed && hadFocus) document.getElementById('main_content')?.focus({preventScroll:true});
        try { localStorage.setItem(key, String(collapsed)); } catch {}
        return label();
      }
    };
  }
  for (const handle of document.querySelectorAll('[data-resize-pane]')) {
    const sidebar = handle.dataset.resizePane === 'sidebar';
    const pane = handle.previousElementSibling, next = handle.nextElementSibling;
    const key = 'pm.desktop.width.' + handle.dataset.resizePane;
    let preferred = null, drag = null;
    try {
      const n = Number(localStorage.getItem(key));
      if (Number.isFinite(n) && n > 0) preferred = n;
    } catch {}
    function bounds() {
      const available = pane.getBoundingClientRect().width + next.getBoundingClientRect().width;
      const min = sidebar ? 155 : 170;
      return {min, max: Math.max(min, Math.floor(available - (sidebar ? 330 : 240)))};
    }
    function layout() {
      if (!desktop.matches || !handle.offsetWidth) {
        pane.style.removeProperty('--user-pane-width');
        return;
      }
      const {min, max} = bounds();
      if (preferred !== null) {
        pane.style.setProperty('--user-pane-width', Math.max(min, Math.min(max, preferred)) + 'px');
      } else pane.style.removeProperty('--user-pane-width');
      handle.setAttribute('aria-valuemin', min);
      handle.setAttribute('aria-valuemax', max);
      handle.setAttribute('aria-valuenow', Math.round(pane.getBoundingClientRect().width));
    }
    function resize(width) {
      const {min, max} = bounds();
      preferred = Math.round(Math.max(min, Math.min(max, width)));
      layout();
    }
    function save() {
      const root = document.documentElement, name = handle.dataset.resizePane;
      root.toggleAttribute('data-sized-' + name, preferred !== null);
      if (preferred === null) root.style.removeProperty('--saved-' + name + '-width');
      else root.style.setProperty('--saved-' + name + '-width', preferred + 'px');
      try {
        if (preferred === null) localStorage.removeItem(key);
        else localStorage.setItem(key, preferred);
      } catch {}
    }
    function reset() { preferred = null;save();layout(); }
    handle.addEventListener('pointerdown', e => {
      if (!e.isPrimary || e.button !== 0) return;
      e.preventDefault();
      handle.focus({preventScroll:true});
      handle.setPointerCapture(e.pointerId);
      drag = {id:e.pointerId, x:e.clientX, width:pane.getBoundingClientRect().width};
      document.body.classList.add('pane-resizing');
    });
    handle.addEventListener('pointermove', e => {
      if (drag && drag.id === e.pointerId) resize(drag.width + e.clientX - drag.x);
    });
    handle.addEventListener('lostpointercapture', () => {
      drag = null;
      document.body.classList.remove('pane-resizing');
      save();
    });
    handle.addEventListener('dblclick', reset);
    handle.addEventListener('keydown', e => {
      if (e.key === 'Home') { e.preventDefault(); reset(); return; }
      if (!['ArrowLeft','ArrowRight'].includes(e.key)) return;
      e.preventDefault();
      resize(pane.getBoundingClientRect().width + (e.key === 'ArrowLeft' ? -16 : 16));
      save();
    });
    layout();
    const observer = new ResizeObserver(layout);
    observer.observe(handle.parentElement);
    if (sidebar) observer.observe(next);
    desktop.addEventListener('change', layout);
  }
})();
