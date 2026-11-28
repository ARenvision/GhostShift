// Committed samples with their arrival wall times (DDR-13). Pure and immutable.

export interface CommittedSample {
  readonly epoch: number;
  readonly sample_id: number;
  readonly clock_ticks: number;
  readonly event_cursor: number;
  readonly state: string;
  readonly speed: number;
  /** Wall-clock arrival time in seconds. */
  readonly arrivedAt: number;
}

export interface SampleStore {
  readonly epoch: number | null;
  readonly samples: readonly CommittedSample[];
}

export function emptySampleStore(): SampleStore {
  return { epoch: null, samples: [] };
}

/**
 * Appends a sample. A sample from an older epoch, or with a sample_id not above the latest of
 * the same epoch, is ignored. A newer epoch starts a fresh list.
 */
export function appendSample(store: SampleStore, sample: CommittedSample): SampleStore {
  if (store.epoch !== null && sample.epoch < store.epoch) return store;
  if (store.epoch === null || sample.epoch > store.epoch) {
    return { epoch: sample.epoch, samples: [sample] };
  }
  const last = store.samples[store.samples.length - 1];
  if (last !== undefined && sample.sample_id <= last.sample_id) return store;
  return { epoch: store.epoch, samples: [...store.samples, sample] };
}

/**
 * Drops samples older than needed to interpolate at wall time `q` (the render-delayed time):
 * keeps the latest sample with arrivedAt <= q and everything after it, and always at least the
 * latest two samples.
 */
export function pruneSamples(store: SampleStore, q: number): SampleStore {
  const { samples } = store;
  let keepFrom = 0;
  for (let i = 0; i < samples.length; i++) {
    if (samples[i]!.arrivedAt <= q) keepFrom = i;
    else break;
  }
  keepFrom = Math.min(keepFrom, Math.max(0, samples.length - 2));
  if (keepFrom === 0) return store;
  return { epoch: store.epoch, samples: samples.slice(keepFrom) };
}
