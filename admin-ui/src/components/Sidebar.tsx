import { NavLink, useNavigate } from "react-router-dom";

import { clearAdminToken } from "../lib/session";

const links = [
  { to: "/dashboard", label: "Dashboard" },
  { to: "/apartments", label: "Apartments" },
  { to: "/codes", label: "Access Codes" },
  { to: "/managers", label: "Managers" },
  { to: "/devices", label: "Devices" },
  { to: "/wifi-watcher", label: "Wi-Fi Watcher" },
  { to: "/commands", label: "Commands" },
  { to: "/logs", label: "Access Logs" },
  { to: "/support", label: "Support" },
];

export function Sidebar({ warning, healthy }: { warning: boolean; healthy: boolean }) {
  const navigate = useNavigate();

  const onLogout = () => {
    clearAdminToken();
    navigate("/login", { replace: true });
  };

  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="chip">FlatManager</span>
        <h1>Admin Console</h1>
      </div>

      <nav className="menu">
        {links.map((link) => (
          <NavLink
            key={link.to}
            to={link.to}
            className={({ isActive }) => `menu-link ${isActive ? "active" : ""}`}
          >
            {link.label}
            {link.to === "/dashboard" && (warning || healthy) && (
              <span
                className={warning ? "dashboard-alert" : "dashboard-alert healthy"}
                role="img"
                aria-label={warning ? "Dashboard warning" : "Dashboard healthy"}
              />
            )}
          </NavLink>
        ))}
      </nav>

      <button type="button" className="ghost-button" onClick={onLogout}>
        Logout
      </button>
    </aside>
  );
}
