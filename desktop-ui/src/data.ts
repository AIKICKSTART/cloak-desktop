import acrobatLogo from "./assets/product-logos/acrobat.svg";
import excelLogo from "./assets/product-logos/excel.svg";
import wordLogo from "./assets/product-logos/word.svg";
import claudeLogo from "./assets/provider-logos/claude.svg";
import codexLogo from "./assets/provider-logos/codex-openai.svg";
import kimiLogo from "./assets/provider-logos/kimi.png";
import minimaxLogo from "./assets/provider-logos/minimax.svg";
import openrouterLogo from "./assets/provider-logos/openrouter.svg";
import piLogo from "./assets/provider-logos/pi-agent.svg";
import zaiLogo from "./assets/provider-logos/zai.svg";

export type RouteId =
  | "license"
  | "providers"
  | "health"
  | "home"
  | "settings"
  | "workspace-acrobat"
  | "workspace-word"
  | "workspace-excel";

export type ProductId = "acrobat" | "word" | "excel";
export type SourceFormat = "pdf" | "docx" | "xlsx";

export type Product = {
  id: ProductId;
  label: string;
  format: string;
  title: string;
  summary: string;
  ledger: string;
  status: string;
  route: RouteId;
  sourceFormat: SourceFormat;
  demoFile: string;
  logo: string;
  toneClass: string;
};

export type Provider = {
  id: "pi" | "codex" | "claude" | "minimax" | "kimi" | "zai" | "openrouter";
  name: string;
  mode: string;
  models: string[];
  connected: boolean;
  colorClass: string;
  logo: string;
};

export const routes: Array<{
  id: RouteId;
  label: string;
  detail: string;
  group: "Setup" | "Application" | "Workspaces";
}> = [
  {
    id: "license",
    label: "License activation",
    detail: "Trial, key, account",
    group: "Setup",
  },
  {
    id: "providers",
    label: "Provider setup",
    detail: "Model access and auth",
    group: "Setup",
  },
  {
    id: "health",
    label: "Health verification",
    detail: "Runtime and boundary checks",
    group: "Setup",
  },
  {
    id: "home",
    label: "Home",
    detail: "Choose a document format",
    group: "Application",
  },
  {
    id: "settings",
    label: "Settings",
    detail: "Model API keys",
    group: "Application",
  },
  {
    id: "workspace-acrobat",
    label: "Acrobat workspace",
    detail: "PDF placeholder",
    group: "Workspaces",
  },
  {
    id: "workspace-word",
    label: "Word workspace",
    detail: "DOCX placeholder",
    group: "Workspaces",
  },
  {
    id: "workspace-excel",
    label: "Excel workspace",
    detail: "XLSX placeholder",
    group: "Workspaces",
  },
];

export const products: Product[] = [
  {
    id: "acrobat",
    label: "Acrobat",
    format: "PDF",
    title: "Hiring Pack",
    summary:
      "Complete new-hire dossier with identity, payroll, equity, benefits, IT, and security sections.",
    ledger: "14 ledger entries",
    status: "3 redactions live",
    route: "workspace-acrobat",
    sourceFormat: "pdf",
    demoFile: "/demo-docs/hr_onboarding.pdf",
    logo: acrobatLogo,
    toneClass: "tone-acrobat",
  },
  {
    id: "word",
    label: "Word",
    format: "DOCX",
    title: "Hiring Brief",
    summary:
      "Offer memo, payroll evidence, compliance notes, compensation summary, and open gates.",
    ledger: "9 ledger entries",
    status: "5 redactions live",
    route: "workspace-word",
    sourceFormat: "docx",
    demoFile: "/demo-docs/adobe_hiring_brief.docx",
    logo: wordLogo,
    toneClass: "tone-word",
  },
  {
    id: "excel",
    label: "Excel",
    format: "XLSX",
    title: "Compensation Workbook",
    summary:
      "Formula-safe synthetic workbook for offer economics, entity ledgers, and readiness risk.",
    ledger: "31 ledger entries",
    status: "12 entity cells synthesized",
    route: "workspace-excel",
    sourceFormat: "xlsx",
    demoFile: "/demo-docs/adobe_hiring_workbook.xlsx",
    logo: excelLogo,
    toneClass: "tone-excel",
  },
];

export const providers: Provider[] = [
  {
    id: "pi",
    name: "Pi agent CLI",
    mode: "Local proxy",
    models: ["MiniMax M2.7 highspeed", "Kimi Code", "Z.AI GLM"],
    connected: true,
    colorClass: "provider-blue",
    logo: piLogo,
  },
  {
    id: "codex",
    name: "Codex CLI",
    mode: "Local CLI auth",
    models: ["GPT-5", "Codex"],
    connected: false,
    colorClass: "provider-green",
    logo: codexLogo,
  },
  {
    id: "claude",
    name: "Claude Code",
    mode: "Local CLI auth",
    models: ["Sonnet", "Opus", "Haiku"],
    connected: false,
    colorClass: "provider-blue",
    logo: claudeLogo,
  },
  {
    id: "minimax",
    name: "MiniMax direct",
    mode: "API key",
    models: ["m2.7", "m2.7-highspeed"],
    connected: true,
    colorClass: "provider-orange",
    logo: minimaxLogo,
  },
  {
    id: "kimi",
    name: "Moonshot Kimi",
    mode: "API key",
    models: ["k2.6", "k2.6-coding", "k2.6-thinking"],
    connected: false,
    colorClass: "provider-purple",
    logo: kimiLogo,
  },
  {
    id: "zai",
    name: "Z.AI",
    mode: "API key",
    models: ["glm-5.1", "glm-5-turbo"],
    connected: false,
    colorClass: "provider-yellow",
    logo: zaiLogo,
  },
  {
    id: "openrouter",
    name: "OpenRouter",
    mode: "API key",
    models: ["200+ models"],
    connected: false,
    colorClass: "provider-red",
    logo: openrouterLogo,
  },
];

export const healthChecks = [
  {
    label: "Local runtime ready",
    detail: "AI Kick Start sidecar - local only",
    state: "Pass",
  },
  {
    label: "Local sidecar reachable",
    detail: "GET /api/health -> 200 OK - 7ms p95",
    state: "Pass",
  },
  {
    label: "Detector L1 + L2 + L3 loaded",
    detail: "42 regex - spaCy - GLiNER urchin-v2.5",
    state: "Pass",
  },
  {
    label: "Anthropic token valid",
    detail: "OAuth scope: api - expires in 89 days",
    state: "Pass",
  },
  {
    label: "MiniMax API key accepted",
    detail: "2 models reachable - m2.7 and m2.7-highspeed",
    state: "Pass",
  },
  {
    label: "ChatGPT Plus/Pro configured",
    detail: "Codex subscription checks run against Codex CLI and Pi at runtime.",
    state: "Pass",
  },
];

export function routeToHash(route: RouteId) {
  return `#/${route.replace("workspace-", "workspace/")}`;
}

export function hashToRoute(hash: string): RouteId {
  const normalized = hash.replace(/^#\/?/, "").replace("/", "-");
  if (routes.some((route) => route.id === normalized)) {
    return normalized as RouteId;
  }
  return "license";
}

export function productByRoute(route: RouteId): Product {
  return products.find((product) => product.route === route) ?? products[0];
}
