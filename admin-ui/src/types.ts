export type DeviceStatus = {
  id: number;
  apartment_id: string;
  apartment_timezone: string;
  device_name: string;
  status: string;
  last_seen: string | null;
  last_seen_seconds_ago: number | null;
  last_ip: string | null;
};

export type CommandSummary = {
  id: number;
  apartment_id: string;
  apartment_timezone: string;
  device_id: number;
  command: string;
  status: string;
  duration_ms: number;
  created_at: string;
  expires_at: string;
  delivered_at: string | null;
  acknowledged_at: string | null;
};

export type AccessLogSummary = {
  id: number;
  apartment_id: string;
  apartment_timezone: string;
  timestamp: string;
  ip_address: string;
  result: string;
  reason: string | null;
  command_id: number | null;
  access_code_id: number | null;
};

export type FirmwareRelease = {
  id: number;
  version: string;
  build_id: string;
  target: string;
  config_id: string;
  sha256: string;
  byte_size: number;
  created_at: string;
};

export type WifiHost = {
  ip: string;
  mac: string | null;
  dns_name: string | null;
  evidence: "icmp" | "new_arp_entry" | "arp_cache_only";
};

export type WifiScan = {
  id: number;
  received_at: string;
  report: {
    boot_id: string;
    scan_id: number;
    local_ip: string;
    subnet_mask: string;
    gateway: string;
    wifi_ssid: string;
    complete: boolean;
    truncated: boolean;
    probed: number;
    probe_errors: number;
    duration_ms: number;
    hosts: WifiHost[];
  };
};

export type ControllerDiagnostics = {
  uptime_s: number;
  reset_reason: string;
  restart_count: number | null;
  free_heap: number;
  min_free_heap: number;
  rssi_dbm: number;
  watchdog_active: boolean;
};

export type UptimeHistory = {
  as_of: string;
  runs: Array<Pick<ControllerDiagnostics, "uptime_s" | "reset_reason" | "restart_count"> & {
    reported_at: string;
  }>;
  outages: Array<{ offline_at: string; recovered_at: string | null }>;
};

export type AdminDevice = {
  monitoring_enabled: boolean;
  diagnostics?: ControllerDiagnostics | null;
  last_boot_at?: string | null;
  firmware_version: string | null;
  firmware_build: string | null;
  firmware_target: string | null;
  firmware_config_id: string | null;
  firmware_seen_at: string | null;
  application_type: "door-opener" | "controller" | "wifi-watcher" | null;
  wifi_ip: string | null;
  wifi_ssid: string | null;
  update_release_id: number | null;
  update_status: string | null;
  update_error: string | null;
  update_updated_at: string | null;
  id: number;
  apartment_id: string;
  apartment_timezone: string;
  device_name: string;
  status: string;
  last_seen: string | null;
  last_ip: string | null;
  created_at: string;
  updated_at: string;
};

export type NewDeviceResponse = {
  id: number;
  apartment_id: string;
  device_name: string;
  raw_token: string;
  created_at: string;
};

export type RotateDeviceTokenResponse = {
  id: number;
  raw_token: string;
  updated_at: string;
};

export type DeviceUpdatePayload = {
  monitoring_enabled?: boolean;
  apartment_id?: string;
  device_name?: string;
};

export type AccessCodeForm = {
  apartment_id: string;
  code: string;
  valid_from: string;
  valid_until: string;
  input_timezone?: string;
  max_uses: number;
  booking_reference?: string;
  guest_name?: string;
};

export type AccessCodeSummary = {
  id: number;
  apartment_id: string;
  apartment_timezone: string;
  valid_from: string;
  valid_until: string;
  max_uses: number;
  used_count: number;
  active: boolean;
  booking_reference: string | null;
  guest_name: string | null;
  created_at: string;
  updated_at: string;
};

export type ApartmentTimezone = {
  apartment_id: string;
  timezone: string;
  address_line1?: string | null;
  address_line2?: string | null;
  postal_code?: string | null;
  city?: string | null;
  country_code?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  has_guest_background?: boolean;
  guest_background_image_id?: number | null;
  gallery_count?: number;
};

export type ApartmentImage = {
  id: number;
  apartment_id: string;
  original_filename: string;
  content_type: string;
  byte_size: number;
  sort_order: number;
  image_url: string;
  is_guest_background: boolean;
  created_at: string;
  updated_at: string;
};

export type ApartmentImageBulkUploadResult = {
  uploaded: ApartmentImage[];
  skipped_existing: ApartmentImage[];
};

export type ApartmentUpdatePayload = {
  timezone?: string;
  address_line1?: string | null;
  address_line2?: string | null;
  postal_code?: string | null;
  city?: string | null;
  country_code?: string | null;
  latitude?: number | null;
  longitude?: number | null;
};

export type Manager = {
  id: number;
  name: string;
  apartment_id: string;
  enabled: boolean;
  expired: boolean;
  removed: boolean;
  expires_at: string;
  last_login_at: string | null;
  last_activity_at: string | null;
  created_at: string;
};

export type ManagerAudit = {
  id: number;
  action: string;
  resource_id: number | null;
  created_at: string;
  command_status: string | null;
};

export type DashboardSnapshot = {
  status: "online" | "degraded";
  revision: string;
  timestamp: string;
  services: Record<"api" | "database" | "admin_ui" | "guest_ui" | "manager_ui", "online" | "offline" | "unknown">;
  devices: {
    id: number;
    name: string;
    apartment: string;
    type: string | null;
    state: "online" | "offline";
    last_seen: string | null;
    offline_since: string | null;
  }[];
  apartments: {
    apartment: string;
    timezone: string;
    remaining_uses: number | null;
    max_uses: number | null;
    current_codes: number;
    denied_today: number;
    unconfirmed_today: number;
    last_opened: string | null;
  }[];
  activity: {
    id: number;
    apartment: string;
    timestamp: string;
    kind: string;
    source: string | null;
  }[];
};
