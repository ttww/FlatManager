import { useEffect, useState, type FormEvent } from "react";
import { apiDate, localInput } from "./dates.js";

type Manager = {
  name: string;
  apartment_id: string;
  apartment_timezone: string;
  door: { id: number; name: string } | null;
};
type Code = {
  id: number;
  active: boolean;
  valid_from: string;
  valid_until: string;
  max_uses: number;
  used_count: number;
  booking_reference: string | null;
  guest_name: string | null;
};
type Form = {
  code: string;
  valid_from: string;
  valid_until: string;
  max_uses: number;
  booking_reference: string;
  guest_name: string;
};

const empty: Form = {
  code: "", valid_from: "", valid_until: "", max_uses: 20, booking_reference: "", guest_name: "",
};

class RequestError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function request<T>(path: string, method = "GET", data?: object): Promise<T> {
  const response = await fetch(`/api/manager${path}`, {
    method,
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-Manager-Request": "1" },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string } | null;
    throw new RequestError(
      typeof body?.detail === "string" ? body.detail : `Request failed (${response.status}).`,
      response.status,
    );
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export default function App() {
  const [manager, setManager] = useState<Manager | null>(null);
  const [loading, setLoading] = useState(true);
  const [key, setKey] = useState("");
  const [createdCode, setCreatedCode] = useState("");
  const [codes, setCodes] = useState<Code[]>([]);
  const [form, setForm] = useState<Form>(empty);
  const [editing, setEditing] = useState<Code | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [command, setCommand] = useState<number | null>(null);

  const loadCodes = async () => setCodes(await request<Code[]>("/access-codes"));
  useEffect(() => {
    void request<Manager>("/me").then((value) => {
      setManager(value);
      return loadCodes();
    }).catch((e: unknown) => {
      setManager(null);
      if (!(e instanceof RequestError && e.status === 401)) {
        setError(e instanceof Error ? e.message : "Could not load the manager session.");
      }
    }).finally(() => setLoading(false));
  }, []);

  const run = async (action: () => Promise<void>) => {
    setError("");
    setMessage("");
    setBusy(true);
    try { await action(); }
    catch (e) {
      if (e instanceof RequestError && e.status === 401) setManager(null);
      setError(e instanceof Error ? e.message : "Request failed.");
    }
    finally { setBusy(false); }
  };

  const login = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      await request("/login", "POST", { key });
      setKey("");
      setManager(await request<Manager>("/me"));
      await loadCodes();
    });
  };
  const save = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const element = event.currentTarget;
    const data = new FormData(element);
    const dateTime = (field: string) => `${data.get(field)}T${data.get(field + "_time")}`;
    void run(async () => {
      const start = dateTime("valid_from");
      const end = dateTime("valid_until");
      const payload = {
        valid_from: new Date(start).toISOString(), valid_until: new Date(end).toISOString(),
        max_uses: form.max_uses,
        booking_reference: form.booking_reference || null, guest_name: form.guest_name || null,
      };
      const startChanged = start !== form.valid_from;
      const endChanged = end !== form.valid_until;
      if ((startChanged || endChanged) && payload.valid_until <= payload.valid_from) {
        throw new Error("Valid until must be after valid from.");
      }
      if (editing === null) {
        await request("/access-codes", "POST", { ...payload, code: form.code });
      } else {
        const changes: Partial<typeof payload> & { code?: string } = {};
        if (form.code) changes.code = form.code;
        if (startChanged) changes.valid_from = payload.valid_from;
        if (endChanged) changes.valid_until = payload.valid_until;
        if (form.max_uses !== editing.max_uses) changes.max_uses = form.max_uses;
        for (const field of ["guest_name", "booking_reference"] as const) {
          if (form[field] !== (editing[field] ?? "")) changes[field] = payload[field];
        }
        await request(`/access-codes/${editing.id}`, "PATCH", changes);
      }
      if (form.code) setCreatedCode(form.code);
      element.reset();
      setForm(empty);
      setEditing(null);
      await loadCodes();
      setMessage("Code saved.");
    });
  };
  const edit = (code: Code) => {
    setCreatedCode("");
    setEditing(code);
    setForm({
      code: "", valid_from: localInput(code.valid_from), valid_until: localInput(code.valid_until),
      max_uses: code.max_uses, booking_reference: code.booking_reference ?? "", guest_name: code.guest_name ?? "",
    });
  };
  const open = () => {
    const door = manager?.door;
    if (!door || !window.confirm(`Request opening for ${door.name} (device #${door.id})?`)) return;
    void run(async () => {
      const result = await request<{ command_id: number }>("/open", "POST", { expected_device_id: door.id });
      setCommand(result.command_id);
      setMessage("Open command requested.");
    });
  };

  if (loading) return <main><p>Loading...</p></main>;
  if (!manager) return <main className="login"><section>
    <h1>FlatManager</h1><h2>Manager sign in</h2>
    <form onSubmit={login}>
      <label>Manager key<input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} required /></label>
      <button disabled={busy}>Sign in</button>
    </form>
    {error && <p className="notice error" role="alert">{error}</p>}
  </section></main>;

  return <main>
    <header><div><h1>{manager.apartment_id}</h1><p>Manager: {manager.name}</p></div>
      <button className="secondary" onClick={() => void run(async () => {
        await request("/logout", "POST");
        setManager(null);
        setCodes([]);
        setCommand(null);
        setCreatedCode("");
        setEditing(null);
        setForm(empty);
      })}>Sign out</button></header>
    {error && <p className="notice error" role="alert">{error}</p>}
    {message && <p className="notice" role="status">{message}</p>}
    {createdCode && <p className="notice">
      New door code: <strong>{createdCode}</strong>. Copy it now; it cannot be retrieved later.{" "}
      <button type="button" className="secondary" onClick={() => setCreatedCode("")}>Dismiss</button>
    </p>}
    <section><h2>Door</h2>
      {manager.door
        ? <p>Door: <strong>{manager.door.name}</strong> (device #{manager.door.id})</p>
        : <p>No door configured for this flat.</p>}
      <div className="actions">
        <button disabled={busy || !manager.door} onClick={open}>Request door opening</button>
        {command !== null && <button className="secondary" disabled={busy} onClick={() => void run(async () => {
          const result = await request<{ status: string }>(`/commands/${command}`);
          setMessage(`Command status: ${result.status}.`);
        })}>Refresh command status</button>}
      </div>
    </section>
    <section><h2>{editing === null ? "Create door code" : `Edit code #${editing.id}`}</h2>
      <p>Times use your browser's local timezone.</p>
      <form className="code-form" key={editing?.id ?? "new"} onSubmit={save}>
        <label>{editing ? "New numeric code (optional)" : "Numeric code"}
          <input autoFocus={!!editing} inputMode="numeric" pattern="[0-9]{4,12}" autoComplete="off" value={form.code}
            placeholder={editing ? "Leave blank to keep current code" : "4 to 12 digits"}
            onChange={(e) => setForm({ ...form, code: e.target.value })} required={!editing} />
        </label>
        <label>Maximum uses<input type="number" min="1" max="10000" value={form.max_uses} onChange={(e) => setForm({ ...form, max_uses: Number(e.target.value) })} required /></label>
        <div className="validity-range">
          {(["valid_from", "valid_until"] as const).map((field) => {
            const label = field === "valid_from" ? "Valid from" : "Valid until";
            const [date, time] = form[field].split("T");
            return <div key={field}>
              <label htmlFor={field}>{label}</label>
              <input id={field} type="date" name={field} defaultValue={date} required />
              <input aria-label={`${label} time`} type="time" name={`${field}_time`} defaultValue={time} required />
            </div>;
          })}
        </div>
        <label>Booking reference<input value={form.booking_reference} onChange={(e) => setForm({ ...form, booking_reference: e.target.value })} /></label>
        <label>Guest name<input value={form.guest_name} onChange={(e) => setForm({ ...form, guest_name: e.target.value })} /></label>
        <div className="actions"><button disabled={busy}>Save</button>
          {editing !== null && <button className="secondary" type="button" onClick={() => { setEditing(null); setForm(empty); }}>Cancel</button>}
        </div>
      </form>
    </section>
    <section><h2>Door codes</h2><div className="scroll"><table>
      <thead><tr><th>ID</th><th>Status</th><th>Valid from</th><th>Valid until</th><th>Uses</th><th>Booking / guest</th><th>Actions</th></tr></thead>
      <tbody>{codes.map((code) => <tr key={code.id}>
        <td>{code.id}</td><td>{code.active ? "Active" : "Inactive"}</td>
        <td>{apiDate(code.valid_from).toLocaleString()}</td><td>{apiDate(code.valid_until).toLocaleString()}</td>
        <td>{code.used_count}/{code.max_uses}</td><td>{code.booking_reference || "-"} / {code.guest_name || "-"}</td>
        <td><div className="actions">
          <button className="secondary" type="button" disabled={busy || editing?.id === code.id} onClick={() => edit(code)}>Edit</button>
          <button className="secondary" disabled={!code.active || busy} type="button" onClick={() => void run(async () => {
            await request(`/access-codes/${code.id}/deactivate`, "POST"); await loadCodes(); setMessage("Code deactivated.");
          })}>Deactivate</button>
          <button className="secondary" disabled={busy} type="button" onClick={() => {
            if (window.confirm("Permanently delete this code?")) void run(async () => {
              await request(`/access-codes/${code.id}`, "DELETE"); await loadCodes(); setMessage("Code deleted.");
            });
          }}>Delete</button>
        </div></td>
      </tr>)}</tbody>
    </table></div></section>
  </main>;
}
