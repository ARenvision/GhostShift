// Requirements 10.16, 16.13: stale forecast banner. The banner does not own Start;
// the Planning view uses `startDisabledReason` to disable it.

export interface StalenessBannerProps {
  stale: boolean;
  onRefresh: () => void;
  refreshing: boolean;
}

/** Returns why Start is disabled, or null when Start is allowed. */
export function startDisabledReason(stale: boolean, activeRun: boolean | string | null | undefined): string | null {
  if (activeRun) {
    return typeof activeRun === "string"
      ? `An Active_Run already exists (${activeRun}).`
      : "An Active_Run already exists.";
  }
  if (stale) {
    return "The forecast is out of date. Refresh the forecast before starting.";
  }
  return null;
}

export function StalenessBanner({ stale, onRefresh, refreshing }: StalenessBannerProps) {
  if (!stale) return null;
  return (
    <div className="staleness-banner" role="alert">
      <p>
        This forecast is out of date because the configuration, the window length, or the
        comparable runs have changed. Start is disabled until the forecast is refreshed.
      </p>
      <button type="button" onClick={onRefresh} disabled={refreshing}>
        {refreshing ? "Refreshing forecast…" : "Refresh forecast"}
      </button>
    </div>
  );
}

export default StalenessBanner;
