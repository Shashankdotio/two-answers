import Link from "next/link";

export default function NotFound() {
  return <div className="mx-auto max-w-[520px] px-gutter py-16">
    <h1 className="text-2xl font-semibold">Page not found</h1>
    <p className="mt-2 text-sm text-ink-2">That address does not exist here.</p>
    <Link href="/" className="btn btn-primary mt-5">Go to the start page</Link>
  </div>;
}
