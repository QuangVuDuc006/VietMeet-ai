---
name: Velocity Flux
colors:
  surface: '#f9f9ff'
  surface-dim: '#d3daef'
  surface-bright: '#f9f9ff'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#f1f3ff'
  surface-container: '#e9edff'
  surface-container-high: '#e1e8fd'
  surface-container-highest: '#dce2f7'
  on-surface: '#141b2b'
  on-surface-variant: '#434655'
  inverse-surface: '#293040'
  inverse-on-surface: '#edf0ff'
  outline: '#737686'
  outline-variant: '#c3c6d7'
  surface-tint: '#0053db'
  primary: '#004ac6'
  on-primary: '#ffffff'
  primary-container: '#2563eb'
  on-primary-container: '#eeefff'
  inverse-primary: '#b4c5ff'
  secondary: '#00687a'
  on-secondary: '#ffffff'
  secondary-container: '#57dffe'
  on-secondary-container: '#006172'
  tertiary: '#632ecd'
  on-tertiary: '#ffffff'
  tertiary-container: '#7d4ce7'
  on-tertiary-container: '#f6edff'
  error: '#ba1a1a'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
  primary-fixed: '#dbe1ff'
  primary-fixed-dim: '#b4c5ff'
  on-primary-fixed: '#00174b'
  on-primary-fixed-variant: '#003ea8'
  secondary-fixed: '#acedff'
  secondary-fixed-dim: '#4cd7f6'
  on-secondary-fixed: '#001f26'
  on-secondary-fixed-variant: '#004e5c'
  tertiary-fixed: '#e9ddff'
  tertiary-fixed-dim: '#d0bcff'
  on-tertiary-fixed: '#23005c'
  on-tertiary-fixed-variant: '#5516be'
  background: '#f9f9ff'
  on-background: '#141b2b'
  surface-variant: '#dce2f7'
typography:
  headline-xl:
    fontFamily: Inter
    fontSize: 36px
    fontWeight: '700'
    lineHeight: 44px
    letterSpacing: -0.02em
  headline-lg:
    fontFamily: Inter
    fontSize: 24px
    fontWeight: '600'
    lineHeight: 32px
    letterSpacing: -0.01em
  headline-lg-mobile:
    fontFamily: Inter
    fontSize: 20px
    fontWeight: '600'
    lineHeight: 28px
  headline-md:
    fontFamily: Inter
    fontSize: 18px
    fontWeight: '600'
    lineHeight: 24px
  body-lg:
    fontFamily: Inter
    fontSize: 16px
    fontWeight: '400'
    lineHeight: 24px
  body-md:
    fontFamily: Inter
    fontSize: 14px
    fontWeight: '400'
    lineHeight: 20px
  label-md:
    fontFamily: Inter
    fontSize: 12px
    fontWeight: '500'
    lineHeight: 16px
    letterSpacing: 0.02em
  label-sm:
    fontFamily: Inter
    fontSize: 11px
    fontWeight: '600'
    lineHeight: 14px
rounded:
  sm: 0.25rem
  DEFAULT: 0.5rem
  md: 0.75rem
  lg: 1rem
  xl: 1.5rem
  full: 9999px
spacing:
  base: 4px
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 32px
  2xl: 48px
  gutter: 20px
  margin-mobile: 16px
  margin-desktop: 32px
  max-width: 1440px
---

## Brand & Style

This design system is engineered for high-performance AI workflows. It merges the focused utility of **Minimalism** with a **Corporate Modern** edge, emphasizing speed, precision, and clarity. The aesthetic is inspired by industry leaders like Linear and Notion—relying on generous negative space, crisp borders, and a singular, vibrant accent to drive user action.

The emotional goal is "Effortless Power." Users should feel that the interface is lightweight and fast, yet robust enough to handle complex generative tasks. We achieve this through a "high-energy minimal" approach: using monochromatic foundations punctuated by sharp, electric highlights and smooth, high-fidelity micro-interactions.

