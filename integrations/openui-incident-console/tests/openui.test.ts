import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { checkAnswer } from "../src/lib/check-answer";
import { INCIDENT_RULES, buildSystemPrompt } from "../src/prompt";

describe("system prompt", () => {
  const prompt = buildSystemPrompt();

  it("lists the OpenUI components the console relies on", () => {
    for (const name of ["Chart", "Table", "Badge", "Code", "Form", "TextArea"]) {
      expect(prompt).toContain(name);
    }
  });

  it("includes the incident rules after the library's own rules", () => {
    for (const rule of INCIDENT_RULES) expect(prompt).toContain(rule);
  });
});

describe("checkAnswer", () => {
  it("accepts a recorded triage answer with no validation errors", () => {
    const raw = readFileSync(new URL("./fixtures/inc-2041-answer.oui.txt", import.meta.url), "utf8");
    const report = checkAnswer(raw);
    expect(report.errors).toEqual([]);
    expect(report.incomplete).toBe(false);
    expect(report.components.Chart).toBeGreaterThanOrEqual(1);
    expect(report.components.Table).toBeGreaterThanOrEqual(1);
    expect(report.components.Code).toBe(1);
  });

  it("reports a component the library does not have", () => {
    const report = checkAnswer('root = Col([Title("x"), Sparkline([1, 2, 3])])');
    expect(report.errors.join(" ")).toContain("unknown-component");
  });
});
