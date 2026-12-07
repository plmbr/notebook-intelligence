/**
 * What the server sends in place of a stored API key (see
 * credential_mask.py). Posting it back leaves the stored key as it is.
 */
export const SECRET_MASK = '********';

/**
 * The value a key field holds after an edit.
 *
 * While the field still shows the mask, the mask is one unit, not text to
 * edit. Every edit auto-saves and the server treats only the mask as
 * "unchanged", so an edit that left part of it behind would be stored as the
 * key. Selecting the mask on focus does not prevent that: a click, End or an
 * arrow key drops the selection, and some browsers drop it on mouseup.
 *
 * An edit to the mask is one insertion, deletion or replacement, so what is
 * left of the mask sits at the ends of the new value:
 *
 * - Text typed or pasted into or next to the mask keeps the text and drops the
 *   asterisks around it (`********abc`, `***x*****`, `x*****`).
 * - Part of the mask deleted, with nothing typed, keeps the mask. Clearing the
 *   field removes the key, and the mask is selected on focus for that.
 * - Anything else is taken as typed.
 *
 * A key that starts or ends with asterisks, typed over the mask, loses them.
 * No provider issues one.
 */
export function nextSecretValue(previous: string, next: string): string {
  if (previous !== SECRET_MASK || next === '' || next === SECRET_MASK) {
    return next;
  }
  if (next.includes(SECRET_MASK)) {
    return next.replace(SECRET_MASK, '');
  }
  if (/^\*+$/.test(next)) {
    return previous;
  }
  const typed = next.replace(/^\*+/, '').replace(/\*+$/, '');
  return next.length - typed.length <= SECRET_MASK.length ? typed : next;
}
