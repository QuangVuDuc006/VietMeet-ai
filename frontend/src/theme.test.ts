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
