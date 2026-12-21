import { useEffect, useRef } from 'react';

// Only the topmost open surface handles Tab and Escape.
const stack = [];

export default function useFocusBoundary(active, dismiss) {
  const ref = useRef(null);
  const close = useRef(dismiss);
  close.current = dismiss;

  useEffect(() => {
    if (!active) return;
    const surface = ref.current;
    const previous = document.activeElement;
    stack.push(surface);
    const controls = () => [...surface.querySelectorAll(
      'a[href], button, input, select, textarea, [tabindex], [contenteditable=true]'
    )].filter(el => el.tabIndex >= 0 && !el.disabled && el.getClientRects().length);

    if (!surface.contains(previous)) surface.focus();
    function onKey(event) {
      if (stack.at(-1) !== surface || event.defaultPrevented) return;
      if (event.key === 'Escape') close.current?.();
      if (event.key !== 'Tab') return;
      const items = controls();
      const index = items.indexOf(document.activeElement);
      if (index === -1 || (event.shiftKey ? index === 0 : index === items.length - 1)) {
        event.preventDefault();
        (event.shiftKey ? items.at(-1) : items[0])?.focus();
      }
    }
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      stack.splice(stack.indexOf(surface), 1);
      if (previous?.isConnected) previous.focus({ preventScroll: true });
    };
  }, [active]);
  return ref;
}
