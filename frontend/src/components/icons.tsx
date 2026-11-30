// Hand-drawn, monochromatic line icons for the navbar and buttons.
//
// These are ORIGINAL, simple SVGs — deliberately NOT the official AWS
// Architecture / brand icons (those carry licensing and trademark
// restrictions). Each icon is evocative of the service or action it labels
// while staying visually consistent with the others:
//   - 24x24 viewBox, sized to 1em so CSS font-size controls the rendered size
//   - stroke="currentColor" so they inherit the surrounding text color
//   - fill="none" (line-icon style), rounded joins/caps for a soft, sober look
//   - aria-hidden so screen readers rely on the adjacent text label instead
import type { SVGProps } from "react";

type IconProps = SVGProps<SVGSVGElement>;

// Shared attributes keep every icon consistent (weight, caps, sizing).
function Base({ children, ...props }: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="1em"
      height="1em"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...props}
    >
      {children}
    </svg>
  );
}

// Home — a simple house with a roof and a door.
export function HomeIcon(props: IconProps) {
  return (
    <Base {...props}>
      <path d="M4 11 12 4l8 7" />
      <path d="M6 10v9h12v-9" />
      <path d="M10 19v-5h4v5" />
    </Base>
  );
}

// EC2 (compute) — a chip/processor: a square core with leads on every side.
export function Ec2Icon(props: IconProps) {
  return (
    <Base {...props}>
      <rect x="7" y="7" width="10" height="10" rx="1.5" />
      <path d="M10 10.5h4v3h-4z" />
      <path d="M9.5 4v2M14.5 4v2M9.5 18v2M14.5 18v2" />
      <path d="M4 9.5h2M4 14.5h2M18 9.5h2M18 14.5h2" />
    </Base>
  );
}

// Rules (scheduling) — a calendar page with a small clock hint.
export function RulesIcon(props: IconProps) {
  return (
    <Base {...props}>
      <rect x="4" y="5" width="16" height="15" rx="2" />
      <path d="M4 9h16M8 3v4M16 3v4" />
      <path d="M12 12.5v2.5l1.6 1" />
    </Base>
  );
}

// History — a clock with a counter-clockwise "rewind" arrow.
export function HistoryIcon(props: IconProps) {
  return (
    <Base {...props}>
      <path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1" />
      <path d="M5 3v3.5h3.5" />
      <path d="M12 8v4.2l2.8 1.7" />
    </Base>
  );
}

// ECS (containers) — stacked container boxes.
export function EcsIcon(props: IconProps) {
  return (
    <Base {...props}>
      <rect x="4" y="12" width="7" height="7" rx="1" />
      <rect x="13" y="12" width="7" height="7" rx="1" />
      <rect x="8.5" y="4" width="7" height="7" rx="1" />
    </Base>
  );
}

// EKS (kubernetes) — a ship's helm/wheel (Kubernetes' nautical motif).
export function EksIcon(props: IconProps) {
  return (
    <Base {...props}>
      <circle cx="12" cy="12" r="8" />
      <circle cx="12" cy="12" r="2.4" />
      <path d="M12 4v3.6M12 16.4V20M4 12h3.6M16.4 12H20M6.3 6.3l2.6 2.6M15.1 15.1l2.6 2.6M17.7 6.3l-2.6 2.6M8.9 15.1l-2.6 2.6" />
    </Base>
  );
}

// RDS (relational database) — a stacked cylinder.
export function RdsIcon(props: IconProps) {
  return (
    <Base {...props}>
      <ellipse cx="12" cy="6" rx="7" ry="2.6" />
      <path d="M5 6v12c0 1.4 3.1 2.6 7 2.6s7-1.2 7-2.6V6" />
      <path d="M5 12c0 1.4 3.1 2.6 7 2.6s7-1.2 7-2.6" />
    </Base>
  );
}

// Beanstalk (Elastic Beanstalk) — a sprouting leaf/plant.
export function BeanstalkIcon(props: IconProps) {
  return (
    <Base {...props}>
      <path d="M12 21v-8" />
      <path d="M12 13c0-3.3 2.5-5.5 6-5.5-.2 3.4-2.7 5.5-6 5.5Z" />
      <path d="M12 15c0-2.8-2.1-4.7-5-4.7.2 2.9 2.3 4.7 5 4.7Z" />
    </Base>
  );
}

// Log out — a door with an arrow pointing out.
export function LogoutIcon(props: IconProps) {
  return (
    <Base {...props}>
      <path d="M14 4h4a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-4" />
      <path d="M10 8l-4 4 4 4" />
      <path d="M6 12h9" />
    </Base>
  );
}
