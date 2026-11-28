import { describe, expect, it } from "vitest";
import { speedStatusText } from "./PlaybackControls";

describe("speedStatusText", () => {
  it("says paused and keeps the selected speed (Requirement 31.12)", () => {
    expect(speedStatusText("paused", 500)).toBe("Paused (500x selected)");
    expect(speedStatusText("running", 500)).toBe("Playing at 500x (Demo)");
    expect(speedStatusText("completed", 8, "Run completed")).toBe("Run completed: playback finished.");
  });
});
