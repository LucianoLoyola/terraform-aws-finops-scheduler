import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { clearToken } from "../api/client";

// Shell with a top navbar and the routed page rendered via <Outlet/>.
export default function Layout() {
  const navigate = useNavigate();

  function handleLogout() {
    clearToken();
    navigate("/login", { replace: true });
  }

  return (
    <div className="app-shell">
      <header className="navbar">
        <div className="brand">FinOps Scheduler</div>
        <nav className="nav-links">
          <NavLink to="/instances">Instances</NavLink>
          <NavLink to="/rules">Rules</NavLink>
          <NavLink to="/history">History</NavLink>
        </nav>
        <button type="button" className="logout" onClick={handleLogout}>
          Log out
        </button>
      </header>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
