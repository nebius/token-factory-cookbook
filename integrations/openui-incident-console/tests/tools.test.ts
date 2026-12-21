import { describe, expect, it } from "vitest";
import {
  failedRequestsSince,
  getIncident,
  getRecentDeploys,
  getRunbook,
  getServiceMetrics,
  listIncidents,
} from "../src/lib/incidents/tools";

describe("listIncidents", () => {
  it("lists the most severe incident first", () => {
    const result = listIncidents();
    expect(result.incidents.map((i) => i.id)).toEqual(["INC-2041", "INC-2039", "INC-2035"]);
  });

  it("treats 'open' as anything not resolved", () => {
    const result = listIncidents({ status: "open" });
    expect(result.incidents.map((i) => i.id)).toEqual(["INC-2041", "INC-2039"]);
    expect(result.incidents[0].minutes_open).toBe(70);
  });
});

describe("getServiceMetrics", () => {
  it("returns 24 five-minute points with a pre-incident baseline", () => {
    const result = getServiceMetrics({ service: "checkout-api", metric: "p95_latency_ms" });
    if ("error" in result) throw new Error(result.error);
    expect(result.points).toHaveLength(24);
    expect(result.points[0]).toEqual({ time: "09:00", value: 182 });
    expect(result.points[9]).toEqual({ time: "09:45", value: 640 });
    // The baseline stops before the 09:45 sample, when INC-2041 started.
    expect(result.baseline).toBe(181);
    expect(result.peak).toBe(2310);
    expect(result.latest).toBe(1720);
  });

  it("keeps two decimals for error rates", () => {
    const result = getServiceMetrics({ service: "checkout-api", metric: "error_rate_pct" });
    if ("error" in result) throw new Error(result.error);
    expect(result.baseline).toBe(0.23);
    expect(result.unit).toBe("%");
  });

  it("names the valid choices for an unknown service", () => {
    const result = getServiceMetrics({ service: "checkout-db", metric: "p95_latency_ms" });
    expect(result).toHaveProperty("error");
    expect((result as { error: string }).error).toContain("checkout-api");
  });
});

describe("getIncident", () => {
  it("computes impact from the samples and links the deploy that preceded it", () => {
    const result = getIncident({ incident_id: "inc-2041" });
    if ("error" in result) throw new Error(result.error);
    expect(result.impact).toMatchObject({
      failed_requests_since_start: 13653,
      current_error_rate_pct: 3.7,
      peak_error_rate_pct: 6.1,
      current_p95_latency_ms: 1720,
    });
    expect(result.related_deploys).toHaveLength(1);
    expect(result.related_deploys[0]).toMatchObject({ version: "v2.14.0", minutes_before_incident_start: 3 });
    // The first alert fired 6 minutes after the start: they are different moments.
    expect(result.first_alert_at).toBe("2026-12-09T09:51:00Z");
    expect(result.related_deploys[0].config_changes[0]).toEqual({ key: "DB_POOL_MAX", from: "50", to: "10" });
  });

  it("has no metric impact for an incident outside the sample window", () => {
    const result = getIncident({ incident_id: "INC-2035" });
    if ("error" in result) throw new Error(result.error);
    expect(result.impact).toBeNull();
    expect(result.minutes_open).toBe(52);
  });

  it("names known incidents for an unknown ID", () => {
    expect(getIncident({ incident_id: "INC-1" })).toEqual({
      error: "Unknown incident. Known incidents: INC-2041, INC-2039, INC-2035.",
    });
  });

  it("counts failed requests from the first degraded sample", () => {
    expect(failedRequestsSince("checkout-api", "2026-12-09T09:45:00Z")).toBe(13653);
    expect(failedRequestsSince("nope", "2026-12-09T09:45:00Z")).toBeNull();
  });
});

describe("getRecentDeploys and getRunbook", () => {
  it("lists recent deploys newest first", () => {
    const result = getRecentDeploys({ service: "checkout-api", hours: 24 });
    if ("error" in result) throw new Error(result.error);
    expect(result.deploys.map((d) => d.version)).toEqual(["v2.14.0", "v2.13.2"]);
    expect(getRecentDeploys({ hours: 2 })).toMatchObject({ count: 1 });
  });

  it("returns the runbook and its rollback command", () => {
    const result = getRunbook({ service: "checkout-api" });
    if ("error" in result) throw new Error(result.error);
    expect(result.rollback_command).toBe("deployctl rollback checkout-api --to <previous_version>");
    expect(getRunbook({ service: "checkout-db" })).toHaveProperty("error");
  });
});
