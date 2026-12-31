import type { FormEvent } from "react";
import { useEffect, useState } from "react";

import { QrModal } from "../components/QrModal";
import { UptimePanel } from "../components/UptimePanel";
import { api } from "../lib/api";
import { formatDateTime, getDisplayTimezone, statusClass, type TimezoneDisplayMode } from "../lib/format";
import { guestUrl } from "../lib/guestUrl";
import { getAdminToken } from "../lib/session";
import type { FirmwareRelease, AdminDevice, ApartmentTimezone, NewDeviceResponse, RotateDeviceTokenResponse } from "../types";

type DevicesPageProps = {
  timezoneDisplayMode: TimezoneDisplayMode;
  browserTimezone: string;
};

function DeviceHealth({ device, timezone }: { device: AdminDevice; timezone: string }) {
  const health = device.diagnostics;
  if (!health) return null;
  const seconds = health.uptime_s;
  const uptime = [
    Math.floor(seconds / 86400) + "d",
    Math.floor(seconds / 3600) % 24 + "h",
    Math.floor(seconds / 60) % 60 + "m",
    seconds % 60 + "s",
  ].join(" ");
  return (
    <details>
      <summary>Diagnostics · {health.rssi_dbm} dBm</summary>
      <div>Uptime at report: {uptime}</div>
      <div>Last boot (approx.): {formatDateTime(device.last_boot_at ?? null, timezone)}</div>
      <div>Reset cause: {health.reset_reason}</div>
      <div>Restarts: {health.restart_count ?? "Unknown"}</div>
      <div>Free heap: {(health.free_heap / 1024).toFixed(1)} KiB</div>
      <div>Minimum free heap: {(health.min_free_heap / 1024).toFixed(1)} KiB</div>
      <div>Task watchdog: {health.watchdog_active ? "Active" : "Inactive"}</div>
    </details>
  );
}

