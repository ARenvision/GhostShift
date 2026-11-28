import { useState } from "react";
import { HashRouter, NavLink, Navigate, Route, Routes } from "react-router-dom";
import { Logo } from "./components/Logo";
import { PlannerProvider } from "./state/plannerContext";
import { GuideView } from "./views/GuideView";
import { History } from "./views/History";
import { ResultsView } from "./views/ResultsView";
import { WarehouseView } from "./views/WarehouseView";

const LINKS = [
  { to: "/warehouse", label: "Warehouse" },
  { to: "/results", label: "Results" },
  { to: "/history", label: "History" },
  { to: "/guide", label: "How to use" },
];

export function AppRoutes() {
  // Bumped after a workspace switch so every routed view remounts without its old state (Requirement 31.9).
  // The planner context sits above this key (DDR-19 item 2), so it is reset explicitly after a switch.
  const [epoch, setEpoch] = useState(0);
  return (
    <PlannerProvider>
      <header className="app-header">
        <h1 className="app-title">
          <Logo size={30} />
          <span>GhostShift</span>
        </h1>
        <nav className="app-nav" aria-label="Views">
          {LINKS.map((l) => (
            <NavLink key={l.to} to={l.to} className={({ isActive }) => (isActive ? "active" : "")}>
              {l.label}
            </NavLink>
          ))}
        </nav>
      </header>
      <main className="app-main" key={epoch}>
        <Routes>
          <Route path="/" element={<Navigate to="/warehouse" replace />} />
          <Route path="/warehouse" element={<WarehouseView onSwitched={() => setEpoch((e) => e + 1)} />} />
          <Route path="/planning" element={<Navigate to="/warehouse" replace />} />
          <Route path="/live" element={<Navigate to="/warehouse" replace />} />
          <Route path="/guide" element={<GuideView onSwitched={() => setEpoch((e) => e + 1)} />} />
          <Route path="/results" element={<ResultsView />} />
          <Route path="/results/:runId" element={<ResultsView />} />
          <Route path="/history" element={<History />} />
          <Route path="*" element={<Navigate to="/warehouse" replace />} />
        </Routes>
      </main>
    </PlannerProvider>
  );
}

/** Hash router: StaticFiles(html=True) has no index fallback for deep links. */
export function App() {
  return (
    <HashRouter>
      <AppRoutes />
    </HashRouter>
  );
}
