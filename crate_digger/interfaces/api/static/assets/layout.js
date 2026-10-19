// Panel preferences belong to this browser, independently of library settings.
const root = document.documentElement;
const shell = document.querySelector(".shell");
const storageKey = "crate-digger-panels";
let saved = {};
try { saved = JSON.parse(localStorage.getItem(storageKey)) || {}; } catch { /* Use defaults. */ }
const panels = [
  { name: "nav", min: 140, max: 300, width: 180 },
  { name: "detail", min: 300, max: 560, width: 340 },
];
for (const panel of panels) {
  const stored = saved[panel.name];
  if (Number.isFinite(stored?.width)) panel.width = Math.max(panel.min, Math.min(panel.max, stored.width));
  panel.collapsed = stored?.collapsed === true;
  panel.handle = document.querySelector(`#resize-${panel.name}`);
  panel.toggle = document.querySelector(`#toggle-${panel.name}`);
}
function persist() {
  try {
    localStorage.setItem(storageKey, JSON.stringify(Object.fromEntries(
      panels.map(({ name, width, collapsed }) => [name, { width, collapsed }]),
    )));
  } catch { /* Layout remains usable when storage is unavailable. */ }
}
function apply() {
  const wide = shell.classList.contains("wide");
  const railWidth = panels.reduce((sum, panel) => sum + (panel.collapsed && !(panel.name === "detail" && wide) ? (panel.name === "nav" ? 56 : 44) : 0), 0);
  const available = Math.max(440, innerWidth - 300 - railWidth);
  const visible = panels.filter(panel => !panel.collapsed && !(panel.name === "detail" && wide));
  const desired = visible.reduce((sum, panel) => sum + panel.width, 0);
  const flexible = visible.reduce((sum, panel) => sum + panel.width - panel.min, 0);
  const excess = Math.max(0, desired - available);
  for (const panel of panels) {
    const other = panels.find(other => other !== panel);
    const otherWidth = other.collapsed || (other.name === "detail" && wide) ? 0 : other.min;
    panel.limit = Math.max(panel.min, Math.min(panel.max, available - otherWidth));
    panel.actual = Math.min(panel.width, panel.limit);
    if (visible.includes(panel) && flexible > 0)
      panel.actual = Math.round(panel.width - excess * (panel.width - panel.min) / flexible);
    root.style.setProperty(`--${panel.name}-width`, `${panel.collapsed ? (panel.name === "nav" ? 56 : 44) : panel.actual}px`);
    root.classList.toggle(`${panel.name}-collapsed`, panel.collapsed);
    panel.toggle.setAttribute("aria-expanded", String(!panel.collapsed));
    panel.toggle.title = `${panel.collapsed ? "Expand" : "Collapse"} ${panel.name === "nav" ? "library" : "player"} sidebar`;
    panel.toggle.setAttribute("aria-label", panel.toggle.title);
    panel.handle.setAttribute("aria-valuemin", String(panel.min));
    panel.handle.setAttribute("aria-valuemax", String(panel.limit));
    panel.handle.setAttribute("aria-valuenow", String(panel.actual));
  }
}
for (const panel of panels) {
  panel.toggle.addEventListener("click", () => {
    panel.collapsed = !panel.collapsed;
    apply(); persist();
  });
  panel.handle.addEventListener("keydown", event => {
    let width = panel.actual;
    const direction = panel.name === "nav" ? 1 : -1;
    if (event.key === "ArrowLeft") width -= 16 * direction;
    else if (event.key === "ArrowRight") width += 16 * direction;
    else if (event.key === "Home") width = panel.min;
    else if (event.key === "End") width = panel.limit;
    else return;
    event.preventDefault();
    panel.width = Math.max(panel.min, Math.min(panel.limit, width));
    apply(); persist();
  });
  panel.handle.addEventListener("pointerdown", event => {
    if (event.button !== 0) return;
    event.preventDefault();
    panel.handle.focus();
    panel.handle.setPointerCapture(event.pointerId);
    root.classList.add("resizing-panels");
    const start = event.clientX;
    const width = panel.actual;
    panel.handle.onpointermove = move => {
      panel.width = Math.max(panel.min, Math.min(panel.limit,
        width + (move.clientX - start) * (panel.name === "nav" ? 1 : -1)));
      apply();
    };
    panel.handle.onlostpointercapture = () => {
      panel.handle.onpointermove = null;
      root.classList.remove("resizing-panels");
      persist();
    };
  });
}
addEventListener("resize", apply);
new MutationObserver(apply).observe(shell, { attributes: true, attributeFilter: ["class"] });
apply();
