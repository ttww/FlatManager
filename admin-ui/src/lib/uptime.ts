import type { UptimeHistory } from "../types";

export function duration(seconds: number) {
  const total = Math.floor(seconds);
  const units = [
    [Math.floor(total / 86400), "d"],
    [Math.floor(total / 3600) % 24, "h"],
    [Math.floor(total / 60) % 60, "m"],
    [total % 60, "s"],
  ] as const;
  return units.filter(([value]) => value).map(([value, unit]) => value + unit).join(" ") || "0s";
}

export function uptimeWindow(history: UptimeHistory, days: number) {
  const end = Date.parse(history.as_of);
  const start = end - days * 86400000;
  const runs = history.runs.map((run, i) => {
    const until = Date.parse(run.reported_at);
    const previous = history.runs[i - 1]?.restart_count;
    const missed = previous != null && run.restart_count != null
      ? Math.max(0, run.restart_count - previous - 1) : 0;
    return {
      kind: "boot" as const, at: until - run.uptime_s * 1000, until, missed,
      reason: run.reset_reason, seconds: run.uptime_s,
    };
  });
  const outages = history.outages.map(outage => ({
    kind: "outage" as const,
    at: Date.parse(outage.offline_at),
    until: outage.recovered_at ? Date.parse(outage.recovered_at) : end,
    ongoing: !outage.recovered_at,
  })).filter(event => event.until >= start && event.at <= end);

  // A run describes controller uptime through its last report, even across a network outage.
  const visible = runs.filter(run => run.until >= start && run.at <= end);
  const max = Math.max(1, ...visible.map(run => run.seconds));
  const unit = max >= 172800 ? 86400 : max >= 3600 ? 3600 : max >= 60 ? 60 : 1;
  const ceiling = Math.ceil(max / (unit * 2)) * unit * 2;
  const offlineMs = outages.reduce((total, event) =>
    total + Math.max(0, Math.min(end, event.until) - Math.max(start, event.at)), 0);
  const events = [...visible.filter(run => run.at >= start), ...outages].sort((a, b) => b.at - a.at);
  return { start, end, ceiling, latest: runs.at(-1), visible, outages, offlineMs, events };
}
