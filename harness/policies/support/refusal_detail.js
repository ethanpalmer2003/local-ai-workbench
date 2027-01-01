/** Shared refusal detail: one formatter for every matched rule, token or command excerpt. */

export function withMatch(reason, details) {
  const values = (Array.isArray(details) ? details : [details])
    .map((detail) =>
      String(detail ?? '')
        .replace(/\s+/g, ' ')
        .trim(),
    )
    .filter(Boolean);
  if (!values.length) return reason;
  return `${reason} (matched ${values.join('; ')})`;
}
