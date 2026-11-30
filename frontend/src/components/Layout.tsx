import type { ComponentType, SVGProps } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { clearToken } from "../api/client";
import {
  BeanstalkIcon,
  Ec2Icon,
  EcsIcon,
  EksIcon,
  HistoryIcon,
  HomeIcon,
  LogoutIcon,
  RdsIcon,
  RulesIcon,
} from "./icons";

type IconType = ComponentType<SVGProps<SVGSVGElement>>;

// Active navigation targets, each paired with an original line icon that
// evokes the underlying AWS service (EC2 = compute chip, Rules = calendar,
// History = clock-with-rewind) or a generic concept (Home = house).
const NAV_ITEMS: { to: string; label: string; Icon: IconType }[] = [
  { to: "/home", label: "Home", Icon: HomeIcon },
  { to: "/instances", label: "Instances", Icon: Ec2Icon },
  { to: "/rules", label: "Rules", Icon: RulesIcon },
  { to: "/history", label: "History", Icon: HistoryIcon },
];

// Compute services that are planned but not yet implemented. They appear in the
// navbar greyed out and non-interactive so operators can see the roadmap. Each
// is mapped to an evocative icon (containers, helm, database, sprout).
const DISABLED_SERVICES: { label: string; Icon: IconType }[] = [
  { label: "ECS", Icon: EcsIcon },
  { label: "EKS", Icon: EksIcon },
  { label: "RDS", Icon: RdsIcon },
  { label: "Beanstalk", Icon: BeanstalkIcon },
];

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
          {NAV_ITEMS.map(({ to, label, Icon }) => (
            <NavLink key={to} to={to}>
              <Icon className="nav-icon" />
              <span>{label}</span>
            </NavLink>
          ))}
          {/* Planned services: shown but disabled (not yet supported). */}
          {DISABLED_SERVICES.map(({ label, Icon }) => (
            <span
              key={label}
              className="nav-disabled"
              aria-disabled="true"
              title="Coming soon"
            >
              <Icon className="nav-icon" />
              <span>{label}</span>
            </span>
          ))}
        </nav>
        <button type="button" className="logout" onClick={handleLogout}>
          <LogoutIcon className="nav-icon" />
          <span>Log out</span>
        </button>
      </header>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
