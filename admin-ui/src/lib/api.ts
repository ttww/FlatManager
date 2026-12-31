import type {
  WifiScan,
  FirmwareRelease,
  AccessCodeForm,
  AccessCodeSummary,
  AccessLogSummary,
  AdminDevice,
  ApartmentImage,
  ApartmentImageBulkUploadResult,
  ApartmentTimezone,
  ApartmentUpdatePayload,
  CommandSummary,
  DashboardSnapshot,
  DeviceStatus,
  DeviceUpdatePayload,
  NewDeviceResponse,
  Manager,
  ManagerAudit,
  RotateDeviceTokenResponse,
  UptimeHistory,
} from "../types";
import { clearAdminToken } from "./session";

function resolveApiBase(): string {
  const configured = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim();
  const origin = window.location.origin;
  const isRemoteHost = !/^localhost$|^127\.0\.0\.1$/.test(window.location.hostname);

  if (!configured) {
    return origin;
  }

  if ((configured.includes("localhost") || configured.includes("127.0.0.1")) && isRemoteHost) {
    return origin;
  }

  return configured;
}

const API_BASE = resolveApiBase();
const BASE_PATH = import.meta.env.VITE_BASE_PATH ?? "/admin/";

function adminLoginPath(): string {
  const base = BASE_PATH.endsWith("/") ? BASE_PATH.slice(0, -1) : BASE_PATH;
  return `${base}/login`;
}

