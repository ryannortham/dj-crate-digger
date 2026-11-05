// Keep this policy aligned with text/validation.py at the service boundary.
const unsafeCharacters =
  /[\p{Cc}\p{Cs}\p{Zl}\p{Zp}\u061c\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]/u;

export function validateName(value: string, limit: number, label: string) {
  if (unsafeCharacters.test(value))
    throw new Error(
      `${label} cannot contain control or hidden formatting characters.`,
    );
  const name = value.trim();
  if (!name || !/[^\p{Z}\p{C}]/u.test(name) || [...name].length > limit)
    throw new Error(
      `Enter ${label.toLowerCase()} between 1 and ${limit} characters.`,
    );
  return name;
}
