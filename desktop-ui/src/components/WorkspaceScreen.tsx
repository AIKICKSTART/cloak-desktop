import { ArrowUp, Download, Eye, PanelRightOpen } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { productByRoute, products, routeToHash, type Product, type RouteId } from "../data";
import {
  applyReveal,
  askDocument,
  fetchDocumentVariant,
  fetchRevealMap,
  getActiveDocument,
  listChatModels,
  onActiveDocumentChange,
  runDocumentPipeline,
  segmentForChips,
  type ModelInfo,
  type PipelinePhase,
  type PipelineResult,
  type RevealItem,
  type UploadedDocument,
} from "../runtime";
import { ProductMasthead, ScreenHeader, TrustStrip } from "./Shared";
import { DocxVariantView, XlsxVariantView } from "./DocumentViewers";

export function WorkspaceScreen({ route }: { route: RouteId }) {
  const product = productByRoute(route);
  const [document, setDocument] = useState<UploadedDocument | null>(() => getActiveDocument());
  const [pipeline, setPipeline] = useState<PipelineResult | null>(null);
  const [phase, setPhase] = useState<PipelinePhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const activeDocument = document?.productId === product.id ? document : null;

  useEffect(() => onActiveDocumentChange(setDocument), []);

  useEffect(() => {
    let cancelled = false;
    if (!activeDocument) {
      setPipeline(null);
      setPhase("idle");
      setError(null);
      return;
    }

    setPipeline(null);
    setPhase("extracting");
    setError(null);
    runDocumentPipeline(activeDocument.documentId, (phase) => {
      if (!cancelled) setPhase(phase);
    })
      .then((result) => {
        if (!cancelled) {
          setPipeline(result);
          setPhase("ready");
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Pipeline failed");
          setPhase("error");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [activeDocument?.documentId]);

  return (
    <div className="screen-stack">
      <ScreenHeader
        eyebrow={`Application - Workspace - ${product.format}`}
        title={`${product.label} workspace.`}
        description="Live two-pane workspace: document preview with original, transformed, and synthesized variants on the left; redaction ledger and protected chat on the right."
      />

      <div className={`workspace-canvas ${product.toneClass}`}>
        <ProductMasthead activeProduct={product} />
        <div className="doc-titlebar">
          <h2>
            <small>
              {product.label} - {product.format}
            </small>
            {workspaceTitle(product)}
          </h2>
          <div>
            <span className="stamp">{product.id === "excel" ? "Restricted" : "Confidential"}</span>
            <span>{pipeline ? `${pipeline.ledger.length} entities` : product.ledger}</span>
          </div>
        </div>

        <div className="workspace-grid">
          <DocumentPane
            document={activeDocument}
            error={error}
            phase={phase}
            pipeline={pipeline}
            product={product}
          />
          <ChatPane
            document={activeDocument}
            error={error}
            phase={phase}
            pipeline={pipeline}
            product={product}
          />
        </div>
      </div>
    </div>
  );
}

function workspaceTitle(product: Product) {
  if (product.id === "excel") {
    return "Compensation Workbook - FY2026";
  }
  if (product.id === "word") {
    return "Hiring Brief - Sarah Chen";
  }
  return "Hiring Pack - Sarah Chen";
}

function DocumentPane({
  product,
  document,
  pipeline,
  phase,
  error,
}: {
  product: Product;
  document: UploadedDocument | null;
  pipeline: PipelineResult | null;
  phase: PipelinePhase;
  error: string | null;
}) {
  return (
    <section className="ws-pane document-pane">
      {document ? (
        <LiveDocumentPane
          document={document}
          error={error}
          phase={phase}
          pipeline={pipeline}
          product={product}
        />
      ) : (
        <>
          <div className="ws-toolbar">
            <span>{toolbarLabel(product)}</span>
            <div>
              <button className="ws-icon-btn active" type="button">
                SYN
              </button>
              <button className="ws-icon-btn" type="button">
                ORIG
              </button>
              <button className="ws-icon-btn" type="button">
                DIFF
              </button>
            </div>
          </div>
          <EmptyWorkspaceNotice product={product} />
          {product.id === "acrobat" && <PdfMock />}
          {product.id === "word" && <WordMock />}
          {product.id === "excel" && <ExcelMock />}
        </>
      )}
    </section>
  );
}

function EmptyWorkspaceNotice({ product }: { product: Product }) {
  return (
    <div className="workspace-notice">
      <strong>No live {product.format} session yet.</strong>
      <span>
        Upload a document from Home or launch the bundled {product.label} demo to run
        extraction, redaction, synthetic-twin rendering, ledger, and chat.
      </span>
    </div>
  );
}

function LiveDocumentPane({
  product,
  document,
  pipeline,
  phase,
  error,
}: {
  product: Product;
  document: UploadedDocument;
  pipeline: PipelineResult | null;
  phase: PipelinePhase;
  error: string | null;
}) {
  const [variant, setVariant] = useState<"original" | "transformed" | "synthesized">("synthesized");
  const [blob, setBlob] = useState<Blob | null>(null);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [variantError, setVariantError] = useState<string | null>(null);

  useEffect(() => {
    let revoked: string | null = null;
    setBlob(null);
    setBlobUrl(null);
    setVariantError(null);
    if (phase !== "ready") return;

    fetchDocumentVariant(document.documentId, variant)
      .then((fetched) => {
        const url = URL.createObjectURL(fetched);
        revoked = url;
        setBlob(fetched);
        setBlobUrl(url);
      })
      .catch((err) => {
        setVariantError(err instanceof Error ? err.message : "Variant failed");
      });

    return () => {
      if (revoked) URL.revokeObjectURL(revoked);
    };
  }, [document.documentId, phase, variant]);

  if (phase === "extracting") {
    return <PipelineState title="Extracting" body="Reading document text and structure locally." />;
  }

  if (phase === "replacing") {
    return <PipelineState title="Detecting & replacing" body="Detecting entities and replacing raw values with synthetic placeholders locally." />;
  }

  if (phase === "synthesizing") {
    return <PipelineState title="Synthesizing" body="Generating coherent synthetic twins for each detected entity locally." />;
  }

  if (phase === "loading-ledger") {
    return <PipelineState title="Loading ledger" body="Fetching the entity ledger from the local sidecar." />;
  }

  if (phase === "error") {
    return <PipelineState title="Pipeline failed" body={error ?? "The local pipeline failed."} danger />;
  }

  if (!pipeline) {
    return <PipelineState title="Ready to process" body="Waiting for the local sidecar." />;
  }

  return (
    <div className="live-document">
      <div className="variant-tabs">
        {(["original", "transformed", "synthesized"] as const).map((entry) => (
          <button
            className={entry === variant ? "active" : ""}
            key={entry}
            type="button"
            onClick={() => setVariant(entry)}
          >
            {entry}
          </button>
        ))}
        {blobUrl && (
          <a className="variant-download" href={blobUrl} download={`${document.filename}-${variant}`}>
            <Download size={14} />
            Download
          </a>
        )}
      </div>

      <div className="document-summary">
        <span>{product.format}</span>
        <strong>{pipeline.replace.replacements.length} protected entities</strong>
        <em>{document.documentId}</em>
      </div>

      {variantError && <p className="drop-error">{variantError}</p>}
      {!blob && !variantError && <p className="drop-status">Loading {variant} preview…</p>}

      {product.sourceFormat === "pdf" && blobUrl && (
        // sandbox WITHOUT allow-scripts (audit S36): if the blob were ever an
        // unexpected content-type, no script can run in the webview or pivot to
        // Tauri IPC. allow-same-origin is kept so the same-origin blob: loads in
        // the built-in PDF viewer, which is not gated by allow-scripts.
        <iframe
          className="variant-frame"
          src={blobUrl}
          title={`${document.filename} ${variant}`}
          sandbox="allow-same-origin"
        />
      )}
      {product.sourceFormat === "docx" && blob && <DocxVariantView key={variant} blob={blob} />}
      {product.sourceFormat === "xlsx" && blob && <XlsxVariantView key={variant} blob={blob} />}
    </div>
  );
}

function PipelineState({
  title,
  body,
  danger = false,
}: {
  title: string;
  body: string;
  danger?: boolean;
}) {
  return (
    <div className={danger ? "pipeline-state danger" : "pipeline-state"}>
      <strong>{title}</strong>
      <span>{body}</span>
    </div>
  );
}

function toolbarLabel(product: Product) {
  if (product.id === "excel") {
    return "Sheet 1 / 6 - Offers";
  }
  if (product.id === "word") {
    return "Section 2 / 6";
  }
  return "Page 3 / 8";
}

function PdfMock() {
  return (
    <div className="pdf-stage">
      <article className="pdf-page">
        <span className="stamp-box">CONFIDENTIAL</span>
        <h3>Adobe Hiring Pack</h3>
        <p className="doc-meta">People Team - Onboarding - 03 / 08</p>
        <h4>1. Identity and eligibility</h4>
        <FormRow label="Full legal name" value="{{PERSON_1}}" />
        <FormRow label="Email" value="{{EMAIL_1}}" />
        <FormRow label="Address" value="{{ADDRESS_1}}" />
        <FormRow label="Date of birth" value="{{DATE_1}}" />
        <h4>2. Payroll and banking</h4>
        <FormRow label="Account number" value="{{ACCOUNT_1}}" />
        <FormRow label="Routing" value="{{ACCOUNT_2}}" />
        <FormRow label="Tax ID" value="{{ID_1}}" />
        <h4>3. Equity election</h4>
        <p>
          The Restricted Stock Unit grant for <span className="pii-placeholder">{"{{PERSON_1}}"}</span>{" "}
          is structured under the 2026-FY ESPP framework. Vesting cliff: 12 months.
          Total RSUs at offer: <strong>2,400 units</strong>.
        </p>
      </article>
    </div>
  );
}

function WordMock() {
  return (
    <div className="docx-stage">
      <article className="docx-page">
        <div className="docx-ribbon">
          {["File", "Home", "Insert", "Layout", "References", "Review", "View"].map((tab) => (
            <span className={tab === "Insert" ? "active" : ""} key={tab}>
              {tab}
            </span>
          ))}
        </div>
        <h3>Hiring Brief - Senior Designer</h3>
        <p className="doc-meta">
          People Team - candidate <span className="pii-placeholder">{"{{PERSON_1}}"}</span> - Adobe Inc.
        </p>
        <h4>1. Offer memo</h4>
        <p>
          Adobe Inc. extends an offer of employment to{" "}
          <span className="pii-placeholder">{"{{PERSON_1}}"}</span> for the position of Senior
          Designer. The proposed start date is{" "}
          <span className="pii-placeholder">{"{{DATE_1}}"}</span>.
        </p>
        <h4>2. Compensation summary</h4>
        <table>
          <tbody>
            <tr>
              <td>Base salary</td>
              <td>
                <span className="pii-placeholder">{"{{AMOUNT_1}}"}</span>
              </td>
            </tr>
            <tr>
              <td>Sign-on bonus</td>
              <td>
                <span className="pii-placeholder">{"{{AMOUNT_2}}"}</span>
              </td>
            </tr>
            <tr>
              <td>Annual target bonus</td>
              <td>15 percent of base</td>
            </tr>
          </tbody>
        </table>
        <h4>4. Open gates</h4>
        <GateRow state="open" label="Visa attestation date pending" />
        <GateRow state="open" label="Beneficiary signature required" />
        <GateRow state="done" label="IT asset acknowledgement cleared" />
      </article>
    </div>
  );
}

function ExcelMock() {
  const rows = [
    ["{{PERSON_1}}", "Senior Designer", "25,000", "220,000", "15%", "278,000", "2,400"],
    ["{{PERSON_2}}", "Staff Engineer", "40,000", "285,000", "18%", "376,300", "4,200"],
    ["{{PERSON_3}}", "PM, Imaging", "30,000", "240,000", "15%", "306,000", "3,000"],
    ["{{PERSON_4}}", "Designer II", "15,000", "165,000", "12%", "199,800", "1,400"],
  ];

  return (
    <div className="xlsx-stage">
      <div className="xlsx-ribbon">
        {["File", "Home", "Insert", "Page Layout", "Formulas", "Data", "Review", "View"].map(
          (tab) => (
            <span className={tab === "Home" ? "active" : ""} key={tab}>
              {tab}
            </span>
          ),
        )}
      </div>
      <div className="xlsx-formula">
        <span>F4</span>
        <b>fx</b>
        <code>=D4*E4 + C4</code>
        <strong>Formula preserved - numbers visible to model</strong>
      </div>
      <div className="sheet-wrap">
        <table className="sheet">
          <thead>
            <tr>
              <th />
              {["A", "B", "C", "D", "E", "F", "G"].map((letter) => (
                <th key={letter}>{letter}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>1</td>
              <td colSpan={7} className="sheet-heading">
                FY2026 Offer Economics - synthetic entity ledger
              </td>
            </tr>
            <tr>
              <td>2</td>
              {["Candidate", "Role", "Sign-on", "Base", "Bonus", "Year-1 Cash", "RSU"].map(
                (heading) => (
                  <td className="sheet-subhead" key={heading}>
                    {heading}
                  </td>
                ),
              )}
            </tr>
            {rows.map((row, rowIndex) => (
              <tr key={row.join("-")}>
                <td>{rowIndex + 3}</td>
                {row.map((cell, cellIndex) => (
                  <td
                    className={`${cell.startsWith("{{") ? "entity-cell" : ""} ${
                      cellIndex > 1 ? "numeric-cell" : ""
                    } ${rowIndex === 1 && (cellIndex === 4 || cellIndex === 5) ? "selected" : ""}`}
                    key={`${rowIndex}-${cellIndex}`}
                  >
                    {cell.startsWith("{{") ? <span className="pii-placeholder">{cell}</span> : cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="sheet-tabs">
        {["Offers", "Forecasts", "Entities", "Gates", "Assumptions", "Charts"].map((tab) => (
          <span className={tab === "Offers" ? "active" : ""} key={tab}>
            {tab}
          </span>
        ))}
      </div>
    </div>
  );
}

function FormRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="form-row">
      <span>{label}</span>
      <b>
        <span className="pii-placeholder">{value}</span>
      </b>
    </div>
  );
}

function GateRow({ state, label }: { state: "open" | "done"; label: string }) {
  return (
    <div className={`gate-row ${state}`}>
      <span>{state === "done" ? "OK" : "!"}</span>
      <b>{label}</b>
      <small>{state === "done" ? "DONE" : "OPEN"}</small>
    </div>
  );
}

function ChatPane({
  product,
  document,
  pipeline,
  phase,
  error,
}: {
  product: Product;
  document: UploadedDocument | null;
  pipeline: PipelineResult | null;
  phase: PipelinePhase;
  error: string | null;
}) {
  if (document) {
    return (
      <LiveChatPane
        document={document}
        error={error}
        phase={phase}
        pipeline={pipeline}
        product={product}
      />
    );
  }

  return (
    <section className="ws-pane chat-pane">
      <div className="work-tabs">
        {["Chat", "Transform", `Ledger - ${product.ledger.split(" ")[0]}`, "Audit", "Canvas"].map(
          (tab, index) => (
            <button className={index === 0 ? "active" : ""} key={tab} type="button">
              {tab}
            </button>
          ),
        )}
      </div>

      <div className="chat-stream">
        <TrustStrip
          green
          title={product.id === "excel" ? "Formula-safe redaction." : "Boundary active."}
          body={product.status}
        />
        <div className="chat-prompt-card">
          <p>You - 14:42</p>
          <span>{promptFor(product)}</span>
        </div>
        <div className="boundary-rail">Trust boundary - placeholders only beyond this line</div>
        <div className="chat-answer-card">
          <p>
            <span className="ai-orb" />
            {answerModel(product)}
          </p>
          <span>{answerFor(product)}</span>
        </div>
        <div className="restore-note">Restored locally - raw values never left the machine</div>
      </div>

      <div className="chat-composer">
        <textarea rows={2} placeholder={`Ask about the ${product.label} document...`} />
        <div>
          <span>1.2k / 200k</span>
          <button type="button">
            <ArrowUp size={16} />
          </button>
        </div>
      </div>
      <a className="workspace-next" href={routeToHash(nextProductRoute(product))}>
        <PanelRightOpen size={15} />
        Next workspace
      </a>
    </section>
  );
}

function LiveChatPane({
  product,
  document,
  pipeline,
  phase,
  error,
}: {
  product: Product;
  document: UploadedDocument;
  pipeline: PipelineResult | null;
  phase: PipelinePhase;
  error: string | null;
}) {
  const [question, setQuestion] = useState(promptFor(product));
  const [answer, setAnswer] = useState("");
  const [chatError, setChatError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const model = useMemo(() => models[0]?.id, [models]);

  // Reveal state — local only, never sent to the model
  const [revealMap, setRevealMap] = useState<RevealItem[] | null>(null);
  const [revealed, setRevealed] = useState<RevealItem[] | null>(null);
  const [revealing, setRevealing] = useState(false);

  useEffect(() => {
    listChatModels().then(setModels).catch(() => setModels([]));
  }, []);

  // Pre-fetch the reveal map as soon as we have a ready document so
  // the toggle button responds instantly with no extra round-trip.
  useEffect(() => {
    if (phase !== "ready") return;
    let cancelled = false;
    fetchRevealMap(document.documentId)
      .then((items) => { if (!cancelled) setRevealMap(items); })
      .catch(() => { /* silent — on-demand fallback below */ });
    return () => { cancelled = true; };
  }, [document.documentId, phase]);

  async function onToggleReveal(): Promise<void> {
    if (revealed) { setRevealed(null); return; }
    if (revealMap) { setRevealed(revealMap); return; }
    // Map hadn't loaded yet — fetch it on demand (display-side only).
    setRevealing(true);
    try {
      const items = await fetchRevealMap(document.documentId);
      setRevealMap(items);
      setRevealed(items);
    } catch {
      setRevealed([]);
    } finally {
      setRevealing(false);
    }
  }

  async function sendQuestion() {
    const trimmed = question.trim();
    if (!trimmed || busy || phase !== "ready") return;
    setBusy(true);
    setAnswer("");
    setRevealed(null); // reset reveal on new question
    setChatError(null);
    try {
      await askDocument(document.documentId, trimmed, model, (delta) => {
        setAnswer((current) => current + delta);
      });
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Chat failed");
    } finally {
      setBusy(false);
    }
  }

  // Compute the displayed answer: when revealed, swap synthetic→original.
  // This is purely local/display-side — no data leaves the machine.
  const displayedAnswer = revealed && answer
    ? applyReveal(answer, revealed)
    : answer;

  const revealSource = revealed ?? revealMap ?? [];
  const chipMode: "synthetic" | "original" = revealed ? "original" : "synthetic";

  return (
    <section className="ws-pane chat-pane">
      <div className="work-tabs">
        {["Chat", "Transform", `Ledger - ${pipeline?.ledger.length ?? 0}`, "Audit", "Canvas"].map(
          (tab, index) => (
            <button className={index === 0 ? "active" : ""} key={tab} type="button">
              {tab}
            </button>
          ),
        )}
      </div>

      <div className="chat-stream">
        <TrustStrip
          green
          title={phase === "ready" ? "Boundary active." : phaseTrustTitle(phase)}
          body={
            phase === "ready"
              ? `${pipeline?.replace.replacements.length ?? 0} raw values replaced before model access.`
              : error ?? phaseTrustBody(phase)
          }
        />
        {pipeline?.ledger.slice(0, 6).map((item) => (
          <div className="ledger-mini-row" key={item.placeholder}>
            <strong>{item.placeholder}</strong>
            <span>{item.entityType}</span>
            <code>{item.synthetic ?? "retained"}</code>
          </div>
        ))}
        <div className="boundary-rail">Trust boundary - placeholders only beyond this line</div>
        <div className="chat-answer-card">
          <p>
            <span className="ai-orb" />
            {busy ? "Streaming" : answer ? (revealed ? "Restored locally" : "AI answer") : "Agent ready"}
          </p>
          {displayedAnswer ? (
            <AnswerWithChips
              text={displayedAnswer}
              source={revealSource}
              mode={chipMode}
            />
          ) : (
            <span>Ask a question about this protected document.</span>
          )}
        </div>
        {chatError && <p className="drop-error">{chatError}</p>}
        {answer && (
          <div className="reveal-toolbar">
            <button
              className="btn btn-secondary"
              type="button"
              disabled={revealing || busy}
              onClick={() => void onToggleReveal()}
              title={revealed
                ? "Hide local restorations — show synthetic values as sent to the model."
                : "Restore synthetic values to originals locally. Nothing is sent to the model."}
            >
              <Eye size={13} />
              {revealing ? "Revealing…" : revealed
                ? `Hide restorations · ${revealed.length}`
                : "Reveal restorations"}
            </button>
            {revealed && (
              <span className="restore-note">Restored locally — raw values never left the machine</span>
            )}
          </div>
        )}
      </div>

      <div className="chat-composer">
        <textarea
          rows={3}
          value={question}
          onChange={(event) => setQuestion(event.currentTarget.value)}
          placeholder={`Ask about ${document.filename}...`}
        />
        <div>
          <span>{models.length ? models[0].label : "local model route"}</span>
          <button
            type="button"
            disabled={busy || phase !== "ready" || !question.trim()}
            onClick={() => void sendQuestion()}
          >
            <ArrowUp size={16} />
          </button>
        </div>
      </div>
      <a className="workspace-next" href={routeToHash(nextProductRoute(product))}>
        <PanelRightOpen size={15} />
        Next workspace
      </a>
    </section>
  );
}

/** Render the answer text with inline PII chips for each synthetic or
 *  original value span. Purely display-side — no network calls here. */
function AnswerWithChips({
  text,
  source,
  mode,
}: {
  text: string;
  source: RevealItem[];
  mode: "synthetic" | "original";
}): React.JSX.Element {
  const segments = segmentForChips(text, source, mode);
  return (
    <span>
      {segments.map((seg, i) => {
        if (seg.kind === "text") {
          return <span key={i}>{seg.value}</span>;
        }
        return (
          <span
            key={i}
            className={seg.mode === "synthetic" ? "synthetic-chip" : "restored-chip"}
            title={seg.tooltip}
          >
            {seg.value}
          </span>
        );
      })}
    </span>
  );
}

function phaseTrustTitle(phase: PipelinePhase): string {
  switch (phase) {
    case "extracting": return "Extracting…";
    case "replacing": return "Detecting & replacing…";
    case "synthesizing": return "Synthesizing…";
    case "loading-ledger": return "Loading ledger…";
    default: return "Pipeline running.";
  }
}

function phaseTrustBody(phase: PipelinePhase): string {
  switch (phase) {
    case "extracting": return "Reading document text locally.";
    case "replacing": return "Detecting entities and replacing raw values with placeholders locally.";
    case "synthesizing": return "Generating synthetic twins for detected entities locally.";
    case "loading-ledger": return "Fetching the entity ledger from the local sidecar.";
    default: return "Preparing this document for safe AI chat.";
  }
}

function promptFor(product: Product) {
  if (product.id === "excel") {
    return "What is the total Year-1 cash exposure and which workstreams are blocking?";
  }
  if (product.id === "word") {
    return "Summarize the brief and list the gates blocking Sarah Chen's start date.";
  }
  return "Is the hiring pack complete and consistent? List outstanding items for Sarah Chen.";
}

function answerFor(product: Product) {
  if (product.id === "excel") {
    return "Total Year-1 cash is USD 1,160,100 across four offers. Two gates remain open: visa attestation and beneficiary signature.";
  }
  if (product.id === "word") {
    return "Sarah Chen's Year-1 cash exposure is USD 287,500. Visa attestation and beneficiary signature are still blocking.";
  }
  return "The hiring pack is 83 percent complete. Beneficiary signature, visa attestation date, and IT asset acknowledgement still need review.";
}

function answerModel(product: Product) {
  if (product.id === "excel") {
    return "MiniMax - streaming";
  }
  if (product.id === "word") {
    return "GPT-5 - streaming";
  }
  return "Claude - streaming";
}

function nextProductRoute(product: Product): RouteId {
  const index = products.findIndex((entry) => entry.id === product.id);
  return products[(index + 1) % products.length].route;
}
