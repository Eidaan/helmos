import Link from "next/link";

export default function NotFound() {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-2 px-6 text-center">
      <div className="text-[15px] font-semibold">Page not found</div>
      <p className="text-[13px] text-fg-muted">There&apos;s nothing at this address.</p>
      <Link href="/" className="mt-2 text-[13px] font-medium text-accent hover:underline">
        Go to the inbox
      </Link>
    </main>
  );
}
