import { ArrowRight, Check, Upload } from "lucide-react";
import { useRef, useState, type ReactNode } from "react";
import brandIcon from "../assets/brand/aikickstart-app-icon.png";
import { products, routeToHash, type Product } from "../data";
import {
  previewDocument,
  saveActiveDocument,
  uploadDocument,
  type PreviewResponse,
} from "../runtime";

export function ScreenHeader({
  eyebrow,
  title,
  description,
}: {
  eyebrow: string;
  title: string;
  description: string;
}) {
  return (
    <div className="screen-head">
      <div>
        <p className="section-eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
      </div>
      <p>{description}</p>
    </div>
  );
}

export function ButtonLink({
  href,
  variant = "chrome",
  children,
}: {
  href: string;
  variant?: "chrome" | "ghost" | "secondary";
  children: ReactNode;
}) {
  return (
    <a className={`btn btn-${variant}`} href={href}>
      {children}
    </a>
  );
}

export function StepRail({ current }: { current: number }) {
  const steps = ["License", "Providers", "Verify"];

  return (
    <aside className="step-rail">
      <p>Setup</p>
      <ol>
        {steps.map((step, index) => {
          const stepNumber = index + 1;
          const state =
            stepNumber < current ? "done" : stepNumber === current ? "current" : "";

          return (
            <li className={state} key={step}>
              <span className="num">{stepNumber < current ? <Check size={12} /> : stepNumber}</span>
              {step}
            </li>
          );
        })}
      </ol>
    </aside>
  );
}

export function WizardFrame({
  step,
  children,
}: {
  step: number;
  children: ReactNode;
}) {
  return (
    <div className="wizard-frame">
      <StepRail current={step} />
      <div className="wizard-content">{children}</div>
    </div>
  );
}

export function TrustStrip({
  title,
  body,
  green = false,
}: {
  title: string;
  body: string;
  green?: boolean;
}) {
  return (
    <div className={green ? "trust-strip green" : "trust-strip"}>
      <img className="seal brand-seal-logo" src={brandIcon} alt="" />
      <span>
        <strong>{title}</strong>
        <em>{body}</em>
      </span>
    </div>
  );
}

export function ProductBadge({
  product,
  active,
}: {
  product: Product;
  active?: boolean;
}) {
  return (
    <a
      className={`format-logo-badge compact ${product.toneClass} ${active ? "active" : ""}`}
      href={routeToHash(product.route)}
    >
      <img src={product.logo} alt="" />
      <span className="title">{product.label}</span>
    </a>
  );
}

export function ProductMasthead({ activeProduct }: { activeProduct?: Product }) {
  return (
    <div className="ink-band app-masthead" data-od-id="product-masthead">
      <div className="masthead-left">
        <span className="brand-chip">
          <img className="brand-mark small brand-logo" src={brandIcon} alt="" />
          AI Kick Start
        </span>
        <span className="masthead-divider" />
        <span className="masthead-products">
          {products.map((product) => (
            <ProductBadge
              active={activeProduct?.id === product.id}
              key={product.id}
              product={product}
            />
          ))}
          <span className="format-logo-badge compact tone-cloak">
            <img className="mini-v brand-logo" src={brandIcon} alt="" />
            <span className="title">AI Kick Start</span>
          </span>
        </span>
      </div>
      <div className="masthead-right">
        <span className="runtime-pill dark">
          <span className="status-dot on" />
          Sidecar 200
        </span>
        <button
          className="btn btn-dark-ghost"
          type="button"
          onClick={() => window.dispatchEvent(new CustomEvent("cloak-open-terminal"))}
        >
          Open Pi terminal
        </button>
      </div>
    </div>
  );
}

export function BoundaryConsole() {
  return (
    <div className="boundary-console" data-od-id="home-boundary-console">
      <div className="boundary-console-head">
        <span>Live trust boundary</span>
        <span>Redaction active</span>
      </div>
      <div className="boundary-console-grid">
        <div className="boundary-console-pane">
          <p>Local prompt</p>
          <Signal label="Person - Sarah Chen" value="PERSON_1" restored />
          <Signal label="Email - sarah.chen@acme.io" value="EMAIL_1" restored />
          <Signal label="Account - 4111-2222-3333-4444" value="ACCOUNT_1" restored />
        </div>
        <div className="boundary-console-pane safe">
          <p>To provider</p>
          <Signal label="{{PERSON_1}} via Anthropic" value="SAFE" />
          <Signal label="{{EMAIL_1}}" value="SAFE" />
          <Signal label="{{ACCOUNT_1}}" value="SAFE" />
          <strong>0 raw values on the wire</strong>
        </div>
      </div>
    </div>
  );
}