async function requestResponse(
  path: string,
  adminToken: string,
  options: RequestInit = {},
): Promise<Response> {
  const headers = new Headers(options.headers ?? {});
  if (!(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  if (adminToken) {
    headers.set("X-Admin-Token", adminToken);
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (response.status === 401) {
    clearAdminToken();
    if (window.location.pathname !== adminLoginPath()) {
      window.location.replace(adminLoginPath());
    }
    throw new Error("Unauthorized");
  }

  if (!response.ok) {
    if (response.status === 413) {
      throw new Error(
        "Upload rejected by reverse proxy (413 Request Entity Too Large). Increase NGINX client_max_body_size or use a smaller image.",
      );
    }
    const detail = await response.text();
    throw new Error(detail || `Request failed (${response.status})`);
  }

  return response;
}

async function request<T>(
  path: string,
  adminToken: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await requestResponse(path, adminToken, options);
  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export const api = {
  dashboard(token: string, since: string | undefined, signal: AbortSignal) {
    const query = since ? `?since=${encodeURIComponent(since)}&timeout=60` : "";
    return request<DashboardSnapshot>(`/api/admin/dashboard${query}`, token, { signal, cache: "no-store" });
  },
  listWifiScans(token: string, deviceId: number, limit = 20) {
    return request<WifiScan[]>(`/api/admin/devices/${deviceId}/wifi-scans?limit=${limit}`, token);
  },
  deviceUptime(token: string, deviceId: number, signal: AbortSignal) {
    return request<UptimeHistory>(`/api/admin/devices/${deviceId}/uptime`, token, { signal, cache: "no-store" });
  },
  listFirmware(token: string) {
    return request<FirmwareRelease[]>("/api/admin/firmware", token);
  },
  uploadFirmware(token: string, binary: File, signature: File) {
    const body = new FormData();
    body.append("file", binary);
    body.append("signature", signature);
    return request<FirmwareRelease>("/api/admin/firmware", token, { method: "POST", body });
  },
  cancelFirmware(token: string, deviceId: number) {
    return request<{status: string}>(`/api/admin/devices/${deviceId}/firmware`, token, { method: "DELETE" });
  },
  installFirmware(token: string, deviceId: number, releaseId: number) {
    return request<{status: string}>(`/api/admin/devices/${deviceId}/firmware/${releaseId}`, token, { method: "POST" });
  },
  listManagers(token: string) {
    return request<Manager[]>("/api/admin/managers", token);
  },
  managerPortal(token: string) {
    return request<{ url: string | null }>("/api/admin/manager-portal", token);
  },
  createManager(token: string, payload: { name: string; apartment_id: string; expires_at: string }) {
    return request<Manager & { raw_key: string }>("/api/admin/managers", token, {
      method: "POST", body: JSON.stringify(payload),
    });
  },
  updateManager(token: string, id: number, payload: { enabled?: boolean; expires_at?: string }) {
    return request<Manager>(`/api/admin/managers/${id}`, token, {
      method: "PATCH", body: JSON.stringify(payload),
    });
  },
  recreateManagerKey(token: string, id: number) {
    return request<Manager & { raw_key: string }>(`/api/admin/managers/${id}/recreate-key`, token, {
      method: "POST",
    });
  },
  deleteManager(token: string, id: number) {
    return request<void>(`/api/admin/managers/${id}`, token, { method: "DELETE" });
  },
  managerAudit(token: string, id: number, before?: number) {
    const query = before === undefined ? "" : `?before=${before}`;
    return request<ManagerAudit[]>(`/api/admin/managers/${id}/audit${query}`, token);
  },
  listApartmentTimezones(adminToken: string, apartmentId?: string) {
    const query = apartmentId ? `?apartment_id=${encodeURIComponent(apartmentId)}` : "";
    return request<ApartmentTimezone[]>(`/api/admin/apartments${query}`, adminToken);
  },

  createApartment(
    adminToken: string,
    payload: {
      apartment_id: string;
      timezone: string;
      address_line1?: string | null;
      address_line2?: string | null;
      postal_code?: string | null;
      city?: string | null;
      country_code?: string | null;
      latitude?: number | null;
      longitude?: number | null;
    },
  ) {
    return request<ApartmentTimezone>("/api/admin/apartments", adminToken, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getApartmentTimezone(adminToken: string, apartmentId: string) {
    return request<ApartmentTimezone>(`/api/admin/apartments/${encodeURIComponent(apartmentId)}`, adminToken);
  },

  updateApartmentTimezone(adminToken: string, apartmentId: string, timezone: string) {
    return request<ApartmentTimezone>(
      `/api/admin/apartments/${encodeURIComponent(apartmentId)}/timezone`,
      adminToken,
      {
        method: "PUT",
        body: JSON.stringify({ timezone }),
      },
    );
  },

  updateApartment(adminToken: string, apartmentId: string, payload: ApartmentUpdatePayload) {
    return request<ApartmentTimezone>(
      `/api/admin/apartments/${encodeURIComponent(apartmentId)}`,
      adminToken,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    );
  },

  deleteApartment(adminToken: string, apartmentId: string) {
    return request<void>(`/api/admin/apartments/${encodeURIComponent(apartmentId)}`, adminToken, {
      method: "DELETE",
    });
  },

  uploadApartmentGuestBackground(adminToken: string, apartmentId: string, file: File) {
    const formData = new FormData();
    formData.append("file", file);
    return request<ApartmentTimezone>(
      `/api/admin/apartments/${encodeURIComponent(apartmentId)}/guest-background`,
      adminToken,
      {
        method: "POST",
        body: formData,
      },
    );
  },

  deleteApartmentGuestBackground(adminToken: string, apartmentId: string) {
    return request<ApartmentTimezone>(
      `/api/admin/apartments/${encodeURIComponent(apartmentId)}/guest-background`,
      adminToken,
      {
        method: "DELETE",
      },
    );
  },

  listApartmentImages(adminToken: string, apartmentId: string) {
    return request<ApartmentImage[]>(
      `/api/admin/apartments/${encodeURIComponent(apartmentId)}/images`,
      adminToken,
    );
  },

  async getApartmentImage(adminToken: string, apartmentId: string, imageId: number, signal: AbortSignal) {
    const response = await requestResponse(
      `/api/admin/apartments/${encodeURIComponent(apartmentId)}/images/${imageId}/file`,
      adminToken,
      { signal, cache: "no-store" },
    );
    return response.blob();
  },

  uploadApartmentImage(adminToken: string, apartmentId: string, file: File) {
    const formData = new FormData();
    formData.append("file", file);
    return request<ApartmentImage>(
      `/api/admin/apartments/${encodeURIComponent(apartmentId)}/images`,
      adminToken,
      {
        method: "POST",
        body: formData,
      },
    );
  },

  uploadApartmentImages(adminToken: string, apartmentId: string, files: File[]) {
    const formData = new FormData();
    for (const file of files) {
      formData.append("files", file);
    }
    return request<ApartmentImageBulkUploadResult>(
      `/api/admin/apartments/${encodeURIComponent(apartmentId)}/images/bulk`,
      adminToken,
      {
        method: "POST",
        body: formData,
      },
    );
  },

  reorderApartmentImages(
    adminToken: string,
    apartmentId: string,
    items: Array<{ image_id: number; sort_order: number }>,
  ) {
    return request<ApartmentImage[]>(
      `/api/admin/apartments/${encodeURIComponent(apartmentId)}/images/reorder`,
      adminToken,
      {
        method: "PATCH",
        body: JSON.stringify({ items }),
      },
    );
  },

  setApartmentGuestBackgroundImage(adminToken: string, apartmentId: string, imageId: number) {
    return request<ApartmentTimezone>(
      `/api/admin/apartments/${encodeURIComponent(apartmentId)}/images/${imageId}/set-guest-background`,
      adminToken,
      { method: "POST" },
    );
  },

  deleteApartmentImage(adminToken: string, apartmentId: string, imageId: number) {
    return request<void>(
      `/api/admin/apartments/${encodeURIComponent(apartmentId)}/images/${imageId}`,
      adminToken,
      { method: "DELETE" },
    );
  },

  getDeviceStatus(adminToken: string, apartmentId?: string) {
    const query = apartmentId ? `?apartment_id=${encodeURIComponent(apartmentId)}` : "";
    return request<DeviceStatus[]>(`/api/admin/devices/status${query}`, adminToken);
  },

  getRecentCommands(adminToken: string, apartmentId?: string) {
    const query = apartmentId ? `?apartment_id=${encodeURIComponent(apartmentId)}` : "";
    return request<CommandSummary[]>(`/api/admin/commands/recent${query}`, adminToken);
  },

  getRecentLogs(adminToken: string, apartmentId?: string) {
    const query = apartmentId ? `?apartment_id=${encodeURIComponent(apartmentId)}` : "";
    return request<AccessLogSummary[]>(`/api/admin/access-logs/recent${query}`, adminToken);
  },

  listDevices(adminToken: string) {
    return request<AdminDevice[]>("/api/admin/devices", adminToken);
  },

  createDevice(adminToken: string, payload: { apartment_id: string; device_name: string }) {
    return request<NewDeviceResponse>("/api/admin/devices", adminToken, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  rotateDeviceToken(adminToken: string, deviceId: number) {
    return request<RotateDeviceTokenResponse>(`/api/admin/devices/${deviceId}/rotate-token`, adminToken, {
      method: "POST",
    });
  },

  updateDevice(adminToken: string, deviceId: number, payload: DeviceUpdatePayload) {
    return request<AdminDevice>(`/api/admin/devices/${deviceId}`, adminToken, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  deleteDevice(adminToken: string, deviceId: number) {
    return request<void>(`/api/admin/devices/${deviceId}`, adminToken, {
      method: "DELETE",
    });
  },

  createAccessCode(adminToken: string, payload: AccessCodeForm) {
    return request<AccessCodeSummary>("/api/admin/access-codes", adminToken, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listAccessCodes(adminToken: string, apartmentId?: string) {
    const query = apartmentId ? `?apartment_id=${encodeURIComponent(apartmentId)}` : "";
    return request<AccessCodeSummary[]>(`/api/admin/access-codes${query}`, adminToken);
  },

  updateAccessCode(adminToken: string, codeId: number, payload: Partial<AccessCodeForm>) {
    return request<AccessCodeSummary>(`/api/admin/access-codes/${codeId}`, adminToken, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  deleteAccessCode(adminToken: string, codeId: number) {
    return request<void>(`/api/admin/access-codes/${codeId}`, adminToken, {
      method: "DELETE",
    });
  },

  deactivateAccessCode(adminToken: string, codeId: number) {
    return request<AccessCodeSummary>(`/api/admin/access-codes/${codeId}/deactivate`, adminToken, {
      method: "POST",
    });
  },

  manualOpen(adminToken: string, apartmentId: string) {
    return request<unknown>("/api/admin/commands/manual-open", adminToken, {
      method: "POST",
      body: JSON.stringify({ apartment_id: apartmentId }),
    });
  },

  deleteAllCommands(adminToken: string) {
    return request<void>("/api/admin/commands", adminToken, { method: "DELETE" });
  },

  deleteAllAccessLogs(adminToken: string) {
    return request<void>("/api/admin/access-logs", adminToken, { method: "DELETE" });
  },
};
