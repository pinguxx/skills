---
name: motion-craft
description: Author, audit, and refine CSS transitions, animations, and micro-interactions in web apps and components. Enforces explicit transition properties, crisp easing budgets, origin-aware overlays, and reduced-motion support.
---

# Motion Craft

UI motion should confirm state changes without slowing the user down. Apply these rules when authoring or reviewing CSS animations and transitions.

## Rules
1. **Never use `transition: all`.** List the exact properties being transitioned (`transform`, `opacity`, `background-color`, `border-color`, `box-shadow`). Animating layout properties (`width`, `height`, `top`, `left`) causes reflow jank.
2. **Keep durations tight.**
   - Micro-feedback (`:active` press, focus ring, hover tint): `100ms` to `150ms`.
   - Entrances, popovers, dropdowns, tooltips: `120ms` to `220ms` with `ease-out` or `cubic-bezier(0.16, 1, 0.3, 1)`. Never use `ease-in` for entrances.
   - Exits: faster than entrances (`100ms` to `160ms`).
3. **Origin-aware overlays (never `scale(0)`).** Popovers, dropdowns, tooltips, and context menus should scale from `0.95` to `0.98` (never `scale(0)`) anchored to the edge nearest their trigger (`transform-origin: bottom center` when placed above, `top center` when placed below). Centered modals scale from `center`.
4. **Tooltip group warm-up.** Only the first tooltip in a hover sequence should wait for the open delay; moving directly to a sibling tooltip within ~300ms should open it immediately with zero delay.
5. **Respect reduced motion with an intentional still state.** Every `@keyframes` animation and non-trivial transition must include a `@media (prefers-reduced-motion: reduce)` rule that removes spatial movement, collapses duration, and guarantees scroll-reveal or entrance elements render immediately at `opacity: 1; transform: none;` (never stuck invisible at `opacity: 0`).
6. **Lock one motion language per page.** Pick one easing curve and duration scale (for example, `cubic-bezier(0.16, 1, 0.3, 1)` across `120ms` / `200ms` / `280ms`) and reuse it consistently instead of mixing unrelated easing curves across sibling components.
7. **Do not block interaction.** Animations must never prevent a user from clicking or typing before the transition finishes.
8. **Repeated-action feedback loops.** High-frequency user actions (complete, rate, check, save, toggle) should return crisp `<250ms` visual confirmation (subtle lift, progress tick, or celebration pulse) instead of a dead silent state swap.
9. **Tactile signature objects & quiet ambient life.** Key collectible or focal elements (cards, badges, progress indicators, brand accents) may use subtle GPU-only `transform`/`box-shadow` hover lift (gated by `@media (hover: hover) and (pointer: fine)`) or low-frequency ambient motion, always disabled under `prefers-reduced-motion: reduce`.
10. **Subtle mobile haptics.** On coarse-pointer devices that support `navigator.vibrate`, pair key confirmations and milestone wins with brief tactile ticks (`8–18ms`) rather than loud audio buzzers.
