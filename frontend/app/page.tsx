import Link from "next/link";
import { btnPrimary, btnSecondary, Card } from "@/components/ui";
import { CLASSIFICATIONS, CLASSIFICATION_HELP } from "@/lib/format";
import { ClassificationBadge } from "@/components/ui";

const steps = [
  { n: "1", title: "Add sources", text: "Provide 2 to 5 public web pages or PDF files that discuss the same topic." },
  { n: "2", title: "Run the investigation", text: "We fetch and extract text, pull out checkable claims, and compare them in context." },
  { n: "3", title: "Review the evidence", text: "Every finding links back to the exact excerpt, page and retrieval date. You decide what it means." },
];

export default function Home() {
  return (
    <div className="space-y-12">
      <section className="py-4 sm:py-10">
        <p className="text-sm font-semibold uppercase tracking-wide text-indigo-800">Evidence-first claim comparison</p>
        <h1 className="mt-2 max-w-3xl text-3xl font-bold tracking-tight text-slate-900 sm:text-5xl">
          Find where your sources disagree, and see exactly why.
        </h1>
        <p className="mt-4 max-w-2xl text-lg text-slate-700">
          RealityGap AI compares claims across web pages and PDFs, checks whether they are really
          comparable (same place, version, period and method), and shows the exact source text
          behind every finding. It never declares a claim true or false.
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Link href="/investigations/new" className={btnPrimary}>
            Start an investigation
          </Link>
          <Link href="/investigations" className={btnSecondary}>
            View investigations
          </Link>
        </div>
      </section>

      <section aria-labelledby="how">
        <h2 id="how" className="mb-4 text-xl font-semibold text-slate-900">How it works</h2>
        <ol className="grid gap-4 md:grid-cols-3">
          {steps.map((s) => (
            <li key={s.n}>
              <Card className="h-full">
                <span className="flex h-8 w-8 items-center justify-center rounded-full bg-indigo-700 text-sm font-bold text-white" aria-hidden="true">
                  {s.n}
                </span>
                <h3 className="mt-3 font-semibold text-slate-900">{s.title}</h3>
                <p className="mt-1 text-sm text-slate-700">{s.text}</p>
              </Card>
            </li>
          ))}
        </ol>
      </section>

      <section aria-labelledby="outcomes">
        <h2 id="outcomes" className="mb-4 text-xl font-semibold text-slate-900">What a finding can say</h2>
        <ul className="grid gap-3 md:grid-cols-2">
          {CLASSIFICATIONS.map((c) => (
            <li key={c} className="rounded-lg border border-slate-200 bg-white p-4">
              <ClassificationBadge type={c} />
              <p className="mt-2 text-sm text-slate-700">{CLASSIFICATION_HELP[c]}</p>
            </li>
          ))}
        </ul>
      </section>

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <h2 className="text-lg font-semibold text-slate-900">Supported inputs</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">
            <li>Public web page URLs (http or https)</li>
            <li>Text-based PDF files, up to 20 MB each</li>
            <li>2 to 5 sources per investigation</li>
          </ul>
        </Card>
        <Card>
          <h2 className="text-lg font-semibold text-slate-900">Limitations</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">
            <li>Pages that require a login, or that render only in a browser, may not be readable.</li>
            <li>Scanned PDFs without a text layer are not supported.</li>
            <li>Claim extraction is rule-based and can miss claims or misread context. Always check the excerpt.</li>
            <li>A potential conflict is a prompt for human review, not proof that a source is wrong.</li>
          </ul>
        </Card>
      </div>
    </div>
  );
}
