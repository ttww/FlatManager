import { useEffect, useState, type FormEvent } from "react";

import { api } from "../lib/api";
import { formatDateTime } from "../lib/format";
import { getAdminToken } from "../lib/session";
import type { ApartmentTimezone, Manager, ManagerAudit } from "../types";

export function ManagersPage() {
  const [managers, setManagers] = useState<Manager[]>([]);
  const [apartments, setApartments] = useState<ApartmentTimezone[]>([]);
  const [name, setName] = useState("");
  const [apartment, setApartment] = useState("");
  const [expiry, setExpiry] = useState("");
  const [key, setKey] = useState("");
  const [message, setMessage] = useState("");
  const [audit, setAudit] = useState<ManagerAudit[]>([]);
  const [auditName, setAuditName] = useState("");
  const [auditId, setAuditId] = useState<number | null>(null);
  const [moreAudit, setMoreAudit] = useState(false);
  const [portalUrl, setPortalUrl] = useState<string | null>(null);
  const [portalMessage, setPortalMessage] = useState("");
  const token = getAdminToken();

  const load = async () => {
    const [managerRows, apartmentRows] = await Promise.all([
      api.listManagers(token), api.listApartmentTimezones(token),
    ]);
    setManagers(managerRows);
    setApartments(apartmentRows);
  };

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void Promise.all([api.listManagers(token), api.listApartmentTimezones(token)])
        .then(([managerRows, apartmentRows]) => {
          setManagers(managerRows);
          setApartments(apartmentRows);
        })
        .catch((error: unknown) =>
          setMessage(error instanceof Error ? error.message : "Could not load managers."));
      void api.managerPortal(token)
        .then(({ url }) => {
          setPortalUrl(url);
          setPortalMessage(url ? "" : "Manager UI is not configured. Set MANAGER_UI_ORIGIN.");
        })
        .catch((error: unknown) =>
          setPortalMessage(error instanceof Error ? error.message : "Could not load the manager UI link."));
    }, 0);
    return () => window.clearTimeout(timer);
  }, [token]);

  const run = async (action: () => Promise<void>) => {
    setMessage("");
    try {
      await action();
      await load();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Operation failed.");
    }
  };

  const create = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      const created = await api.createManager(token, {
        name, apartment_id: apartment, expires_at: new Date(expiry).toISOString(),
      });
      setKey(created.raw_key);
      setName("");
      setExpiry("");
    });
  };

  const renew = (manager: Manager) => {
    const value = window.prompt("New expiry date and time (e.g. 2027-12-31T12:00)", "");
    if (!value) return;
    void run(async () => {
      const date = new Date(value);
      if (Number.isNaN(date.getTime())) throw new Error("Invalid expiry date.");
      await api.updateManager(token, manager.id, { expires_at: date.toISOString() });
    });
  };

  return (
    <section className="panel">
      <header className="panel-header">
        <h2>Managers</h2>
        <p>Give each person access to one flat. Dates use your browser timezone.</p>
      </header>
      <div className="manager-portal">
        {portalUrl
          ? <a className="primary-button" href={portalUrl} target="_blank" rel="noopener noreferrer">Open Manager UI</a>
          : <button className="primary-button" type="button" disabled>Open Manager UI</button>}
        {portalMessage && <p className="inline-message" role="alert">{portalMessage}</p>}
      </div>
      <form className="grid-form" onSubmit={create}>
        <label>Name<input value={name} onChange={(e) => setName(e.target.value)} required /></label>
        <label>Flat
          <select value={apartment} onChange={(e) => setApartment(e.target.value)} required>
            <option value="">Select flat</option>
            {apartments.map((row) => <option key={row.apartment_id}>{row.apartment_id}</option>)}
          </select>
        </label>
        <label>Expires<input type="datetime-local" value={expiry} onChange={(e) => setExpiry(e.target.value)} required /></label>
        <div className="form-actions"><button className="primary-button">Create manager</button></div>
      </form>
      {key && <p className="inline-message">Copy this key now; it will not be shown again: <code>{key}</code>{" "}
        <button type="button" onClick={() => setKey("")}>Dismiss</button></p>}
      {message && <p className="inline-message" role="alert">{message}</p>}
      <div className="table-wrap">
        <table>
          <thead><tr><th>Name</th><th>Flat</th><th>Status</th><th>Expires</th><th>Last login</th><th>Last activity</th><th>Actions</th></tr></thead>
          <tbody>{managers.map((manager) => (
            <tr key={manager.id}>
              <td>{manager.name}</td><td>{manager.apartment_id}</td>
              <td>{manager.removed ? "Removed" : !manager.enabled ? "Disabled" : manager.expired ? "Expired" : "Enabled"}</td>
              <td>{formatDateTime(manager.expires_at, Intl.DateTimeFormat().resolvedOptions().timeZone)}</td>
              <td>{formatDateTime(manager.last_login_at, Intl.DateTimeFormat().resolvedOptions().timeZone)}</td>
              <td>{formatDateTime(manager.last_activity_at, Intl.DateTimeFormat().resolvedOptions().timeZone)}</td>
              <td><div className="row-actions">
                {!manager.removed && <><button type="button" onClick={() => void run(async () => { await api.updateManager(token, manager.id, { enabled: !manager.enabled }); })}>
                  {manager.enabled ? "Disable" : "Enable"}
                </button>
                <button type="button" onClick={() => renew(manager)}>Renew</button>
                <button type="button" onClick={() => {
                  if (window.confirm("Recreate this key? Existing sessions will stop working.")) {
                    void run(async () => setKey((await api.recreateManagerKey(token, manager.id)).raw_key));
                  }
                }}>Recreate key</button>
                <button type="button" className="danger" onClick={() => {
                  if (window.confirm("Remove this manager and revoke access?")) {
                    void run(async () => { await api.deleteManager(token, manager.id); });
                  }
                }}>Remove</button></>}
                <button type="button" onClick={() => void run(async () => {
                  const rows = await api.managerAudit(token, manager.id);
                  setAudit(rows); setAuditName(manager.name); setAuditId(manager.id);
                  setMoreAudit(rows.length === 100);
                })}>Activity</button>
              </div></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      {auditName && <section><h3>Activity: {auditName}</h3>
        <ul>{audit.map((entry) => <li key={entry.id}>
          {formatDateTime(entry.created_at, Intl.DateTimeFormat().resolvedOptions().timeZone)}: {entry.action}
          {entry.resource_id != null ? ` #${entry.resource_id}` : ""}
          {entry.command_status ? ` (${entry.command_status})` : ""}
        </li>)}</ul>
        {moreAudit && auditId !== null && <button type="button" onClick={() => void run(async () => {
          const rows = await api.managerAudit(token, auditId, audit[audit.length - 1].id);
          setAudit((previous) => [...previous, ...rows]);
          setMoreAudit(rows.length === 100);
        })}>Load older activity</button>}
      </section>}
    </section>
  );
}
