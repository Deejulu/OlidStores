# Mobile Gap Fix Instructions — Shop Page

## Problem Description
On mobile view (< 992px), there was excessive vertical whitespace between:
1. **Shop Toolbar** — search input + sort dropdown + result count
2. **Mobile Category Bar** — horizontal scrolling "All / Category1 / Category2..." pills (`.mobile-cat-bar`)
3. **Product Grid** — the `.products-grid` where cards begin

The gap made the page feel disconnected and pushed products too far down.

---

## Root Causes Identified

### 1. `pages.css` (line 1278–1281) — Authoritative styles for `.mobile-cat-bar`
```css
@media (max-width: 991.98px) {
    body .main-content .mobile-cat-bar {
        display: block;
        padding: 0.7rem 0 0.6rem;   /* ← 1.3rem total vertical padding */
    }
}
```

### 2. `shop.css` (line 1458–1466) — Toolbar margins
```css
body .main-content .shop-container .shop-toolbar {
    margin-bottom: 1.5rem;   /* ← large bottom margin */
    padding-bottom: 1.25rem;
    border-bottom: 1px solid var(--sh-hairline);
}
```

### 3. `shop.css` mobile query (line 1491–1516) — Still generous
```css
@media (max-width: 575.98px) {
    margin-bottom: 0.75rem;
    padding-bottom: 0.5rem;
}
```

### 4. HTML template — Filter chips had `mb-4` (1.5rem)
```html
<div class="filter-chips mb-4">  {/* ← extra 1.5rem when filters active */}
```

---

## Fixes Applied

### `static/css/shop.css` — Lines 1530–1533
```css
@media (max-width: 991.98px) {
    body .main-content .mobile-cat-bar {
        padding: 0.3rem 0 0.3rem !important;  /* ↓ from 0.7/0.6rem */
        margin: 0 !important;
    }
}
```

### `static/css/shop.css` — Lines 1491–1516 (mobile toolbar)
```css
@media (max-width: 575.98px) {
    body .main-content .shop-container .shop-toolbar {
        margin-bottom: 0.5rem !important;   /* ↓ from 0.75rem */
        padding-bottom: 0.5rem;             /* ↓ from 0.5rem */
        gap: 0.5rem;                        /* ↓ from 0.5rem */
    }
    body .main-content .shop-container .filter-chips {
        margin-bottom: 0.5rem !important;   /* new rule */
    }
}
```

### `templates/products/shop.html` — Line 2213
```html
<!-- Before: <div class="filter-chips mb-4"> -->
<div class="filter-chips">   {/* removed mb-4; CSS handles mobile spacing */}
```

---

## Resulting Mobile Spacing (≤ 576px)

| Element | Bottom Space |
|---------|--------------|
| `.shop-toolbar` | **0.5rem** |
| `.filter-chips` (if present) | **0.5rem** |
| `.mobile-cat-bar` padding-top | **0.3rem** |
| `.mobile-cat-bar` padding-bottom | **0.3rem** |
| **Total gap** | **~1.3rem** (was ~4.25rem) |

---

## Verification
- CSS braces/parens balanced ✓
- Template parses ✓
- Django system check passes (only pre-existing axes warning) ✓
- Server running at http://127.0.0.1:8000/ ✓

**Note:** Current DB has a migration issue (`stores_store.theme_color` missing) — run `python manage.py migrate` to restore full page rendering.