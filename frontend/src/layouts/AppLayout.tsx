import { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { StatusBadge } from "../components/StatusBadge";
import { useSystemStatus } from "../hooks/useSystemStatus";
import { GlobalSearch } from "../components/GlobalSearch";
import { AccessPanel } from "../services/workspace";
import { navigation } from "../routes/navigation";

export function AppLayout() {
  const [open, setOpen] = useState(false);
  const status = useSystemStatus();
  const location = useLocation();
  const title =
    navigation.find((item) => item.path === location.pathname)?.label ||
    "Providers";
  return (
    <div className="app-shell">
      <aside className={open ? "sidebar open" : "sidebar"}>
        <NavLink to="/" className="brand" aria-label="ReconX home">
          <span className="brand-mark">
            R<span>×</span>
          </span>
          recon<span className="brand-x">x</span>
        </NavLink>
        <div className="workspace-label">FINANCIAL OPERATIONS</div>
        <nav aria-label="Main navigation">
          {navigation.map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              end
              onClick={() => setOpen(false)}
            >
              <span aria-hidden="true">{item.icon}</span>
              {item.label}
            </NavLink>
          ))}
          <NavLink to="/providers" onClick={() => setOpen(false)}>
            <span aria-hidden="true">⌁</span>Providers
          </NavLink>
        </nav>
        <div className="sidebar-footer">
          <span className="small-tag">OPEN SOURCE</span>
          <p>
            Independent by design.
            <br />
            Grounded in evidence.
          </p>
          <span className="version">ReconX · v0.1.0</span>
        </div>
      </aside>
      <div className="workspace">
        <header>
          <button
            className="menu-button"
            aria-label="Toggle navigation"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            ☰
          </button>
          <div className="header-label">
            Workspace <span>/</span> <strong>{title}</strong>
          </div>
          <GlobalSearch />
          <span className="session-profile">Workspace session · UTC</span>
          <StatusBadge status={status} />
        </header>
        <main id="main-content">
          <AccessPanel />
          <Outlet />
        </main>
        <footer>
          RECONX <span>Financial intelligence, built on evidence.</span>
          <span>Evidence workspace · UTC</span>
        </footer>
      </div>
    </div>
  );
}
