export function money(minor: string, currency: string, exponent: number): string {
  if (!/^\d+$/.test(minor) || !/^[A-Z]{3}$/.test(currency) || !Number.isInteger(exponent) ||
      exponent < 0 || exponent > 6) return "Amount unavailable";
  const padded = minor.padStart(exponent + 1, "0");
  const integer = exponent ? padded.slice(0, -exponent) : padded;
  const grouped = new Intl.NumberFormat("en-US").format(BigInt(integer));
  return `${currency} ${grouped}${exponent ? `.${padded.slice(-exponent)}` : ""}`;
}

export function dateTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "Time unavailable" :
    new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }).format(date);
}

export function label(value: string) {
  return value.replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
}

export function memberLabel(id: string | null, current?: string) {
  return id === null ? "Unassigned" : id === current ? "You" : `Staff ${id.slice(-6).toUpperCase()}`;
}

export const bodyBytes = (body: object) => new TextEncoder().encode(JSON.stringify(body)).length;

export const statuses = ["open", "pending", "closed"] as const;
export const priorities = ["low", "normal", "high", "urgent"] as const;
