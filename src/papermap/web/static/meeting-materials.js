(() => {
  const picker = document.querySelector('#meeting-materials');
  if (!picker) return;
  const form = picker.closest('form');
  const details = picker.querySelector('details'), browser = picker.querySelector('.material-browser');
  const search = browser.querySelector('input'), group = browser.querySelector('select');
  const results = browser.querySelector('.material-results'), status = browser.querySelector('[role=status]');
  const more = browser.querySelector('.material-more'), retry = browser.querySelector('.material-retry');
  const selection = picker.querySelector('.material-selection');
  const chosen = new Map(), topic = form.elements.title;
  let suggestedTitle = '';
  let kind = '', offset = 0, request = 0, timer;
  const categories = new Map([...picker.querySelectorAll('.material-kinds button')].map(btn => [btn.dataset.kind, btn.textContent]));
  const keyOf = ref => ref.kind + ':' + ref.id;
  const initial = JSON.parse(picker.dataset.initial);
  if (initial) chosen.set(keyOf(initial), initial);

  try{
    const draft=JSON.parse(localStorage.getItem('pm-meeting-draft:'+location.pathname+location.search)||'{}');
    if(Array.isArray(draft.materials)){chosen.clear();for(const ref of draft.materials)chosen.set(keyOf(ref),ref)}
  }catch{}
  function showSelection() {
    picker.selectedRefs=[...chosen.values()];
    if (!topic.value.trim() || topic.value === suggestedTitle) {
      suggestedTitle = [...chosen.values()].map(ref => ref.title).join(' · ').slice(0, topic.maxLength);
      topic.value = suggestedTitle;
    }
    selection.replaceChildren(...Array.from(chosen.values(), ref => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.dataset.selectedMaterial = '';
      btn.dataset.kind = ref.kind;
      btn.dataset.id = ref.id;
      btn.textContent = categories.get(ref.kind) + ' · ' + ref.title + ' ×';
      btn.setAttribute('aria-label', window.t('移除') + ' ' + ref.title);
      btn.onclick = () => toggle(ref);
      return btn;
    }));
    for (const input of results.querySelectorAll('input')) input.checked = chosen.has(input.value);
  }
  function toggle(ref) {
    const key = keyOf(ref);
    if (chosen.has(key)) chosen.delete(key); else chosen.set(key, ref);
    showSelection();
    form.dispatchEvent(new Event('input', {bubbles:true}));
  }
  function resultRow(ref) {
    const label = document.createElement('label'), cb = document.createElement('input'), title = document.createElement('span');
    cb.type = 'checkbox'; cb.value = keyOf(ref); cb.checked = chosen.has(cb.value);
    cb.onchange = () => toggle(ref);
    title.textContent = ref.title;
    label.append(cb, title);
    if (ref.hint && ref.hint !== ref.title) {
      const small = document.createElement('small'); small.textContent = ref.hint; title.append(small);
    }
    return label;
  }
  async function load() {
    const ticket = ++request;
    more.hidden = retry.hidden = true;
    status.textContent = window.t('加载中…');
    const query = new URLSearchParams({kind,q:search.value,group:kind==='paper'?group.value:'',offset});
    try {
      const res = await fetch('/api/meetings/materials?' + query);
      if (!res.ok) throw new Error();
      const data = await res.json();
      if (ticket !== request) return;
      results.append(...data.items.map(resultRow));
      offset += data.items.length;
      status.textContent = offset ? '' : window.t('没有匹配的资料');
      more.hidden = !data.more;
    } catch {
      if (ticket === request) { status.textContent = window.t('资料加载失败'); retry.hidden = false; }
    }
  }
  function refresh(delay = 0) {
    clearTimeout(timer); request++; offset = 0;
    results.replaceChildren(); more.hidden = retry.hidden = true;
    timer = setTimeout(load, delay);
  }
  for (const btn of picker.querySelectorAll('.material-kinds button')) btn.onclick = () => {
    kind = btn.dataset.kind; browser.hidden = false; group.hidden = kind !== 'paper';
    picker.querySelectorAll('.material-kinds button').forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
    search.value = ''; refresh(); search.focus();
  };
  search.oninput = e => { e.stopPropagation(); refresh(140); };
  search.onkeydown = e => { if (e.key === 'Enter') e.preventDefault(); };
  group.oninput = e => e.stopPropagation();
  group.onchange = () => refresh();
  more.onclick = retry.onclick = load;
  for (const event of ['click','focus']) form.elements.title.addEventListener(event, () => { details.open = true; });
  showSelection();
})();
