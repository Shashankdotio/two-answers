"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { useData } from "../state/dataSession";
import { useDemo } from "../state/demoSession";
import { setSidebarCollapsed } from "../sidebar";
import type { CsvDataset } from "./CsvDatasetPanel";
import { Icon, Logo, type IconName } from "./ui";

const links: { href: string; label: string; icon: IconName }[] = [
  { href: "/demo", label: "Demo", icon: "flask" },
  { href: "/data", label: "My data", icon: "database" },
];

const skipLink = <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2">Skip to content</a>;

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  return pathname === "/" ? <LandingFrame>{children}</LandingFrame> : <WorkspaceFrame pathname={pathname}>{children}</WorkspaceFrame>;
}

function LandingFrame({ children }: { children: ReactNode }) {
  return <div className="home relative isolate min-h-dvh overflow-x-clip">
    {skipLink}
    <div aria-hidden="true" className="home-backdrop absolute inset-x-0 top-0 -z-10 h-[56rem] overflow-hidden">
      <div className="home-plane -top-40 left-[calc(50%-3rem)]" /><div className="home-plane left-[calc(50%+11rem)] top-16" />
    </div>
    <header className="mx-auto flex h-14 max-w-[1200px] items-center px-gutter">
      <Link href="/" aria-label="TwoAnswers home" className="flex h-8 items-center gap-2 rounded-md text-base font-semibold"><Logo />TwoAnswers</Link>
    </header>
    <main id="main" tabIndex={-1}>{children}</main>
  </div>;
}

function WorkspaceFrame({ pathname, children }: { pathname: string; children: ReactNode }) {
  const demo = useDemo();
  const data = useData();
  const inDemo = pathname === "/demo";
  const review = inDemo ? demo.review : data.review;

  return <div className="flex min-h-dvh flex-col md:h-dvh md:flex-row md:overflow-clip">
    {skipLink}
    <aside aria-label="Sidebar" className="flex shrink-0 items-center gap-2 px-3 py-2 transition-[width] duration-200 ease-out md:w-56 md:flex-col md:items-stretch md:gap-0 md:overflow-hidden md:p-2 collapsed:w-12">
      <div className="flex items-center justify-between md:mb-4 md:h-8 collapsed:h-auto collapsed:flex-col collapsed:gap-1">
        <Link href="/" aria-label="TwoAnswers home" title="Home" className="flex h-8 items-center gap-2 whitespace-nowrap rounded-md px-1.5 text-sm font-semibold"><Logo /><span className="hidden sm:inline collapsed:hidden">TwoAnswers</span></Link>
        <SidebarToggle />
      </div>
      <nav aria-label="Workspaces" className="flex gap-0.5 md:flex-col">
        <h2 className="hidden px-2 pb-1 text-2xs font-medium text-ink-3 md:block collapsed:hidden">Workspaces</h2>
        {links.map((link) => {
          const current = pathname === link.href;
          return <Link key={link.href} href={link.href} title={link.label} aria-current={current ? "page" : undefined}
            className={`flex h-8 items-center gap-2 whitespace-nowrap rounded-md px-2 text-sm font-medium transition-colors duration-150 ${current ? "bg-raised text-ink shadow-raised" : "text-ink-2 hover:bg-hover hover:text-ink"}`}>
            <Icon name={link.icon} size={16} className={`hidden sm:block ${current ? "text-accent-ink" : ""}`} /><span className="collapsed:sr-only">{link.label}</span>
            {link.href === "/data" && data.datasets.length > 0 && <span aria-label={`${data.datasets.length} loaded`} className="ml-auto pl-1 text-2xs tabular-nums text-ink-2 collapsed:hidden">{data.datasets.length}</span>}
          </Link>;
        })}
      </nav>
      <TableTree key={pathname} datasets={inDemo ? demo.datasets : data.datasets} profile={(inDemo ? demo : data).dataProfile.data ?? review.plan?.profile} />
    </aside>
    <main id="main" tabIndex={-1} className="relative min-w-0 flex-1 bg-surface md:my-2 md:mr-2 md:overflow-y-auto md:rounded-xl md:shadow-sheet">{children}</main>
  </div>;
}

function SidebarToggle() {
  // The attribute on <html> drives the layout; this state only mirrors it for the button.
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => { setCollapsed(document.documentElement.dataset.sidebar === "collapsed"); }, []);
  const label = collapsed ? "Expand sidebar" : "Collapse sidebar";
  return <button type="button" aria-label={label} title={label} aria-expanded={!collapsed} onClick={() => { setSidebarCollapsed(!collapsed); setCollapsed(!collapsed); }}
    className="btn btn-quiet btn-icon hidden md:inline-flex"><Icon name="sidebar" size={16} /></button>;
}

type TypedProfile = { tables: { name: string; columns: { name: string; type?: string; detected_type?: string }[] }[] };

/** Tables in the active workspace. Column types appear once the backend has profiled them. */
function TableTree({ datasets, profile }: { datasets: CsvDataset[]; profile?: TypedProfile | null }) {
  return <div className="hidden min-h-0 flex-1 flex-col overflow-y-auto pt-6 md:flex collapsed:hidden">
    <h2 className="px-2 pb-1 text-2xs font-medium text-ink-3">Tables</h2>
    {datasets.length === 0 ? <p className="px-2 py-1 text-xs text-ink-3">Tables appear here once data is loaded.</p>
      : datasets.map((dataset) => {
        const types = new Map(profile?.tables.find((table) => table.name === dataset.name)?.columns.map((column) => [column.name, column.detected_type ?? column.type]));
        return <details key={dataset.name} className="group">
          <summary className="flex h-7 cursor-pointer list-none items-center gap-1.5 rounded-md px-2 text-xs text-ink-2 transition-colors duration-150 hover:bg-hover hover:text-ink [&::-webkit-details-marker]:hidden">
            <Icon name="chevron" size={12} className="text-ink-3 transition-transform duration-150 group-open:rotate-90" />
            <span className="min-w-0 truncate font-mono" title={dataset.name}>{dataset.name}</span><span className="ml-auto text-2xs tabular-nums text-ink-3">{dataset.columns.length}</span>
          </summary>
          <ul className="mb-1 ml-[13px] border-l border-line pl-3">{dataset.columns.map((column, index) => <li key={index} className="flex items-baseline justify-between gap-2 py-0.5 pr-2 font-mono text-2xs"><span className="min-w-0 truncate text-ink-2" title={column}>{column}</span><span className="shrink-0 lowercase text-ink-3">{types.get(column) ?? ""}</span></li>)}</ul>
        </details>;
      })}
  </div>;
}
