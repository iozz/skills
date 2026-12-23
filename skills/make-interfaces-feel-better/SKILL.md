---
name: make-interfaces-feel-better
description: Polish pass on UI details - radii, optical alignment, press and hover feedback, enter/exit motion, icon swaps, numerals, text wrapping. Use when building or reviewing UI components, or when something "feels off".
---

# Make interfaces feel better

The repo's `DESIGN.md`, tokens and shared components win over every value below. Express a fix in the styling system already in place, and fix a repeated detail in the shared component rather than at each use.

## Look first

Open the changed screens in a browser and go through each state: hover, focus, active, disabled, loading, empty, error, long text. Replay motion at 10% speed (Animations panel): what feels off there is subtly wrong at full speed.

## Values

**Surfaces**

- Nested corners: outer radius = inner radius + padding. Past 24px of padding, choose each radius on its own.
- Optical alignment: the icon side of a button gets 2px less padding than the text side; a play triangle moves about 2px right. Fix an off-centre icon in its SVG first.
- Images: an inset 1px outline, pure black at 10% on light, pure white at 10% on dark. A tinted outline reads as dirt.
- Hit area: 44px on touch, 40px on a dense desktop screen, extended with a pseudo-element, never overlapping a neighbour.

**Type and icons**

- `tabular-nums` on any number that updates or sits in a column; `text-wrap: balance` on headings, `pretty` on short text.
- Icon stroke follows the text beside it: 1.5px at regular weight, 2px at semibold. One icon set per surface, coloured through `currentColor`; outline by default, filled for the active state.

**Motion**

- Interactive state changes use transitions, which reverse mid-way. Keyframes are for sequences that run once.
- Press: `scale(0.96)`, 150ms ease-out, never under 0.95.
- Exit is quieter and shorter than enter (150ms against 300ms), with a small fixed offset (about 12px) instead of the full height.
- Icon swap: cross-fade with scale 0.25 → 1, opacity 0 → 1 and blur 4px → 0, 300ms `cubic-bezier(0.2, 0, 0, 1)`, no bounce. Without a motion library, keep both icons in the DOM.
- Stagger (about 100ms between groups) only for a rare entrance such as a hero or a success screen.
- Frequent interactions (row hover, typing, tab change) get instant feedback, or a colour or opacity change of 150ms at most.
- A control in its default state does not animate on page load (`initial={false}` on `AnimatePresence`).
- Name the transitioned properties, never `all`. Add `will-change` only against a stutter you saw.
- Every animated change also has a static cue, and `prefers-reduced-motion` keeps only that cue.

## Report

When asked to build or fix, apply the changes and list them in a few lines. When asked to review, give one line per finding, `file:line — what the user sees — fix`, most visible first. Name the states you did not look at.
