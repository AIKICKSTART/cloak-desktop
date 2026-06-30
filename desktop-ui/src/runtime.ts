import { Channel, invoke } from "@tauri-apps/api/core";
import type { ProductId, SourceFormat } from "./data";

const ACTIVE_DOCUMENT_KEY = "cloak.activeDocument";
const DOCUMENT_EVENT = "cloak-document-ready";

type SidecarLaunchState = {
  baseUrl: string;
  portOpen: boolean;
  managed: boolean;
  message: string;
  authToken?: string;
};

let cachedBaseUrl: string | null = null;
let cachedAuthToken: string | null = null;

export interface SidecarHealth {
  ok: boolean;
  baseUrl: string;
  portOpen: boolean | null;
  managed?: boolean;
  service?: string;
  detail?: string;
}

export interface ProviderToolStatus {
  id: "pi" | "codex" | "claude" | string;
  label: string;
  command: string;
  installed: boolean;
  authenticated?: boolean;
  authStatus?: string;
  installHint: string;
  authHint: string;
}

export interface UploadedDocument {
  documentId: string;
  filename: string;
  status: string;
  sourceFormat: SourceFormat;
  productId: ProductId;
  uploadedAt: string;
}

export interface PreviewReplacement {
  placeholder: string;
  entityType: string;
  source: string;
  confidence: number;
}

export interface PreviewResponse {
  filename: string;
  level: string;
  entityCount: number;
  highSeverityCount: number;
  entityBreakdown: Record<string, number>;
  requiresRedaction: boolean;
  transformedSample: string;
  replacements: PreviewReplacement[];
  sampleTruncated: boolean;
  sourceFormat: SourceFormat;
}

export interface ReplaceResponse {
  documentId: string;
  status: string;
  replacements: PreviewReplacement[];
  transformedText: string;
  sourceFormat: SourceFormat;
}

export interface LedgerItem {
  placeholder: string;
  entityType: string;
  confidence: number;
  source: string;
  original: string;
  synthetic: string | null;
  policy: string;
}

export interface RevealItem {
  synthetic: string;
  original: string;
}

export interface PipelineResult {
  replace: ReplaceResponse;
  ledger: LedgerItem[];
}

export type PipelinePhase =
  | "idle"
  | "extracting"
  | "replacing"
  | "synthesizing"
  | "loading-ledger"
  | "ready"
  | "error";

export interface ModelInfo {
  id: string;
  label: string;
  provider: string;
  model: string;
}

export interface ModelCatalog {
  models: ModelInfo[];
  piAvailable?: boolean;
}

export async function checkSidecarHealth(): Promise<SidecarHealth> {
  const launchState = await ensureSidecarRunning();
  const baseUrl = launchState?.baseUrl ?? (await getSidecarBaseUrl());
  const portOpen = launchState?.portOpen ?? (await getSidecarPortState());

  try {
    const response = await fetch(`${baseUrl}/health`, { method: "GET" });
    const body = (await response.json().catch(() => null)) as { service?: string } | null;

    return {
      ok: response.ok,
      baseUrl,
      portOpen,
      managed: launchState?.managed,
      service: body?.service,
      detail: response.ok ? launchState?.message : `Health returned ${response.status}`,
    };
  } catch (error) {
    return {
      ok: false,
      baseUrl,
      portOpen,
      managed: launchState?.managed,
      detail: error instanceof Error ? error.message : "Sidecar health request failed",
    };
  }
}

export function getActiveDocument(): UploadedDocument | null {
  try {
    const raw = window.localStorage.getItem(ACTIVE_DOCUMENT_KEY);
    return raw ? (JSON.parse(raw) as UploadedDocument) : null;
  } catch {
    return null;
  }
}

export function saveActiveDocument(document: UploadedDocument): void {
  window.localStorage.setItem(ACTIVE_DOCUMENT_KEY, JSON.stringify(document));
  window.dispatchEvent(new CustomEvent(DOCUMENT_EVENT, { detail: document }));
}

export function onActiveDocumentChange(callback: (document: UploadedDocument | null) => void) {
  const handler = () => callback(getActiveDocument());
  window.addEventListener("storage", handler);
  window.addEventListener(DOCUMENT_EVENT, handler);
  return () => {
    window.removeEventListener("storage", handler);
    window.removeEventListener(DOCUMENT_EVENT, handler);
  };
}

export async function previewDocument(file: File): Promise<PreviewResponse> {
  const form = new FormData();
  form.append("file", file);
  const response = await sidecarFetch("/preview", { method: "POST", body: form });
  return readJson<PreviewResponse>(response, "preview failed");
}

