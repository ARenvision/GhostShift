// Presentation-only twin of ghostshift.engine.units (Requirement 26, DDR-8).
// This is the only frontend file allowed to hold tick conversion literals.
// Operational results come from the Backend; this module only formats ticks.

export const TICKS_PER_SECOND = 10;
export const TICKS_PER_MINUTE = 600;
export const TICKS_PER_HOUR = 36_000;
export const SHIFT_TICKS = 288_000;
export const SHIFT_SECONDS = 28_800;
export const IDEAL_LINE_TICKS = 240_000;

/** Label required wherever labor figures are shown (Requirement 26). */
export const LABOR_LABEL = "modeled assigned employee-hours";

export function ticksToSeconds(ticks: number): number {
  return ticks / TICKS_PER_SECOND;
}

export function ticksToMinutes(ticks: number): number {
  return ticks / TICKS_PER_MINUTE;
}

/** Employee-ticks to modeled assigned employee-hours. */
export function employeeTicksToHours(employeeTicks: number): number {
  return employeeTicks / TICKS_PER_HOUR;
}

export function secondsToTicks(seconds: number): number {
  return Math.round(seconds * TICKS_PER_SECOND);
}

export function minutesToTicks(minutes: number): number {
  return Math.round(minutes * TICKS_PER_MINUTE);
}

function pad2(n: number): string {
  return n < 0 || n > 9 ? String(n) : `0${n}`;
}

/** Formats a tick count as H:MM:SS (whole seconds, rounded down). */
export function formatDuration(ticks: number): string {
  const t = Math.floor(Math.max(0, ticks));
  const hours = Math.floor(t / TICKS_PER_HOUR);
  const minutes = Math.floor((t % TICKS_PER_HOUR) / TICKS_PER_MINUTE);
  const seconds = Math.floor((t % TICKS_PER_MINUTE) / TICKS_PER_SECOND);
  return `${hours}:${pad2(minutes)}:${pad2(seconds)}`;
}

/** Display text for a labor figure, for example "13.33 modeled assigned employee-hours". */
export function formatEmployeeHours(hours: number, digits = 2): string {
  return `${hours.toFixed(digits)} ${LABOR_LABEL}`;
}

/** A backend exact fraction (`{numerator, denominator}`) as a number, for display only. */
export function fractionToNumber(f: { numerator: number; denominator: number }): number {
  return f.denominator === 0 ? 0 : f.numerator / f.denominator;
}

/** Display text for a backend minutes fraction, for example "480.0". */
export function formatMinutes(f: { numerator: number; denominator: number }, digits = 1): string {
  return fractionToNumber(f).toFixed(digits);
}

/** Display text for a backend hours fraction, for example "13.33 modeled assigned employee-hours". */
export function formatHoursFraction(f: { numerator: number; denominator: number }, digits = 2): string {
  return formatEmployeeHours(fractionToNumber(f), digits);
}

/** Display text for a backend ratio fraction as a percentage, for example "93.3%". */
export function formatPercent(f: { numerator: number; denominator: number }, digits = 1): string {
  return `${(fractionToNumber(f) * 100).toFixed(digits)}%`;
}
