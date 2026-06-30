import { useEffect, useRef, useState } from "react";
import { Play, Square, X } from "lucide-react";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import {
  piProxyStatus,
  ptyKill,
  ptyOpen,
  ptyResize,
  ptyWrite,
  startPiProxy,
  stopPiProxy,
  type ProxyStatus,
} from "../runtime";

const MAX_LOG_LINES = 600;

export function TerminalPanel({ open, onClose }: { open: boolean; onClose: () => void }): React.JSX.Element | null {
  const [tab, setTab] = useState<"proxy" | "advanced">("proxy");

  if (!open) return null;

  return (
    <div className="terminal-overlay" role="dialog" aria-modal="true" aria-label="Pi terminal">
      <div className="terminal-shell">
        <header className="terminal-head">
          <div className="terminal-tabs">
            <button
              type="button"
              className={tab === "proxy" ? "active" : ""}
              onClick={() => setTab("proxy")}
            >
              Pi Agent
            </button>
            <button
              type="button"
              className={tab === "advanced" ? "active" : ""}
              onClick={() => setTab("advanced")}
            >
              Advanced shell
            </button>
          </div>
          <button className="terminal-close" type="button" onClick={onClose} aria-label="Close terminal">
            <X size={16} />
          </button>
        </header>
        {tab === "proxy" ? <ProxyTab /> : <AdvancedTab />}
      </div>
    </div>
  );
}

function ProxyTab(): React.JSX.Element {
  const [status, setStatus] = useState<ProxyStatus>({ running: false, port: 4141 });
  const [log, setLog] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const logRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    piProxyStatus().then(setStatus).catch(() => undefined);
  }, []);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [log]);

  function append(line: string): void {
    setLog((current) => [...current, line].slice(-MAX_LOG_LINES));
  }

  async function start(): Promise<void> {
    setBusy(true);
    setError(null);
    setLog([]);
    try {
      const next = await startPiProxy((event) => {
        if (event.kind === "log") {
          append(event.line);
        } else {
          append("— proxy exited —");
          setStatus((s) => ({ ...s, running: false }));
        }
      });
      setStatus(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start pi proxy");
    } finally {
      setBusy(false);
    }
  }

  async function stop(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await stopPiProxy();
      setStatus((s) => ({ ...s, running: false }));
      append("— stopped —");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to stop pi proxy");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="terminal-body">
      <div className="terminal-toolbar">
        {status.running ? (
          <button className="btn btn-secondary" type="button" disabled={busy} onClick={() => void stop()}>
            <Square size={14} />
            Stop Pi Agent
          </button>
        ) : (
          <button className="btn btn-chrome" type="button" disabled={busy} onClick={() => void start()}>
            <Play size={14} />
            Start Pi Agent
          </button>
        )}
        <span className={status.running ? "runtime-pill" : "runtime-pill dark"}>
          <span className={status.running ? "status-dot on" : "status-dot"} />
          {status.running ? `running :${status.port}` : "stopped"}
        </span>
        <span className="terminal-hint">
          Runs pi-openai-proxy with MiniMax on synthesized values only — raw data never leaves the boundary.
        </span>
      </div>
      {error && <p className="drop-error">{error}</p>}
      <div className="terminal-log" ref={logRef}>
        {log.length === 0 ? (
          <p className="terminal-empty">
            Start the agent to launch the local OpenAI-compatible proxy and stream its log here.
          </p>
        ) : (
          log.map((line, index) => <div key={index}>{line}</div>)
        )}
      </div>
    </div>
  );
}

function AdvancedTab(): React.JSX.Element {
  const mountRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;

    const term = new Terminal({
      convertEol: true,
      fontFamily: "var(--font-mono), Consolas, monospace",
      fontSize: 13,
      theme: { background: "#0b0d12" },
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(mount);
    fit.fit();

    let disposed = false;
    void ptyOpen(term.rows, term.cols, (event) => {
      if (disposed) return;
      if (event.kind === "data") term.write(event.data);
      else term.write("\r\n— shell exited —\r\n");
    }).catch((err) => {
      term.write(`\r\nFailed to open shell: ${err instanceof Error ? err.message : String(err)}\r\n`);
    });

    const onData = term.onData((data) => {
      void ptyWrite(data).catch(() => undefined);
    });

    const observer = new ResizeObserver(() => {
      try {
        fit.fit();
        void ptyResize(term.rows, term.cols).catch(() => undefined);
      } catch {
        /* fit can throw before layout settles — ignore */
      }
    });
    observer.observe(mount);

    return () => {
      disposed = true;
      observer.disconnect();
      onData.dispose();
      void ptyKill().catch(() => undefined);
      term.dispose();
    };
  }, []);

  return (
    <div className="terminal-body">
      <div className="terminal-toolbar">
        <span className="terminal-hint">
          Local interactive shell. Run <code>pi --version</code>, <code>pi /login</code>, or any command.
        </span>
      </div>
      <div className="terminal-xterm" ref={mountRef} />
    </div>
  );
}
