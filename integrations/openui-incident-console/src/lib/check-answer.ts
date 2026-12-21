import { createParser, parseMessage, type LibraryJSONSchema } from "@openuidev/lang-core";
import librarySpec from "../generated/spec.json";

export interface AnswerReport {
  statements: number;
  components: Record<string, number>;
  errors: string[];
  warnings: string[];
  incomplete: boolean;
  unresolved: string[];
}

function collect(value: unknown, counts: Record<string, number>): void {
  if (Array.isArray(value)) {
    value.forEach((item) => collect(item, counts));
    return;
  }
  if (value && typeof value === "object") {
    const node = value as { type?: string; typeName?: string; props?: unknown };
    if (node.type === "element" && node.typeName) {
      counts[node.typeName] = (counts[node.typeName] ?? 0) + 1;
      collect(node.props, counts);
      return;
    }
    Object.values(value).forEach((item) => collect(item, counts));
  }
}

/**
 * Parse a finished model answer the way the browser does and report what it would render:
 * which components, and any validation errors the renderer would drop or tolerate.
 */
export function checkAnswer(raw: string): AnswerReport {
  const parser = createParser(librarySpec.schema as unknown as LibraryJSONSchema, librarySpec.root);
  const result = parser.parse(parseMessage(raw).content);
  const components: Record<string, number> = {};
  collect(result.root, components);
  const describe = (e: { code: string; component: string; path: string }) => `${e.code} ${e.component}${e.path}`;
  return {
    statements: result.meta.statementCount,
    components,
    errors: result.meta.errors.filter((e) => e.severity !== "warning").map(describe),
    warnings: result.meta.errors.filter((e) => e.severity === "warning").map(describe),
    incomplete: result.meta.incomplete,
    unresolved: result.meta.unresolved,
  };
}
