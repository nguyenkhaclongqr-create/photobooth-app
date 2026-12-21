---
name: frontend-design
description: >-
  Modern UI/UX and Frontend Design standard in SaaS, Korean Minimalist, and Apple UI style.
  Use this skill whenever the user asks to design, redesign, polish, modernize, or audit any
  web interface, CSS, HTML layout, or responsive mobile-first experience without breaking
  existing JavaScript logic or backend APIs.
---

# Frontend Design & Modern UI/UX Standard

Follow this guide whenever creating or refreshing web interfaces so every page feels clean, intentional, mobile-first, and human-crafted (SaaS / Korean Minimalist / Apple UI) rather than generic AI-styled templates.

---

## 1. Visual Aesthetic & Anti-Patterns

### Core Aesthetic
- **Style:** Modern SaaS (Linear / Vercel / Stripe), Korean Minimalist (clean editorial whitespace, soft surfaces), and Apple UI (clarity, deference, subtle depth).
- **Whitespace & Restraint:** Let content breathe. Prefer crisp `1px` hairline borders, subtle tonal elevation, and generous padding over heavy boxes or decorative clutter.
- **Icons:** Prefer crisp inline SVGs (Lucide / Heroicons style, `1.5px–2px` stroke) for UI controls instead of excessive emojis.

### Strictly Avoid ("Anti-AI-Slop")
- **NO** loud purple-blue / pink-cyan neon gradients on backgrounds or buttons.
- **NO** heavy neon glow `box-shadow` or mismatched glassmorphism soup.
- **NO** cluttered cards nested inside cards with competing borders.
- **NO** native browser `alert()` for user feedback (use a smooth non-blocking Toast notification).

---

## 2. Color System & Typography

### Cohesive 3-Role Palette
Always establish a disciplined palette using CSS Variables (`:root`):
1. **Clean Canvas & Surfaces (1 neutral family):**
   - *Light Minimal (Recommended for Studio / Photobooth / SaaS):* Canvas `#F9FAFB`, Card Surface `#FFFFFF`, Subtle Surface `#F3F4F6`, Hairline Border `#E5E7EB`.
   - *Refined Dark (Optional):* Canvas `#0B0C0E`, Card Surface `#14161A`, Subtle Surface `#1C1F26`, Hairline Border `rgba(255,255,255,0.09)`.
2. **High-Contrast Text (WCAG AA >= 4.5:1):**
   - Primary text (`#111827` on light / `#F4F4F5` on dark).
   - Secondary muted text (`#6B7280` on light / `#9CA3AF` on dark).
3. **Single Purposeful Accent Color:**
   - Pick **one** brand accent (e.g., Ink Black `#111827`, Apple Blue `#2563EB`, or Studio Rose `#E11D48`) reserved strictly for primary CTAs, active tabs, and selected states.
   - Use semantic colors only for status feedback: Success `#059669`, Warning `#D97706`, Danger `#DC2626`.

### Vietnamese-Friendly Modern Typography
- Use **Be Vietnam Pro**, **Plus Jakarta Sans**, or **Inter** (via Google Fonts with `display=swap` and clean system fallback: `"Be Vietnam Pro", "Inter", system-ui, -apple-system, sans-serif`).
- **Diacritic Legibility:** Maintain comfortable line-height (`1.5` for body, `1.25` for headings) so Vietnamese tone marks never clip or collide.
- **Numeric Precision:** Apply `font-variant-numeric: tabular-nums` to prices (`15.000đ`), counters (`4 / 6`), and countdown timers.

---

## 3. Mobile-First Layout & UX Hierarchy

### Mobile-First Ergonomics
- Design for **360px–430px phone screens first**, then scale up gracefully to tablet (`>= 768px`) and desktop (`>= 1024px`).
- **Touch Targets:** Every interactive button, switch, tab, and input MUST have `min-height: 44px` (ideally `44px–48px`) and adequate spacing (`gap >= 8px`).
- **Zero Horizontal Overflow:** Enforce `max-width: 100%`, responsive grids (`minmax(0, 1fr)`), and clean wrapping so nothing overflows horizontally on mobile.

