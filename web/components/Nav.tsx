"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useStore } from "@/lib/store";

const LINKS = [
  ["/", "Analyze"],
  ["/tracker", "Tracker"],
  ["/insights", "Insights"],
] as const;

export default function Nav() {
  const path = usePathname();
  const { running } = useStore();
  return (
    <header className="border-b border-line bg-surface">
      <nav className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 px-4">
        <span className="py-3 text-lg font-bold">JobPilot</span>
        {LINKS.map(([href, label]) => (
          <Link
            key={href}
            href={href}
            aria-current={path === href ? "page" : undefined}
            className="border-b-2 border-transparent py-3 text-muted hover:text-ink aria-[current=page]:border-accent aria-[current=page]:text-ink"
          >
            {label}
          </Link>
        ))}
        {running && path !== "/" && <span className="ml-auto text-sm text-muted">Analysis running…</span>}
      </nav>
    </header>
  );
}
