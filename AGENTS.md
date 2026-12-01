# AGENTS.md — Olid Stores CSS Architecture

## Overview
This document describes the styling architecture for the Olid Stores e-commerce platform.

## File Structure
```
static/css/
├── app.css                          # Entry point — imports all system files
├── tokens/                          # Design tokens (single source of truth)
│   ├── _colors.css                  # Colors, gradients, semantic roles
│   ├── _typography.css              # Font families, sizes, weights, line heights
│   ├── _spacing.css                 # Spacing scale + layout constants
│   ├── _shadows.css                 # Shadow hierarchy (dark overrides in _dark-mode.css)
│   └── _animations.css              # Durations, easing, border-radius, z-index
├── base/                            # Reset and base element styles
│   ├── _reset.css                   # modern-normalize + custom reset
│   ├── _base.css                    # Unclassed elements, containers, utilities
│   └── _typography.css              # Heading classes, body text, text utilities
├── utilities/                       # Helper utilities
│   ├── _dark-mode.css               # Dark theme overrides (zero !important)
│   └── _helpers.css                 # Utility classes (visibility, flexbox, etc.)
├── vendors/                         # Third-party CSS overrides
│   └── _bootstrap-overrides.css     # Bootstrap theme customization
├── components/                      # Component library (built in Part B)
│   ├── _buttons.css
│   ├── _cards.css
│   ├── _forms.css
│   ├── _navigation.css
│   ├── _modals.css
│   └── _badges.css
├── pages/                           # Page-specific styles (built in Part B)
│   ├── _home.css
│   ├── _shop.css
│   ├── _checkout.css
│   └── _account.css
└── legacy/                          # Original files (deprecated, being migrated)
    ├── main.css, base.css, cards.css, etc.
```

## Cascade Architecture
```css
@layer reset, base, typography, components, utilities, overrides;
```
- **reset**: Normalize, base element styles
- **base**: Unclassed HTML elements, `:root` tokens
- **typography**: Heading classes, body text, text utilities
- **components**: Buttons, cards, forms, navigation, modals
- **utilities**: Helper classes (`.sr-only`, `.text-center`)
- **overrides**: Dark mode, responsive adjustments, vendor overrides

## Design Tokens
All visual values are defined as CSS custom properties on `:root`.

### Color System
- **Primary**: Luxury gold/bronze palette (`#D4AF37`, `#B8860B`, `#CD7F32`)
- **Neutrals**: Charcoal scale (`--color-ink-50` to `--color-ink-950`)
- **Semantic**: Surface hierarchy (`--color-surface-0` to `--color-surface-4`)
- **Status**: Success, error, warning, info variants

### Dark Mode
Single API: `data-theme="dark"` attribute on `<html>` element.
- Toggle via `.dark-mode-toggle-btn` elements
- Persisted in `localStorage` as `'theme'` key
- Default: light mode (user must explicitly choose dark)

## Running the Server
```bash
.venv\Scripts\python manage.py runserver
```
Dev server: http://127.0.0.1:8000/

## Test & Lint Commands
```bash
.venv\Scripts\python manage.py check          # Django system checks
.venv\Scripts\python manage.py test           # Run test suite
.venv\Scripts\python manage.py test core      # Run core app tests only
curl -s http://127.0.0.1:8000/static/css/app.css | head -5  # Verify CSS serves
```
No CSS linter is configured (no Node.js build tools). Review CSS manually or
add `stylelint` with a config file when Node.js is available.

## Testing Changes
1. Check all CSS files serve: `Invoke-WebRequest -Uri http://127.0.0.1:8000/static/css/...`
2. Verify page renders without console errors
3. Test dark mode toggle (Ctrl+Shift+D or click icon)
4. Verify responsive breakpoints
5. Check `!important` count: `Select-String -Path static/css\*.css -Pattern "!important"`
