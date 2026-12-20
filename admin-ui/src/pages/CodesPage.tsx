import type { FormEvent } from "react";
import { useEffect, useState } from "react";

import { api } from "../lib/api";
import { formatDateTime, getDisplayTimezone, statusClass, type TimezoneDisplayMode } from "../lib/format";
import { getAdminToken } from "../lib/session";
import type { AccessCodeForm, AccessCodeSummary } from "../types";

const initialForm: AccessCodeForm = {
  apartment_id: "",
  code: "",
  valid_from: "",
  valid_until: "",
  max_uses: 20,
  booking_reference: "",
  guest_name: "",
};

type AccessCodeEditForm = Pick<
  AccessCodeForm,
  "valid_from" | "valid_until" | "max_uses" | "booking_reference" | "guest_name"
>;

type CodesPageProps = {
  timezoneDisplayMode: TimezoneDisplayMode;
  browserTimezone: string;
};

function dateTimeLocalValue(input: string, timezone: string): string {
  const hasTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(input);
  const date = new Date(hasTimezone ? input : `${input}Z`);
  if (Number.isNaN(date.getTime())) return "";

  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((value) => value.type === type)?.value ?? "";

  return `${part("year")}-${part("month")}-${part("day")}T${part("hour")}:${part("minute")}`;
}

function accessCodeStatus(
  code: AccessCodeSummary,
  now: number,
): "inactive" | "upcoming" | "expired" | "used up" | "active" {
  if (!code.active) return "inactive";

  const timestamp = (input: string) => {
    const hasTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(input);
    return Date.parse(hasTimezone ? input : `${input}Z`);
  };
  const validFrom = timestamp(code.valid_from);
  const validUntil = timestamp(code.valid_until);
  if (now < validFrom) return "upcoming";
  if (now > validUntil) return "expired";
  if (code.used_count >= code.max_uses) return "used up";
  return "active";
}