export async function uploadDocument(file: File): Promise<UploadedDocument> {
  const form = new FormData();
  form.append("file", file);
  const response = await sidecarFetch("/upload", { method: "POST", body: form });
  const body = await readJson<{
    documentId: string;
    filename: string;
    status: string;
    sourceFormat: SourceFormat;
  }>(response, "upload failed");

  return {
    ...body,
    productId: productIdForFormat(body.sourceFormat),
    uploadedAt: new Date().toISOString(),
  };
}

export async function uploadDemoDocument(
  path: string,
  filename: string,
): Promise<UploadedDocument> {
  const asset = await fetch(path);
  if (!asset.ok) {
    throw new Error(`Demo document missing (${asset.status})`);
  }
  const blob = await asset.blob();
  return uploadDocument(new File([blob], filename, { type: blob.type || mimeForFilename(filename) }));
}

export async function runDocumentPipeline(
  documentId: string,
  onPhase?: (phase: PipelinePhase) => void,
): Promise<PipelineResult> {
  onPhase?.("extracting");
  await readJson(
    await sidecarFetch("/extract", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ documentId }),
    }),
    "extract failed",
  );

  onPhase?.("replacing");
  const replace = await readJson<ReplaceResponse>(
    await sidecarFetch("/replace", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ documentId }),
    }),
    "replace failed",
  );

  onPhase?.("synthesizing");
  await sidecarFetch("/synthesize", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ documentId }),
  }).catch(() => null);

  onPhase?.("loading-ledger");
  const ledgerResponse = await sidecarFetch(`/ledger/${documentId}`);
  const ledger = await readJson<{ items: LedgerItem[] }>(ledgerResponse, "ledger failed");
  return { replace, ledger: ledger.items };
}

/** Fetch the synthetic→original reveal map from the local sidecar.
 *  This is display-side only — no raw values leave the machine. */
export async function fetchRevealMap(documentId: string): Promise<RevealItem[]> {
  const response = await sidecarFetch(`/reveal/${documentId}`);
  if (!response.ok) return [];
  const body = (await response.json()) as { items: RevealItem[] };
  return body.items ?? [];
}

// Mirrors sidecar/app/services/restorer.py:_fold_dashes. Some models emit
// unicode dash variants; fold them to ASCII so synthetic keys still match.
function foldDashes(s: string): string {
  return s.replace(/[‐‑‒–—―−]/g, "-");
}

/** Replace every synthetic value in ``text`` with its original counterpart.
 *  Purely local/display-side — nothing is sent to any remote service. */
export function applyReveal(text: string, reveal: RevealItem[]): string {
  const folded = foldDashes(text);
  const ordered = [...reveal]
    .map((r) => ({ ...r, synthetic: foldDashes(r.synthetic) }))
    .sort((a, b) => b.synthetic.length - a.synthetic.length);
  let out = folded;
  for (const { synthetic, original } of ordered) {
    if (!synthetic) continue;
    out = out.split(synthetic).join(original);
  }
  return out;
}

type ChipSegment =
  | { kind: "text"; value: string }
  | { kind: "chip"; value: string; tooltip: string; mode: "synthetic" | "original" };

/** Split ``text`` into annotated segments for PII chip rendering.
 *  Returns plain text segments interleaved with chip segments.
 *  - ``mode === "synthetic"`` → blue chip; tooltip shows the original value.
 *  - ``mode === "original"``  → red chip; tooltip shows what was sent to model. */
export function segmentForChips(
  text: string,
  source: RevealItem[],
  mode: "synthetic" | "original",
): ChipSegment[] {
  if (source.length === 0) return [{ kind: "text", value: text }];

  const lookup = new Map<string, string>();
  for (const r of source) {
    if (!r.synthetic || !r.original) continue;
    if (mode === "synthetic") lookup.set(foldDashes(r.synthetic), r.original);
    else lookup.set(r.original, foldDashes(r.synthetic));
  }
  if (lookup.size === 0) return [{ kind: "text", value: text }];

  const folded = foldDashes(text);
  const ordered = [...lookup.keys()].sort((a, b) => b.length - a.length);
  const escaped = ordered.map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  const pattern = new RegExp(`(${escaped})`);

  const segments: ChipSegment[] = [];
  for (const piece of folded.split(pattern)) {
    const opposite = lookup.get(piece);
    if (opposite) {
      const tooltip =
        mode === "synthetic"
          ? `Will restore locally to: ${opposite}`
          : `Was sent to the model as: ${opposite}`;
      segments.push({ kind: "chip", value: piece, tooltip, mode });
    } else if (piece) {
      segments.push({ kind: "text", value: piece });
    }
  }
  return segments;
}

