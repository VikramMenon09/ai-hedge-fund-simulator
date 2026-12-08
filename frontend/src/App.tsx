import { NavLink, Route, Routes, Link } from "react-router-dom";
import { api, API_BASE, USE_FIXTURES } from "./api/client";
import { useAsync } from "./lib/hooks";
import Overview from "./pages/Overview";
import NewBacktest from "./pages/NewBacktest";
import RunResult from "./pages/RunResult";
import Runs from "./pages/Runs";
import DataPage from "./pages/DataPage";
import SettingsPage from "./pages/SettingsPage";

function BackendStatus() {
  const h = useAsync(() => api.health(), []);
  if (h.loading) return <span className="status"><span className="dot" aria-hidden="true" /> checking backend…</span>;
  if (h.error) {
    return (
      <span className="status" role="status">
        <span className="dot dot-down" aria-hidden="true" /> backend unreachable
        <button type="button" className="btn btn-sm" onClick={h.reload}>Retry</button>
      </span>
    );
  }
  return (
    <span className="status" role="status" title={`${API_BASE}`}>
      <span className="dot dot-ok" aria-hidden="true" /> backend ok{h.data?.version ? <span className="hide-sm"> · v{h.data.version}</span> : null}
    </span>
  );
}

export default function App() {
  return (
    <>
      <a href="#main" className="sr-only">Skip to content</a>
      {USE_FIXTURES && (
        <div className="banner-fixture" role="note">
          SYNTHETIC FIXTURE DATA (layout testing only, not from the backend)
        </div>
      )}
      <header className="topbar">
        <div className="topbar-in">
          <Link to="/" className="brand">AI Hedge Fund <span>Simulator</span></Link>
          <nav className="nav" aria-label="Main">
            <NavLink to="/" end>Overview</NavLink>
            <NavLink to="/backtest">New backtest</NavLink>
            <NavLink to="/runs">History</NavLink>
            <NavLink to="/data">Data</NavLink>
            <NavLink to="/settings">Settings</NavLink>
          </nav>
          <BackendStatus />
        </div>
      </header>
      <main id="main" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/backtest" element={<NewBacktest />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/runs/:id" element={<RunResult />} />
          <Route path="/data" element={<DataPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<div className="state">Page not found. <Link to="/">Go to overview</Link>.</div>} />
        </Routes>
      </main>
      <footer>Simulation for learning. Not investment advice. No real trade is ever placed.</footer>
    </>
  );
}