export function CodesPage({ timezoneDisplayMode, browserTimezone }: CodesPageProps) {
  const [form, setForm] = useState<AccessCodeForm>(initialForm);
  const [codes, setCodes] = useState<AccessCodeSummary[]>([]);
  const [recentCodes, setRecentCodes] = useState<Record<number, string>>({});
  const [apartmentIds, setApartmentIds] = useState<string[]>([]);
  const [apartmentTimezone, setApartmentTimezone] = useState("UTC");
  const [result, setResult] = useState("");
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(0);
  const [editingCodeId, setEditingCodeId] = useState<number | null>(null);
  const [editForm, setEditForm] = useState<AccessCodeEditForm | null>(null);
  const [savingEdit, setSavingEdit] = useState(false);

  const loadCodes = async () => {
    try {
      const rows = await api.listAccessCodes(getAdminToken());
      setCodes(rows);
    } catch (error) {
      setResult(error instanceof Error ? error.message : "Failed to load access codes.");
    }
  };

  useEffect(() => {
    const timerId = window.setTimeout(() => {
      setNow(Date.now());
      void loadCodes();
    }, 0);
    const clockId = window.setInterval(() => setNow(Date.now()), 60_000);
    void (async () => {
      try {
        const apartments = await api.listApartmentTimezones(getAdminToken());
        setApartmentIds(apartments.map((row) => row.apartment_id));
      } catch {
        setApartmentIds([]);
      }
    })();
    return () => {
      window.clearTimeout(timerId);
      window.clearInterval(clockId);
    };
  }, []);

  const loadApartmentTimezone = async (apartmentId: string) => {
    const normalizedApartmentId = apartmentId.trim();
    if (!normalizedApartmentId) {
      setApartmentTimezone("UTC");
      return;
    }

    try {
      const apartment = await api.getApartmentTimezone(getAdminToken(), normalizedApartmentId);
      setApartmentTimezone(apartment.timezone);
    } catch {
      setApartmentTimezone("Apartment not found");
    }
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setResult("");
    setBusy(true);

    try {
      const normalizedApartmentId = form.apartment_id.trim();
      if (apartmentTimezone === "Apartment not found") {
        setResult("Apartment not found. Create it on the Apartments page first.");
        return;
      }
      const normalizedTimezone = apartmentTimezone.trim() || "UTC";
      const payload: AccessCodeForm = {
        ...form,
        apartment_id: normalizedApartmentId,
        valid_from: form.valid_from,
        valid_until: form.valid_until,
        input_timezone: normalizedTimezone,
      };

      const createdCode = await api.createAccessCode(getAdminToken(), payload);
      setRecentCodes((current) => ({ ...current, [createdCode.id]: form.code }));
      setResult("Access code created successfully.");
      setForm(initialForm);
      setApartmentTimezone("UTC");
      await loadCodes();
    } catch (error) {
      setResult(`Create failed. ${error instanceof Error ? error.message : ""}`);
    } finally {
      setBusy(false);
    }
  };

  const onDeactivate = async (codeId: number) => {
    setResult("");
    try {
      await api.deactivateAccessCode(getAdminToken(), codeId);
      await loadCodes();
    } catch (error) {
      setResult(error instanceof Error ? error.message : "Deactivate failed.");
    }
  };

  const onDelete = async (codeId: number) => {
    if (!window.confirm("Delete this access code?")) return;

    setResult("");
    try {
      await api.deleteAccessCode(getAdminToken(), codeId);
      setRecentCodes((current) => {
        const next = { ...current };
        delete next[codeId];
        return next;
      });
      await loadCodes();
    } catch (error) {
      setResult(error instanceof Error ? error.message : "Delete failed.");
    }
  };

  const onEdit = (code: AccessCodeSummary) => {
    setEditingCodeId(code.id);
    setEditForm({
      valid_from: dateTimeLocalValue(code.valid_from, code.apartment_timezone),
      valid_until: dateTimeLocalValue(code.valid_until, code.apartment_timezone),
      max_uses: code.max_uses,
      booking_reference: code.booking_reference ?? "",
      guest_name: code.guest_name ?? "",
    });
    setResult("");
  };

  const onSaveEdit = async (code: AccessCodeSummary) => {
    if (!editForm) return;
    if (!editForm.valid_from || !editForm.valid_until) {
      setResult("Both validity dates are required.");
      return;
    }
    if (editForm.valid_until <= editForm.valid_from) {
      setResult("Valid Until must be later than Valid From.");
      return;
    }
    if (editForm.max_uses < Math.max(1, code.used_count) || editForm.max_uses > 10_000) {
      setResult(`Max Uses must be at least ${Math.max(1, code.used_count)} and no more than 10,000.`);
      return;
    }

    setSavingEdit(true);
    setResult("");
    try {
      await api.updateAccessCode(getAdminToken(), code.id, {
        ...editForm,
        input_timezone: code.apartment_timezone,
      });
      setEditingCodeId(null);
      setEditForm(null);
      setResult("Access code updated successfully.");
      await loadCodes();
    } catch (error) {
      setResult(error instanceof Error ? error.message : "Update failed.");
    } finally {
      setSavingEdit(false);
    }
  };

  const cancelEdit = () => {
    setEditingCodeId(null);
    setEditForm(null);
    setResult("");
  };

  const displayTimezone = (apartmentTimezone: string) =>
    getDisplayTimezone(timezoneDisplayMode, apartmentTimezone, browserTimezone);

  return (
    <section className="panel">
      <header className="panel-header">
        <h2>Access Codes</h2>
        <p>Create and manage booking-linked codes with validity windows and usage limits.</p>
      </header>

      <form className="grid-form" onSubmit={onSubmit}>
        <label>
          Apartment
          <select
            value={form.apartment_id}
            onChange={(event) => {
              const value = event.target.value;
              setForm((prev) => ({ ...prev, apartment_id: value }));
              void loadApartmentTimezone(value);
            }}
            required
          >
            <option value="">— select apartment —</option>
            {apartmentIds.map((id) => (
              <option key={id} value={id}>{id}</option>
            ))}
          </select>
        </label>

        <label>
          Apartment Timezone
          <input
            value={apartmentTimezone}
            readOnly
            aria-readonly
          />
        </label>

        <label>
          Numeric Code
          <input
            value={form.code}
            onChange={(event) =>
              setForm((prev) => ({
                ...prev,
                code: event.target.value.replace(/\D+/g, ""),
              }))
            }
            inputMode="numeric"
            pattern="[0-9]+"
            title="Only digits are allowed"
            required
          />
        </label>

        <label>
          Valid From
          <input
            type="datetime-local"
            lang="de-DE"
            step={60}
            value={form.valid_from}
            onChange={(event) => setForm((prev) => ({ ...prev, valid_from: event.target.value }))}
            required
          />
        </label>

        <label>
          Valid Until
          <input
            type="datetime-local"
            lang="de-DE"
            step={60}
            value={form.valid_until}
            onChange={(event) => setForm((prev) => ({ ...prev, valid_until: event.target.value }))}
            required
          />
        </label>

        <label>
          Max Uses
          <input
            type="number"
            min={1}
            max={1000}
            value={form.max_uses}
            onChange={(event) =>
              setForm((prev) => ({ ...prev, max_uses: Number.parseInt(event.target.value, 10) || 1 }))
            }
            required
          />
        </label>

        <label>
          Booking Reference
          <input
            value={form.booking_reference ?? ""}
            onChange={(event) =>
              setForm((prev) => ({ ...prev, booking_reference: event.target.value }))
            }
          />
        </label>

        <label>
          Guest Name
          <input
            value={form.guest_name ?? ""}
            onChange={(event) => setForm((prev) => ({ ...prev, guest_name: event.target.value }))}
          />
        </label>

        <div className="form-actions">
          <button type="submit" className="primary-button" disabled={busy}>
            {busy ? "Creating..." : "Create Code"}
          </button>
        </div>
      </form>

      {result ? <p className="inline-message">{result}</p> : null}

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Apartment</th>
              <th>Code</th>
              <th>Status</th>
              <th>Uses</th>
              <th>Valid From</th>
              <th>Valid Until</th>
              <th>Booking</th>
              <th>Guest</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {codes.map((code) => {
              const isEditing = editingCodeId === code.id && editForm !== null;
              const status = accessCodeStatus(code, now);
              const statusType = status === "active" ? "online" : status === "upcoming" ? "pending" : "failed";
              return (
                <tr key={code.id}>
                  <td>{code.id}</td>
                  <td>{code.apartment_id}</td>
                  <td title={
                    recentCodes[code.id]
                      ? "Visible only until this page is reloaded."
                      : "This code was stored as a one-way hash and cannot be recovered."
                  }>
                    <code>{recentCodes[code.id] ?? "Unavailable"}</code>
                  </td>
                  <td>
                    <span className={`status-pill ${statusClass(statusType)}`}>
                      {status}
                    </span>
                  </td>
                  <td>
                    {isEditing ? (
                      <input
                        type="number"
                        min={Math.max(1, code.used_count)}
                        max={10_000}
                        aria-label="Max Uses"
                        value={editForm.max_uses}
                        onChange={(event) =>
                          setEditForm({
                            ...editForm,
                            max_uses: Number.parseInt(event.target.value, 10) || 0,
                          })
                        }
                        required
                      />
                    ) : `${code.used_count}/${code.max_uses}`}
                  </td>
                  <td>
                    {isEditing ? (
                      <input
                        type="datetime-local"
                        lang="de-DE"
                        step={60}
                        aria-label="Valid From"
                        value={editForm.valid_from}
                        onChange={(event) => setEditForm({ ...editForm, valid_from: event.target.value })}
                        required
                      />
                    ) : formatDateTime(code.valid_from, displayTimezone(code.apartment_timezone))}
                  </td>
                  <td>
                    {isEditing ? (
                      <input
                        type="datetime-local"
                        lang="de-DE"
                        step={60}
                        aria-label="Valid Until"
                        value={editForm.valid_until}
                        onChange={(event) => setEditForm({ ...editForm, valid_until: event.target.value })}
                        required
                      />
                    ) : formatDateTime(code.valid_until, displayTimezone(code.apartment_timezone))}
                  </td>
                  <td>
                    {isEditing ? (
                      <input
                        aria-label="Booking Reference"
                        value={editForm.booking_reference ?? ""}
                        onChange={(event) => setEditForm({ ...editForm, booking_reference: event.target.value })}
                      />
                    ) : code.booking_reference ?? "-"}
                  </td>
                  <td>
                    {isEditing ? (
                      <input
                        aria-label="Guest Name"
                        value={editForm.guest_name ?? ""}
                        onChange={(event) => setEditForm({ ...editForm, guest_name: event.target.value })}
                      />
                    ) : code.guest_name ?? "-"}
                  </td>
                  <td>
                    <div className="row-actions">
                      {isEditing ? (
                        <>
                          <button type="button" onClick={() => void onSaveEdit(code)} disabled={savingEdit}>
                            {savingEdit ? "Saving..." : "Save"}
                          </button>
                          <button type="button" onClick={cancelEdit} disabled={savingEdit}>Cancel</button>
                        </>
                      ) : (
                        <>
                          <button type="button" onClick={() => onEdit(code)}>Edit</button>
                          <button
                            type="button"
                            onClick={() => void onDeactivate(code.id)}
                            disabled={!code.active}
                          >
                            Deactivate
                          </button>
                        </>
                      )}
                      <button
                        type="button"
                        className="danger"
                        onClick={() => void onDelete(code.id)}
                        disabled={isEditing}
                      >
                        Delete
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
