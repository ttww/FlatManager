// Validate the wall clock without applying the browser's timezone.
export function parseDateTime(value: string): string {
  const normalized = value.trim()
    .replace(/^(\d{1,2})\.(\d{1,2})\.(\d{4})/, "$3-$2-$1")
    .replace(/,?\s+/, "T");
  const match = /^(\d{4})-(\d{1,2})-(\d{1,2})T(\d{1,2}):(\d{2})$/.exec(normalized);
  if (!match) return "";
  const [, year, month, day, hours, minutes] = match;
  const pad = (part: string) => part.padStart(2, "0");
  const local = `${year}-${pad(month)}-${pad(day)}T${pad(hours)}:${minutes}`;
  const parsed = new Date(`${local}:00Z`);
  if (!Number.isFinite(parsed.getTime()) || parsed.getUTCFullYear() < 1) return "";
  return parsed.toISOString().slice(0, 16) === local ? local : "";
}

export function displayDateTime(iso: string): string {
  if (!iso) return "";
  const [date, time] = iso.split("T");
  return `${date.split("-").reverse().join(".")} ${time}`;
}

export function validityWindow(form: { valid_from: string; valid_until: string }) {
  const valid_from = parseDateTime(form.valid_from);
  const valid_until = parseDateTime(form.valid_until);
  if (!valid_from || !valid_until) {
    const field = !valid_from ? "Valid From" : "Valid Until";
    throw new Error(`Check the date and time for ${field}. Use DD.MM.YYYY HH:mm, e.g. 25.12.2026 14:30.`);
  }
  if (valid_until <= valid_from) throw new Error("Valid Until must be later than Valid From.");
  return { valid_from, valid_until };
}
