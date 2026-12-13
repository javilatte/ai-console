// The orb on the start screen. The library is the vendored plain-JS build (see vendor/thinking-orbs/SOURCE.md); it
// draws into an <svg> in the text colour, and holds still on its own when the system asks for reduced motion.
import { mountOrb } from './vendor/thinking-orbs/orb-core.js';

for (const svg of document.querySelectorAll('svg[data-orb]')) {
  mountOrb(svg, { state: svg.dataset.orb, size: Number(svg.getAttribute('width')) || 20, label: svg.dataset.label || undefined });
}
