// Tests for the pure display-side restore/chip functions in runtime.ts.
//
// Security invariant: these functions run entirely locally — no raw values
// leave the machine. The tests verify:
//   applyReveal  — correct substitution, longest-key-first ordering,
//                  unicode-dash folding, no-match passthrough.
//   segmentForChips — correct segment splitting, mode/tooltip values,
//                     no-source passthrough.

import { describe, expect, it } from "vitest";
import { applyReveal, segmentForChips } from "./runtime";
import type { RevealItem } from "./runtime";

// ---------------------------------------------------------------------------
// applyReveal
// ---------------------------------------------------------------------------

describe("applyReveal", () => {
  it("replaces a synthetic value with the original", () => {
    const items: RevealItem[] = [{ synthetic: "Jane Smith", original: "Alice Jones" }];
    expect(applyReveal("Hello Jane Smith!", items)).toBe("Hello Alice Jones!");
  });

  it("leaves text unchanged when there are no matching synthetics", () => {
    const items: RevealItem[] = [{ synthetic: "Bob", original: "Carol" }];
    expect(applyReveal("No match here.", items)).toBe("No match here.");
  });

  it("replaces multiple occurrences of the same synthetic", () => {
    const items: RevealItem[] = [{ synthetic: "Acme Corp", original: "Verridian AI" }];
    const text = "Acme Corp and Acme Corp again.";
    expect(applyReveal(text, items)).toBe("Verridian AI and Verridian AI again.");
  });

  it("handles an empty reveal list", () => {
    expect(applyReveal("Some text.", [])).toBe("Some text.");
  });

  it("skips entries with empty synthetic strings", () => {
    const items: RevealItem[] = [
      { synthetic: "", original: "should-not-appear" },
      { synthetic: "Foo", original: "Bar" },
    ];
    expect(applyReveal("Foo baz.", items)).toBe("Bar baz.");
  });

  // CRITICAL: longest-key-first ordering prevents {{ACCOUNT_1}} from
  // corrupting {{ACCOUNT_10}} when the shorter key is a prefix of the longer.
  it("applies longest synthetic first so prefix keys do not corrupt longer ones", () => {
    const items: RevealItem[] = [
      { synthetic: "ACCOUNT_1", original: "savings-001" },
      { synthetic: "ACCOUNT_10", original: "checking-010" },
    ];
    // If shortest-first were used, "ACCOUNT_10" → "savings-010" (wrong).
    const text = "balance: ACCOUNT_10 and ACCOUNT_1";
    expect(applyReveal(text, items)).toBe("balance: checking-010 and savings-001");
  });

  it("folds unicode dashes in the text so synthetic keys still match", () => {
    // The model may emit an en-dash (–) where the original synthetic had an ASCII hyphen.
    const items: RevealItem[] = [{ synthetic: "Jane-Smith", original: "Alice Jones" }];
    // U+2013 EN DASH in the text
    expect(applyReveal("Hello Jane–Smith!", items)).toBe("Hello Alice Jones!");
  });

  it("folds unicode dashes in the synthetic key itself", () => {
    // The reveal item from the sidecar may also carry a unicode dash.
    const items: RevealItem[] = [{ synthetic: "Jane—Smith", original: "Alice Jones" }];
    expect(applyReveal("Hello Jane-Smith!", items)).toBe("Hello Alice Jones!");
  });
});

// ---------------------------------------------------------------------------
// segmentForChips
// ---------------------------------------------------------------------------

describe("segmentForChips", () => {
  it("returns a single text segment when source list is empty", () => {
    const segments = segmentForChips("plain text", [], "synthetic");
    expect(segments).toEqual([{ kind: "text", value: "plain text" }]);
  });

  it("returns a single text segment when nothing in the text matches", () => {
    const items: RevealItem[] = [{ synthetic: "Bob", original: "Alice" }];
    const segments = segmentForChips("no match here", items, "synthetic");
    expect(segments).toEqual([{ kind: "text", value: "no match here" }]);
  });

  it("splits into chip + surrounding text in synthetic mode", () => {
    const items: RevealItem[] = [{ synthetic: "Jane Smith", original: "Alice Jones" }];
    const segments = segmentForChips("Hello Jane Smith today", items, "synthetic");

    expect(segments).toEqual([
      { kind: "text", value: "Hello " },
      {
        kind: "chip",
        value: "Jane Smith",
        tooltip: "Will restore locally to: Alice Jones",
        mode: "synthetic",
      },
      { kind: "text", value: " today" },
    ]);
  });

  it("splits into chip + surrounding text in original mode", () => {
    const items: RevealItem[] = [{ synthetic: "Jane Smith", original: "Alice Jones" }];
    const segments = segmentForChips("Hello Alice Jones today", items, "original");

    expect(segments).toEqual([
      { kind: "text", value: "Hello " },
      {
        kind: "chip",
        value: "Alice Jones",
        tooltip: "Was sent to the model as: Jane Smith",
        mode: "original",
      },
      { kind: "text", value: " today" },
    ]);
  });

  it("assigns mode: 'synthetic' on chip segments in synthetic mode", () => {
    const items: RevealItem[] = [{ synthetic: "Acme", original: "Verridian" }];
    const segments = segmentForChips("Acme", items, "synthetic");
    const chip = segments.find((s) => s.kind === "chip");
    expect(chip).toBeDefined();
    if (chip?.kind === "chip") {
      expect(chip.mode).toBe("synthetic");
    }
  });

  it("assigns mode: 'original' on chip segments in original mode", () => {
    const items: RevealItem[] = [{ synthetic: "Acme", original: "Verridian" }];
    const segments = segmentForChips("Verridian", items, "original");
    const chip = segments.find((s) => s.kind === "chip");
    expect(chip).toBeDefined();
    if (chip?.kind === "chip") {
      expect(chip.mode).toBe("original");
    }
  });

  it("handles multiple distinct chips in a single string", () => {
    const items: RevealItem[] = [
      { synthetic: "Jane", original: "Alice" },
      { synthetic: "Acme Corp", original: "Verridian AI" },
    ];
    const segments = segmentForChips("Jane works at Acme Corp.", items, "synthetic");
    const chipValues = segments.filter((s) => s.kind === "chip").map((s) => s.value);
    expect(chipValues).toContain("Jane");
    expect(chipValues).toContain("Acme Corp");
  });

  it("skips entries where synthetic or original is empty", () => {
    const items: RevealItem[] = [
      { synthetic: "", original: "Ghost" },
      { synthetic: "Foo", original: "" },
      { synthetic: "Bar", original: "Baz" },
    ];
    const segments = segmentForChips("Bar Foo", items, "synthetic");
    // Only "Bar" has a valid pair; "Foo" has no original so is skipped.
    const chips = segments.filter((s) => s.kind === "chip");
    expect(chips).toHaveLength(1);
    expect(chips[0].value).toBe("Bar");
  });

  it("folds unicode dashes when matching in synthetic mode", () => {
    const items: RevealItem[] = [{ synthetic: "Jane-Smith", original: "Alice Jones" }];
    // Text has an en-dash; after fold it should match "Jane-Smith".
    const segments = segmentForChips("Hello Jane–Smith!", items, "synthetic");
    const chip = segments.find((s) => s.kind === "chip");
    expect(chip).toBeDefined();
  });
});
