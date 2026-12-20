import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { formatDateTime, getDisplayTimezone, type TimezoneDisplayMode } from "../lib/format";
import { getAdminToken } from "../lib/session";
import type { AdminDevice, WifiScan } from "../types";

type Props = { timezoneDisplayMode: TimezoneDisplayMode; browserTimezone: string };
const networkKey = (scan: WifiScan) => JSON.stringify([
  scan.report.wifi_ssid, scan.report.subnet_mask, scan.report.gateway,
]);
const numericIp = (ip: string) => ip.split(".").reduce((n, octet) => n * 256 + Number(octet), 0);

export function WifiWatcherPage({ timezoneDisplayMode, browserTimezone }: Props) {
  const [devices, setDevices] = useState<AdminDevice[]>([]);
  const [deviceId, setDeviceId] = useState(0);
  const [scanId, setScanId] = useState(0);
  const [data, setData] = useState<{ deviceId: number; scans: WifiScan[] } | null>(null);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const watcher = devices.find((d) => d.id === deviceId) ?? devices[0];
  const activeId = watcher?.id ?? 0;

  useEffect(() => {
    let active = true;
    void api.listDevices(getAdminToken()).then((rows) => {
      if (active) setDevices(rows.filter((d) => d.application_type === "wifi-watcher"));
    }).catch((e: unknown) => { if (active) setError(e instanceof Error ? e.message : "Load failed"); });
    return () => { active = false; };
  }, [refresh]);

  useEffect(() => {
    if (!activeId) return;
    let active = true;
    let latestId: number | null = null;
    let loading = false;
    const load = async () => {
      if (loading) return;
      loading = true;
      try {
        const latest = await api.listWifiScans(getAdminToken(), activeId, 1);
        if (active) { setError(""); setNow(Date.now()); }
        if ((latest[0]?.id ?? 0) === latestId) return;
        const scans = await api.listWifiScans(getAdminToken(), activeId, 100);
        if (active) {
          latestId = scans[0]?.id ?? 0;
          setData({ deviceId: activeId, scans });
        }
      } catch (e: unknown) {
        if (active) setError(e instanceof Error ? e.message : "Load failed");
      } finally { loading = false; }
    };
    void load();
    const timer = window.setInterval(() => { setNow(Date.now()); void load(); }, 15000);
    return () => { active = false; window.clearInterval(timer); };
  }, [activeId, refresh]);

  const scans = data?.deviceId === activeId ? data.scans : [];
  const selected = scans.find((scan) => scan.id === scanId) ?? scans[0];
  const timezone = getDisplayTimezone(timezoneDisplayMode, browserTimezone, watcher?.apartment_timezone ?? "UTC");
  const format = (time: string | null) => formatDateTime(time, timezone);
  const needle = query.trim().toLowerCase();
  const hosts = (selected?.report.hosts ?? []).filter((host) =>
    [host.ip, host.mac, host.dns_name].some((value) => value?.toLowerCase().includes(needle)),
  ).sort((a, b) => numericIp(a.ip) - numericIp(b.ip));
  const received = selected?.received_at;
  const stale = received && now - Date.parse(/Z|[+-]\d\d:\d\d$/.test(received) ? received : `${received}Z`) > 300000;

  return <section className="panel">
    <header className="panel-header">
      <h2>Wi-Fi Watcher</h2>
      <p>Network observations from your controllers. Refreshes every 15 seconds.</p>
    </header>
    <div className="grid-form watcher-controls">
      <label>Controller
        <select value={activeId} onChange={(e) => { setDeviceId(Number(e.target.value)); setScanId(0); }}>
          {!devices.length && <option value={0}>No Wi-Fi watcher registered</option>}
          {devices.map((d) => <option key={d.id} value={d.id}>{d.device_name} · {d.apartment_id}</option>)}
        </select>
      </label>
      <label>Scan history
        <select value={scanId && scans.some((scan) => scan.id === scanId) ? scanId : 0}
          onChange={(e) => setScanId(Number(e.target.value))}>
          <option value={0}>Latest scan</option>
          {scans.map((scan) => <option key={scan.id} value={scan.id}>
            {format(scan.received_at)} · {scan.report.wifi_ssid} · {scan.report.complete ? "Complete" : "Partial"}
          </option>)}
        </select>
      </label>
      <label>Find an address or device
        <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="IP, MAC or DNS name" />
      </label>
      <div className="form-actions"><button type="button" onClick={() => setRefresh((n) => n + 1)}>Refresh</button></div>
    </div>
    {error && <p className="inline-message" role="alert">{error}</p>}
    {!selected && !error && <p className="muted">{activeId ? "Waiting for the first scan report…" : "Install wifi-watcher firmware on a controller to get started."}</p>}
    {selected && <>
      <div className="watcher-summary">
        <div><span className="muted">Wi-Fi</span><strong>{selected.report.wifi_ssid}</strong></div>
        <div><span className="muted">Gateway</span><strong>{selected.report.gateway}</strong></div>
        <div><span className="muted">Addresses</span><strong>{selected.report.hosts.length}</strong></div>
        <div><span className="muted">Fresh responses</span><strong>{selected.report.hosts.filter((h) => h.evidence !== "arp_cache_only").length}</strong></div>
      </div>
      <p><span className={`status-pill ${selected.report.complete ? "ok" : "warn"}`}>{selected.report.complete ? "Complete scan" : "Partial scan"}</span>
        {" "}Received {format(selected.received_at)} · {(selected.report.duration_ms / 1000).toFixed(1)} s · {selected.report.probed} addresses probed</p>
      <p className="tiny muted">Controller {selected.report.local_ip} · Mask {selected.report.subnet_mask} · Latest 100 scans retained. Multiple addresses can belong to one physical device.</p>
      {stale && <p className="inline-message" role="status">This snapshot is older than five minutes. Presence information may be stale.</p>}
      {!selected.report.complete && <p className="inline-message">{selected.report.truncated ? "The report reached its size limit. " : ""}Scan incomplete; omitted addresses do not indicate missing devices. Probe errors: {selected.report.probe_errors}.</p>}
      <div className="table-wrap"><table>
        <thead><tr><th>IP address</th><th>DNS name</th><th>MAC address</th><th>Evidence</th><th>Last confirmed</th></tr></thead>
        <tbody>{hosts.map((host) => {
          const confirmed = scans.find((scan) => scan.id <= selected.id && networkKey(scan) === networkKey(selected)
            && scan.report.hosts.some((old) => old.ip === host.ip && old.evidence !== "arp_cache_only"
              && (!host.mac || !old.mac || host.mac === old.mac)));
          return <tr key={host.ip}>
            <td><code>{host.ip}</code></td><td>{host.dns_name ?? "Unknown"}</td><td><code>{host.mac ?? "Unknown"}</code></td>
            <td><span className={`status-pill ${host.evidence === "arp_cache_only" ? "pending" : "ok"}`}>
              {host.evidence === "icmp" ? "Ping reply" : host.evidence === "new_arp_entry" ? "New ARP entry" : "Cache only"}
            </span></td>
            <td title="Server receipt time of a report with fresh evidence for this address.">{format(confirmed?.received_at ?? null)}</td>
          </tr>;
        })}</tbody>
      </table></div>
      {!hosts.length && <p className="muted">No matching observations in this scan.</p>}
      <p className="tiny muted">Cache entries are not proof of current presence. Missing-device alerts are not enabled.</p>
    </>}
  </section>;
}
