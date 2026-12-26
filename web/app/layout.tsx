import "@fontsource-variable/schibsted-grotesk";
import "@fontsource-variable/funnel-display";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";
import type { Metadata, Viewport } from "next";
import Nav from "@/components/Nav";

export const metadata: Metadata = { title: "NightWatch", description: "An AI on-call engineer that investigates production incidents and waits for a human before it acts." };
export const viewport: Viewport = { themeColor: "#0a1128" };
export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body><Nav />{children}</body></html>;
}
