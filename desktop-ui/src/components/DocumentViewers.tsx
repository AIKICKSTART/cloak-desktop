import { useEffect, useMemo, useState } from "react";
import mammoth from "mammoth";
import * as XLSX from "xlsx";

const PLACEHOLDER_PATTERN = /(\{\{[A-Z_]+_\d+\}\})/g;
const PLACEHOLDER_TOKEN = /^\{\{[A-Z_]+_\d+\}\}$/;

/** Document/prose tag allowlist. Anything outside this set is unwrapped
 *  (kept text, dropped tag) unless it is in DROP_WITH_CONTENT. */
const ALLOWED_TAGS = new Set([
  "a", "b", "blockquote", "br", "caption", "code", "col", "colgroup",
  "dd", "del", "div", "dl", "dt", "em", "h1", "h2", "h3", "h4", "h5", "h6",
  "hr", "i", "li", "ol", "p", "pre", "s", "span", "strong", "sub", "sup",
  "table", "tbody", "td", "tfoot", "th", "thead", "tr", "u", "ul",
]);

/** Elements removed together with their subtree — these can execute script
 *  or pull external/active content even with their attributes stripped. */
const DROP_WITH_CONTENT = new Set([
  "script", "style", "iframe", "object", "embed", "link", "meta",
  "form", "input", "button", "textarea", "select", "option", "svg", "math",
]);

const GLOBAL_ATTRS = new Set(["class", "title"]);
const TAG_ATTRS: Record<string, Set<string>> = {
  a: new Set(["href", "name", "target", "rel"]),
  td: new Set(["colspan", "rowspan"]),
  th: new Set(["colspan", "rowspan", "scope"]),
  col: new Set(["span"]),
};

/** Hardened allowlist sanitizer for Mammoth-rendered DOCX HTML.
 *
 *  Office files are fully attacker-controlled input — the document passed the
 *  local trust pipeline for PII, not for safety. This mirrors the web
 *  frontend's allowlist (frontend/lib/sanitize-html.ts): keep only a prose
 *  allowlist, drop active elements with their content, strip every event
 *  handler / inline style / non-allowlisted attribute, and reject any URL
 *  scheme except http/https/mailto/# (no javascript:, no data:). */
export function sanitizeDocxHtml(html: string): string {
  if (typeof document === "undefined") return "";
  const template = document.createElement("template");
  template.innerHTML = html;
  sanitizeChildren(template.content);
  return template.innerHTML;
}

function sanitizeChildren(parent: ParentNode): void {
  for (const child of Array.from(parent.childNodes)) {
    if (child.nodeType === Node.COMMENT_NODE) {
      child.remove();
      continue;
    }
    if (child.nodeType !== Node.ELEMENT_NODE) continue;

    const el = child as HTMLElement;
    const tag = el.tagName.toLowerCase();

    if (DROP_WITH_CONTENT.has(tag)) {
      el.remove();
      continue;
    }

    sanitizeChildren(el);

    if (!ALLOWED_TAGS.has(tag)) {
      el.replaceWith(...Array.from(el.childNodes));
      continue;
    }

    for (const attr of Array.from(el.attributes)) {
      const name = attr.name.toLowerCase();
      const allowed = GLOBAL_ATTRS.has(name) || TAG_ATTRS[tag]?.has(name);
      if (!allowed || name.startsWith("on")) {
        el.removeAttribute(attr.name);
        continue;
      }
      if (name === "href" && !isSafeHref(attr.value.trim())) {
        el.removeAttribute(attr.name);
      }
    }

    if (tag === "a") {
      const anchor = el as HTMLAnchorElement;
      if (anchor.getAttribute("href")) {
        anchor.target = "_blank";
        anchor.rel = "noreferrer noopener";
      }
    }
  }
}

function isSafeHref(href: string): boolean {
  if (!href) return false;
  if (href.startsWith("#")) return true;
  try {
    const url = new URL(href, window.location.origin);
    return ["http:", "https:", "mailto:"].includes(url.protocol);
  } catch {
    return false;
  }
}

/** Wrap `{{TYPE_N}}` placeholders in chip spans inside already-sanitised HTML. */
export function chipifyPlaceholders(html: string): string {
  return html.replace(PLACEHOLDER_PATTERN, '<span class="pii-placeholder">$1</span>');
}

async function blobToArrayBuffer(blob: Blob): Promise<ArrayBuffer> {
  return blob.arrayBuffer();
}

export function DocxVariantView({ blob }: { blob: Blob }): React.JSX.Element {
  const [html, setHtml] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    void (async () => {
      try {
        const buffer = await blobToArrayBuffer(blob);
        const result = await mammoth.convertToHtml({ arrayBuffer: buffer });
        if (!cancelled) setHtml(chipifyPlaceholders(sanitizeDocxHtml(result.value)));
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "DOCX render failed");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [blob]);

  if (loading) return <p className="drop-status">Rendering DOCX…</p>;
  if (error) return <p className="drop-error">{error}</p>;
  return <article className="docx-variant" dangerouslySetInnerHTML={{ __html: html }} />;
}

type Sheet = { name: string; rows: string[][] };

export function XlsxVariantView({ blob }: { blob: Blob }): React.JSX.Element {
  const [sheets, setSheets] = useState<Sheet[]>([]);
  const [active, setActive] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    void (async () => {
      try {
        const buffer = await blobToArrayBuffer(blob);
        const wb = XLSX.read(buffer, { type: "array", sheetStubs: true });
        const parsed: Sheet[] = wb.SheetNames.map((name) => {
          const matrix = XLSX.utils.sheet_to_json<string[]>(wb.Sheets[name], {
            header: 1,
            blankrows: false,
            defval: "",
            raw: false,
          });
          return { name, rows: matrix.map((row) => row.map((cell) => String(cell ?? ""))) };
        });
        if (!cancelled) {
          setSheets(parsed);
          setActive(0);
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "XLSX render failed");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [blob]);

  const current = sheets[active];
  const columnCount = useMemo(
    () => current?.rows.reduce((max, row) => Math.max(max, row.length), 0) ?? 0,
    [current],
  );

  if (loading) return <p className="drop-status">Rendering XLSX…</p>;
  if (error) return <p className="drop-error">{error}</p>;
  if (!current) return <p className="drop-status">Empty workbook.</p>;

  return (
    <div className="xlsx-variant">
      <div className="xlsx-variant-scroll">
        <table className="sheet">
          <tbody>
            {current.rows.map((row, r) => (
              <tr key={r}>
                <td className="xlsx-row-index">{r + 1}</td>
                {Array.from({ length: columnCount }, (_, c) => (
                  <td key={c}>{renderCell(row[c] ?? "")}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {sheets.length > 1 && (
        <div className="sheet-tabs">
          {sheets.map((sheet, index) => (
            <span
              key={sheet.name}
              className={index === active ? "active" : ""}
              role="button"
              tabIndex={0}
              onClick={() => setActive(index)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") setActive(index);
              }}
            >
              {sheet.name}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function renderCell(value: string): React.ReactNode {
  if (!PLACEHOLDER_PATTERN.test(value)) return value;
  return value.split(PLACEHOLDER_PATTERN).map((piece, index) =>
    PLACEHOLDER_TOKEN.test(piece) ? (
      <span className="pii-placeholder" key={index}>
        {piece}
      </span>
    ) : (
      <span key={index}>{piece}</span>
    ),
  );
}
