"use client";

import { useEffect, useState } from "react";
import { applyTheme, readThemeChoice, THEME_KEY, type ThemeChoice } from "../theme";
import { Icon, type IconName } from "./ui";

const options: { value: ThemeChoice; label: string; icon: IconName }[] = [
  { value: "system", label: "System theme", icon: "monitor" },
  { value: "light", label: "Light theme", icon: "sun" },
  { value: "dark", label: "Dark theme", icon: "moon" },
];

export function ThemeControl({ inSidebar = false }: { inSidebar?: boolean }) {
  // null until mounted: the stored choice is not known during server rendering.
  const [choice, setChoice] = useState<ThemeChoice | null>(null);

  useEffect(() => { setChoice(readThemeChoice()); }, []);

  useEffect(() => {
    if (!choice) return;
    applyTheme(choice);
    if (choice !== "system") return;
    const query = matchMedia("(prefers-color-scheme: dark)");
    const follow = () => applyTheme("system");
    query.addEventListener("change", follow);
    return () => query.removeEventListener("change", follow);
  }, [choice]);

  function select(value: ThemeChoice) {
    setChoice(value);
    try { localStorage.setItem(THEME_KEY, value); } catch { /* private mode: the choice lasts for this visit */ }
  }

  return <fieldset className={`segmented ${inSidebar ? "collapsed:flex-col" : ""}`}>
    <legend className="sr-only">Theme</legend>
    {options.map((option) => <label key={option.value} title={option.label} className="segment w-7">
      <input type="radio" name="theme" value={option.value} checked={choice === option.value} onChange={() => select(option.value)} className="sr-only" />
      <Icon name={option.icon} size={14} /><span className="sr-only">{option.label}</span>
    </label>)}
  </fieldset>;
}
