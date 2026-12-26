// Asked of the editor's page by main_window.rs: which appearance the person
// saved ("light" or "dark"), or "system" when nothing is saved. null while
// the start screen still covers the editor or before a theme is applied (web/
// index.html, web/src/state/palettes.ts): there is nothing to go by yet.
(() => {
  const root = document.documentElement;
  if (document.getElementById("bn-boot") || !root.dataset.palette) return null;
  try {
    if (!localStorage.getItem("bionodulo.palette")) return "system";
  } catch {
    return "system";
  }
  return root.classList.contains("dark") ? "dark" : "light";
})()
