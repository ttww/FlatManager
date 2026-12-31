import { useEffect, useId, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { api } from "../lib/api";
import { formatDateTime, statusClass } from "../lib/format";
import { getAdminToken } from "../lib/session";
import { duration, uptimeWindow } from "../lib/uptime";
import type { AdminDevice, UptimeHistory } from "../types";
import "./uptime.css";

const periods = { "1h": 1 / 24, "24h": 1, "7d": 7, "30d": 30 };
type Period = keyof typeof periods;
type WindowData = ReturnType<typeof uptimeWindow>;
const stamp = (ms: number, zone: string) => formatDateTime(new Date(ms).toISOString(), zone);

function UptimeChart({ data, zone }: { data: WindowData; zone: string }) {
  const gradient = useId();
  const { start, end, ceiling, visible, outages } = data;
  const x = (ms: number) => 100 * (ms - start) / (end - start);
  const y = (seconds: number) => 100 * (1 - seconds / ceiling);
  const day = new Intl.DateTimeFormat("en-GB", { timeZone: zone, weekday: "short" });
  const tick = new Intl.DateTimeFormat("en-GB", {
    timeZone: zone,
    ...(end - start > 86400000 ? { day: "numeric", month: "short" } : { hour: "2-digit", minute: "2-digit" }),
  });
  return (
    <figure className="uptime-graph">
      <div className="uptime-axis" aria-hidden="true">
        {[ceiling, ceiling / 2, 0].map(value =>
          <span key={value} style={{ top: y(value) + "%" }}>{duration(value)}</span>)}
      </div>
      <svg width="100%" height="100%" role="img"
        aria-label={`Reported uptime from ${stamp(start, zone)} to ${stamp(end, zone)}. ${outages.length} offline ${outages.length === 1 ? "period" : "periods"}.`}>
        <defs>
          <linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1">
            <stop stopColor="#239c7c" stopOpacity=".23" />
            <stop offset="1" stopColor="#239c7c" stopOpacity=".025" />
          </linearGradient>
        </defs>
        {[0, 25, 50, 75, 100].map(level =>
          <line key={level} x2="100%" y1={level + "%"} y2={level + "%"}
            stroke="#e5dfd4" strokeDasharray={level % 50 ? "3 5" : undefined} />)}
        {outages.map(outage => {
          const left = Math.max(0, x(outage.at));
          return <rect key={outage.at} x={left + "%"} height="100%" fill="#f3c6b8"
            stroke="#dd927c" strokeWidth="1.5" width={Math.max(0, x(outage.until) - left) + "%"}>
            <title>Offline · {stamp(outage.at, zone)} – {outage.ongoing ? "ongoing" : stamp(outage.until, zone)}</title>
          </rect>;
        })}
        {visible.map(run => {
          const left = Math.max(start, run.at);
          const x1 = x(left), x2 = x(run.until);
          const y1 = y((left - run.at) / 1000), y2 = y(run.seconds);
          return <g key={run.until}>
            <title>{run.reason} · {stamp(run.at, zone)} · {duration(run.seconds)} uptime</title>
            <svg viewBox="0 0 100 100" preserveAspectRatio="none">
              <polygon points={`${x1},100 ${x1},${y1} ${x2},${y2} ${x2},100`} fill={`url(#${gradient})`} pointerEvents="none" />
              <line x1={x1} x2={x2} y1={y1} y2={y2} stroke="#11795e" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
            </svg>
            <circle cx={x2 + "%"} cy={y2 + "%"} r="4" fill="#11795e" stroke="white" strokeWidth="1.5" />
            {run.at >= start && <>
              <line x1={x1 + "%"} x2={x1 + "%"} y2="100%" stroke="#aa6718" strokeDasharray="4 4" />
              <circle cx={x1 + "%"} cy="100%" r="4.5" fill="#bd7115" stroke="white" strokeWidth="1.5" />
            </>}
          </g>;
        })}
      </svg>
      <div className="uptime-ticks" aria-hidden="true">
        {[0, 25, 50, 75, 100].map(p => <span key={p} style={{ left: p + "%" }}>
          {end - start === 86400000 && (p === 0 || p === 100) && day.format(p === 0 ? start : end) + " "}
          {tick.format(start + (end - start) * p / 100)}
        </span>)}
      </div>
      <figcaption>
        <span className="uptime-key run">Uptime</span>
        <span className="uptime-key boot">Boot</span>
        <span className="uptime-key outage">Offline</span>
        <span>{zone}</span>
      </figcaption>
    </figure>
  );
}

function History({ history, zone, period }: { history: UptimeHistory; zone: string; period: Period }) {
  const [expanded, setExpanded] = useState(false);
  const data = uptimeWindow(history, periods[period]);
  const { latest, offlineMs, events } = data;
  return <>
    <dl className="uptime-metrics">
      <div><dt>Uptime at last report</dt><dd>{latest ? duration(latest.seconds) : "Unknown"}</dd></div>
      <div><dt>Last boot (estimated)</dt><dd>{latest ? stamp(latest.at, zone) : "Unknown"}</dd></div>
      <div><dt>Last reset reason</dt><dd>{latest?.reason ?? "Unknown"}</dd></div>
      <div><dt>Recorded offline · {period}</dt><dd>{duration(offlineMs / 1000)}</dd></div>
    </dl>
    {data.visible.length || data.outages.length ? <UptimeChart data={data} zone={zone} /> : null}
    {!data.visible.length && <p className="muted">{latest
      ? "No uptime reports in this period." : "This device has not reported uptime or reset reasons."}</p>}
    {events.length > 0 && <ol className="uptime-events" aria-label="Boots and outages, newest first">
      {(expanded ? events : events.slice(0, 3)).map(event => (
        <li key={event.kind + event.at}>
          <span className={`uptime-key ${event.kind}`}>{event.kind === "boot" ? "Boot" : "Offline"}</span>
          <time dateTime={new Date(event.at).toISOString()}>{stamp(event.at, zone)}</time>
          {event.kind === "boot" ? <>
            <strong>{event.reason}</strong>
            <span>{duration(event.seconds)} uptime</span>
            {event.missed > 0 && <small>
              {event.missed} earlier {event.missed === 1 ? "restart" : "restarts"} without a report. Time and cause unknown.
            </small>}
          </> : <>
            <strong>{event.ongoing ? "Still offline" : `Back online · ${stamp(event.until, zone)}`}</strong>
            <span>{duration((event.until - event.at) / 1000)} offline</span>
          </>}
        </li>
      ))}
    </ol>}
    {events.length > 3 && <button className="uptime-more" type="button" aria-expanded={expanded}
      onClick={() => setExpanded(!expanded)}>
      {expanded ? "Show fewer events" : `Show all ${events.length} events`}
    </button>}
    <p className="uptime-note">
      {latest && <>Last diagnostics · {stamp(latest.until, zone)} · {zone}. </>}
      The line ends at the last report for each boot. Offline periods indicate missing heartbeats.
    </p>
  </>;
}

type Props = { devices: AdminDevice[]; displayTimezone: (zone: string) => string };

export function UptimePanel({ devices, displayTimezone }: Props) {
  const [params, setParams] = useSearchParams();
  const device = devices.find(item => item.id === Number(params.get("device")))
    ?? devices.find(item => item.application_type === "door-opener" && item.diagnostics)
    ?? devices.find(item => item.diagnostics) ?? devices[0];
  const [period, setPeriod] = useState<Period>("24h");
  const [result, setResult] = useState<{ id: number; history?: UptimeHistory }>();
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    // The Devices page refreshes its device objects on each successful poll.
    const request = new AbortController();
    api.deviceUptime(getAdminToken(), device.id, request.signal).then(history => {
      if (!request.signal.aborted) setResult({ id: device.id, history });
    }).catch(() => {
      if (!request.signal.aborted) setResult({ id: device.id });
    });
    return () => request.abort();
  }, [device, retry]);

  return (
    <section className="panel uptime-panel" aria-label="Uptime and restarts">
      <header className="panel-header">
        <h2>Uptime &amp; restarts</h2>
        <span className={`status-pill ${statusClass(device.status)}`}>{device.status}</span>
        <select aria-label="Uptime device" value={device.id}
          onChange={event => setParams({ device: event.target.value }, { replace: true })}>
          {devices.map(item => <option key={item.id} value={item.id}>{item.device_name} · {item.apartment_id}</option>)}
        </select>
        <div className="timezone-toggle" role="group" aria-label="Uptime period">
          {(Object.keys(periods) as Period[]).map(label =>
            <button type="button" key={label} aria-pressed={period === label}
              className={period === label ? "active" : ""} onClick={() => setPeriod(label)}>{label}</button>)}
        </div>
      </header>
      {result?.id !== device.id ? <p role="status">Loading uptime…</p> : result.history
        ? <History key={device.id + period} history={result.history} period={period} zone={displayTimezone(device.apartment_timezone)} />
        : <p role="alert">Could not load uptime history. <button type="button" onClick={() => setRetry(n => n + 1)}>Retry</button></p>}
    </section>
  );
}
