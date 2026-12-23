"use client";

import { useState } from "react";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, ErrorState, InlineError, LoadingRows, PageHeader } from "@/components/ui";
import { ApiError, endOtherSessions, endSession, getSessions } from "@/lib/api";
import { agoText, dateTime } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";

export default function AccountPage() {
  const toast = useToast();
  const { me, signOut } = useSession();
  const sessions = useApi(getSessions, []);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const rows = sessions.data ?? [];
  const others = rows.filter((r) => !r.current).length;

  const end = async (key: string, run: () => Promise<{ ended: number }>) => {
    setBusy(key);
    setError(null);
    try {
      const { ended } = await run();
      toast.ok(ended === 1 ? "Signed out one device" : `Signed out ${ended} devices`);
      sessions.reload();
    } catch (e) {
      setError(e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div>
      <PageHeader title="Where you're signed in" subtitle={me.user.name} />
      <div className="max-w-[760px] space-y-4 px-5 py-6 md:px-8">
        <Card
          title="Devices"
          actions={
            others ? (
              <Button size="sm" variant="secondary" loading={busy === "others"} onClick={() => end("others", endOtherSessions)}>
                Sign out everywhere else
              </Button>
            ) : null
          }
        >
          {sessions.error ? (
            <ErrorState error={sessions.error} onRetry={sessions.reload} compact />
          ) : !sessions.data ? (
            <LoadingRows rows={2} />
          ) : (
            <ul className="divide-y divide-line">
              {rows.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2 text-[14px] font-medium">
                      {r.device}
                      {r.current ? <Badge tone="ok">This device</Badge> : null}
                      {r.kind === "token" ? <Badge>Script or assistant</Badge> : null}
                    </div>
                    <div className="mt-0.5 text-[12px] text-fg-muted">
                      {r.company} · last used {agoText(r.last_seen_at)} · signed in {dateTime(r.signed_in_at)}
                    </div>
                  </div>
                  {r.current ? (
                    <Button size="sm" variant="ghost" onClick={signOut}>
                      Sign out
                    </Button>
                  ) : (
                    <Button size="sm" variant="ghost" loading={busy === r.id} onClick={() => end(r.id, () => endSession(r.id))}>
                      Sign out
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
        {error ? <InlineError>{error}</InlineError> : null}
        <p className="text-[13px] text-fg-muted">See a device you don&apos;t know? Sign it out, then choose a new password with &ldquo;Forgot password&rdquo; on the sign-in page. That signs out every device.</p>
      </div>
    </div>
  );
}
