import { useState } from "react";
import { Link, useOutletContext } from "react-router-dom";

import { formatDateTime, getDisplayTimezone, type TimezoneDisplayMode } from "../lib/format";
import type { DashboardState } from "../lib/useDashboard";
import type { DashboardSnapshot } from "../types";

const icons = {
  api: "M8 6 2 12l6 6m8-12 6 6-6 6M14 3l-4 18",
  database: "M3 6a9 3.5 0 1 0 18 0 9 3.5 0 1 0-18 0v12a9 3.5 0 0 0 18 0V6M3 12a9 3.5 0 0 0 18 0",
  admin_ui: "M4 4h16q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V6q0-2 2-2ZM12 17v4m-5 0h10",
  guest_ui: "M7 2h10q1 0 1 1v18q0 1-1 1H7q-1 0-1-1V3q0-1 1-1Zm4 16h2",
  manager_ui: "M4 7h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V9q0-2 2-2Zm4 0V4q0-1 1-1h6q1 0 1 1v3M2 12q10 3 20 0m-10 1v2",
  door: "M3 21h18M6 21V4h12v17m-4-9h.5",
  wifi: "M2 8q10-9 20 0M5 12q7-6 14 0m-11 4q4-4 8 0m-4 4h.1",
  confirmed: "m5 12 5 5 9-10",
  denied: "m6 6 12 12M6 18 18 6",
  clock: "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0m9-5v5l3 2",
  request: "M4 12h16m-6-6 6 6-6 6",
  warning: "M12 5v9m0 5h.1",
};

function Icon({ name }: { name: keyof typeof icons }) {
  return (
    <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={icons[name]} />
    </svg>
  );
}

const services = [
  ["api", "API"], ["database", "Database"], ["admin_ui", "Admin UI"],
  ["guest_ui", "Guest UI"], ["manager_ui", "Manager UI"],
] as const;

const events: Record<string, [string, keyof typeof icons, string]> = {
  confirmed: ["Opening confirmed", "confirmed", "online"],
  requested: ["Opening requested", "request", ""],
  denied: ["Access denied", "denied", "offline"],
  device_offline: ["Device unavailable", "warning", "offline"],
  failed: ["Opening failed", "denied", "offline"],
  expired: ["Command expired", "clock", "caution"],
  timeout: ["Request timed out", "clock", "caution"],
  rate_limited: ["Rate limit reached", "warning", "caution"],
  simulated: ["Simulated access", "request", ""],
  success: ["Successful access", "confirmed", "online"],
};
const sources: Record<string, string> = {
  guest: "Guest", admin_manual: "Admin", manager_manual: "Manager", chatgpt_guest: "ChatGPT guest",
};

