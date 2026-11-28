// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import type { RunEvent } from "../api/types";
import { ConveyorCanvas } from "./ConveyorCanvas";

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const events: RunEvent[] = [
  { seq: 0, time_ticks: 0, phase: "a", kind: "release_inspect", package_id: 1, worker_id: null, interruption_event_id: null, category: null },
  { seq: 1, time_ticks: 1, phase: "a", kind: "defect_detected", package_id: 2, worker_id: null, interruption_event_id: null, category: 4 },
];

let root: Root | null = null;
let host: HTMLDivElement | null = null;

async function mount(reducedMotion: boolean): Promise<HTMLDivElement> {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => {
    root!.render(<ConveyorCanvas events={events} simTime={5} reducedMotion={reducedMotion} />);
  });
  return host;
}

afterEach(async () => {
  await act(async () => root?.unmount());
  host?.remove();
  root = null;
  host = null;
});

describe("ConveyorCanvas", () => {
  it("renders a text alternative with stage counts and a labelled ghost", async () => {
    const el = await mount(false);
    const alt = el.querySelector('[data-testid="conveyor-text-alt"]')!;
    expect(alt.textContent).toContain("Inspected packages: 2");
    expect(alt.textContent).toContain("Accepted packages: 1");
    expect(alt.textContent).toContain("waiting in the correction queue: 1");
    const ghost = el.querySelector('[data-testid="ghost"]')!;
    expect(ghost.getAttribute("data-category")).toBe("4");
    expect(ghost.textContent).toContain("Category 4");
  });

  it("uses step mode under reduced motion and keeps all information", async () => {
    const el = await mount(true);
    expect(el.querySelector('[data-testid="conveyor"]')!.getAttribute("data-reduced-motion")).toBe("true");
    expect(el.querySelector('[data-testid="conveyor-text-alt"]')!.textContent).toContain("Inspected packages: 2");
    expect(el.querySelectorAll('[data-testid="ghost"]')).toHaveLength(1);
  });
});
