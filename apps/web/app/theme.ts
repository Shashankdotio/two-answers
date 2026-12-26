export type ThemeChoice = "system" | "light" | "dark";
export const THEME_KEY = "twoanswers-theme";

export function readThemeChoice(): ThemeChoice {
  try {
    const stored = localStorage.getItem(THEME_KEY);
    return stored === "light" || stored === "dark" ? stored : "system";
  } catch {
    return "system";
  }
}

export function applyTheme(choice: ThemeChoice) {
  const dark = choice === "dark" || (choice === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}

export const SIDEBAR_KEY = "twoanswers-sidebar";

export function setSidebarCollapsed(collapsed: boolean) {
  if (collapsed) document.documentElement.dataset.sidebar = "collapsed";
  else delete document.documentElement.dataset.sidebar;
  try { localStorage.setItem(SIDEBAR_KEY, collapsed ? "collapsed" : "open"); } catch { /* private mode: lasts for this visit */ }
}

// Runs in <head> before first paint so neither the theme nor the sidebar jumps.
export const bootScript = `(function(){var r=document.documentElement,c,s;try{c=localStorage.getItem("${THEME_KEY}");s=localStorage.getItem("${SIDEBAR_KEY}")}catch(e){}var d=c==="dark"||(c!=="light"&&matchMedia("(prefers-color-scheme: dark)").matches);r.dataset.theme=d?"dark":"light";if(s==="collapsed")r.dataset.sidebar=s})()`;