export function DevicesPage({ timezoneDisplayMode, browserTimezone }: DevicesPageProps) {
  const [releases, setReleases] = useState<FirmwareRelease[]>([]);
  const [binary, setBinary] = useState<File | null>(null);
  const [signature, setSignature] = useState<File | null>(null);
  const [firmwareBusy, setFirmwareBusy] = useState(false);
  const [selectedRelease, setSelectedRelease] = useState<Record<number, number>>({});
  const [devices, setDevices] = useState<AdminDevice[]>([]);
  const [apartmentIds, setApartmentIds] = useState<string[]>([]);
  const [apartmentId, setApartmentId] = useState("");
  const [deviceName, setDeviceName] = useState("");
  const [editingDeviceId, setEditingDeviceId] = useState<number | null>(null);
  const [editApartmentId, setEditApartmentId] = useState("");
  const [editDeviceName, setEditDeviceName] = useState("");
  const [editBusy, setEditBusy] = useState(false);
  const [monitoringBusy, setMonitoringBusy] = useState<number | null>(null);
  const [lastCreated, setLastCreated] = useState<NewDeviceResponse | null>(null);
  const [lastRotated, setLastRotated] = useState<RotateDeviceTokenResponse | null>(null);
  const [message, setMessage] = useState("");
  const [qrApartmentId, setQrApartmentId] = useState<string | null>(null);

  const load = async () => {
    try {
      const [rows, firmware] = await Promise.all([
        api.listDevices(getAdminToken()), api.listFirmware(getAdminToken()),
      ]);
      setDevices(rows);
      setReleases(firmware);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Failed to load devices");
    }
  };

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
    api
      .listApartmentTimezones(getAdminToken())
      .then((rows: ApartmentTimezone[]) => setApartmentIds(rows.map((r) => r.apartment_id)))
      .catch(() => setApartmentIds([]));
  }, []);

  useEffect(() => {
    const timer = window.setInterval(() => void load(), 10000);
    return () => window.clearInterval(timer);
  }, []);

  const onUploadFirmware = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!binary || !signature) return;
    setFirmwareBusy(true);
    try {
      const release = await api.uploadFirmware(getAdminToken(), binary, signature);
      setMessage(`Firmware ${release.version} uploaded. Select a device to install it.`);
      await load();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Firmware upload failed");
    } finally { setFirmwareBusy(false); }
  };

  const onCancelFirmware = async (deviceId: number) => {
    setFirmwareBusy(true);
    try {
      await api.cancelFirmware(getAdminToken(), deviceId);
      await load();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not cancel update");
    } finally { setFirmwareBusy(false); }
  };

  const onInstallFirmware = async (device: AdminDevice, releaseId: number) => {
    if (!window.confirm(`Install firmware on ${device.device_name}? Door control will be temporarily unavailable during the update.`)) return;
    setFirmwareBusy(true);
    try {
      await api.installFirmware(getAdminToken(), device.id, releaseId);
      setMessage("Update queued. The device checks for updates approximately every minute.");
      await load();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Firmware update failed");
    } finally { setFirmwareBusy(false); }
  };

  const onCreate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setMessage("");

    try {
      const created = await api.createDevice(getAdminToken(), {
        apartment_id: apartmentId,
        device_name: deviceName,
      });
      setLastCreated(created);
      setApartmentId("");
      setDeviceName("");
      await load();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Create failed");
    }
  };

  const onRotate = async (deviceId: number) => {
    setMessage("");
    try {
      const rotated = await api.rotateDeviceToken(getAdminToken(), deviceId);
      setLastRotated(rotated);
      await load();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Rotate failed");
    }
  };

  const onDelete = async (deviceId: number) => {
    if (!window.confirm("Delete this device?")) return;

    setMessage("");
    try {
      await api.deleteDevice(getAdminToken(), deviceId);
      await load();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Delete failed");
    }
  };

  const onMonitoringChange = async (device: AdminDevice, enabled: boolean) => {
    setMonitoringBusy(device.id);
    setMessage("");
    try {
      const updated = await api.updateDevice(getAdminToken(), device.id, { monitoring_enabled: enabled });
      if (updated.monitoring_enabled !== enabled) throw new Error("Monitoring preference was not saved.");
      setDevices(current => current.map(row => row.id === device.id ? updated : row));
      setMessage(`${device.device_name} ${enabled ? "included in" : "excluded from"} dashboard monitoring.`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Monitoring update failed");
    } finally {
      setMonitoringBusy(null);
    }
  };

  const onStartEdit = (device: AdminDevice) => {
    setEditingDeviceId(device.id);
    setEditApartmentId(device.apartment_id);
    setEditDeviceName(device.device_name);
    setMessage("");
  };

  const onCancelEdit = () => {
    setEditingDeviceId(null);
    setEditApartmentId("");
    setEditDeviceName("");
  };

  const onSaveEdit = async (deviceId: number) => {
    const nextApartmentId = editApartmentId.trim();
    const nextDeviceName = editDeviceName.trim();

    if (!nextApartmentId || !nextDeviceName) {
      setMessage("Apartment ID and device name are required.");
      return;
    }

    setEditBusy(true);
    setMessage("");
    try {
      await api.updateDevice(getAdminToken(), deviceId, {
        apartment_id: nextApartmentId,
        device_name: nextDeviceName,
      });
      onCancelEdit();
      await load();
      setMessage("Device updated.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Update failed");
    } finally {
      setEditBusy(false);
    }
  };

  const displayTimezone = (apartmentTimezone: string) =>
    getDisplayTimezone(timezoneDisplayMode, apartmentTimezone, browserTimezone);
  const lastSeenHeaderLabel =
    timezoneDisplayMode === "local"
      ? `Last Seen (Local: ${browserTimezone})`
      : "Last Seen (Apartment Timezone)";

  return <>
    {devices.length > 0 && <UptimePanel devices={devices} displayTimezone={displayTimezone} />}
    <section className="panel devices-panel">
      <header className="panel-header">
        <h2>Devices</h2>
        <p>Select Monitor to include a device in dashboard and overall health checks. Dedicated door alarms stay active.</p>
      </header>

      <form onSubmit={onCreate} className="device-form">
        <select
          value={apartmentId}
          onChange={(event) => setApartmentId(event.target.value)}
          required
        >
          <option value="">— select apartment —</option>
          {apartmentIds.map((id) => (
            <option key={id} value={id}>{id}</option>
          ))}
        </select>
        <input
          value={deviceName}
          onChange={(event) => setDeviceName(event.target.value)}
          placeholder="Device name"
          required
        />
        <button type="submit" className="primary-button">
          Create Device
        </button>
      </form>

      {lastCreated ? (
        <div className="token-card">
          <strong>One-time token (store securely):</strong>
          <code>{lastCreated.raw_token}</code>
        </div>
      ) : null}

      {lastRotated ? (
        <div className="token-card">
          <strong>Rotated token for device #{lastRotated.id}:</strong>
          <code>{lastRotated.raw_token}</code>
        </div>
      ) : null}

      {message ? <p className="inline-message" role="status">{message}</p> : null}

      <h3>Publish signed firmware</h3>
      <form onSubmit={(event) => void onUploadFirmware(event)} className="grid-form">
        <label>Application binary (.bin)<input type="file" accept=".bin" required onChange={(event) => setBinary(event.target.files?.[0] ?? null)} /></label>
        <label>RSA signature (.bin.sig)<input type="file" accept=".sig" required onChange={(event) => setSignature(event.target.files?.[0] ?? null)} /></label>
        <button type="submit" disabled={firmwareBusy || !binary || !signature}>{firmwareBusy ? "Working..." : "Upload firmware"}</button>
        <p>Uploading publishes a release. Installation is started separately for a compatible device.</p>
      </form>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Apartment</th>
              <th>Name</th>
              <th>Application type</th>
              <th>Status</th>
              <th>{lastSeenHeaderLabel}</th>
              <th>Last reported Wi-Fi</th>
              <th>Local IP</th>
              <th>Firmware</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {devices.map((device) => (
              <tr key={device.id}>
                <td>{device.id}</td>
                <td>
                  {editingDeviceId === device.id ? (
                    <select
                      value={editApartmentId}
                      onChange={(event) => setEditApartmentId(event.target.value)}
                    >
                      <option value="">— select apartment —</option>
                      {apartmentIds.map((id) => (
                        <option key={id} value={id}>{id}</option>
                      ))}
                    </select>
                  ) : (
                    device.apartment_id
                  )}
                </td>
                <td>
                  {editingDeviceId === device.id ? (
                    <input
                      value={editDeviceName}
                      onChange={(event) => setEditDeviceName(event.target.value)}
                    />
                  ) : (
                    device.device_name
                  )}
                </td>
                <td>{device.application_type ?? "Unknown"}</td>
                <td>
                  <span className={`status-pill ${device.monitoring_enabled ? statusClass(device.status) : "muted"}`}>
                    {device.status}
                  </span>
                  <label className="device-monitor">
                    <input
                      type="checkbox"
                      aria-label={`Monitor ${device.device_name}`}
                      checked={device.monitoring_enabled}
                      disabled={monitoringBusy !== null}
                      onChange={event => void onMonitoringChange(device, event.target.checked)}
                    />
                    Monitor
                  </label>
                </td>
                <td>{formatDateTime(device.last_seen, displayTimezone(device.apartment_timezone))}</td>
                <td>{device.wifi_ssid ?? "Unknown"}</td>
                <td>{device.wifi_ip ?? "Unknown"}</td>
                <td>
                  <div>{device.firmware_version ?? "Unknown — initial flash required"}</div>
                  {device.firmware_build && <small title={device.firmware_build}>{device.firmware_target} · {device.firmware_build.slice(0, 8)}</small>}
                  <div>{device.update_status ?? ""}</div>
                  {device.update_status === "queued" && <button type="button" disabled={firmwareBusy}
                    onClick={() => void onCancelFirmware(device.id)}>Cancel queued update</button>}
                  {device.update_error && <div role="alert">{device.update_error}</div>}
                  {device.firmware_seen_at && <small>Reported: {formatDateTime(device.firmware_seen_at, displayTimezone(device.apartment_timezone))}</small>}
                  <DeviceHealth device={device} timezone={displayTimezone(device.apartment_timezone)} />
                  {releases.some((r) => r.target === device.firmware_target && r.config_id === device.firmware_config_id && r.build_id !== device.firmware_build) && <div className="row-actions">
                    <select aria-label={`Firmware for ${device.device_name}`}
                      value={selectedRelease[device.id] ?? ""}
                      onChange={(event) => setSelectedRelease((current) => ({...current, [device.id]: Number(event.target.value)}))}>
                      <option value="">Select available firmware</option>
                      {releases.filter((r) => r.target === device.firmware_target && r.config_id === device.firmware_config_id && r.build_id !== device.firmware_build).map((r) =>
                        <option key={r.id} value={r.id}>{r.version} · {r.build_id.slice(0, 8)}</option>)}
                    </select>
                    <button type="button" disabled={firmwareBusy || !selectedRelease[device.id] || ["queued", "downloading", "rebooting"].includes(device.update_status ?? "")}
                      onClick={() => void onInstallFirmware(device, selectedRelease[device.id])}>Install update</button>
                  </div>}
                </td>
                <td>
                  <div className="row-actions">
                    {editingDeviceId === device.id ? (
                      <>
                        <button
                          type="button"
                          onClick={() => void onSaveEdit(device.id)}
                          disabled={editBusy}
                        >
                          {editBusy ? "Saving..." : "Save"}
                        </button>
                        <button type="button" onClick={onCancelEdit} disabled={editBusy}>
                          Cancel
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => setQrApartmentId(device.apartment_id)}
                          title="Show guest QR code"
                        >
                          QR Code
                        </button>
                        <button type="button" onClick={() => onStartEdit(device)}>
                          Edit
                        </button>
                        <button type="button" onClick={() => void onRotate(device.id)}>
                          Rotate Token
                        </button>
                        <button type="button" className="danger" onClick={() => void onDelete(device.id)}>
                          Delete
                        </button>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {qrApartmentId ? (
        <QrModal
          url={guestUrl(qrApartmentId)}
          apartmentId={qrApartmentId}
          onClose={() => setQrApartmentId(null)}
        />
      ) : null}
    </section>
  </>;
}
