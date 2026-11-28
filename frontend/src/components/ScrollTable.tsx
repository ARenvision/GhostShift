// Requirements 18.1, 18.2 (DDR-6): a data table scrolls horizontally inside its own container,
// so a wide table never makes the page scroll sideways. Focusable so keyboard users can scroll it.
import type { ReactNode } from "react";

export function ScrollTable({ children }: { children: ReactNode }) {
  return (
    <div className="table-scroll" tabIndex={0}>
      {children}
    </div>
  );
}

export default ScrollTable;