export async function fetchDocumentVariant(
  documentId: string,
  variant: "original" | "transformed" | "synthesized",
): Promise<Blob> {
  const response = await sidecarFetch(`/pdf-variant/${documentId}/${variant}`);
  if (!response.ok) {
    const message = await errorMessage(response, "variant failed");
    throw new Error(message);
  }
  return response.blob();
}

export async function listChatModels(): Promise<ModelInfo[]> {
  const body = await listModelCatalog();
  return body.models;
}

export async function listModelCatalog(): Promise<ModelCatalog> {
  const response = await sidecarFetch("/models");
  if (!response.ok) {
    return { models: [], piAvailable: false };
  }
  return (await response.json()) as ModelCatalog;
}

export async function askDocument(
  documentId: string,
  question: string,
  model?: string,
  onDelta?: (delta: string) => void,
): Promise<string> {
  const response = await sidecarFetch("/ask", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ documentId, question, model }),
  });
  if (!response.body) {
    throw new Error("Chat returned no stream");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let answer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      const line = frame.split("\n").find((entry) => entry.startsWith("data:"));
      if (!line) continue;
      const payload = line.slice(5).trim();
      if (!payload) continue;
      const event = JSON.parse(payload) as
        | { delta: string }
        | { done: true }
        | { error: { code: string; message: string } };
      if ("delta" in event) {
        answer += event.delta;
        onDelta?.(event.delta);
      } else if ("error" in event) {
        throw new Error(event.error.message);
      }
    }
  }

  return answer;
}

export async function checkProviderTools(): Promise<ProviderToolStatus[]> {
  try {
    return await invoke<ProviderToolStatus[]>("check_provider_tools");
  } catch {
    const catalog = await listModelCatalog().catch(() => ({ models: [], piAvailable: false }));
    const providers = new Set(catalog.models.map((model) => model.provider));
    return [
      providerToolFallback({
        id: "pi",
        label: "Pi agent CLI",
        command: "pi",
        ready: Boolean(catalog.piAvailable),
        readyStatus: "proxy ok",
        installHint: "npm i -g @mariozechner/pi-coding-agent",
        authHint: "pi /login, then run scripts\\pi-proxy.ps1",
      }),
      providerToolFallback({
        id: "codex",
        label: "Codex CLI",
        command: "codex",
        ready: providers.has("codex"),
        readyStatus: "auth ok",
        installHint: "npm i -g @openai/codex",
        authHint: "codex login",
      }),
      providerToolFallback({
        id: "claude",
        label: "Claude Code CLI",
        command: "claude",
        ready: providers.has("claude"),
        readyStatus: "auth ok",
        installHint: "npm i -g @anthropic-ai/claude-code",
        authHint: "claude login",
      }),
    ];
  }
}

function providerToolFallback(config: {
  id: "pi" | "codex" | "claude";
  label: string;
  command: string;
  ready: boolean;
  readyStatus: string;
  installHint: string;
  authHint: string;
}): ProviderToolStatus {
  return {
    id: config.id,
    label: config.label,
    command: config.command,
    installed: config.ready,
    authenticated: config.ready,
    authStatus: config.ready ? config.readyStatus : "missing",
    installHint: config.installHint,
    authHint: config.authHint,
  };
}

async function ensureSidecarRunning(): Promise<{
  baseUrl: string;
  portOpen: boolean;
  managed: boolean;
  message: string;
  authToken?: string;
} | null> {
  try {
    const state = await invoke<SidecarLaunchState>("ensure_sidecar_running");
    cachedBaseUrl = state.baseUrl;
    if (state.authToken) {
      cachedAuthToken = state.authToken;
    }
    return state;
  } catch {
    return null;
  }
}

async function getSidecarBaseUrl(): Promise<string> {
  if (cachedBaseUrl) {
    return cachedBaseUrl;
  }
  try {
    cachedBaseUrl = await invoke<string>("get_sidecar_base_url");
    return cachedBaseUrl;
  } catch {
    return "http://127.0.0.1:8765/api";
  }
}

async function getSidecarPortState(): Promise<boolean | null> {
  try {
    return await invoke<boolean>("is_sidecar_port_open");
  } catch {
    return null;
  }
}

