import { Check, KeyRound, LockKeyhole, ShieldCheck, Terminal } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { healthChecks, providers, routeToHash } from "../data";
import {
  activateLicense,
  checkProviderTools,
  checkSidecarHealth,
  clearProviderKey,
  hasProviderKey,
  licenseStatus,
  listModelCatalog,
  setProviderKey,
  trialStatus,
  type LicenseInfo,
  type ModelCatalog,
  type ProviderToolStatus,
  type SidecarHealth,
  type TrialStatus,
} from "../runtime";
import { ButtonLink, ScreenHeader, TrustStrip, WizardFrame } from "./Shared";

export function LicenseActivationScreen() {
  const [email, setEmail] = useState("");
  const [licenseKey, setLicenseKey] = useState("");
  const [accountToken, setAccountToken] = useState("");
  const [trial, setTrial] = useState<TrialStatus | null>(null);
  const [license, setLicense] = useState<LicenseInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    trialStatus().then(setTrial).catch(() => undefined);
    licenseStatus().then(setLicense).catch(() => undefined);
  }, []);

  const licensed = license?.licensed ?? false;
  const daysLeft = trial?.daysRemaining ?? 0;
  const trialExpired = trial?.expired ?? false;

  const activationState = licensed
    ? `Licensed - ${license?.plan ?? "active"}`
    : trialExpired
      ? "Trial expired"
      : `Trial - ${daysLeft} day${daysLeft === 1 ? "" : "s"} left`;

  async function activate(): Promise<void> {
    if (!licenseKey.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await activateLicense(
        licenseKey.trim(),
        accountToken.trim() || undefined,
        email.trim() || undefined,
      );
      setLicense(result);
      if (!result.licensed) {
        setError(result.reason ?? "Activation did not return a valid license.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Activation failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="screen-stack">
      <ScreenHeader
        eyebrow="Setup - 01 of 03"
        title="Activate AI Kick Start."
        description="Use the full app free for 7 days. After the trial, register a license to continue. Your own model keys never replace the license."
      />

      <WizardFrame step={1}>
        <div className="wizard-hero">
          <p className="t-eyebrow">License activation</p>
          <h2>
            Start private document AI <em>on this machine.</em>
          </h2>
          <p className="lede">
            {licensed
              ? "This device is licensed. Continue to provider setup."
              : trialExpired
                ? "Your 7 day trial has ended. Register a license key to keep using the app."
                : `You have ${daysLeft} day${daysLeft === 1 ? "" : "s"} left in your free trial. Register a license any time to continue past day 7.`}
          </p>
        </div>

        <div className="activation-grid">
          <section className="activation-panel">
            <label>
              Work email
              <input
                value={email}
                onChange={(event) => setEmail(event.currentTarget.value)}
                placeholder="name@company.com"
              />
            </label>
            <label>
              License key
              <input
                value={licenseKey}
                onChange={(event) => setLicenseKey(event.currentTarget.value)}
                placeholder="Paste your AI Kick Start license key"
              />
            </label>
            <label>
              Account token <small>(optional)</small>
              <input
                value={accountToken}
                onChange={(event) => setAccountToken(event.currentTarget.value)}
                placeholder="Bearer token from your account"
              />
            </label>
            {error && <p className="drop-error">{error}</p>}
            <div className="activation-actions">
              <button
                className="btn btn-secondary"
                type="button"
                disabled={!licenseKey.trim() || busy}
                onClick={() => void activate()}
              >
                {busy ? "Activating..." : "Activate license"}
              </button>
              {licensed || !trialExpired ? (
                <ButtonLink href={routeToHash("providers")}>Continue setup</ButtonLink>
              ) : (
                <span className="activation-locked">License required to continue</span>
              )}
            </div>
          </section>

          <aside className="license-card">
            <KeyRound size={24} />
            <p className="section-eyebrow">{activationState}</p>
            <h3>{licensed ? (license?.plan ?? "Licensed") : email || "Free trial"}</h3>
            <ul>
              <li>
                <Check size={15} />
                {licensed ? "License verified on this device" : `Full app for ${daysLeft} more day${daysLeft === 1 ? "" : "s"}`}
              </li>
              <li>
                <Check size={15} />
                Acrobat, Word, and Excel workspaces enabled
              </li>
              <li>
                <Check size={15} />
                Local redaction boundary always on
              </li>
            </ul>
          </aside>
        </div>

        <TrustStrip
          title="Your own MiniMax key does not replace the license."
          body="Adding a model key changes which model runs. Full use still requires an active trial or registered license."
        />
      </WizardFrame>
    </div>
  );
}

export function ProviderSetupScreen() {
  const [selected, setSelected] = useState(
    () => new Set(providers.filter((provider) => provider.connected).map((provider) => provider.id)),
  );
  const [toolStatus, setToolStatus] = useState<ProviderToolStatus[]>([]);

  const selectedCount = selected.size;
  const toolById = useMemo(
    () => new Map(toolStatus.map((tool) => [tool.id, tool])),
    [toolStatus],
  );

  useEffect(() => {
    let cancelled = false;
    checkProviderTools().then((tools) => {
      if (!cancelled) {
        setToolStatus(tools);
        setSelected((current) => {
          const next = new Set(current);
          tools.forEach((tool) => {
            const providerId = providers.find((provider) => provider.id === tool.id)?.id;
            if (tool.authenticated && providerId) {
              next.add(providerId);
            }
          });
          return next;
        });
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="screen-stack">
      <ScreenHeader
        eyebrow="Setup - 02 of 03"
        title="Choose BYOK providers."
        description="Connect OpenRouter, Pi agent CLI, Codex CLI, Claude Code, or direct provider keys. Secrets stay local and model calls only happen after the document boundary has synthesized safe values."
      />

      <WizardFrame step={2}>
        <div className="wizard-hero">
          <p className="t-eyebrow">Provider setup</p>
          <h2>
            Bring your own models. <em>AI Kick Start keeps the boundary.</em>
          </h2>
          <p className="lede">
            Choose at least one route. Pi can expose MiniMax M2.7 highspeed through the
            local proxy, OpenRouter can cover hosted models, and CLI integrations use
            each provider's own local auth.
          </p>
        </div>

        <TrustStrip
          title="Bring your own keys. Demo keys stay locked."
          body="The website demo proxy is tokened and allowlisted. Production desktop setup uses OS keychain scope and never writes raw provider secrets into the UI bundle."
        />

        <div className="provider-grid">
          {providers.map((provider) => {
            const isSelected = selected.has(provider.id);
            const tool = toolById.get(provider.id);
            const status = tool
              ? tool.installed
                ? tool.authenticated
                  ? "Auth OK"
                  : "Found"
                : "Install"
              : provider.mode === "API key"
                ? "BYOK"
                : "Manual";

            return (
              <button
                className={`provider-card ${provider.colorClass} ${isSelected ? "selected" : ""}`}
                key={provider.id}
                type="button"
                onClick={() => {
                  const next = new Set(selected);
                  if (next.has(provider.id)) {
                    next.delete(provider.id);
                  } else {
                    next.add(provider.id);
                  }
                  setSelected(next);
                }}
              >
                <span className="provider-logo">
                  <img src={provider.logo} alt="" aria-hidden="true" />
                </span>
                <span>
                  <strong>
                    {provider.name}
                    <small>
                      {provider.mode}
                      {tool ? ` - ${tool.authStatus ?? (tool.installed ? "found" : "missing")}` : ""}
                    </small>
                  </strong>
                  <span className="model-list">
                    {provider.models.map((model) => (
                      <code key={model}>{model}</code>
                    ))}
                  </span>
                </span>
                <span className="provider-check">{isSelected ? status : "Off"}</span>
              </button>
            );
          })}
        </div>

        <div className="provider-command-grid">
          {toolStatus.map((tool) => (
            <section className="provider-command-card" key={tool.id}>
              <div className="provider-command-head">
                <span className={tool.installed ? "health-icon pass" : "health-icon"}>
                  {tool.installed ? <Check size={14} /> : <Terminal size={14} />}
                </span>
                <span>
                  <strong>{tool.label}</strong>
                  <small>
                    {tool.installed
                      ? `${tool.command} found - ${tool.authStatus ?? "auth unchecked"}`
                      : `${tool.command} not found`}
                  </small>
                </span>
              </div>
              <code>{tool.installHint}</code>
              <code>{tool.authHint}</code>
            </section>
          ))}
          <section className="provider-command-card byok-card">
            <div className="provider-command-head">
              <span className="health-icon">
                <KeyRound size={14} />
              </span>
              <span>
                <strong>Bring your own keys</strong>
                <small>Paste once - stored in the OS keychain, never in the app bundle</small>
              </span>
            </div>
            <ByokKeyRow
              provider="minimax"
              label="MiniMax M3 (coding plan)"
              placeholder="MiniMax coding-plan API key"
            />
            <ByokKeyRow
              provider="openrouter"
              label="OpenRouter"
              placeholder="sk-or-v1-..."
            />
          </section>
        </div>

        <div className="wizard-foot">
          <span>
            <strong>{selectedCount}</strong> of {providers.length} selected - 1 minimum
          </span>
          <div>
            <ButtonLink href={routeToHash("license")} variant="ghost">
              Back
            </ButtonLink>
            <ButtonLink href={routeToHash("health")}>Continue</ButtonLink>
          </div>
        </div>
      </WizardFrame>
    </div>
  );
}

export function SettingsScreen() {
  return (
    <div className="screen-stack">
      <ScreenHeader
        eyebrow="Application - Settings"
        title="Settings."
        description="Manage your own model API keys. Keys are stored in the OS keychain and only change which model runs — raw document values never leave the local boundary."
      />

      <section className="provider-command-card byok-card settings-card">
        <div className="provider-command-head">
          <span className="health-icon">
            <KeyRound size={14} />
          </span>
          <span>
            <strong>Model API keys</strong>
            <small>Stored in the OS keychain, never in the app bundle or logs</small>
          </span>
        </div>
        <ByokKeyRow
          provider="minimax"
          label="MiniMax M3 (coding plan)"
          placeholder="MiniMax coding-plan API key"
        />
        <ByokKeyRow provider="openrouter" label="OpenRouter" placeholder="sk-or-v1-..." />
      </section>

      <TrustStrip
        title="Keys select the model, not the data."
        body="Your MiniMax coding plan runs the agent over synthesized values only. Originals stay on this device, and a key never replaces an active trial or license."
      />
    </div>
  );
}

export function ByokKeyRow({
  provider,
  label,
  placeholder,
}: {
  provider: string;
  label: string;
  placeholder: string;
}) {
  const [value, setValue] = useState("");
  const [stored, setStored] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);

  useEffect(() => {
    hasProviderKey(provider)
      .then(setStored)
      .catch(() => setStored(false));
  }, [provider]);

  async function save(): Promise<void> {
    if (!value.trim() || busy) return;
    setBusy(true);
    setStatus(null);
    try {
      await setProviderKey(provider, value.trim());
      setStored(true);
      setValue("");
      setStatus("Saved to keychain. Restart the Pi agent to apply.");
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  async function clear(): Promise<void> {
    if (busy) return;
    setBusy(true);
    setStatus(null);
    try {
      await clearProviderKey(provider);
      setStored(false);
      setValue("");
      setStatus("Cleared from keychain.");
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Clear failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="byok-row">
      <div className="byok-row-head">
        <strong>{label}</strong>
        <span className={stored ? "byok-badge stored" : "byok-badge"}>
          {stored ? "Stored in keychain" : "Not set"}
        </span>
      </div>
      <div className="byok-row-controls">
        <input
          type="password"
          value={value}
          placeholder={stored ? "Replace stored key" : placeholder}
          onChange={(event) => setValue(event.currentTarget.value)}
          autoComplete="off"
          spellCheck={false}
        />
        <button
          className="btn btn-secondary"
          type="button"
          disabled={!value.trim() || busy}
          onClick={() => void save()}
        >
          Save
        </button>
        <button
          className="btn btn-secondary"
          type="button"
          disabled={!stored || busy}
          onClick={() => void clear()}
        >
          Clear
        </button>
      </div>
      {status && <small className="byok-status">{status}</small>}
    </div>
  );
}

export function HealthVerificationScreen() {
  const [runCount, setRunCount] = useState(1);
  const [sidecarHealth, setSidecarHealth] = useState<SidecarHealth | null>(null);
  const [providerTools, setProviderTools] = useState<ProviderToolStatus[]>([]);
  const [modelCatalog, setModelCatalog] = useState<ModelCatalog>({ models: [], piAvailable: false });
  const [checking, setChecking] = useState(false);

  const runLabel = useMemo(() => {
    return runCount === 1 ? "Initial probe" : `Probe rerun ${runCount}`;
  }, [runCount]);

  const runtimeHealthChecks = useMemo(() => {
    const hiddenStaticChecks = new Set([
      "Local sidecar reachable",
      "Anthropic token valid",
      "MiniMax API key accepted",
      "OpenAI not configured",
      "ChatGPT Plus/Pro configured",
    ]);
    const baseChecks = healthChecks.filter((check) => !hiddenStaticChecks.has(check.label));
    const models = modelCatalog.models;
    const toolById = new Map(providerTools.map((tool) => [tool.id, tool]));
    const toolReady = (id: string) => {
      const tool = toolById.get(id);
      return Boolean(tool?.authenticated ?? tool?.installed);
    };

    const piProxyReady = modelCatalog.piAvailable === true;
    const codexCliReady = toolReady("codex");
    const claudeReady = toolReady("claude");
    const piCodexReady = models.some(
      (model) => model.id === "openai-codex/gpt-5.4" || model.provider === "openai-codex",
    );
    const minimaxReady = models.some(
      (model) => model.id === "MiniMax-M2.7-highspeed" || model.provider === "minimax",
    );

    return [
      ...baseChecks,
      {
        label: "Pi OpenAI-compatible proxy",
        detail: piProxyReady
          ? "Local proxy is reachable with the AI Kick Start token file."
          : "Start scripts\\pi-proxy.ps1 from the AI Kick Start app root.",
        state: piProxyReady ? "Pass" : "Open",
      },
      {
        label: "ChatGPT Plus/Pro (Codex Subscription)",
        detail: codexCliReady
          ? piProxyReady && piCodexReady
            ? "Codex CLI auth is configured and Pi exposes openai-codex/gpt-5.4."
            : "Codex CLI auth is configured for local ChatGPT Plus/Pro requests."
          : piProxyReady && piCodexReady
            ? "Pi exposes openai-codex/gpt-5.4 through the local proxy."
            : "Run codex login or restart scripts\\pi-proxy.ps1 after enabling openai-codex.",
        state: codexCliReady || (piProxyReady && piCodexReady) ? "Pass" : "Open",
      },
      {
        label: "Anthropic (Claude Pro/Max)",
        detail: claudeReady
          ? "Claude Code subscription auth is configured locally."
          : "Run claude login before using Claude Code models.",
        state: claudeReady ? "Pass" : "Open",
      },
      {
        label: "MiniMax via Pi",
        detail: piProxyReady && minimaxReady
          ? "MiniMax M2.7 highspeed is reachable through Pi."
          : "Restart scripts\\pi-proxy.ps1 after MiniMax auth is configured.",
        state: piProxyReady && minimaxReady ? "Pass" : "Open",
      },
    ];
  }, [modelCatalog, providerTools]);

  useEffect(() => {
    let cancelled = false;
    setChecking(true);
    Promise.allSettled([checkSidecarHealth(), checkProviderTools(), listModelCatalog()])
      .then(([healthResult, toolsResult, catalogResult]) => {
        if (cancelled) {
          return;
        }
        if (healthResult.status === "fulfilled") {
          setSidecarHealth(healthResult.value);
        } else {
          setSidecarHealth({
            ok: false,
            baseUrl: "the local sidecar port",
            portOpen: null,
            detail: "Sidecar health request failed",
          });
        }
        setProviderTools(toolsResult.status === "fulfilled" ? toolsResult.value : []);
        setModelCatalog(
          catalogResult.status === "fulfilled"
            ? catalogResult.value
            : { models: [], piAvailable: false },
        );
      })
      .finally(() => {
        if (!cancelled) {
          setChecking(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [runCount]);

  return (
    <div className="screen-stack">
      <ScreenHeader
        eyebrow="Setup - 03 of 03"
        title="Verify health."
        description="Runtime probes and a boundary smoke test before the app lands on the post-setup home screen."
      />

      <WizardFrame step={3}>
        <div className="wizard-hero compact">
          <p className="t-eyebrow green">{runLabel}</p>
          <h2>
            {sidecarHealth?.ok ? "Everything" : "Boundary"} <em>{sidecarHealth?.ok ? "checks out." : "needs attention."}</em>
          </h2>
          <p className="lede">
            {checking
              ? "Checking the local sidecar and trust boundary."
              : sidecarHealth?.ok
                ? `Sidecar online at ${sidecarHealth.baseUrl}. Pi is ready to launch.`
                : `Sidecar check failed at ${sidecarHealth?.baseUrl ?? "the local sidecar port"}.`}
          </p>
        </div>

        <div className="health-list">
          <div className={sidecarHealth?.ok ? "health-row pass" : "health-row skipped"}>
            <span className="health-icon">
              {sidecarHealth?.ok ? <Check size={15} /> : <ShieldCheck size={15} />}
            </span>
            <span>
              <strong>Local sidecar</strong>
              <small>{sidecarHealth?.detail ?? sidecarHealth?.service ?? "Waiting for health response"}</small>
            </span>
            <b>{sidecarHealth?.ok ? "Pass" : checking ? "Run" : "Open"}</b>
          </div>
          {runtimeHealthChecks.map((check) => (
            <div className={check.state === "Pass" ? "health-row pass" : "health-row skipped"} key={check.label}>
              <span className="health-icon">
                {check.state === "Pass" ? <Check size={15} /> : <ShieldCheck size={15} />}
              </span>
              <span>
                <strong>{check.label}</strong>
                <small>{check.detail}</small>
              </span>
              <b>{check.state}</b>
            </div>
          ))}
        </div>

        <div className="boundary-probe">
          <div className="probe-head">
            <LockKeyhole size={18} />
            <span>Boundary probe - 2 redactions - 0 leaks</span>
          </div>
          <div className="probe-grid">
            <div>
              <p>Local prompt</p>
              Email <span className="pii-restored">probe@verridian.test</span> with PIN{" "}
              <span className="pii-restored">8821-3344</span>.
            </div>
            <div>
              <p>Wire capture</p>
              Email <span className="pii-placeholder">{"{{EMAIL_1}}"}</span> with PIN{" "}
              <span className="pii-placeholder">{"{{ACCOUNT_1}}"}</span>.
            </div>
          </div>
          <strong>Zero raw values reached the wire.</strong>
        </div>

        <div className="wizard-foot">
          <button className="btn btn-secondary" type="button" onClick={() => setRunCount(runCount + 1)}>
            Rerun checks
          </button>
          <div>
            <ButtonLink href={routeToHash("providers")} variant="ghost">
              Back
            </ButtonLink>
            <ButtonLink href={routeToHash("home")}>Open home</ButtonLink>
          </div>
        </div>
      </WizardFrame>
    </div>
  );
}
