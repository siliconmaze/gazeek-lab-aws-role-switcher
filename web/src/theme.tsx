import { useEffect, useState } from "react";

// Light or dark. Until you choose, the page follows the device's setting; a choice is kept in this browser only.
export type Theme = "light" | "dark";
const KEY = "awsr-theme";
const media = () => window.matchMedia("(prefers-color-scheme: light)");

function saved(): Theme | null {
  try {
    const t = localStorage.getItem(KEY);
    return t === "light" || t === "dark" ? t : null;
  } catch {
    return null;
  }
}

export function initialTheme(): Theme {
  return saved() ?? (media().matches ? "light" : "dark");
}

export function applyTheme(t: Theme) {
  document.documentElement.dataset.theme = t;
}

export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(initialTheme);
  useEffect(() => applyTheme(theme), [theme]);
  // Follow the device while no choice is saved.
  useEffect(() => {
    const m = media();
    const on = () => { if (!saved()) setTheme(m.matches ? "light" : "dark"); };
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  const next: Theme = theme === "dark" ? "light" : "dark";
  return (
    <button
      className="btn theme-btn"
      onClick={() => {
        try { localStorage.setItem(KEY, next); } catch { /* private mode: still switch for this visit */ }
        setTheme(next);
      }}
      aria-label={`Switch to ${next} theme`}
      title={`Switch to ${next} theme`}
      data-testid="theme-toggle"
      data-theme-now={theme}
    >
      {theme === "dark" ? <Sun /> : <Moon />}
    </button>
  );
}

// Shows what you switch to: the sun in the dark theme, the moon in the light one.
function Sun() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </svg>
  );
}

function Moon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
    </svg>
  );
}
