# Light/Dark Theme Toggle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an accessible header control that follows the operating-system theme on first use and persists later light/dark choices locally.

**Architecture:** A focused theme utility resolves, applies, and persists `light`/`dark` values. A React `ThemeToggle` component displays the current action and delegates browser state changes to that utility. Root-level CSS variables supply both palettes so every existing page state changes consistently.

**Tech Stack:** React 19, TypeScript 5.8, CSS custom properties, Vitest, Testing Library, Vite

## Global Constraints

- Put the toggle beside the `MVP cục bộ` label in the existing site header.
- Use `prefers-color-scheme` only when no valid explicit choice exists in `localStorage`.
- Persist only `light` or `dark` under the key `vietmeet-theme`.
- Storage failures must not break rendering or in-session toggling.
- Preserve the current layout and all transcription behavior.
- Do not add a dependency or a three-state system selector.

---

## File Structure

- Create `frontend/src/theme.ts`: theme types plus initial resolution, root application, reading, and persistence.
- Create `frontend/src/theme.test.ts`: unit tests for system fallback, saved preference priority, invalid values, and storage errors.
- Create `frontend/src/components/ThemeToggle.tsx`: accessible interactive control with inline sun/moon SVGs.
- Create `frontend/src/components/ThemeToggle.test.tsx`: interaction test for DOM state, accessible copy, and persistence.
- Modify `frontend/src/main.tsx`: apply the resolved theme before the first React render.
- Modify `frontend/src/App.tsx`: render the toggle in a header actions group.
- Modify `frontend/src/styles/global.css`: convert remaining palette literals to semantic variables and define the dark palette and toggle styling.

### Task 1: Theme state utility and startup initialization

**Files:**
- Create: `frontend/src/theme.ts`
- Create: `frontend/src/theme.test.ts`
- Modify: `frontend/src/main.tsx`

**Interfaces:**
- Produces: `type Theme = "light" | "dark"`
- Produces: `THEME_STORAGE_KEY: "vietmeet-theme"`
- Produces: `getInitialTheme(storage?, prefersDark?): Theme`
- Produces: `applyTheme(theme, root?): void`
- Produces: `getAppliedTheme(root?): Theme`
- Produces: `persistTheme(theme, storage?): void`

- [ ] **Step 1: Write failing tests for resolving the initial theme**

Create `frontend/src/theme.test.ts` with real storage-like objects and preference callbacks:

```ts
import { describe, expect, it, vi } from "vitest";

import {
  THEME_STORAGE_KEY,
  getInitialTheme,
  persistTheme,
} from "./theme";

describe("getInitialTheme", () => {
  it("uses the operating-system preference when there is no saved theme", () => {
    const storage = { getItem: vi.fn(() => null) };

    expect(getInitialTheme(storage, () => true)).toBe("dark");
    expect(getInitialTheme(storage, () => false)).toBe("light");
  });

  it("gives a valid saved theme priority over the operating system", () => {
    const storage = { getItem: vi.fn(() => "light") };

    expect(getInitialTheme(storage, () => true)).toBe("light");
    expect(storage.getItem).toHaveBeenCalledWith(THEME_STORAGE_KEY);
  });

  it("ignores an invalid saved value", () => {
    const storage = { getItem: vi.fn(() => "sepia") };

    expect(getInitialTheme(storage, () => true)).toBe("dark");
  });

  it("falls back to the system preference when storage cannot be read", () => {
    const storage = {
      getItem: vi.fn(() => {
        throw new DOMException("blocked");
      }),
    };

    expect(getInitialTheme(storage, () => true)).toBe("dark");
  });
});

describe("persistTheme", () => {
  it("does not throw when browser storage rejects a write", () => {
    const storage = {
      setItem: vi.fn(() => {
        throw new DOMException("blocked");
      }),
    };

    expect(() => persistTheme("dark", storage)).not.toThrow();
  });
});
```

- [ ] **Step 2: Run the utility tests and confirm RED**

Run:

```powershell
npm test -- --run src/theme.test.ts
```

from `frontend/`.

Expected: FAIL because `./theme` does not exist.

- [ ] **Step 3: Implement the minimal theme utility**

Create `frontend/src/theme.ts`:

```ts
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
```

- [ ] **Step 4: Initialize the root theme before React renders**

In `frontend/src/main.tsx`, import the utility and apply it immediately before `createRoot`:

```ts
import { App } from "./App";
import "./styles/global.css";
import { applyTheme, getInitialTheme } from "./theme";

applyTheme(getInitialTheme());
```

Keep the existing root-element validation and `StrictMode` render unchanged.

- [ ] **Step 5: Run tests and type checking to confirm GREEN**

Run from `frontend/`:

```powershell
npm test -- --run src/theme.test.ts
npm run typecheck
```

Expected: all theme tests PASS and TypeScript exits with code 0.

- [ ] **Step 6: Commit the utility task**

```powershell
git add frontend/src/theme.ts frontend/src/theme.test.ts frontend/src/main.tsx
git commit -m "feat(frontend): initialize persisted color theme"
```

### Task 2: Accessible header toggle

**Files:**
- Create: `frontend/src/components/ThemeToggle.tsx`
- Create: `frontend/src/components/ThemeToggle.test.tsx`
- Modify: `frontend/src/App.tsx`

**Interfaces:**
- Consumes: `Theme`, `applyTheme`, `getAppliedTheme`, and `persistTheme` from `frontend/src/theme.ts`.
- Produces: `ThemeToggle(): JSX.Element` with a native button whose pressed state means dark mode is active.

- [ ] **Step 1: Write the failing interaction test**

Create `frontend/src/components/ThemeToggle.test.tsx`:

