/** Shared refusal detail: every matched guard names what it matched. */

export function withMatch(reason, detail) {
  const text = String(detail ?? '')
    .replace(/\s+/g, ' ')
    .trim();
  if (!text) return reason;
  const clipped = text.length > 140 ? `${text.slice(0, 137)}...` : text;
  return `${reason} (matched ${clipped})`;
}
