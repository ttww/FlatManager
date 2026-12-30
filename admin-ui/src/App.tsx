import { useEffect, useMemo, useState } from "react";
import { Navigate, Outlet, Route, Routes, useMatch } from "react-router-dom";

import "./admin.css";
import "./dashboard.css";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { Sidebar } from "./components/Sidebar";
import { getBrowserTimezone, type TimezoneDisplayMode } from "./lib/format";
import { useDashboard } from "./lib/useDashboard";
import { ApartmentsPage } from "./pages/ApartmentsPage";
import { CodesPage } from "./pages/CodesPage";
import { CommandsPage } from "./pages/CommandsPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DevicesPage } from "./pages/DevicesPage";
import { LoginPage } from "./pages/LoginPage";
import { ManagersPage } from "./pages/ManagersPage";
import { LogsPage } from "./pages/LogsPage";
import { SupportPage } from "./pages/SupportPage";
import { WifiWatcherPage } from "./pages/WifiWatcherPage";

const TIMEZONE_DISPLAY_MODE_KEY = "admin-timezone-display-mode";

function resolveInitialDisplayMode(): TimezoneDisplayMode {
  const stored = window.localStorage.getItem(TIMEZONE_DISPLAY_MODE_KEY);
  return stored === "apartment" ? "apartment" : "local";
}

type AdminLayoutProps = {
  browserTimezone: string;
  timezoneDisplayMode: TimezoneDisplayMode;
  onTimezoneDisplayModeChange: (mode: TimezoneDisplayMode) => void;
};

function AdminLayout({
  browserTimezone,
  timezoneDisplayMode,
  onTimezoneDisplayModeChange,
}: AdminLayoutProps) {
  const dashboard = useDashboard();
  const { snapshot, disconnected } = dashboard;
  const warning = disconnected || !!snapshot && (
    Object.values(snapshot.services).includes("offline")
    || snapshot.devices.some(device => device.state === "offline")
    || snapshot.apartments.some(apartment => apartment.remaining_uses === 0)
  );
  const isDashboard = useMatch("/dashboard");
  return (
    <div className="app-shell">
      <Sidebar warning={warning} healthy={snapshot?.status === "online"} />
      <main className={isDashboard ? "content-shell dashboard" : "content-shell"}>
        {isDashboard && (
          <header className="dash-title">
            <h2>Dashboard</h2>
            <span className={`dash-status ${disconnected ? "offline" : snapshot ? "online" : ""}`} role="status">
              {disconnected ? "Reconnecting" : snapshot ? "Live" : "Connecting"}
            </span>
          </header>
        )}
        <section className="timezone-toolbar" aria-label="Timezone display mode">
          <p className="tiny muted">
            {isDashboard
              ? (timezoneDisplayMode === "local" ? browserTimezone : "Time zone")
              : `Time display: ${timezoneDisplayMode === "local" ? `Local (${browserTimezone})` : "Apartment timezone"}`}
          </p>
          <div className="timezone-toggle" role="group" aria-label="Select timezone mode">
            <button
              type="button"
              className={timezoneDisplayMode === "local" ? "active" : ""}
              onClick={() => onTimezoneDisplayModeChange("local")}
            >
              Local
            </button>
            <button
              type="button"
              className={timezoneDisplayMode === "apartment" ? "active" : ""}
              onClick={() => onTimezoneDisplayModeChange("apartment")}
            >
              Apartment
            </button>
          </div>
        </section>
        <Outlet context={dashboard} />
      </main>
    </div>
  );
}

function App() {
  const browserTimezone = useMemo(() => getBrowserTimezone(), []);
  const [timezoneDisplayMode, setTimezoneDisplayMode] = useState<TimezoneDisplayMode>(() => resolveInitialDisplayMode());

  useEffect(() => {
    window.localStorage.setItem(TIMEZONE_DISPLAY_MODE_KEY, timezoneDisplayMode);
  }, [timezoneDisplayMode]);

  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />

      <Route element={<ProtectedRoute />}>
        <Route
          element={
            <AdminLayout
              browserTimezone={browserTimezone}
              timezoneDisplayMode={timezoneDisplayMode}
              onTimezoneDisplayModeChange={setTimezoneDisplayMode}
            />
          }
        >
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route
            path="/dashboard"
            element={<DashboardPage timezoneDisplayMode={timezoneDisplayMode} browserTimezone={browserTimezone} />}
          />
          <Route path="/apartments" element={<ApartmentsPage />} />
          <Route path="/managers" element={<ManagersPage />} />
          <Route
            path="/codes"
            element={<CodesPage timezoneDisplayMode={timezoneDisplayMode} browserTimezone={browserTimezone} />}
          />
          <Route
            path="/devices"
            element={<DevicesPage timezoneDisplayMode={timezoneDisplayMode} browserTimezone={browserTimezone} />}
          />
          <Route
            path="/commands"
            element={<CommandsPage timezoneDisplayMode={timezoneDisplayMode} browserTimezone={browserTimezone} />}
          />
          <Route
            path="/logs"
            element={<LogsPage timezoneDisplayMode={timezoneDisplayMode} browserTimezone={browserTimezone} />}
          />
          <Route path="/support" element={<SupportPage />} />
          <Route path="/wifi-watcher" element={<WifiWatcherPage timezoneDisplayMode={timezoneDisplayMode} browserTimezone={browserTimezone} />} />
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default App;
