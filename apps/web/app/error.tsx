"use client";

export default function ErrorScreen({ reset }: { error: Error; reset: () => void }) {
  return <div role="alert" className="mx-auto max-w-[520px] px-gutter py-16">
    <h1 className="text-2xl font-semibold">This screen stopped working</h1>
    <p className="mt-2 text-sm text-ink-2">Nothing was verified by this error. Your tables are still loaded unless you reload the page.</p>
    <button type="button" onClick={reset} className="btn btn-primary mt-5">Try again</button>
  </div>;
}
