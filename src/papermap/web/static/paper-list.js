// The list owns its filters and cursors. The detail panel owns the active paper.
window.pmLibraryList = function (list, openPaper, toast) {
  const scroller = list.closest(".library-list-scroll");
  const query = document.getElementById("q"), filter = document.getElementById("status_filter");
  const count = document.querySelector("[data-list-count]");
  const rows = list.getElementsByClassName("paper-row");
  const selected = () => list.querySelector(".paper-row.selected");
  const find = id => list.querySelector('.paper-row[data-id="' + CSS.escape(String(id)) + '"]');
  function select(id) {
    selected()?.classList.remove("selected");
    find(id)?.classList.add("selected");
  }
  function params() {
    const p = new URLSearchParams();
    if (query.value.trim()) p.set("q", query.value.trim());
    if (filter.value) p.set("status", filter.value);
    if (list.dataset.c) p.set("c", list.dataset.c);
    return p;
  }
  let scope = params().toString(), timer, active, lastHtml, anchor;
  const observer = window.IntersectionObserver && new IntersectionObserver(entries => {
    for (const entry of entries) if (entry.isIntersecting) extend(entry.target);
  }, { root: scroller, rootMargin: "0px 0px 600px 0px" });
  function observe() {
    observer?.disconnect();
    const bottom = list.querySelector("[data-before]");
    if (bottom) observer?.observe(bottom);
  }
  observe();

  async function load(button) {
    const p = params(), key = p.toString(), reset = key !== scope;
    if (button && (reset || !button.isConnected)) return false;
    if (button) {
      p.set(button.dataset.after ? "after" : "before", button.dataset.after || button.dataset.before);
      button.disabled = true;
    } else if (!reset && rows.length) {
      p.set("size", rows.length);
      if (list.querySelector("[data-after]")) p.set("focus", rows[0].dataset.id);
    }
    active?.abort();
    const request = active = new AbortController();
    try {
      const r = await fetch("/papers/list?" + p, { signal: request.signal });
      if (!r.ok) throw Error();
      const html = await r.text();
      if (request.signal.aborted || key !== params().toString()) return false;
      if (!button && !reset && html === lastHtml) return true;
      const template = document.createElement("template");
      template.innerHTML = html;
      const fragment = template.content;
      const total = fragment.querySelector("[data-list-total]");
      if (total) {
        if (count) count.textContent = total.dataset.listTotal;
        const options = total.content.querySelector("select");
        if (options && filter.innerHTML !== options.innerHTML) {
          filter.replaceChildren(...options.childNodes);
          // Moving optgroups between selects can reset the browser's selected option.
          filter.value = p.get("status") || "";
        }
        total.remove();
      }
      if (button) {
        const first = button.dataset.after && rows[0];
        const top = first && first.getBoundingClientRect().top;
        button.replaceWith(fragment);
        if (first) scroller.scrollTop += first.getBoundingClientRect().top - top;
        lastHtml = null;
      } else {
        const multi = reset ? [] : [...list.querySelectorAll(".paper-row.multi")].map(r => r.dataset.id);
        list.replaceChildren(fragment);
        if (reset) { anchor = null; scroller.scrollTop = 0; }
        if (multi.length) {
          const ids = new Set(multi);
          for (const row of rows) if (ids.has(row.dataset.id)) row.classList.add("multi");
        }
        scope = key;
        lastHtml = html;
      }
      select(list.dataset.selected);
      observe();
      return true;
    } catch (error) {
      if (!request.signal.aborted) toast(t("资料加载失败"));
      return false;
    } finally {
      if (button) button.disabled = false;
      if (active === request) active = null;
    }
  }
  function extend(button) {
    if (button._loading) return button._loading;
    if (active) return false;
    return button._loading = load(button).finally(() => { delete button._loading; });
  }
  function refresh() {
    clearTimeout(timer);
    return load();
  }
  function search(event) {
    active?.abort();
    clearTimeout(timer);
    if (!event.isComposing) timer = setTimeout(refresh, 180);
  }
  query.addEventListener("input", search);
  query.addEventListener("compositionend", search);
  filter.addEventListener("change", refresh);
  list.addEventListener("click", e => {
    const more = e.target.closest(".list-more");
    if (more) { extend(more); return; }
    const row = e.target.closest(".paper-row");
    if (!row) return;
    e.preventDefault();
    if (e.metaKey || e.ctrlKey) {
      if (!list.querySelector(".multi")) selected()?.classList.add("multi");
      row.classList.toggle("multi");
      anchor = row.dataset.id;
      return;
    }
    const start = e.shiftKey && (find(anchor) || selected());
    if (start) {
      const items = [...rows];
      const [i, j] = [items.indexOf(start), items.indexOf(row)].sort((a, b) => a - b);
      items.forEach((item, k) => item.classList.toggle("multi", k >= i && k <= j));
      return;
    }
    list.querySelectorAll(".multi").forEach(item => item.classList.remove("multi"));
    anchor = row.dataset.id;
    openPaper(anchor);
  });
  document.addEventListener("keydown", async e => {
    if (!["ArrowDown", "ArrowUp"].includes(e.key) || e.defaultPrevented || e.isComposing ||
        e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.target.isContentEditable ||
        e.target.closest("textarea, input, select, [role=textbox], [role=separator], dialog, .jump, #jot_drawer") ||
        document.querySelector("dialog[open], .jump, .welcome, #jot_drawer:not([hidden])")) return;
    const current = selected();
    const step = e.key === "ArrowDown" ? "nextElementSibling" : "previousElementSibling";
    let next = current ? current[step] : rows[0];
    if (!next) return;
    e.preventDefault();
    if (next.matches(".list-more")) {
      if (!await extend(next) || selected() !== current) return;
      next = current[step];
    }
    if (!next?.matches(".paper-row") || e.target !== document.activeElement) return;
    list.querySelectorAll(".multi").forEach(row => row.classList.remove("multi"));
    anchor = next.dataset.id;
    openPaper(anchor);
    next.scrollIntoView({ block: "nearest" });
  });
  if (new URLSearchParams(location.search).has("id")) selected()?.scrollIntoView({ block: "nearest" });
  return { params, select, refresh };
};
