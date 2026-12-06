(() => {
  const box = document.querySelector('#library-tools');
  const kind = box.dataset.kind;
  let busy = false;
  async function send(action, values) {
    if (busy) return;
    busy = true;
    try {
      const result = await pmApi('/api/library/'+kind+'/'+action, values);
      if (result.ok) {
        if (action==='create') location.assign((kind==='fields'?'/field/':'/handbook/')+result.slug);
        else location.reload();
      }
    } finally { busy = false; }
  }
  for (const action of ['create','merge']) {
    const form = box.querySelector('[data-'+action+']');
    form.onsubmit = event => { event.preventDefault(); send(action, Object.fromEntries(new FormData(form))); };
  }
  box.querySelectorAll('[data-undo]').forEach(btn => btn.onclick = () => send('undo', {source:btn.dataset.undo,target:btn.dataset.target}));
  let source = '';
  for (const tile of document.querySelectorAll('.field-tile')) {
    const slug = tile.pathname.split('/').pop();
    tile.draggable = true;
    tile.ondragstart = e => { source = slug; e.dataTransfer.setData('text/plain', slug); e.dataTransfer.effectAllowed='move'; };
    tile.ondragend = () => { source=''; document.querySelectorAll('.field-tile').forEach(t=>t.style.outline=''); };
    tile.ondragover = e => { if (source && source !== slug) { e.preventDefault(); tile.style.outline='2px solid currentColor'; } };
    tile.ondragleave = () => tile.style.outline='';
    tile.ondrop = e => { e.preventDefault(); tile.style.outline=''; if (source && source !== slug) send('merge',{source,target:slug}); };
  }
})();

// Long press arms the move. A pan before that point remains ordinary page scrolling.
(() => {
  const box = document.querySelector('#library-tools');
  const grid = document.querySelector('.field-grid');
  if (!box || !grid) return;
  let timer, gesture, target, suppressClick = false;
  function reset() {
    clearTimeout(timer);
    target?.classList.remove('merge-target');
    gesture?.tile.removeAttribute('aria-grabbed');
    gesture = target = null;
  }
  grid.addEventListener('touchstart', event => {
    reset();
    const tile = event.target.closest('.field-tile'), touch = event.touches[0];
    if (!tile || event.touches.length !== 1) return;
    suppressClick = false;
    gesture = {tile, id:touch.identifier, x:touch.clientX, y:touch.clientY, armed:false};
    timer = setTimeout(() => { if (gesture) { gesture.armed=true; tile.setAttribute('aria-grabbed','true'); } },400);
  }, {passive:true});
  grid.addEventListener('touchmove', event => {
    if (!gesture) return;
    const touch=event.touches[0];
    if (event.touches.length !== 1 || touch.identifier !== gesture.id) return reset();
    if (!gesture.armed) {
      if (Math.hypot(touch.clientX-gesture.x,touch.clientY-gesture.y)>9) reset();
      return;
    }
    event.preventDefault();
    target?.classList.remove('merge-target');
    target=document.elementFromPoint(touch.clientX,touch.clientY)?.closest('.field-tile');
    if (target === gesture.tile) target=null;
    target?.classList.add('merge-target');
  }, {passive:false});
  grid.addEventListener('contextmenu', event => { if (gesture) event.preventDefault(); });
  grid.addEventListener('touchend', event => {
    if (gesture?.armed) {
      event.preventDefault(); suppressClick=true;
      if (target) {
        const form=box.querySelector('[data-merge]');
        form.elements.source.value=decodeURIComponent(gesture.tile.pathname.split('/').pop());
        form.elements.target.value=decodeURIComponent(target.pathname.split('/').pop());
        form.requestSubmit();
      }
    }
    reset();
  }, {passive:false});
  grid.addEventListener('touchcancel',reset);
  grid.addEventListener('click', event => { if (suppressClick) {event.preventDefault();suppressClick=false;} },true);
})();
