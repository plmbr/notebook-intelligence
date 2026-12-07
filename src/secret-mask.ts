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
 * - Text typed or pasted next to the mask keeps the text and drops the mask.
 * - Part of the mask deleted, with nothing typed, keeps the mask. Clearing the
 *   field removes the key, and the mask is selected on focus for that.
 * - Anything else is taken as typed.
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
  return next;
}
