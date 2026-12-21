/**
 * Sample on-call data for a fictional storefront, frozen at 10:55 UTC on 2026-12-09.
 *
 * Every number the console shows comes from here through a tool call, so the model
 * never has to invent a metric. Replace this module with calls to your own alerting,
 * metrics and deploy APIs to point the console at real systems.
 */

export const AS_OF = "2026-12-09T10:55:00Z";

/** Metric samples run every 5 minutes from 09:00 to 10:55 UTC: 24 points. */
export const SAMPLE_START = "2026-12-09T09:00:00Z";
export const SAMPLE_STEP_MINUTES = 5;

export type Severity = "SEV-1" | "SEV-2" | "SEV-3" | "SEV-4";
export type IncidentStatus = "investigating" | "mitigated" | "resolved";
export type MetricName = "p95_latency_ms" | "error_rate_pct" | "requests_per_min";

export interface TimelineEvent {
  at: string;
  kind: "deploy" | "alert" | "log" | "action" | "status";
  text: string;
}

export interface Incident {
  id: string;
  title: string;
  severity: Severity;
  status: IncidentStatus;
  service: string;
  started_at: string;
  resolved_at: string | null;
  owner_team: string;
  regions: string[];
  summary: string;
  slo_target_pct: number;
  timeline: TimelineEvent[];
}

export interface ConfigChange {
  key: string;
  from: string;
  to: string;
}

export interface Deploy {
  id: string;
  service: string;
  version: string;
  at: string;
  team: string;
  summary: string;
  config_changes: ConfigChange[];
  previous_version: string;
}

export interface Runbook {
  service: string;
  title: string;
  steps: string[];
  rollback_command: string;
  escalation: string;
}

export const SERVICES = [
  "checkout-api",
  "payments-gateway",
  "inventory-service",
  "search-api",
  "auth-service",
] as const;

export const INCIDENTS: Incident[] = [
  {
    id: "INC-2041",
    title: "Checkout failures and high latency after a checkout-api deploy",
    severity: "SEV-2",
    status: "investigating",
    service: "checkout-api",
    started_at: "2026-12-09T09:45:00Z",
    resolved_at: null,
    owner_team: "checkout-platform",
    regions: ["eu-west", "us-east"],
    summary:
      "checkout-api p95 latency rose from about 180 ms to over 2 s and the 5xx rate passed 6%. Scaling out at 10:18 helped but did not clear it.",
    slo_target_pct: 99.9,
    timeline: [
      { at: "2026-12-09T09:42:00Z", kind: "deploy", text: "checkout-api v2.14.0 rollout started (pipeline ci-4471)" },
      { at: "2026-12-09T09:44:00Z", kind: "deploy", text: "checkout-api v2.14.0 on 100% of pods" },
      { at: "2026-12-09T09:51:00Z", kind: "alert", text: "checkout-api p95 latency above 1,000 ms for 5 minutes" },
      { at: "2026-12-09T09:53:00Z", kind: "alert", text: "checkout-api 5xx rate above 2% for 5 minutes" },
      {
        at: "2026-12-09T09:58:00Z",
        kind: "log",
        text: "New top error: TimeoutError: could not acquire a connection from the pool within 5000 ms",
      },
      { at: "2026-12-09T10:04:00Z", kind: "status", text: "Declared SEV-2 and paged checkout-platform on-call" },
      { at: "2026-12-09T10:18:00Z", kind: "action", text: "Scaled checkout-api from 12 to 20 pods" },
      { at: "2026-12-09T10:22:00Z", kind: "status", text: "5xx rate down to 3.8%, still far above the 0.1% SLO budget" },
    ],
  },
  {
    id: "INC-2039",
    title: "Slow search results in eu-west after a cache node restart",
    severity: "SEV-3",
    status: "mitigated",
    service: "search-api",
    started_at: "2026-12-09T08:20:00Z",
    resolved_at: null,
    owner_team: "discovery",
    regions: ["eu-west"],
    summary: "A cache node restarted with a cold cache. Warming it brought p95 back under 400 ms; the team is watching it.",
    slo_target_pct: 99.5,
    timeline: [
      { at: "2026-12-09T08:20:00Z", kind: "alert", text: "search-api eu-west p95 latency above 800 ms" },
      { at: "2026-12-09T08:31:00Z", kind: "action", text: "Started cache warm-up job on search-cache-eu-3" },
      { at: "2026-12-09T08:55:00Z", kind: "status", text: "Latency back under 400 ms; marked mitigated" },
    ],
  },
  {
    id: "INC-2035",
    title: "Token refresh errors for some mobile clients",
    severity: "SEV-4",
    status: "resolved",
    service: "auth-service",
    started_at: "2026-12-07T14:10:00Z",
    resolved_at: "2026-12-07T15:02:00Z",
    owner_team: "identity",
    regions: ["us-east"],
    summary: "An expired intermediate certificate on one edge pool broke token refresh for older mobile clients.",
    slo_target_pct: 99.9,
    timeline: [
      { at: "2026-12-07T14:10:00Z", kind: "alert", text: "auth-service refresh errors above 0.5% on edge pool b" },
      { at: "2026-12-07T14:48:00Z", kind: "action", text: "Replaced the intermediate certificate on edge pool b" },
      { at: "2026-12-07T15:02:00Z", kind: "status", text: "Error rate back to baseline; resolved" },
    ],
  },
];

