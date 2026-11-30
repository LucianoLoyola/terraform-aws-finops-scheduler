import { APP_VERSION, RECENT_CHANGES } from "../version";

// Landing page: a welcome to the FinOps Scheduler, plus a small version /
// recent-changes badge pinned to the bottom-right of the content area.
export default function HomePage() {
  return (
    <section className="home">
      <div className="panel home-hero">
        <h2>Welcome to FinOps Scheduler</h2>
        <p>
          Schedule and manually trigger start/stop of your AWS resources to keep
          costs under control. Define recurring rules with flexible schedules and
          time zones, or act on demand — all from one private console.
        </p>
        <p className="muted">
          Today the scheduler manages <strong>EC2</strong> instances. Support for
          ECS, EKS, RDS, and Elastic Beanstalk is on the way.
        </p>
        <div className="home-cta">
          <a className="home-link" href="/instances">
            Go to EC2 instances →
          </a>
        </div>
      </div>

      <div className="version-badge" aria-label="Version and recent changes">
        <div className="version-line">
          <span className="version-label">Version</span>
          <span className="version-value">v{APP_VERSION}</span>
        </div>
        <div className="changes">
          <span className="changes-title">Recent changes</span>
          <ul>
            {RECENT_CHANGES.map((change, i) => (
              <li key={i}>{change}</li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
