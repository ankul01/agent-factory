# Skill: Frontend UI Standards (`frontend-ui`)

Use this skill when implementing or reviewing user-facing Next.js 16 / React / Tailwind v4 UI components, pages, and interactive workflows.

## 1. Layout & Responsive Design
- Design **mobile-first** and verify both mobile (`375px`) and desktop (`1280px+`) viewports without horizontal overflow or clipped controls.
- Keep Next.js App Router pages as **Server Components by default**; isolate interactive state (`useState`, event handlers) in small `"use client"` leaf components.
- Use CSS Grid / Flexbox with consistent spacing scales and avoid fixed pixel widths on containers that hold dynamic text.

## 2. Explicit UI States (Loading, Empty, Error)
- Every async or data-driven view must render explicit, intentional states for:
  - **Loading:** skeleton placeholders or non-jarring progress indicators (never blank flashes).
  - **Empty:** clear empty-state copy and a primary next action when no items exist.
  - **Error:** actionable, user-safe error banner/fallback with a retry path (never raw stack traces).

## 3. Semantic HTML & Accessibility (Keyboard + ARIA)
- Use native semantic elements (`<main>`, `<nav>`, `<header>`, `<button>`, `<label>`, `<table>`) instead of clickable `<div>`/`<span>` elements.
- Ensure every interactive control is keyboard-reachable (`Tab` / `Enter` / `Space` / `Escape`) with visible `:focus-visible` rings.
- Provide `aria-label` or associated `<label>` for icon-only buttons and form inputs, `aria-live="polite"` for status updates, and sufficient color contrast.

## 4. Design-Token Consistency (Tailwind v4)
- Use the repository's **Tailwind v4** theme tokens and CSS variables (surface, foreground, border, accent, status colors) rather than ad-hoc hex values or inline `style={{ ... }}` hacks.
- Keep typography hierarchy, border radii, and spacing consistent with existing sibling views.

## 5. Verification
- Run `npx tsc --noEmit && npm run build` (and `npm run lint` when touching `src/`).
- When a **Vercel Preview** deployment is available on the PR, visually inspect the rendered preview URL across desktop and mobile viewports and confirm zero console/hydration errors.
