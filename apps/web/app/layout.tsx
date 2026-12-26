import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { Analytics } from "@vercel/analytics/next";
import { AppShell } from "./components/AppShell";
import { DataProvider } from "./state/dataSession";
import { DemoProvider } from "./state/demoSession";
import { bootScript } from "./sidebar";
import "./globals.css";

const inter = localFont({ src: "./fonts/Inter-latin-var.woff2", weight: "400 600", variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title: "TwoAnswers — SQL verification workspace",
  description: "Check SQL against explicit business rules with an independent, deterministic engine.",
};

// Dark before the stylesheet arrives, and for the browser's own bars and controls.
export const viewport: Viewport = { colorScheme: "dark", themeColor: "#06141b" };

// Sessions live above the routes, so moving between Demo and My data keeps both intact.
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={inter.variable} suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: bootScript }} /></head>
      <body>
        <DemoProvider>
          <DataProvider>
            <AppShell>{children}</AppShell>
          </DataProvider>
        </DemoProvider>
        <Analytics />
      </body>
    </html>
  );
}
