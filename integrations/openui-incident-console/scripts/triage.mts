/**
 * Run the incident console's agent once from the terminal, without the browser.
 *
 *   npm run triage
 *   npm run triage -- "Draft a status page update for INC-2041"
 *   npm run triage -- --save answer.oui
 *
 * Prints each tool call, checks the answer with the same OpenUI parser the browser uses,
 * and prints token usage and the cost at the model's current list price.
 */
import { writeFileSync } from "node:fs";
import { DEFAULT_BASE_URL, graph, modelId } from "../src/agent";
import { checkAnswer } from "../src/lib/check-answer";

export const DEFAULT_PROMPT = "Triage INC-2041: what broke, who is affected, and what should on-call do next?";

interface Usage {
  input_tokens?: number;
  output_tokens?: number;
}

async function listPrice(model: string): Promise<{ prompt: number; completion: number } | null> {
  try {
    const base = process.env.NEBIUS_BASE_URL || DEFAULT_BASE_URL;
    const response = await fetch(`${base}/models?verbose=true`, {
      headers: { Authorization: `Bearer ${process.env.NEBIUS_API_KEY}` },
    });
    const body = (await response.json()) as { data: { id: string; pricing?: { prompt: string; completion: string } }[] };
    const pricing = body.data.find((m) => m.id === model)?.pricing;
    return pricing ? { prompt: Number(pricing.prompt), completion: Number(pricing.completion) } : null;
  } catch {
    return null;
  }
}

async function main() {
  if (!process.env.NEBIUS_API_KEY) {
    console.error("NEBIUS_API_KEY is not set. Copy env.example to .env and add your key.");
    process.exit(1);
  }
  const args = process.argv.slice(2);
  const saveAt = args.indexOf("--save");
  const savePath = saveAt >= 0 ? args[saveAt + 1] : null;
  const words = saveAt >= 0 ? [...args.slice(0, saveAt), ...args.slice(saveAt + 2)] : args;
  const prompt = words.join(" ") || DEFAULT_PROMPT;

  console.log(`model: ${modelId}`);
  console.log(`prompt: ${prompt}`);
  const started = Date.now();
  const result = await graph.invoke({ messages: [{ role: "user", content: prompt }] });
  const seconds = (Date.now() - started) / 1000;

  let input = 0;
  let output = 0;
  let requests = 0;
  for (const message of result.messages) {
    if (message.type !== "ai") continue;
    requests += 1;
    const usage = (message as { usage_metadata?: Usage }).usage_metadata;
    input += usage?.input_tokens ?? 0;
    output += usage?.output_tokens ?? 0;
    for (const call of (message as { tool_calls?: { name: string; args: unknown }[] }).tool_calls ?? []) {
      console.log(`tool: ${call.name} ${JSON.stringify(call.args)}`);
    }
  }

  const last = result.messages.at(-1);
  const answer = typeof last?.content === "string" ? last.content : JSON.stringify(last?.content ?? "");
  if (savePath) writeFileSync(savePath, answer);

  const report = checkAnswer(answer);
  const components = Object.entries(report.components)
    .sort((a, b) => b[1] - a[1])
    .map(([name, count]) => `${name} x${count}`)
    .join(", ");
  console.log(`answer: ${answer.split("\n").length} lines of OpenUI Lang, ${report.statements} statements`);
  console.log(`components: ${components || "none"}`);
  console.log(`errors: ${report.errors.length ? report.errors.join("; ") : "none"}`);

  const price = await listPrice(modelId);
  const cost = price ? `$${(input * price.prompt + output * price.completion).toFixed(4)} at list price` : "price unavailable";
  console.log(`usage: prompt=${input} completion=${output} requests=${requests} wall=${seconds.toFixed(1)}s cost=${cost}`);
  console.log(report.statements > 0 && report.errors.length === 0 ? "console answer: ok" : "console answer: check errors above");
}

main().catch((error) => {
  console.error(error instanceof Error ? error.message : error);
  process.exit(1);
});