async function sidecarFetch(path: string, init: RequestInit = {}): Promise<Response> {
  await ensureSidecarRunning();
  const baseUrl = await getSidecarBaseUrl();
  const headers = new Headers(init.headers);
  if (cachedAuthToken && !headers.has("authorization")) {
    headers.set("authorization", `Bearer ${cachedAuthToken}`);
  }
  return fetch(`${baseUrl}${path}`, { ...init, headers });
}

async function readJson<T>(response: Response, fallback: string): Promise<T> {
  if (!response.ok) {
    const message = await errorMessage(response, fallback);
    throw new Error(message);
  }
  return (await response.json()) as T;
}

async function errorMessage(response: Response, fallback: string): Promise<string> {
  const body = await response.json().catch(() => null);
  return body?.error?.message ?? body?.detail ?? `${fallback} (${response.status})`;
}

// --- In-app terminal: managed pi-proxy launcher + advanced PTY -------------
// All output streams over a Tauri Channel. The proxy/shell never change the
// egress path — only {{TYPE_N}}/synthetic content reaches a model via /api/ask.

export type ProxyEvent =
  | { kind: "log"; stream: "stdout" | "stderr"; line: string }
  | { kind: "exited" };

export interface ProxyStatus {
  running: boolean;
  port: number;
}

export async function startPiProxy(onEvent: (event: ProxyEvent) => void): Promise<ProxyStatus> {
  const channel = new Channel<ProxyEvent>();
  channel.onmessage = onEvent;
  return invoke<ProxyStatus>("start_pi_proxy", { onEvent: channel });
}

export async function stopPiProxy(): Promise<boolean> {
  return invoke<boolean>("stop_pi_proxy");
}

export async function piProxyStatus(): Promise<ProxyStatus> {
  return invoke<ProxyStatus>("pi_proxy_status");
}

export type PtyEvent = { kind: "data"; data: string } | { kind: "exited" };

export async function ptyOpen(
  rows: number,
  cols: number,
  onEvent: (event: PtyEvent) => void,
): Promise<void> {
  const channel = new Channel<PtyEvent>();
  channel.onmessage = onEvent;
  return invoke<void>("pty_open", { rows, cols, onEvent: channel });
}

export async function ptyWrite(data: string): Promise<void> {
  return invoke<void>("pty_write", { data });
}

export async function ptyResize(rows: number, cols: number): Promise<void> {
  return invoke<void>("pty_resize", { rows, cols });
}

export async function ptyKill(): Promise<void> {
  return invoke<void>("pty_kill");
}

// --- BYOK provider keys (stored in the OS keychain) ------------------------
// The plaintext key never returns to the UI — only presence is exposed.
// Keys change which model runs; raw document values never reach a model.

export async function setProviderKey(provider: string, key: string): Promise<void> {
  return invoke<void>("set_provider_key", { provider, key });
}

export async function clearProviderKey(provider: string): Promise<void> {
  return invoke<void>("clear_provider_key", { provider });
}

export async function hasProviderKey(provider: string): Promise<boolean> {
  return invoke<boolean>("has_provider_key", { provider });
}

// --- Trial + license gate --------------------------------------------------

export interface TrialStatus {
  firstRun: number;
  daysRemaining: number;
  expired: boolean;
  tampered: boolean;
}

export interface LicenseInfo {
  licensed: boolean;
  plan: string | null;
  status: string | null;
  expiresAt: string | null;
  reason: string | null;
}

export interface AccessStatus {
  allowed: boolean;
  licensed: boolean;
  trialActive: boolean;
  daysRemaining: number;
  mustActivate: boolean;
}

export async function trialStatus(): Promise<TrialStatus> {
  return invoke<TrialStatus>("trial_status");
}

export async function licenseStatus(): Promise<LicenseInfo> {
  return invoke<LicenseInfo>("license_status");
}

export async function accessStatus(): Promise<AccessStatus> {
  return invoke<AccessStatus>("access_status");
}

export async function activateLicense(
  licenseKey: string,
  accountToken?: string,
  email?: string,
): Promise<LicenseInfo> {
  return invoke<LicenseInfo>("activate_license", {
    licenseKey,
    accountToken: accountToken ?? null,
    email: email ?? null,
  });
}

function productIdForFormat(format: SourceFormat): ProductId {
  if (format === "docx") return "word";
  if (format === "xlsx") return "excel";
  return "acrobat";
}

function mimeForFilename(filename: string): string {
  const lower = filename.toLowerCase();
  if (lower.endsWith(".docx")) {
    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
  }
  if (lower.endsWith(".xlsx")) {
    return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  }
  return "application/pdf";
}
