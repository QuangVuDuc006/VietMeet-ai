export type Theme = "light" | "dark";

export const THEME_STORAGE_KEY = "vietmeet-theme";

type ReadableStorage = Pick<Storage, "getItem">;
type WritableStorage = Pick<Storage, "setItem">;

function isTheme(value: string | undefined | null): value is Theme {
  return value === "light" || value === "dark";
}

export function getInitialTheme(
  storage: ReadableStorage = window.localStorage,
  prefersDark: () => boolean = () =>
    window.matchMedia("(prefers-color-scheme: dark)").matches,
): Theme {
  try {
    const savedTheme = storage.getItem(THEME_STORAGE_KEY);
    if (isTheme(savedTheme)) {
      return savedTheme;
    }
  } catch {
    // Browser privacy settings can make storage unavailable.
  }
  return prefersDark() ? "dark" : "light";
}

export function applyTheme(
  theme: Theme,
  root: HTMLElement = document.documentElement,
): void {
  root.dataset.theme = theme;
  root.style.colorScheme = theme;
}

export function getAppliedTheme(
  root: HTMLElement = document.documentElement,
): Theme {
  return isTheme(root.dataset.theme) ? root.dataset.theme : getInitialTheme();
}

export function persistTheme(
  theme: Theme,
  storage: WritableStorage = window.localStorage,
): void {
  try {
    storage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Keep the current in-memory theme when persistence is unavailable.
  }
}
