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
  const { running, config } = useStore();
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
        <span className="ml-auto flex min-w-0 items-center gap-4 text-sm">
          {running && path !== "/" && <span className="text-muted">Analysis running…</span>}
          {config?.accounts &&
            (config.user ? (
              <Link href="/account" title={config.user.email} className="max-w-48 truncate py-3 text-muted hover:text-ink">
                {config.user.email}
              </Link>
            ) : (
              <Link href="/login" className="py-3 font-medium text-accent">Log in</Link>
            ))}
        </span>
      </nav>
    </header>
  );
}