```tsx
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { THEME_STORAGE_KEY } from "../theme";
import { ThemeToggle } from "./ThemeToggle";

describe("ThemeToggle", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.dataset.theme = "light";
    document.documentElement.style.colorScheme = "light";
  });

  it("switches the root to dark mode and persists the explicit choice", async () => {
    const user = userEvent.setup();
    render(<ThemeToggle />);

    const toggle = screen.getByRole("button", {
      name: "Chuyển sang giao diện tối",
    });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    expect(toggle).toHaveTextContent("Tối");

    await user.click(toggle);

    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    expect(document.documentElement.style.colorScheme).toBe("dark");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    expect(toggle).toHaveAccessibleName("Chuyển sang giao diện sáng");
    expect(toggle).toHaveTextContent("Sáng");
  });
});
```

- [ ] **Step 2: Run the component test and confirm RED**

Run from `frontend/`:

```powershell
npm test -- --run src/components/ThemeToggle.test.tsx
```

Expected: FAIL because `ThemeToggle.tsx` does not exist.

- [ ] **Step 3: Implement the minimal component**

Create `frontend/src/components/ThemeToggle.tsx`:

```tsx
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
```

- [ ] **Step 4: Render the toggle beside the environment label**

In `frontend/src/App.tsx`, import `ThemeToggle` and replace the standalone environment label with:

```tsx
<div className="header-actions">
  <span className="environment-label">MVP cục bộ</span>
  <ThemeToggle />
</div>
```

- [ ] **Step 5: Run the focused and full component tests**

Run from `frontend/`:

```powershell
npm test -- --run src/components/ThemeToggle.test.tsx
npm test -- --run src/components
```

Expected: the new interaction test and all existing component tests PASS.

- [ ] **Step 6: Commit the component task**

```powershell
git add frontend/src/components/ThemeToggle.tsx frontend/src/components/ThemeToggle.test.tsx frontend/src/App.tsx
git commit -m "feat(frontend): add accessible theme toggle"
```

### Task 3: Complete dark palette and responsive styling

**Files:**
- Modify: `frontend/src/styles/global.css`

**Interfaces:**
- Consumes: `data-theme="light" | "dark"` on `document.documentElement`.
- Produces: semantic colors for page, panels, controls, progress, failures, transcript interactions, and the theme toggle.

- [ ] **Step 1: Add semantic light-palette variables**

Extend `:root` with the exact tokens below and update existing selectors to use them instead of palette literals:

```css
--page: #eef4f5;
--grid-line: rgb(227 238 239 / 0.72);
--field-label: #304a4f;
--placeholder: #71858a;
--disabled-surface: #e9f0f1;
--disabled-ink: #687c80;
--accent-line: #9bc9c6;
--accent-selection-line: #8bbfbc;
--surface-hover: #f9fcfc;
--progress-track: #dce6e7;
--skeleton: #e3ebec;
--danger-wash: rgb(250 236 236 / 0.45);
```

Use `var(--page)` and `var(--grid-line)` for `html`/`body`, and replace the corresponding hardcoded colors throughout the file.

- [ ] **Step 2: Add the dark palette**

Immediately after `:root`, add:

```css
:root[data-theme="dark"] {
  color-scheme: dark;
  --page: #091416;
  --grid-line: rgb(40 67 71 / 0.36);
  --surface: #102023;
  --surface-muted: #0c1a1d;
  --ink: #e8f3f3;
  --ink-muted: #9fb3b6;
  --line: #294044;
  --line-strong: #3a565a;
  --field-label: #bfd0d2;
  --placeholder: #84999d;
  --disabled-surface: #17282b;
  --disabled-ink: #84999d;
  --accent: #55c9c2;
  --accent-hover: #73d8d2;
  --accent-soft: #153b3a;
  --accent-line: #397c78;
  --accent-selection-line: #45968f;
  --surface-hover: #14272a;
  --progress-track: #253a3e;
  --skeleton: #213538;
  --danger: #ff9b9b;
  --danger-soft: #3a2023;
  --danger-wash: rgb(111 38 45 / 0.24);
  --shadow: 0 18px 50px rgb(0 0 0 / 0.28);
}
```

- [ ] **Step 3: Style the header group and toggle**

Add:

```css
.header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.theme-toggle {
  min-height: 36px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--ink);
  padding: 7px 10px;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 0.78rem;
  font-weight: 700;
  cursor: pointer;
  transition:
    border-color 150ms ease,
    background-color 150ms ease,
    color 150ms ease,
    transform 120ms ease;
}

.theme-toggle:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.theme-toggle:active {
  transform: translateY(1px);
}

.theme-toggle svg {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}
```

Include `.theme-toggle` in the existing `button:focus-visible` selector. At `max-width: 640px`, hide only `.environment-label` if the two controls do not fit; keep the theme control visible.

- [ ] **Step 4: Run the complete automated verification**

Run from `frontend/`:

```powershell
npm test
npm run typecheck
npm run build
```

Expected: all Vitest tests PASS, TypeScript exits with code 0, and Vite produces `frontend/dist` without errors.

- [ ] **Step 5: Rebuild and visually verify the running web container**

Run from the project root:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build --force-recreate web
```

Open `http://localhost:3000` and verify:

- The first load matches the operating-system theme when `vietmeet-theme` is absent.
- The header toggle remains visible at desktop and mobile widths.
- Toggling updates the page immediately and survives a reload.
- Upload, progress, failure, and transcript surfaces remain readable in both themes.
- Keyboard focus is visible on the toggle.

- [ ] **Step 6: Commit the palette and plan**

```powershell
git add frontend/src/styles/global.css docs/superpowers/plans/2026-07-20-light-dark-theme-toggle.md
git commit -m "feat(frontend): style light and dark themes"
```
