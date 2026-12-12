// Run as a DevTools snippet on the library page of a disposable 25-paper fixture.
// Keep the window in front. The PDF reader can record reading progress in this fixture.
(async () => {
  const sidebar = document.querySelector("body > .sidebar");
  const list = document.querySelector(".list-pane");
  const rows = [...list.querySelectorAll(".paper-row")];
  const panelId = () => document.querySelector("#detail .panel")?.dataset.paper;
  const targets = rows.filter(row => row.dataset.id !== panelId()).slice(0, 24);
  if (targets.length < 24) throw Error("This check requires 24 other papers.");
  const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
  function bounds(element) {
    const { left, width } = element.getBoundingClientRect();
    return [left, width];
  }
  const geometry = () => [...bounds(sidebar), ...bounds(list)];
  const initial = geometry();
  function checkLayout() {
    if (!sidebar.isConnected || !list.isConnected || !rows[0].isConnected) throw Error("Library was remounted.");
    if (geometry().some((value, i) => Math.abs(value - initial[i]) > 0.5)) throw Error("Pane bounds changed.");
  }
  const times = [];
  for (const row of targets) {
    const start = performance.now();
    row.click();
    do {
      await frame();
      checkLayout();
      if (performance.now() - start > 10000) throw Error("Panel timed out: " + row.dataset.id);
    } while (panelId() !== row.dataset.id);
    await frame();
    times.push(performance.now() - start);
  }
  const burst = [...targets].reverse();
  for (const row of burst) row.click();
  const last = burst.at(-1).dataset.id;
  const deadline = performance.now() + 10000;
  while (panelId() !== last) {
    await frame();
    checkLayout();
    if (performance.now() > deadline) throw Error("The last selection did not load.");
  }
  // Give stale in-flight responses time to arrive.
  const settle = performance.now() + 1000;
  while (performance.now() < settle) {
    await frame();
    checkLayout();
    if (panelId() !== last || list.querySelector(".selected")?.dataset.id !== last) {
      throw Error("An older selection replaced the active paper.");
    }
  }
  return { papers: times.length, paneBounds: initial, lastPaper: last, clickToFrameMs: times };
})()
