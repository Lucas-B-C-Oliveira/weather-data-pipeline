/** Display helpers. Pure functions, so they are trivial to test. */

const MINUS = "\u2212";

/** One decimal, with a true minus sign so negative values align with positive ones. */
export function formatNumber(value: number, fractionDigits = 1): string {
  const text = Math.abs(value).toFixed(fractionDigits);
  return value < 0 && Number(text) !== 0 ? `${MINUS}${text}` : text;
}

/** The flag emoji of an ISO 3166-1 alpha-2 code, or nothing when the code is unknown. */
export function flag(countryCode: string | null | undefined): string {
  if (!countryCode || !/^[A-Za-z]{2}$/.test(countryCode)) return "";
  const REGIONAL_INDICATOR_A = 0x1f1e6;
  return String.fromCodePoint(
    ...[...countryCode.toUpperCase()].map(
      (letter) => REGIONAL_INDICATOR_A + letter.charCodeAt(0) - 65,
    ),
  );
}

const relativeTime = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

/** "just now", "12 minutes ago", "yesterday". */
export function timeAgo(isoDate: string, now: number): string {
  const seconds = Math.round((Date.parse(isoDate) - now) / 1000);
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) {
      return relativeTime.format(Math.round(seconds / size), unit);
    }
  }
  return "just now";
}

const utcTime = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "UTC",
});

/** "14:00 UTC". */
export function formatUtcTime(isoDate: string): string {
  return `${utcTime.format(new Date(isoDate))} UTC`;
}

/** "412 ms" or "1.3 s". */
export function formatDuration(milliseconds: number): string {
  return milliseconds < 1000 ? `${milliseconds} ms` : `${formatNumber(milliseconds / 1000)} s`;
}
