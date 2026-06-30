import {
  Activity,
  FileSpreadsheet,
  FileText,
  FileType2,
  Home,
  KeyRound,
  MonitorCheck,
  Moon,
  Settings,
  ShieldCheck,
  Sun,
  TerminalSquare,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import brandIcon from "../assets/brand/aikickstart-app-icon.png";
import { products, routeToHash, routes, type RouteId } from "../data";
import { TerminalPanel } from "./TerminalPanel";

const iconByRoute: Record<RouteId, ReactNode> = {
  license: <KeyRound size={16} />,
  providers: <ShieldCheck size={16} />,
  health: <Activity size={16} />,
  home: <Home size={16} />,
  settings: <Settings size={16} />,
  "workspace-acrobat": <FileText size={16} />,
  "workspace-word": <FileType2 size={16} />,
  "workspace-excel": <FileSpreadsheet size={16} />,
};

type ChromeProps = {
  activeRoute: RouteId;
  theme: "light" | "dark";
  onThemeChange: (theme: "light" | "dark") => void;
  children: ReactNode;
};

export function DesktopChrome({
  activeRoute,
  theme,
  onThemeChange,
  children,
}: ChromeProps) {
  const groups = ["Setup", "Application", "Workspaces"] as const;
  const [terminalOpen, setTerminalOpen] = useState(false);

  useEffect(() => {
    const open = () => setTerminalOpen(true);
    window.addEventListener("cloak-open-terminal", open);
    return () => window.removeEventListener("cloak-open-terminal", open);
  }, []);

  return (
    <div className="desktop-shell">
      <aside className="sidebar" aria-label="AI Kick Start navigation">
        <a className="brand-lockup" href={routeToHash("home")}>
          <img className="brand-mark brand-logo" src={brandIcon} alt="AI Kick Start" />
          <span>
            <strong>AI Kick Start</strong>
            <small>by Verridian AI</small>
          </span>
        </a>

        <nav className="route-list">
          {groups.map((group) => (
            <div className="route-group" key={group}>
              <p>{group}</p>
              {routes
                .filter((route) => route.group === group)
                .map((route, index) => (
                  <a
                    className={route.id === activeRoute ? "route active" : "route"}
                    href={routeToHash(route.id)}
                    key={route.id}
                  >
                    <span className="route-icon">{iconByRoute[route.id]}</span>
                    <span className="route-copy">
                      <span>{route.label}</span>
                      <small>{route.detail}</small>
                    </span>
                    <span className="route-index">{String(index + 1).padStart(2, "0")}</span>
                  </a>
                ))}
            </div>
          ))}
        </nav>

        <div className="sidebar-health">
          <MonitorCheck size={16} />
          <span>
            <strong>Sidecar 200</strong>
            <small>7ms p95 - local only</small>
          </span>
        </div>
      </aside>

      <main className="app-stage">
        <header className="topbar">
          <div className="topbar-products" aria-label="Supported document products">
            {products.map((product) => (
              <a
                href={routeToHash(product.route)}
                className={`format-logo-badge compact ${product.toneClass}`}
                key={product.id}
              >
                <img src={product.logo} alt="" />
                <span className="title">{product.label}</span>
              </a>
            ))}
            <span className="format-logo-badge compact tone-cloak">
              <img className="mini-v brand-logo" src={brandIcon} alt="" />
              <span className="title">AI Kick Start</span>
            </span>
          </div>

          <div className="topbar-actions">
            <span className="runtime-pill">
              <span className="status-dot on" />
              Runtime ready
            </span>
            <button
              className="btn btn-secondary"
              type="button"
              onClick={() => setTerminalOpen(true)}
            >
              <TerminalSquare size={14} />
              Pi terminal
            </button>
            <div className="theme-toggle" aria-label="Theme">
              <button
                className={theme === "light" ? "selected" : ""}
                type="button"
                onClick={() => onThemeChange("light")}
                aria-label="Use light theme"
              >
                <Sun size={14} />
              </button>
              <button
                className={theme === "dark" ? "selected" : ""}
                type="button"
                onClick={() => onThemeChange("dark")}
                aria-label="Use dark theme"
              >
                <Moon size={14} />
              </button>
            </div>
          </div>
        </header>

        <section className="stage-scroll">{children}</section>
      </main>
      <TerminalPanel open={terminalOpen} onClose={() => setTerminalOpen(false)} />
    </div>
  );
}
