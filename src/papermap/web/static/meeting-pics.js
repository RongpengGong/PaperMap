// Pictures in a meeting: pasted, dropped or picked ones wait above the composer; a click enlarges.
(() => {
  const t = window.t || (s => s), MAX = 4, EDGE = 2000;
  const toast = text => window.pmToast?.(text);
  const pictures = list => [...(list || [])].filter(f => /^image\//.test(f.type));
  const holds = e => !!e.dataTransfer && [...e.dataTransfer.items || []].some(i => i.kind === "file" && /^image\//.test(i.type));

  // whatever the browser can show becomes a PNG (or a JPEG when that is far smaller) of a sane size
  async function dataUrl(file) {
    const url = URL.createObjectURL(file);
    try {
      const img = new Image(); img.src = url; await img.decode();
      const scale = Math.min(1, EDGE / Math.max(img.naturalWidth, img.naturalHeight)), canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(img.naturalWidth * scale)); canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
      const g = canvas.getContext("2d"); g.fillStyle = "#fff"; g.fillRect(0, 0, canvas.width, canvas.height);
      g.drawImage(img, 0, 0, canvas.width, canvas.height);
      const png = canvas.toDataURL("image/png");
      return png.length < 5e6 ? png : canvas.toDataURL("image/jpeg", .9);
    } finally { URL.revokeObjectURL(url); }
  }

  // tray: where the previews go; returns what the composer sends
  window.pmMeetingPictures = (tray, input, zone, button) => {
    let urls = [];
    const draw = () => {
      tray.hidden = !urls.length;
      tray.replaceChildren(...urls.map((u, i) => {
        const box = document.createElement("span"), img = document.createElement("img"), x = document.createElement("button");
        img.src = u; img.alt = t("要发送的图片"); x.type = "button"; x.textContent = "×"; x.setAttribute("aria-label", t("移除"));
        x.onclick = () => { urls.splice(i, 1); draw(); input.focus(); };
        box.append(img, x); return box;
      }));
    };
    async function add(files) {
      for (const f of files) {
        if (urls.length >= MAX) { toast(t("一次最多发 4 张图片")); break; }
        try { urls.push(await dataUrl(f)); draw(); } catch (e) { toast(t("这张图片打不开")); }
      }
      input.focus();
    }
    input.addEventListener("paste", e => { const files = pictures(e.clipboardData?.files); if (files.length) { e.preventDefault(); add(files); } });
    const pick = document.createElement("input"); pick.type = "file"; pick.accept = "image/*"; pick.multiple = true; pick.hidden = true;
    button.after(pick); button.onclick = () => pick.click();
    pick.onchange = () => { add(pictures(pick.files)); pick.value = ""; };
    // capture: the page-wide drop imports PDFs, pictures belong to the chat
    const over = on => zone.classList.toggle("mr-drop", on);
    for (const type of ["dragenter", "dragover"]) window.addEventListener(type, e => { if (holds(e)) { e.preventDefault(); e.stopImmediatePropagation(); over(true); } }, true);
    window.addEventListener("dragleave", e => { if (holds(e) || zone.classList.contains("mr-drop")) { e.stopImmediatePropagation(); if (!e.relatedTarget) over(false); } }, true);
    window.addEventListener("drop", e => {
      over(false);
      const files = pictures(e.dataTransfer?.files);
      if (!files.length) return;
      e.preventDefault(); e.stopImmediatePropagation();
      const overlay = document.getElementById("drop_overlay"); if (overlay) overlay.hidden = true;
      add(files);
    }, true);
    return { get list() { return urls; }, take() { const sent = urls; urls = []; draw(); return sent; }, put(back) { urls = [...back, ...urls].slice(0, MAX); draw(); } };
  };

  /* ---------------------------------------------------------------- pictures in the chat */
  window.pmMeetingFigure = image => {
    const fig = document.createElement("figure"), img = document.createElement("img"), cap = document.createElement("figcaption");
    const name = t("图") + image.n;
    img.src = image.src; img.alt = name + (image.caption ? " " + image.caption : ""); img.loading = "lazy"; img.tabIndex = 0; img.setAttribute("role", "button");
    cap.append(name);
    if (image.caption) { const a = document.createElement(image.url ? "a" : "span"); if (image.url) a.href = image.url; a.textContent = image.caption; cap.append(" · ", a); }
    fig.dataset.n = image.n; fig.append(img, cap);
    return fig;
  };
  function enlarge(fig) {
    const shade = document.createElement("div"), card = document.createElement("div"), x = document.createElement("button");
    shade.className = "pm-fig-zoom"; card.className = "pm-fig-zoom-card mr-zoom"; x.type = "button"; x.className = "pm-fig-zoom-x"; x.textContent = "×"; x.title = t("关闭");
    card.append(fig.querySelector("img").cloneNode(), fig.querySelector("figcaption").cloneNode(true), x); shade.append(card);
    const done = () => { shade.remove(); document.removeEventListener("keydown", key, true); };
    const key = e => { if (e.key === "Escape") { e.stopPropagation(); done(); } };
    shade.onclick = e => { if (e.target === shade || e.target === x) done(); };
    document.addEventListener("keydown", key, true); document.body.append(shade); x.focus();
  }
  async function save(img, name) {
    const blob = await (await fetch(img.src)).blob(), api = window.pywebview?.api;
    if (api?.save_data) {
      const data = await new Promise(done => { const r = new FileReader(); r.onload = () => done(r.result); r.readAsDataURL(blob); });
      await api.save_data(name + ".png", data); return;
    }
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name + ".png"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  const of = e => e.target.closest?.(".mr-pics figure");
  document.addEventListener("click", e => { if (e.target.matches?.(".mr-pics img")) enlarge(of(e)); });
  document.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.matches?.(".mr-pics img")) enlarge(of(e)); });
  document.addEventListener("contextmenu", e => {
    const fig = e.target.matches?.(".mr-pics img") && of(e), input = document.querySelector("#host-note");
    if (!fig || !window.pmMenu) return;
    e.preventDefault();
    const name = t("图") + fig.dataset.n, items = [{ label: fig.querySelector("figcaption").textContent }, { text: t("放大"), run: () => enlarge(fig) }];
    if (input) items.push({ text: t("就这张图提问"), run: () => { input.focus(); input.setRangeText(name + " ", input.selectionStart, input.selectionEnd, "end"); input.dispatchEvent(new Event("input")); } });
    items.push({ text: t("存为图片…"), run: () => save(fig.querySelector("img"), name).catch(() => toast(t("保存失败"))) });
    window.pmMenu(e.clientX, e.clientY, items);
  });
})();
