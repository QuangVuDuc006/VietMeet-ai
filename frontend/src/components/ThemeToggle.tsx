import { useState } from "react";

import {
  type Theme,
  applyTheme,
  getAppliedTheme,
  persistTheme,
} from "../theme";

function ThemeIcon({ theme }: { theme: Theme }) {
  if (theme === "light") {
    return (
      <svg aria-hidden="true" viewBox="0 0 24 24">
        <path d="M12 3v2m0 14v2M3 12h2m14 0h2M5.64 5.64l1.42 1.42m9.88 9.88 1.42 1.42m0-12.72-1.42 1.42M7.06 16.94l-1.42 1.42" />
        <circle cx="12" cy="12" r="4" />
      </svg>
    );
  }
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24">
      <path d="M20 15.3A8.5 8.5 0 0 1 8.7 4a8.5 8.5 0 1 0 11.3 11.3Z" />
    </svg>
  );
}

export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(() => getAppliedTheme());
  const nextTheme: Theme = theme === "dark" ? "light" : "dark";

  const toggleTheme = () => {
    applyTheme(nextTheme);
    persistTheme(nextTheme);
    setTheme(nextTheme);
  };

  return (
    <button
      type="button"
      className="theme-toggle"
      aria-label={`Chuyển sang giao diện ${nextTheme === "dark" ? "tối" : "sáng"}`}
      aria-pressed={theme === "dark"}
      onClick={toggleTheme}
    >
      <ThemeIcon theme={nextTheme} />
      <span>{nextTheme === "dark" ? "Tối" : "Sáng"}</span>
    </button>
  );
}
