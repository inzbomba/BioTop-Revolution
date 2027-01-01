/** Copying text also where the clipboard is closed: plain http, an old phone. False: the user has to do it by hand. */
export async function copyText(text) {
  try { if (navigator.clipboard && isSecureContext) { await navigator.clipboard.writeText(text); return true; } } catch { /* the older way below */ }
  const t = document.createElement('textarea'), was = document.activeElement;
  t.value = text;
  t.readOnly = true;
  t.style.cssText = 'position:fixed;left:0;top:0;width:2px;height:2px;opacity:0';
  document.body.append(t);
  t.select();
  t.setSelectionRange(0, text.length);
  let done = false;
  try { done = document.execCommand('copy'); } catch { /* said by the caller */ }
  t.remove();
  was?.focus?.({ preventScroll: true });
  return done;
}
export const canPaste = () => Boolean(isSecureContext && navigator.clipboard?.readText);
