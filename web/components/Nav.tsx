"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";

const PAGES = [["/", "Live"], ["/incidents", "Incidents"], ["/benchmark", "Benchmark"], ["/audit", "Audit log"]];
export function Lantern({ size = 26 }: { size?: number }) {
  return (
    <svg viewBox="0 0 28 28" width={size} height={size} aria-hidden>
      <circle cx="14" cy="3.800" r="2.300" fill="none" stroke="currentColor" strokeWidth="1.800" />
      <path d="M6.500 11.200 14 6l7.500 5.200Z M7.500 22h13v3.500h-13Z" fill="currentColor" />
      <path d="M9.200 11v11M18.800 11v11" stroke="currentColor" strokeWidth="2" />
      <path d="M14 12.400c2.400 2.400 3 3.700 3 5a3 3 0 0 1-6 0c0-1.300.6-2.600 3-5Z" fill="#ffd27a" />
    </svg>);
}
export default function Nav() {
  const path = usePathname();
  return (
    <header className="nav">
      <Link href="/" className="brand"><Lantern />NightWatch</Link>
      <nav>{PAGES.map(([h, l]) => <Link key={h} href={h} aria-current={(h === "/" ? path === h : path.startsWith(h)) ? "page" : undefined}>{l}</Link>)}</nav>
    </header>);
}
