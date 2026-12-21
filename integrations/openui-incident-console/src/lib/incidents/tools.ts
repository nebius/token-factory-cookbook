/**
 * Read-only queries over the sample on-call data. Each function backs one agent tool
 * and returns plain JSON, or `{ error }` with the valid choices so the model can retry.
 * Nothing here calls the network, so the tests run without a key.
 */
import {
  AS_OF,
  DEPLOYS,
  INCIDENTS,
  RUNBOOKS,
  SAMPLE_START,
  SAMPLE_STEP_MINUTES,
  SERIES,
  SERVICES,
  type IncidentStatus,
  type MetricName,
} from "./data";

export const METRICS: Record<MetricName, string> = {
  p95_latency_ms: "ms",
  error_rate_pct: "%",
  requests_per_min: "requests/min",
};

const SEVERITY_ORDER = ["SEV-1", "SEV-2", "SEV-3", "SEV-4"];
const MINUTE = 60_000;

type ErrorResult = { error: string };

function minutesBetween(from: string, to: string): number {
  return Math.round((Date.parse(to) - Date.parse(from)) / MINUTE);
}

/** Sample times as epoch milliseconds. Compare times as numbers, never as ISO strings. */
function sampleTimes(): number[] {
  const start = Date.parse(SAMPLE_START);
  return Array.from({ length: 24 }, (_, i) => start + i * SAMPLE_STEP_MINUTES * MINUTE);
}

function hhmm(ms: number): string {
  return new Date(ms).toISOString().slice(11, 16);
}

function round(value: number, decimals: number): number {
  const scale = 10 ** decimals;
  return Math.round(value * scale) / scale;
}

function mean(values: number[]): number {
  return values.reduce((sum, v) => sum + v, 0) / values.length;
}

export function listIncidents({ status }: { status?: IncidentStatus | "open" } = {}) {
  const rows = INCIDENTS.filter((incident) => {
    if (!status) return true;
    if (status === "open") return incident.status !== "resolved";
    return incident.status === status;
  })
    .sort(
      (a, b) =>
        SEVERITY_ORDER.indexOf(a.severity) - SEVERITY_ORDER.indexOf(b.severity) ||
        Date.parse(b.started_at) - Date.parse(a.started_at),
    )
    .map((incident) => ({
      id: incident.id,
      title: incident.title,
      severity: incident.severity,
      status: incident.status,
      service: incident.service,
      owner_team: incident.owner_team,
      started_at: incident.started_at,
      minutes_open: minutesBetween(incident.started_at, incident.resolved_at ?? AS_OF),
    }));
  return { as_of: AS_OF, count: rows.length, incidents: rows };
}

export function getServiceMetrics({ service, metric }: { service: string; metric: MetricName }) {
  const series = SERIES[service]?.[metric];
  if (!series) {
    return {
      error: `Unknown service or metric. Services: ${SERVICES.join(", ")}. Metrics: ${Object.keys(METRICS).join(", ")}.`,
    } satisfies ErrorResult;
  }
  const times = sampleTimes();
  const decimals = metric === "error_rate_pct" ? 2 : 0;
  const incident = INCIDENTS.find((i) => i.service === service && Date.parse(i.started_at) >= times[0]);
  const baselineEnd = incident ? times.findIndex((t) => t >= Date.parse(incident.started_at)) : series.length;
  const baseline = series.slice(0, Math.max(baselineEnd, 1));
  return {
    service,
    metric,
    unit: METRICS[metric],
    step_minutes: SAMPLE_STEP_MINUTES,
    as_of: AS_OF,
    points: series.map((value, i) => ({ time: hhmm(times[i]), value })),
    baseline: round(mean(baseline), decimals),
    peak: Math.max(...series),
    latest: series[series.length - 1],
  };
}

export function getRecentDeploys({ service, hours = 24 }: { service?: string; hours?: number } = {}) {
  if (service && !SERVICES.includes(service as (typeof SERVICES)[number])) {
    return { error: `Unknown service. Services: ${SERVICES.join(", ")}.` } satisfies ErrorResult;
  }
  const since = Date.parse(AS_OF) - hours * 60 * MINUTE;
  const deploys = DEPLOYS.filter((d) => (!service || d.service === service) && Date.parse(d.at) >= since).sort(
    (a, b) => Date.parse(b.at) - Date.parse(a.at),
  );
  return { as_of: AS_OF, hours, count: deploys.length, deploys };
}

/** Failed requests from the incident start to AS_OF, from the 5-minute error-rate and traffic samples. */
export function failedRequestsSince(service: string, startedAt: string): number | null {
  const series = SERIES[service];
  if (!series) return null;
  const times = sampleTimes();
  const start = Date.parse(startedAt);
  let failed = 0;
  times.forEach((t, i) => {
    if (t >= start) {
      failed += (series.error_rate_pct[i] / 100) * series.requests_per_min[i] * SAMPLE_STEP_MINUTES;
    }
  });
  return Math.round(failed);
}

export function getIncident({ incident_id }: { incident_id: string }) {
  const id = incident_id.trim().toUpperCase();
  const incident = INCIDENTS.find((i) => i.id === id);
  if (!incident) {
    return { error: `Unknown incident. Known incidents: ${INCIDENTS.map((i) => i.id).join(", ")}.` } satisfies ErrorResult;
  }
  const windowStart = Date.parse(incident.started_at) - 2 * 60 * MINUTE;
  const related = DEPLOYS.filter(
    (d) =>
      d.service === incident.service &&
      Date.parse(d.at) >= windowStart &&
      Date.parse(d.at) <= Date.parse(incident.started_at),
  ).map((d) => ({ ...d, minutes_before_incident_start: minutesBetween(d.at, incident.started_at) }));
  const firstAlert = incident.timeline.find((event) => event.kind === "alert");

  const inWindow = Date.parse(incident.started_at) >= Date.parse(SAMPLE_START);
  const series = SERIES[incident.service];
  const impact =
    inWindow && series
      ? {
          failed_requests_since_start: failedRequestsSince(incident.service, incident.started_at),
          current_error_rate_pct: series.error_rate_pct.at(-1),
          current_p95_latency_ms: series.p95_latency_ms.at(-1),
          peak_error_rate_pct: Math.max(...series.error_rate_pct),
          peak_p95_latency_ms: Math.max(...series.p95_latency_ms),
          slo_target_pct: incident.slo_target_pct,
        }
      : null;

  return {
    ...incident,
    as_of: AS_OF,
    minutes_open: minutesBetween(incident.started_at, incident.resolved_at ?? AS_OF),
    first_alert_at: firstAlert?.at ?? null,
    impact,
    related_deploys: related,
  };
}

export function getRunbook({ service }: { service: string }) {
  const runbook = RUNBOOKS.find((r) => r.service === service);
  if (!runbook) {
    return { error: `No runbook for ${service}. Runbooks exist for: ${RUNBOOKS.map((r) => r.service).join(", ")}.` } satisfies ErrorResult;
  }
  return runbook;
}
