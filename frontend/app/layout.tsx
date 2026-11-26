import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "RealityGap AI",
    template: "%s | RealityGap AI",
  },
  description:
    "Evidence-first comparison of claims across sources. Surfaces potential conflicts with exact excerpts for human review.",
};

const nav = [
  { href: "/investigations", label: "Investigations" },
  { href: "/settings", label: "Settings" },
];

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2 focus:text-indigo-900"
        >
          Skip to content
        </a>
        <header className="border-b border-slate-200 bg-white">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3">
            <Link
              href="/"
              className="text-lg font-bold tracking-tight text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-700"
            >
              RealityGap <span className="text-indigo-700">AI</span>
            </Link>
            <nav aria-label="Main" className="flex gap-4 text-sm font-medium">
              {nav.map((n) => (
                <Link
                  key={n.href}
                  href={n.href}
                  className="rounded px-1 py-1 text-slate-800 hover:text-indigo-800 hover:underline focus-visible:outline-2 focus-visible:outline-indigo-700"
                >
                  {n.label}
                </Link>
              ))}
            </nav>
          </div>
        </header>
        <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 py-8">
          {children}
        </main>
        <footer className="border-t border-slate-200 bg-white">
          <p className="mx-auto max-w-6xl px-4 py-4 text-xs text-slate-700">
            RealityGap AI compares what sources say. It does not decide what is true. Findings are
            evidence for human review, not verdicts.
          </p>
        </footer>
      </body>
    </html>
  );
}
