"use client";

import clsx from "clsx";
import { CircleAlert, CircleCheck, CircleX } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { getKeyControls } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { ControlStatus } from "@/lib/types";
import { Card, LoadingRows } from "./ui";

const ICON: Record<ControlStatus, { icon: typeof CircleCheck; cls: string }> = {
  ok: { icon: CircleCheck, cls: "text-ok" },
  attention: { icon: CircleAlert, cls: "text-warn" },
  fail: { icon: CircleX, cls: "text-danger" },
};

/** The key controls an auditor asks about, each with where it stands now. */
export function KeyControlsCard() {
  const controls = useApi(getKeyControls, []);
  const [all, setAll] = useState(false);
  const d = controls.data;
  const rows = d ? (all ? d.rows : d.rows.filter((r) => r.status !== "ok")) : [];
  return (
    <Card
      title={
        <span className="flex items-baseline gap-2">
          Key controls
          {d ? (
            <span className="text-[12px] font-normal text-fg-subtle">
              {d.ok} in order{d.attention ? `, ${d.attention} to look at` : ""}
              {d.fail ? `, ${d.fail} failing` : ""}
            </span>
          ) : null}
        </span>
      }
      actions={
        d ? (
          <button type="button" className="text-[12px] text-fg-subtle underline decoration-line-strong underline-offset-2 hover:text-fg" onClick={() => setAll(!all)}>
            {all ? "Only what needs a look" : `Show all ${d.rows.length}`}
          </button>
        ) : null
      }
    >
      {!d ? (
        controls.error ? (
          <div className="px-4 py-3 text-[13px] text-fg-muted">Key controls could not be loaded.</div>
        ) : (
          <LoadingRows rows={3} />
        )
      ) : !rows.length ? (
        <div className="px-4 py-3 text-[13px] text-ok">Every key control is in order.</div>
      ) : (
        <ul className="divide-y divide-line">
          {rows.map((r) => {
            const I = ICON[r.status];
            return (
              <li key={r.id}>
                <Link href={r.href} className="flex items-start gap-3 px-4 py-2.5 text-[13px] hover:bg-bg-subtle">
                  <I.icon className={clsx("mt-0.5 size-4 shrink-0", I.cls)} />
                  <span className="min-w-0 flex-1">
                    <span>{r.name}</span>
                    <span className="block text-[12px] text-fg-subtle">
                      {r.area} · {r.detail}
                    </span>
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
