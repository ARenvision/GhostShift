// Planner context (DDR-19 item 2). It sits above the routed views and outside the epoch-keyed subtree, so
// the draft targets, the open or closed planning panel, the selected start speed, and the remembered Run
// survive a visit to the guide and back. It holds presentation state only. reset() is called after a
// workspace switch, together with queryClient.clear().
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import type { Basis, PlaybackSpeed } from "../api/types";

/** Targets being typed in the create form: strings exactly as typed, keyed by outcome. */
export interface PlannerDraft {
  basis: Basis;
  values: Record<string, string>;
}

export interface PlannerContextValue {
  draft: PlannerDraft | null;
  setDraft: (d: PlannerDraft | null) => void;
  panelOpen: boolean;
  setPanelOpen: (open: boolean) => void;
  speed: PlaybackSpeed;
  setSpeed: (s: PlaybackSpeed) => void;
  rememberedRunId: string | null;
  setRememberedRunId: (id: string | null) => void;
  reset: () => void;
}

export const DEFAULT_START_SPEED: PlaybackSpeed = 500;

const PlannerContext = createContext<PlannerContextValue | null>(null);

export function PlannerProvider({ children }: { children: ReactNode }) {
  const [draft, setDraft] = useState<PlannerDraft | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [speed, setSpeed] = useState<PlaybackSpeed>(DEFAULT_START_SPEED);
  const [rememberedRunId, setRememberedRunId] = useState<string | null>(null);

  const reset = useCallback(() => {
    setDraft(null);
    setPanelOpen(false);
    setSpeed(DEFAULT_START_SPEED);
    setRememberedRunId(null);
  }, []);

  const value = useMemo<PlannerContextValue>(
    () => ({ draft, setDraft, panelOpen, setPanelOpen, speed, setSpeed, rememberedRunId, setRememberedRunId, reset }),
    [draft, panelOpen, speed, rememberedRunId, reset],
  );
  return <PlannerContext.Provider value={value}>{children}</PlannerContext.Provider>;
}

export function usePlanner(): PlannerContextValue {
  const v = useContext(PlannerContext);
  if (!v) throw new Error("usePlanner must be used inside a PlannerProvider.");
  return v;
}
