import { tool } from "@langchain/core/tools";
import { ChatOpenAI } from "@langchain/openai";
import { createAgent } from "langchain";
import { z } from "zod";
import { getIncident, getRecentDeploys, getRunbook, getServiceMetrics, listIncidents } from "./lib/incidents/tools";
import { buildSystemPrompt } from "./prompt";

export const DEFAULT_BASE_URL = "https://api.tokenfactory.nebius.com/v1";
export const DEFAULT_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017";

const json = (value: unknown) => JSON.stringify(value);

export const tools = [
  tool(async ({ status }) => json(listIncidents({ status })), {
    name: "list_incidents",
    description: "List incidents with severity, status, service, owner team and minutes open, most severe first.",
    schema: z.object({
      status: z
        .enum(["open", "investigating", "mitigated", "resolved"])
        .optional()
        .describe("Filter: 'open' means anything not resolved. Omit for all incidents."),
    }),
  }),
  tool(async ({ incident_id }) => json(getIncident({ incident_id })), {
    name: "get_incident",
    description:
      "Get one incident: summary, timeline, customer impact computed from metrics, and deploys to the same service in the 2 hours before it started.",
    schema: z.object({ incident_id: z.string().describe("Incident ID, e.g. INC-2041.") }),
  }),
  tool(async ({ service, metric }) => json(getServiceMetrics({ service, metric })), {
    name: "get_service_metrics",
    description:
      "Get a service metric as 24 five-minute points from 09:00 to 10:55 UTC, with the pre-incident baseline, the peak and the latest value.",
    schema: z.object({
      service: z.string().describe("Service name, e.g. checkout-api."),
      metric: z.enum(["p95_latency_ms", "error_rate_pct", "requests_per_min"]),
    }),
  }),
  tool(async ({ service, hours }) => json(getRecentDeploys({ service, hours })), {
    name: "get_recent_deploys",
    description: "List deploys with version, team, summary, config changes and the version before it, newest first.",
    schema: z.object({
      service: z.string().optional().describe("Only this service. Omit for every service."),
      hours: z.number().int().min(1).max(168).optional().describe("Look back this many hours from now. Default 24."),
    }),
  }),
  tool(async ({ service }) => json(getRunbook({ service })), {
    name: "get_runbook",
    description: "Get a service's runbook: ordered steps, the rollback command and who to escalate to.",
    schema: z.object({ service: z.string().describe("Service name, e.g. checkout-api.") }),
  }),
];

export const modelId = process.env.NEBIUS_MODEL || DEFAULT_MODEL;

const model = new ChatOpenAI({
  model: modelId,
  apiKey: process.env.NEBIUS_API_KEY,
  streaming: true,
  // Token Factory serves Chat Completions, not the Responses API.
  useResponsesApi: false,
  configuration: { baseURL: process.env.NEBIUS_BASE_URL || DEFAULT_BASE_URL },
});

/**
 * A LangGraph agent, run in-process by the /api/chat route and by scripts/triage.mts.
 * LangGraph runs the tool loop; the system prompt tells the model which OpenUI
 * components it may answer with.
 */
export const graph = createAgent({
  model,
  tools,
  systemPrompt: buildSystemPrompt(),
});
