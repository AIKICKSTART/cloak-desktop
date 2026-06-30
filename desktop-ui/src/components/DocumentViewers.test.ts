// @vitest-environment jsdom
import { describe, expect, test } from "vitest";
import { chipifyPlaceholders, sanitizeDocxHtml } from "./DocumentViewers";

describe("sanitizeDocxHtml", () => {
  test("strips script tags from untrusted docx html", () => {
    const out = sanitizeDocxHtml('<p>hi</p><script>steal()</script>');
    expect(out).toContain("<p>hi</p>");
    expect(out).not.toContain("<script");
    expect(out).not.toContain("steal()");
  });

  test("removes inline event handlers", () => {
    const out = sanitizeDocxHtml('<p onclick="evil()">click</p>');
    expect(out).not.toContain("onclick");
    expect(out).toContain("click");
  });

  test("drops javascript: links", () => {
    const out = sanitizeDocxHtml('<a href="javascript:evil()">x</a>');
    expect(out).not.toContain("javascript:");
  });

  test("keeps benign formatting", () => {
    const out = sanitizeDocxHtml("<h2>Title</h2><table><tr><td>cell</td></tr></table>");
    expect(out).toContain("<h2>Title</h2>");
    expect(out).toContain("<td>cell</td>");
  });

  test("strips img onerror handler payload", () => {
    const out = sanitizeDocxHtml('<img src="x" onerror="steal()">');
    expect(out).not.toContain("onerror");
    expect(out).not.toContain("steal()");
    expect(out).not.toContain("<img");
  });

  test("drops svg with onload payload and its content", () => {
    const out = sanitizeDocxHtml('<p>ok</p><svg onload="steal()"><script>steal()</script></svg>');
    expect(out).toContain("ok");
    expect(out).not.toContain("<svg");
    expect(out).not.toContain("onload");
    expect(out).not.toContain("steal()");
  });

  test("removes nested forms and their inputs", () => {
    const out = sanitizeDocxHtml(
      '<form action="https://evil.example/steal"><input name="x"><button>go</button></form>',
    );
    expect(out).not.toContain("<form");
    expect(out).not.toContain("<input");
    expect(out).not.toContain("<button");
    expect(out).not.toContain("evil.example");
  });

  test("strips uppercase/mixed-case script tags", () => {
    const out = sanitizeDocxHtml("<P>hi</P><ScRiPt>steal()</ScRiPt>");
    expect(out.toLowerCase()).not.toContain("<script");
    expect(out).not.toContain("steal()");
    expect(out).toContain("hi");
  });

  test("rejects data: URLs on anchors", () => {
    const out = sanitizeDocxHtml('<a href="data:text/html,<script>steal()</script>">x</a>');
    expect(out).not.toContain("data:");
    expect(out).not.toContain("steal()");
  });

  test("neutralizes tab-obfuscated javascript: hrefs", () => {
    const out = sanitizeDocxHtml('<a href="jav&#9;ascript:alert(1)">x</a>');
    expect(out.toLowerCase()).not.toContain("javascript:");
    expect(out).not.toContain("alert(1)");
  });

  test("drops srcdoc and other non-allowlisted attributes", () => {
    const out = sanitizeDocxHtml('<div srcdoc="<script>steal()</script>" data-x="y">text</div>');
    expect(out).not.toContain("srcdoc");
    expect(out).not.toContain("data-x");
    expect(out).not.toContain("steal()");
    expect(out).toContain("text");
  });

  test("strips inline style attribute", () => {
    const out = sanitizeDocxHtml('<p style="background:url(javascript:steal())">x</p>');
    expect(out).not.toContain("style");
    expect(out).not.toContain("steal()");
    expect(out).toContain("x");
  });
});

describe("chipifyPlaceholders", () => {
  test("wraps placeholders in chip spans", () => {
    const out = chipifyPlaceholders("Name {{PERSON_1}} and {{EMAIL_2}}.");
    expect(out).toBe(
      'Name <span class="pii-placeholder">{{PERSON_1}}</span> and <span class="pii-placeholder">{{EMAIL_2}}</span>.',
    );
  });

  test("leaves text without placeholders untouched", () => {
    expect(chipifyPlaceholders("plain text")).toBe("plain text");
  });
});