function Signal({
  label,
  value,
  restored = false,
}: {
  label: string;
  value: string;
  restored?: boolean;
}) {
  return (
    <div className="signal">
      <span className={restored ? "pii-restored" : "pii-placeholder"}>{label}</span>
      <b>{value}</b>
    </div>
  );
}

export function FileDropzone() {
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [busy, setBusy] = useState<"preview" | "upload" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const canRun = Boolean(file) && !busy;

  async function onPreview() {
    if (!file || busy) return;
    setBusy("preview");
    setError(null);
    try {
      setPreview(await previewDocument(file));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Preview failed");
    } finally {
      setBusy(null);
    }
  }

  async function onUpload() {
    if (!file || busy) {
      inputRef.current?.click();
      return;
    }
    setBusy("upload");
    setError(null);
    try {
      const document = await uploadDocument(file);
      saveActiveDocument(document);
      const product = products.find((entry) => entry.id === document.productId) ?? products[0];
      window.location.hash = routeToHash(product.route);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
      setBusy(null);
    }
  }

  return (
    <div
      className="file-dropzone"
      data-od-id="file-dropzone"
      onDragOver={(event) => {
        event.preventDefault();
      }}
      onDrop={(event) => {
        event.preventDefault();
        const dropped = event.dataTransfer.files?.[0];
        if (!dropped) return;
        if (!isAcceptedFile(dropped.name)) {
          setError(`Unsupported file: ${dropped.name}. Use PDF, DOCX, or XLSX.`);
          return;
        }
        setFile(dropped);
        setPreview(null);
        setError(null);
      }}
    >
      <div className="tabs">
        {products.map((product) => (
          <ProductBadge key={product.id} product={product} />
        ))}
      </div>
      <h2>Drop a document.</h2>
      <p>PDF, DOCX, or XLSX. All routed through the local sidecar.</p>
      <div className="drop-actions">
        <button className="file-picker" type="button" onClick={() => inputRef.current?.click()}>
          {file ? file.name : "Choose a file or drop it here..."}
        </button>
        <input
          ref={inputRef}
          hidden
          type="file"
          accept=".pdf,.docx,.xlsx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          onChange={(event) => {
            const selected = event.currentTarget.files?.[0] ?? null;
            if (selected && !isAcceptedFile(selected.name)) {
              setError(`Unsupported file: ${selected.name}. Use PDF, DOCX, or XLSX.`);
              return;
            }
            setFile(selected);
            setPreview(null);
            setError(null);
          }}
        />
        <button
          className="btn btn-secondary"
          type="button"
          disabled={!canRun}
          onClick={() => void onPreview()}
        >
          Preview
        </button>
        <button className="btn btn-chrome" type="button" disabled={Boolean(busy)} onClick={() => void onUpload()}>
          <Upload size={16} />
          {busy === "upload" ? "Processing" : file ? "Process" : "Open"}
        </button>
      </div>
      {busy === "preview" && <p className="drop-status">Previewing inside the local boundary...</p>}
      {error && <p className="drop-error">{error}</p>}
      {preview && (
        <div className="preview-result">
          <strong>
            {preview.level} - {preview.entityCount} entities
          </strong>
          <span>
            {Object.entries(preview.entityBreakdown)
              .map(([key, value]) => `${key}: ${value}`)
              .join(" / ") || "No PII detected"}
          </span>
          <pre>{preview.transformedSample}</pre>
        </div>
      )}
    </div>
  );
}

function isAcceptedFile(filename: string) {
  const lower = filename.toLowerCase();
  return lower.endsWith(".pdf") || lower.endsWith(".docx") || lower.endsWith(".xlsx");
}

export function LaunchPill({ label = "Launch" }: { label?: string }) {
  return (
    <span className="launch-pill">
      {label}
      <ArrowRight size={14} />
    </span>
  );
}
