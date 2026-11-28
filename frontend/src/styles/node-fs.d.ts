// Minimal typing for the one Node call used by layout.test.ts (no @types/node dependency).
declare module "node:fs" {
  export function readFileSync(path: string, encoding: "utf8"): string;
}
