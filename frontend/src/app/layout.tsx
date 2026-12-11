import type { Metadata } from "next";
import Link from "next/link";
import { BarChart3, Scale, ShieldCheck } from "lucide-react";
import "./globals.css";

export const metadata: Metadata = {
  title: "AutoSafety Intelligence — U.S. Automotive Safety RAG",
  description:
    "Plain-language U.S. automotive safety assistant grounded in NHTSA Recalls, ODI Investigations, Manufacturer TSBs, Consumer Complaints, and OBD-II DTCs.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-slate-50 text-slate-900 antialiased">
        <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur print:hidden">
          <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3 sm:px-6">
            <Link
              href="/"
              className="flex items-center gap-2.5 text-slate-900 transition-opacity hover:opacity-90"
            >
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-white shadow-sm">
                <ShieldCheck className="h-5 w-5" />
              </div>
              <div>
                <div className="text-sm font-bold leading-tight tracking-tight">
                  AutoSafety Intelligence
                </div>
                <div className="text-[11px] text-slate-500">
                  NHTSA Recalls · TSBs · OBD-II · VIN Lookup
                </div>
              </div>
            </Link>

            <nav className="flex items-center gap-2">
              <Link
                href="/"
                className="rounded-lg px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100 hover:text-slate-900"
              >
                Safety Chat
              </Link>
              <Link
                href="/compare"
                className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50/70 px-3 py-1.5 text-xs font-medium text-blue-800 transition-colors hover:bg-blue-100 hover:text-blue-950"
              >
                <Scale className="h-3.5 w-3.5 text-blue-600" />
                Compare Vehicles
              </Link>
              <Link
                href="/admin"
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 hover:text-slate-900"
              >
                <BarChart3 className="h-3.5 w-3.5 text-slate-500" />
                Admin Metrics
              </Link>
            </nav>
          </div>
        </header>

        <main className="mx-auto max-w-5xl px-4 py-6 sm:px-6">{children}</main>
      </body>
    </html>
  );
}