export const DEPLOYS: Deploy[] = [
  {
    id: "ci-4471",
    service: "checkout-api",
    version: "v2.14.0",
    at: "2026-12-09T09:42:00Z",
    team: "checkout-platform",
    summary: "Move order writes to the new connection pooler",
    config_changes: [
      { key: "DB_POOL_MAX", from: "50", to: "10" },
      { key: "ORDER_WRITE_PATH", from: "legacy", to: "pooled" },
    ],
    previous_version: "v2.13.2",
  },
  {
    id: "ci-4462",
    service: "payments-gateway",
    version: "v5.2.1",
    at: "2026-12-09T08:10:00Z",
    team: "payments",
    summary: "Rotate the TLS certificate for the card processor link",
    config_changes: [],
    previous_version: "v5.2.0",
  },
  {
    id: "ci-4455",
    service: "search-api",
    version: "v1.31.0",
    at: "2026-12-08T22:30:00Z",
    team: "discovery",
    summary: "Add typo tolerance to product search",
    config_changes: [],
    previous_version: "v1.30.4",
  },
  {
    id: "ci-4449",
    service: "checkout-api",
    version: "v2.13.2",
    at: "2026-12-08T16:05:00Z",
    team: "checkout-platform",
    summary: "Fix currency rounding on gift cards",
    config_changes: [],
    previous_version: "v2.13.1",
  },
];

export const RUNBOOKS: Runbook[] = [
  {
    service: "checkout-api",
    title: "checkout-api: high latency or 5xx",
    steps: [
      "Check deploys to checkout-api in the last 2 hours. If one lines up with the start of the incident, roll it back first and investigate after.",
      "Check database pool saturation on the checkout-db dashboard. Pool timeouts in the logs mean the service is starved of connections.",
      "Scaling out pods is a stopgap: it adds pool capacity per pod but loads the database harder.",
      "Confirm payments-gateway is healthy before blaming checkout; escalate to payments if its error rate is above 1%.",
      "For SEV-2, post a status page update at least every 30 minutes until resolved.",
    ],
    rollback_command: "deployctl rollback checkout-api --to <previous_version>",
    escalation: "payments on-call if payments-gateway 5xx is above 1%; database on-call if pool timeouts continue after rollback",
  },
  {
    service: "search-api",
    title: "search-api: slow results",
    steps: [
      "Check cache hit rate per region. A cold cache after a node restart is the usual cause.",
      "Run the cache warm-up job for the affected node.",
      "If p95 stays above 800 ms for 30 minutes after warm-up, roll back the latest search-api deploy.",
    ],
    rollback_command: "deployctl rollback search-api --to <previous_version>",
    escalation: "discovery on-call",
  },
];

/** 24 five-minute samples, 09:00 to 10:55 UTC. checkout-api degrades from 09:45. */
const CHECKOUT_SERIES: Record<MetricName, number[]> = {
  p95_latency_ms: [
    182, 178, 185, 180, 176, 183, 179, 181, 184, 640, 1210, 1880, 2150, 2240, 2310, 2280, 1720, 1650, 1690, 1710,
    1680, 1730, 1700, 1720,
  ],
  error_rate_pct: [
    0.2, 0.3, 0.2, 0.2, 0.3, 0.2, 0.2, 0.3, 0.2, 1.1, 2.9, 4.6, 5.4, 5.8, 6.1, 5.9, 3.8, 3.5, 3.6, 3.7, 3.5, 3.8, 3.6,
    3.7,
  ],
  requests_per_min: [
    4180, 4220, 4250, 4310, 4290, 4330, 4360, 4380, 4400, 4420, 4390, 4410, 4450, 4470, 4440, 4460, 4480, 4500, 4490,
    4510, 4530, 4520, 4550, 4540,
  ],
};

/** A repeating wobble so healthy services do not draw as perfectly flat lines. */
const WOBBLE = [0, 3, -2, 4, -1, 2, -3, 1];

function healthy(base: number, spread: number, decimals = 0): number[] {
  const scale = 10 ** decimals;
  return Array.from({ length: 24 }, (_, i) => Math.round((base + (WOBBLE[i % WOBBLE.length] * spread) / 4) * scale) / scale);
}

export const SERIES: Record<string, Record<MetricName, number[]>> = {
  "checkout-api": CHECKOUT_SERIES,
  "payments-gateway": {
    p95_latency_ms: healthy(240, 8),
    error_rate_pct: healthy(0.1, 0.04, 2),
    requests_per_min: healthy(3900, 40),
  },
  "inventory-service": {
    p95_latency_ms: healthy(95, 4),
    error_rate_pct: healthy(0.05, 0.02, 2),
    requests_per_min: healthy(7200, 60),
  },
  "search-api": {
    p95_latency_ms: healthy(310, 12),
    error_rate_pct: healthy(0.1, 0.04, 2),
    requests_per_min: healthy(9800, 90),
  },
  "auth-service": {
    p95_latency_ms: healthy(60, 3),
    error_rate_pct: healthy(0.02, 0.01, 2),
    requests_per_min: healthy(12500, 100),
  },
};
