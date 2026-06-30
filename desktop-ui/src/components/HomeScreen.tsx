import { ArrowRight, BadgeCheck, FileSearch, GalleryVerticalEnd, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { products, routeToHash } from "../data";
import { saveActiveDocument, uploadDemoDocument } from "../runtime";
import {
  BoundaryConsole,
  FileDropzone,
  LaunchPill,
  ProductMasthead,
  ScreenHeader,
} from "./Shared";

const operatingSteps = [
  {
    icon: <FileSearch size={17} />,
    label: "01 - Brief",
    title: "Classify the job",
    body: "File type, sensitivity, model route, and success criteria are explicit before a provider sees anything.",
  },
  {
    icon: <ShieldCheck size={17} />,
    label: "02 - Boundary",
    title: "Build the synthetic twin",
    body: "The local sidecar extracts, detects, replaces, and records every entity in a ledger first.",
  },
  {
    icon: <GalleryVerticalEnd size={17} />,
    label: "03 - Workspace",
    title: "Preview real variants",
    body: "Original, transformed, and synthesized views stay side by side so the workflow can be inspected.",
  },
  {
    icon: <BadgeCheck size={17} />,
    label: "04 - Handoff",
    title: "Prove the restore loop",
    body: "Answers stream over safe placeholders, then restore locally with evidence instead of trust-me language.",
  },
];

export function HomeScreen() {
  const [launching, setLaunching] = useState<string | null>(null);
  const [launchError, setLaunchError] = useState<string | null>(null);

  async function launchDemo(productId: string) {
    const product = products.find((entry) => entry.id === productId);
    if (!product || launching) return;
    setLaunching(product.id);
    setLaunchError(null);
    try {
      const extension = product.sourceFormat;
      const document = await uploadDemoDocument(
        product.demoFile,
        `${product.id}-demo.${extension}`,
      );
      saveActiveDocument(document);
      window.location.hash = routeToHash(product.route);
    } catch (err) {
      setLaunchError(err instanceof Error ? err.message : "Demo launch failed");
    } finally {
      setLaunching(null);
    }
  }

  return (
    <div className="screen-stack">
      <ScreenHeader
        eyebrow="Application - Private document studio"
        title="Choose the workflow. Keep the originals here."
        description="AI Kick Start treats every run like a skill-grade artifact: clear intent, live preview, ledger evidence, and local restore."
      />

      <div className="app-canvas" data-od-id="home-canvas">
        <ProductMasthead />

        <section className="hero-grid" data-od-id="home-hero">
          <div className="hero-copy">
            <p className="landing-hero-kicker">Skill-grade private AI</p>
            <h1 className="kinetic-title">
              <span>Turn protected files</span>
              <em>into usable AI workspaces</em>
              <span className="format-line">
                for{" "}
                {products.map((product) => (
                  <a
                    className={`product-mention ${product.toneClass}`}
                    href={routeToHash(product.route)}
                    key={product.id}
                  >
                    <img src={product.logo} alt="" />
                    {product.label}
                  </a>
                ))}
              </span>
              <small>with every raw value restored only on this machine.</small>
            </h1>
          </div>

          <BoundaryConsole />
        </section>

        <section className="operating-section" data-od-id="home-operating-method">
          <div className="operating-head">
            <p className="section-eyebrow">Operating method</p>
            <h2>Brief, protect, preview, prove.</h2>
          </div>
          <div className="operating-grid">
            {operatingSteps.map((step) => (
              <article className="operating-card" key={step.label}>
                <span className="operating-icon">{step.icon}</span>
                <small>{step.label}</small>
                <strong>{step.title}</strong>
                <p>{step.body}</p>
              </article>
            ))}
          </div>
        </section>

        <section className="format-section" data-od-id="home-format-launcher">
          <div className="format-head">
            <div>
              <p className="section-eyebrow red">Three polished demos</p>
              <h2>Choose a format.</h2>
            </div>
            <p>
              Each demo opens into the real workspace with a document preview,
              synthetic twin, chat surface, ledger evidence, and local restore path.
            </p>
          </div>

          <div className="demo-card-grid">
            {products.map((product) => (
              <button
                className={`demo-card ${product.toneClass}`}
                key={product.id}
                type="button"
                disabled={Boolean(launching)}
                onClick={() => void launchDemo(product.id)}
                data-od-id={`home-demo-${product.id}`}
              >
                <span className="logo-tile">
                  <img src={product.logo} alt="" />
                </span>
                <span>
                  <small>
                    {product.label} - {product.format}
                  </small>
                  <strong>{product.title}</strong>
                  <p>{product.summary}</p>
                </span>
                <span className="demo-foot">
                  <span className="demo-proof">
                    <b>{product.ledger}</b>
                    <em>{product.status}</em>
                  </span>
                  <LaunchPill label={launching === product.id ? "Opening" : "Launch"} />
                </span>
              </button>
            ))}
          </div>
          {launchError && <p className="drop-error">{launchError}</p>}
        </section>

        <section className="dropzone-section" data-od-id="home-own-file-dropzone">
          <FileDropzone />
          <a className="inline-next" href={routeToHash("workspace-acrobat")}>
            Open Acrobat workspace
            <ArrowRight size={16} />
          </a>
        </section>
      </div>
    </div>
  );
}
