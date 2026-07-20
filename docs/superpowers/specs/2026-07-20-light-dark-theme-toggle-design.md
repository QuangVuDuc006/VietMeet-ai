# Light/Dark Theme Toggle Design

## Goal

Add a compact light/dark appearance control to the VietMeet web interface without changing the existing layout or transcription workflow.

## User experience

- Place the control in the site header beside the `MVP cục bộ` label.
- Show a sun or moon icon plus the Vietnamese label `Sáng` or `Tối` so the action is understandable without relying on the icon alone.
- On the first visit, use the operating system preference from `prefers-color-scheme`.
- After the user changes the theme, remember that explicit choice in `localStorage` and reuse it on later visits.
- Keep keyboard focus visible and expose the current state and action through an accessible button label.

## Architecture

Create a small theme utility that owns the `light`/`dark` type, determines the initial theme, applies it to `document.documentElement.dataset.theme`, and persists explicit user choices. The React toggle component consumes that utility and owns only the interactive state.

Apply the theme on the root HTML element so page backgrounds, the application shell, form controls, progress views, failure views, and transcript views share one source of truth. Existing light colors become semantic CSS variables. Dark mode overrides those variables under `:root[data-theme="dark"]` and sets the corresponding `color-scheme` value for native controls.

## Data flow

1. Read the saved theme if it is a valid `light` or `dark` value.
2. If there is no valid saved value, read the operating system preference.
3. Apply the resolved theme to the HTML element before or during initial application startup.
4. When the button is pressed, switch to the opposite theme, apply it immediately, and save it.

Operating-system changes after an explicit user choice do not override that saved choice. Clearing browser storage restores system-controlled initialization on the next load.

## Error handling

Treat unavailable or failing browser storage as non-fatal. The toggle still works for the current page session. Ignore invalid stored values and fall back to the operating system preference.

## Testing

- Verify the system preference is used when no valid saved value exists.
- Verify a saved preference takes priority over the system preference.
- Verify pressing the control updates the HTML theme, visible label, accessible state, and persisted value.
- Verify invalid or unavailable storage falls back safely.
- Run the full frontend test suite, TypeScript check, and production build.

## Out of scope

- A three-state `system/light/dark` selector.
- Server-side storage or user accounts.
- Changes to transcription behavior or API contracts.