### Clear Visual Hierarchy
Separate every screen into unmistakable visual levels:
1. **Heading (`H1/H2`):** Bold (`700–800`), crisp tight tracking (`-0.02em`), high contrast.
2. **Helper / Subtitle:** Smaller (`13px–14px`), muted neutral color.
3. **Status Badges (`FREE`, `PAID`, `5.000đ`, `LIVE`, `LOCKED`):** Compact pill badges (`border-radius: 999px`, `12px`, `font-weight: 700`) with soft tinted background + high-contrast text.
4. **Primary CTA:** One unmistakable dominant action per section/view; secondary actions use clean ghost or neutral surface styles.

### Micro-Interactions & Feedback
- **Smooth Transitions:** `150ms–200ms cubic-bezier(0.2, 0.8, 0.2, 1)` on hover, focus-visible ring, and active press (`transform: scale(0.98)`).
- **Loading States:** Use subtle shimmer skeleton placeholders or inline disabled spinner text (`Đang xử lý...`) during async fetches.
- **Notifications:** Use a clean floating **Toast** (`role="status"`, auto-dismiss 2.5–3s) instead of `window.alert()`.

---

## 4. Technical Implementation Standards

### Design Tokens (`:root` CSS Variables or Tailwind)
Centralize all visual tokens at the top of the stylesheet:
```css
:root {
  /* Surfaces */
  --bg-canvas: #f9fafb;
  --bg-surface: #ffffff;
  --bg-subtle: #f3f4f6;
  --border-hairline: #e5e7eb;
  --border-strong: #d1d5db;

  /* Text */
  --text-primary: #111827;
  --text-secondary: #6b7280;

  /* Single Brand Accent */
  --accent: #111827;
  --accent-hover: #1f2937;
  --accent-contrast: #ffffff;

  /* Semantic Status */
  --status-success: #059669;
  --status-warning: #d97706;
  --status-danger: #dc2626;

  /* Geometry & Depth */
  --radius-sm: 8px;
  --radius-md: 12px;
  --radius-lg: 16px;
  --radius-xl: 20px;
  --shadow-sm: 0 1px 2px rgba(17, 24, 39, 0.05);
  --shadow-md: 0 6px 20px rgba(17, 24, 39, 0.06);
  --shadow-lg: 0 16px 40px rgba(17, 24, 39, 0.10);
  --ease: cubic-bezier(0.2, 0.8, 0.2, 1);
}
```

### Non-Breaking Refactor Rules (CRITICAL)
When refreshing an existing app's UI:
1. **Preserve All Functional Hooks:** Do NOT remove or rename existing DOM `id`s, `data-*` attributes, form `name`s, `<canvas>` dimensions/coordinate math, or API payload structures used by existing JavaScript.
2. **Preserve Security Controls:** Keep all XSS-safe DOM rendering (`document.createElement`, `textContent`, `replaceChildren`); NEVER introduce unsafe `innerHTML` with user/server strings.
3. **Preserve Auth & RBAC Gates:** Keep login gates, admin gates, and payment modals strictly wired to their backend flows.

---

## 5. Redesign Execution & Verification Checklist

Whenever this skill is activated to upgrade a UI:
1. **Audit First:** Read the target HTML, CSS, and JS files to catalog every `id`, `data-*`, and event listener that must remain intact.
2. **Define Tokens:** Establish `:root` variables (palette, font, radii, shadows, spacing) and load the Vietnamese-friendly web font cleanly.
3. **Refactor Layout & Styles:** Apply Mobile-First responsive CSS, `>= 44px` touch targets, clear visual hierarchy, clean badges, skeletons, and smooth micro-interactions.
4. **Verify Zero Regressions:**
   - Run `node --check` on every modified `.js` file.
   - Verify every JS `getElementById(...)` / `querySelector(...)` still exists in HTML.
   - Confirm no horizontal overflow on mobile (`375px`) and clean alignment on desktop (`1280px+`).
   - Confirm backend endpoints and existing tests still pass untouched.