function SystemHealth({ services: states }: Pick<DashboardSnapshot, "services">) {
  const count = services.filter(([key]) => states[key] === "online").length;
  return (
    <section className="dash-card dash-health">
      <div className="dash-heading">
        <h3>System health</h3>
        <span>{count} of {services.length} online</span>
      </div>
      <div className="dash-services">
        {services.map(([key, name]) => (
          <div className="dash-service" key={key}>
            <Icon name={key} />
            <div>
              <strong>{name}</strong>
              <span className={`dash-status ${states[key]}`}>
                {{ online: "Online", offline: "Offline", unknown: "Checking" }[states[key]]}
              </span>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

type Props = { timezoneDisplayMode: TimezoneDisplayMode; browserTimezone: string };

export function DashboardPage({ timezoneDisplayMode, browserTimezone }: Props) {
  const { snapshot, disconnected } = useOutletContext<DashboardState>();
  const [selected, setSelected] = useState("");
  if (!snapshot) {
    return <p className="dash-card" role="status">{disconnected
      ? "Dashboard unavailable. Retrying automatically…" : "Loading dashboard…"}</p>;
  }

  const { apartments, devices, activity, timestamp: updated } = snapshot;
  const preferred = devices.find(device => device.type === "door-opener")?.apartment;
  const current = apartments.find(row => row.apartment === selected)
    ?? apartments.find(row => row.apartment === preferred) ?? apartments[0];
  const exhausted = apartments.filter(row => row.remaining_uses === 0 && row !== current);
  function time(value: string, apartment: string) {
    const zone = apartments.find(row => row.apartment === apartment)?.timezone ?? "UTC";
    const display = getDisplayTimezone(timezoneDisplayMode, zone, browserTimezone);
    const [date, clock] = formatDateTime(value, display).split(", ");
    const today = formatDateTime(updated, display).split(", ")[0];
    return <time dateTime={value} title={`${date} ${clock} · ${display}`}>
      {date !== today && <span>{date} </span>}{clock}
    </time>;
  }

  return (
    <>
      {disconnected && <p className="dash-card dash-error" role="alert">
        Connection lost. Showing the last update from {formatDateTime(snapshot.timestamp, browserTimezone)} ({browserTimezone}).
      </p>}
      <SystemHealth services={snapshot.services} />
      {snapshot.services.database === "offline" ? (
        <p className="dash-card dash-error">Database unavailable. Apartment, device and activity data cannot be loaded.</p>
      ) : (
        <div className="dash-columns">
          <div className="dash-stack">
            <section className="dash-card">
              <div className="dash-heading">
                <h3>Apartment</h3>
                {current && <select aria-label="Select apartment" value={current.apartment} onChange={event => setSelected(event.target.value)}>
                  {apartments.map(row => <option key={row.apartment}>{row.apartment}</option>)}
                </select>}
              </div>
              {current ? (
                <>
                  <div className="dash-metrics">
                    <Link to="/codes">
                      <span>Code uses left</span>
                      <strong className={current.remaining_uses === 0 ? "dash-negative" : ""}>
                        {current.remaining_uses ?? "—"}
                        {current.max_uses !== null && <small> / {current.max_uses}</small>}
                      </strong>
                    </Link>
                    <Link to="/logs">
                      <span>Denied today</span>
                      <strong className={current.denied_today ? "dash-negative" : ""}>{current.denied_today}</strong>
                    </Link>
                    <Link to="/commands">
                      <span>Unconfirmed today</span>
                      <strong className={current.unconfirmed_today ? "dash-negative" : ""}>{current.unconfirmed_today}</strong>
                    </Link>
                  </div>
                  <p className="dash-note">
                    {current.current_codes === 0 && "No current access code. "}
                    {current.current_codes > 1 && `Lowest balance of ${current.current_codes} codes. `}
                    Daily counts use {current.timezone}.
                  </p>
                  <div className="dash-opening">
                    <Icon name="clock" /> Last confirmed opening
                    <strong>{current.last_opened ? time(current.last_opened, current.apartment) : "None recorded"}</strong>
                  </div>
                  {exhausted.length > 0 && <Link className="dash-negative" to="/codes">
                    Codes exhausted in {exhausted.map(row => row.apartment).join(", ")} →
                  </Link>}
                </>
              ) : <Link to="/apartments">Add an apartment →</Link>}
            </section>
            <section className="dash-card">
              <div className="dash-heading">
                <h3>Monitored devices</h3><Link to="/devices">View all →</Link>
              </div>
              {devices.length === 0 && <p className="dash-note">No devices selected for monitoring.</p>}
              {devices.map(device => {
                const wifi = device.type === "wifi-watcher";
                const label = wifi ? "Wi-Fi watcher" : device.type === "door-opener" ? "Door opener" : device.name;
                const timestamp = device.offline_since ?? device.last_seen;
                return (
                  <Link className="dash-device" key={device.id} to={wifi ? "/wifi-watcher" : `/devices?device=${device.id}`}>
                    <span className="dash-icon"><Icon name={wifi ? "wifi" : "door"} /></span>
                    <div>
                      <strong>{label}</strong>
                      <span>{device.apartment}{label !== device.name && ` · ${device.name}`}</span>
                      <span>{timestamp ? <>{device.offline_since ? "Offline since " : "Last seen "}{time(timestamp, device.apartment)}</> : "Never seen"}</span>
                    </div>
                    <span className={`dash-status ${device.state}`}>{device.state === "online" ? "Online" : "Offline"}</span>
                  </Link>
                );
              })}
            </section>
          </div>
          <section className="dash-card dash-activity">
            <div className="dash-heading">
              <h3>Recent activity</h3><Link to="/logs">Access logs →</Link>
            </div>
            {activity.length === 0 && <p className="dash-note">No access events yet.</p>}
            <ol>
              {activity.map(event => {
                const [label, icon, tone] = events[event.kind] ?? [event.kind, "clock", ""];
                return (
                  <li key={event.id}>
                    <span className={`dash-icon ${tone}`}><Icon name={icon} /></span>
                    <div>
                      <strong>{label}</strong>
                      <span>{event.apartment}{event.source && sources[event.source] && ` · ${sources[event.source]}`}</span>
                    </div>
                    {time(event.timestamp, event.apartment)}
                  </li>
                );
              })}
            </ol>
          </section>
        </div>
      )}
    </>
  );
}
