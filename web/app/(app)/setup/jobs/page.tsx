"use client";

import { useState } from "react";
import { errorText, reportChange, SetupTabs } from "@/components/config";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, EmptyState, ErrorState, InlineError, LoadingRows, PageHeader, Tabs, type Tone } from "@/components/ui";
import { cancelJob, getJobs, retryJob } from "@/lib/api";
import { agoText, dateTime, humanize } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { BackgroundJob, JobStatus } from "@/lib/types";

const STATUS: Record<JobStatus, { label: string; tone: Tone }> = {
  queued: { label: "Waiting", tone: "info" },
  running: { label: "Running", tone: "accent" },
  done: { label: "Done", tone: "ok" },
  failed: { label: "Failed", tone: "danger" },
  cancelled: { label: "Called off", tone: "neutral" },
};

function when(j: BackgroundJob): string {
  if (j.status === "queued" && j.attempts > 0) return `tries again ${dateTime(j.run_at)}`;
  if (j.finished_at) return agoText(j.finished_at);
  return `asked for ${agoText(j.created_at)}`;
}

export default function JobsPage() {
  const toast = useToast();
  const { can } = useSession();
  const [filter, setFilter] = useState<"failed" | "all">("failed");
  const list = useApi(() => getJobs(filter === "failed" ? "failed" : undefined), [filter]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const failed = list.data?.counts.failed ?? 0;

  const act = async (j: BackgroundJob, run: typeof retryJob, title: string) => {
    setBusy(j.id);
    setError(null);
    try {
      reportChange(toast, await run(j.id), { title });
      list.reload();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div>
      <PageHeader title="Settings">
        <SetupTabs className="mt-4 -mb-1" />
      </PageHeader>
      <div className="max-w-[900px] space-y-4 px-5 py-6 md:px-8">
        <Card
          title="Background jobs"
          actions={
            <Tabs
              value={filter}
              onChange={setFilter}
              tabs={[
                { value: "failed", label: failed ? `Failed (${failed})` : "Failed" },
                { value: "all", label: "All" },
              ]}
            />
          }
        >
          {list.error ? (
            <ErrorState error={list.error} onRetry={list.reload} compact />
          ) : !list.data ? (
            <LoadingRows rows={3} />
          ) : list.data.jobs.length === 0 ? (
            <EmptyState title={filter === "failed" ? "Nothing has failed" : "No jobs yet"} hint="Work Helmos does by itself, such as the daily agent run, shows up here." />
          ) : (
            <ul className="divide-y divide-line">
              {list.data.jobs.map((j) => (
                <li key={j.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 px-4 py-3">
                  <div className="min-w-0 flex-1 basis-[240px]">
                    <div className="flex flex-wrap items-center gap-2 text-[14px] font-medium">
                      {j.label}
                      {j.agent ? <span className="font-normal text-fg-muted">{humanize(j.agent)}</span> : null}
                      <Badge tone={STATUS[j.status].tone}>{STATUS[j.status].label}</Badge>
                    </div>
                    <div className="mt-0.5 text-[12px] text-fg-muted">
                      {when(j)}
                      {j.attempts > 1 || j.status === "failed" ? ` · tried ${j.attempts} of ${j.max_attempts} times` : ""}
                    </div>
                    {j.last_error ? <div className="mt-1 text-[12px] break-words text-danger">{j.last_error}</div> : null}
                  </div>
                  {j.status === "failed" && can("jobs.retry") ? (
                    <div className="flex gap-1">
                      <Button size="sm" variant="secondary" loading={busy === j.id} onClick={() => act(j, retryJob, "It will run again in a moment")}>
                        Try again
                      </Button>
                      <Button size="sm" variant="ghost" disabled={busy === j.id} onClick={() => act(j, cancelJob, "Set aside")}>
                        Set aside
                      </Button>
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </Card>
        {error ? <InlineError>{error}</InlineError> : null}
        <p className="text-[13px] text-fg-muted">A job that fails is tried again by itself, with longer pauses each time. It lands here only when that didn&apos;t help. Nothing it started is left half done.</p>
      </div>
    </div>
  );
}
