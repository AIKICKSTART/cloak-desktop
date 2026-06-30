import { useEffect, useState } from "react";
import { DesktopChrome } from "./components/Chrome";
import {
  HealthVerificationScreen,
  LicenseActivationScreen,
  ProviderSetupScreen,
  SettingsScreen,
} from "./components/SetupScreens";
import { HomeScreen } from "./components/HomeScreen";
import { WorkspaceScreen } from "./components/WorkspaceScreen";
import { hashToRoute, type RouteId } from "./data";
import { accessStatus, type AccessStatus } from "./runtime";

/** Enforce the trial/license gate: once the 7-day trial has expired and no
 *  license is active, every route funnels back to activation. During the
 *  trial (or when licensed) nothing is blocked. In the web build the Tauri
 *  call rejects and the gate stays open. */
function useAccessGate(route: RouteId): void {
  const [gate, setGate] = useState<AccessStatus | null>(null);

  useEffect(() => {
    accessStatus().then(setGate).catch(() => setGate(null));
  }, [route]);

  useEffect(() => {
    if (gate?.mustActivate && route !== "license") {
      window.location.hash = "/license";
    }
  }, [gate, route]);
}

function useHashRoute() {
  const [route, setRoute] = useState<RouteId>(() => hashToRoute(window.location.hash));

  useEffect(() => {
    const syncRoute = () => setRoute(hashToRoute(window.location.hash));
    window.addEventListener("hashchange", syncRoute);
    if (!window.location.hash) {
      window.location.hash = "/license";
    }
    return () => window.removeEventListener("hashchange", syncRoute);
  }, []);

  return route;
}

function useTheme() {
  const [theme, setTheme] = useState<"light" | "dark">("light");

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  return [theme, setTheme] as const;
}

export default function App() {
  const route = useHashRoute();
  const [theme, setTheme] = useTheme();
  useAccessGate(route);

  return (
    <DesktopChrome activeRoute={route} theme={theme} onThemeChange={setTheme}>
      {route === "license" && <LicenseActivationScreen />}
      {route === "providers" && <ProviderSetupScreen />}
      {route === "health" && <HealthVerificationScreen />}
      {route === "home" && <HomeScreen />}
      {route === "settings" && <SettingsScreen />}
      {route.startsWith("workspace-") && <WorkspaceScreen route={route} />}
    </DesktopChrome>
  );
}