## Colors

The palette is anchored in a pristine white environment to maximize legibility and focus. **Electric Blue** serves as the primary driver for interactive elements, providing a high-contrast signal against the neutral base.

- **Primary Accent:** Used for primary buttons, active states, and critical progress indicators.
- **Secondary/Tertiary Accents:** Reserved for data visualization, AI-specific features (e.g., "Magic" or "Generate" buttons), and multi-user presence.
- **Neutrals:** A scale of cool grays provides structural definition. We avoid pure black for text to reduce eye strain, opting for a deep **Charcoal** for primary headers and **Slate** for supporting metadata.
- **Semantic Colors:** Used sparingly for status badges and validation messages to ensure immediate cognitive recognition.

## Typography

This design system utilizes **Inter** exclusively to maintain a systematic, utilitarian aesthetic. The hierarchy is defined by tight line heights and slight negative letter-spacing on larger headings to create a dense, professional feel.

- **Headlines:** Use Bold or Semi-Bold weights with optical kerning to anchor sections.
- **Body Text:** Standardized at 14px for most workspace views to maximize information density without sacrificing readability.
- **Labels:** Used for metadata and button text, often utilizing medium weights to maintain prominence at smaller scales.

## Layout & Spacing

The system employs a **Fluid Grid** model with a strict 4px baseline rhythm. This ensures that every element—from icon padding to section margins—is mathematically harmonious.

- **Desktop:** A 12-column grid with a max-width of 1440px. Sidebars are fixed-width (240px to 280px) to provide a stable anchor for navigation.
- **Tablet:** Reflows to an 8-column grid; sidebars may collapse into a drawer or a narrow icon-only rail.
- **Mobile:** A single-column layout with 16px horizontal margins. 
- **Rhythm:** Use `md` (16px) for standard component spacing and `lg` (24px) for layout-level separation.

## Elevation & Depth

We use a "Flat-Plus" approach where depth is communicated primarily through **Tonal Layers** and extremely **Soft Ambient Shadows**.

- **Level 0 (Background):** White or #FAFAFA. This is the canvas.
- **Level 1 (Cards/Sidebar):** Pure white with a 1px border (#E5E7EB). Shadows here are nearly invisible, using a 2px blur and 2% opacity.
- **Level 2 (Dropdowns/Modals):** These elements float higher. Use a multi-layered shadow: a tight 4px blur for definition and a wide 20px blur for environmental depth.
- **Interactive Depth:** On hover, cards may transition from Level 1 to Level 2 to provide tactile feedback.

## Shapes

The shape language is "Soft-Modern." We avoid the clinical feel of sharp corners while steering clear of the overly playful nature of fully rounded pill shapes (except for specific indicators).

- **Standard Containers:** Cards, input fields, and buttons use a 12px - 14px radius.
- **Small Elements:** Checkboxes and small tags use a 4px - 6px radius to maintain visual proportion.
- **Pills:** Reserved exclusively for status badges and avatars to distinguish them from actionable buttons.

## Components

### Buttons
- **Primary:** Solid Electric Blue with a very subtle top-to-bottom gradient (5% variance). Text is white.
- **Secondary:** White background with a 1px #E5E7EB border. Hover state darkens the background to #F9FAFB.
- **Ghost:** No border or background. Used for tertiary actions (e.g., "Cancel").

### Input Fields
- Heights are standardized at 40px (md) and 32px (sm). 
- Borders are 1px #E5E7EB. Focus state uses a 2px Electric Blue ring with 20% opacity.

### Cards
- White background, 1px subtle border, and 12px radius. Content padding is typically 24px.

### Badges & Chips
- Pill-shaped. Use 10% opacity versions of semantic colors (e.g., 10% Green for "Success") with full-saturation text for high legibility and a soft look.

### Navigation
- Sidebar items use a subtle 4px left-accent bar or a light gray background fill for active states. 
- Transitions for all interactive states are set to 200ms (Ease-in-out) for a premium, responsive feel.