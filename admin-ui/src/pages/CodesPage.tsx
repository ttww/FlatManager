import type { FormEvent } from "react";
import { useEffect, useRef, useState } from "react";

import { ValidityInput } from "../components/ValidityInput";
import { api } from "../lib/api";
import { formatDateTime, getDisplayTimezone, statusClass, type TimezoneDisplayMode } from "../lib/format";
import { getAdminToken } from "../lib/session";
import { displayDateTime, validityWindow } from "../lib/validity";
import type { AccessCodeForm, AccessCodeSummary, ApartmentTimezone } from "../types";

const initialForm: AccessCodeForm = {
  apartment_id: "",
  code: "",
  valid_from: "",
  valid_until: "",
  max_uses: 20,
  booking_reference: "",
  guest_name: "",
};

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
  const [apartments, setApartments] = useState<ApartmentTimezone[]>([]);
  const [editing, setEditing] = useState<AccessCodeSummary | null>(null);
  const draft = useRef(initialForm);
  const codeInput = useRef<HTMLInputElement>(null);
  const [result, setResult] = useState("");
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(0);

  const apartmentTimezone = editing?.apartment_timezone ??
    apartments.find((row) => row.apartment_id === form.apartment_id)?.timezone ?? "UTC";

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
        setApartments(await api.listApartmentTimezones(getAdminToken()));
      } catch {
        setApartments([]);
      }
    })();
    return () => {
      window.clearTimeout(timerId);
      window.clearInterval(clockId);
    };
  }, []);

  const onEdit = (code: AccessCodeSummary) => {
    draft.current = form;
    setEditing(code);
    setForm({
      apartment_id: code.apartment_id,
      code: "",
      valid_from: displayDateTime(dateTimeLocalValue(code.valid_from, code.apartment_timezone)),
      valid_until: displayDateTime(dateTimeLocalValue(code.valid_until, code.apartment_timezone)),
      max_uses: code.max_uses,
      booking_reference: code.booking_reference ?? "",
      guest_name: code.guest_name ?? "",
    });
    setResult("");
    codeInput.current?.focus();
    codeInput.current?.scrollIntoView({ block: "center" });
  };

  const finishEdit = () => {
    setEditing(null);
    setForm(draft.current);
    draft.current = initialForm;
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setResult("");
    setBusy(true);

    try {
      if (editing) {
        const changes: Partial<AccessCodeForm> = {};
        if (form.code) changes.code = form.code;
        if (form.max_uses !== editing.max_uses) changes.max_uses = form.max_uses;
        for (const field of ["guest_name", "booking_reference"] as const) {
          if (form[field] !== (editing[field] ?? "")) changes[field] = form[field];
        }
        // Keep the original timestamp precision and UTC offset for untouched dates.
        const dateFields = ["valid_from", "valid_until"] as const;
        const changedDates = dateFields.filter((field) =>
          form[field] !== displayDateTime(dateTimeLocalValue(editing[field], apartmentTimezone))
        );
        if (changedDates.length) {
          const dates = validityWindow(form);
          for (const field of changedDates) changes[field] = dates[field];
          changes.input_timezone = apartmentTimezone;
        }
        await api.updateAccessCode(getAdminToken(), editing.id, changes);
        if (form.code) {
          setRecentCodes((current) => ({ ...current, [editing.id]: form.code }));
        }
        finishEdit();
        setResult("Access code updated successfully.");
      } else {
        const created = await api.createAccessCode(getAdminToken(), {
          ...form,
          ...validityWindow(form),
          input_timezone: apartmentTimezone,
        });
        setRecentCodes((current) => ({ ...current, [created.id]: form.code }));
        setForm(initialForm);
        setResult("Access code created successfully.");
      }
      await loadCodes();
    } catch (error) {
      setResult(error instanceof Error ? error.message : "Save failed.");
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

  const displayTimezone = (apartmentTimezone: string) =>
    getDisplayTimezone(timezoneDisplayMode, apartmentTimezone, browserTimezone);

  return (
    <section className="panel codes-panel">
      <header className="panel-header">
        <h2>{editing ? `Edit Access Code #${editing.id}` : "Access Codes"}</h2>
        <p>Create and manage booking-linked codes with validity windows and usage limits.</p>
      </header>

      <form className="grid-form" onSubmit={onSubmit} onChange={() => setResult("")}>
        <label>
          Apartment
          {editing ? <input value={editing.apartment_id} readOnly /> : (
            <select
              value={form.apartment_id}
              onChange={(event) => setForm({ ...form, apartment_id: event.target.value })}
              required
            >
              <option value="">— select apartment —</option>
              {apartments.map(({ apartment_id }) => (
                <option key={apartment_id} value={apartment_id}>{apartment_id}</option>
              ))}
            </select>
          )}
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
          {editing ? "New Numeric Code (optional)" : "Numeric Code"}
          <input
            ref={codeInput}
            autoComplete="off"
            value={form.code}
            onChange={(event) => setForm({ ...form, code: event.target.value })}
            inputMode="numeric"
            pattern="[0-9]{4,12}"
            title="Enter 4 to 12 digits"
            placeholder={editing ? "Leave blank to keep current code" : "4 to 12 digits"}
            required={!editing}
          />
        </label>

        <label>
          Max Uses
          <input
            type="number"
            min={Math.max(1, editing?.used_count ?? 0)}
            max={10000}
            value={form.max_uses}
            onChange={(event) =>
              setForm((prev) => ({ ...prev, max_uses: Number.parseInt(event.target.value, 10) || 1 }))
            }
            required
          />
        </label>

        <div className="validity-range">
          <ValidityInput
            label="Valid From"
            value={form.valid_from}
            onChange={(valid_from) => setForm((prev) => ({ ...prev, valid_from }))}
          />
          <ValidityInput
            label="Valid Until"
            value={form.valid_until}
            onChange={(valid_until) => setForm((prev) => ({ ...prev, valid_until }))}
          />
        </div>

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
            {busy ? "Saving..." : editing ? "Save" : "Create Code"}
          </button>
          {editing && (
            <button type="button" disabled={busy} onClick={() => { finishEdit(); setResult(""); }}>
              Cancel
            </button>
          )}
        </div>
      </form>

      {result ? <p className="inline-message" role="status">{result}</p> : null}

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
                  <td>{code.used_count}/{code.max_uses}</td>
                  <td>{formatDateTime(code.valid_from, displayTimezone(code.apartment_timezone))}</td>
                  <td>{formatDateTime(code.valid_until, displayTimezone(code.apartment_timezone))}</td>
                  <td>{code.booking_reference ?? "-"}</td>
                  <td>{code.guest_name ?? "-"}</td>
                  <td>
                    <div className="row-actions">
                      <button type="button" disabled={!!editing || busy} onClick={() => onEdit(code)}>
                        Edit
                      </button>
                      <button
                        type="button"
                        onClick={() => void onDeactivate(code.id)}
                        disabled={!code.active || editing?.id === code.id}
                      >
                        Deactivate
                      </button>
                      <button
                        type="button"
                        className="danger"
                        onClick={() => void onDelete(code.id)}
                        disabled={editing?.id === code.id}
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
