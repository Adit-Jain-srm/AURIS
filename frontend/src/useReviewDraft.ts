import { createContext, useContext, useState } from "react";
import type { Comparison, EvidenceRead, PolicyOutcome, QueueItem } from "./api";

interface Draft {
  action: "correct" | "confirm" | "waive" | "comment" | "determine";
  outcome: PolicyOutcome;
  targetId: string;
  candidateId: string;
  evidenceId: string;
  value: string;
  unit: string;
  period: string;
  query: string;
  matches: EvidenceRead[] | null;
  rationale: string;
  busy: boolean;
}

// The workbench owns these drafts. Never persist evidence, queries or rationales to disk or history.
export function useDraftBook() {
  return useState(() => new Map<string, Draft>());
}

export const ReviewDrafts = createContext<ReturnType<typeof useDraftBook> | null>(null);

export function useReviewDraft(item: QueueItem, actor: string, comparison: Comparison | null) {
  const book = useContext(ReviewDrafts);
  if (!book) throw new Error("Review requires a workbench draft provider");
  const [drafts, setDrafts] = book;
  const e = item.exception;
  // A replaced fact or newly evaluated policy needs a fresh human decision.
  const scope = JSON.stringify([
    e.run_id,
    e.id,
    e.status,
    item.current_field_id,
    comparison?.current.map((row) => row.id),
    comparison?.candidates.map((row) => row.id),
    comparison?.policy_test?.evaluated_at,
    comparison?.events.map((event) => event.id),
  ]);
  const key = actor.trim() ? JSON.stringify([scope, actor.trim()]) : scope;
  const initial: Draft = {
    action: e.details?.rule_id ? "determine" : item.current_field_id ? "confirm" : "correct",
    outcome: "conditional",
    targetId: item.current_field_id ?? "",
    candidateId: "",
    evidenceId: "",
    value: "",
    unit: "",
    period: typeof e.details?.period === "string" ? e.details.period : "",
    query: "",
    matches: null,
    rationale: "",
    busy: false,
  };
  function read(entries: Map<string, Draft>) {
    // A reviewer may enter their name after they have started typing.
    return entries.get(key) ?? entries.get(scope) ?? initial;
  }
  function update(changes: Partial<Draft> | null) {
    setDrafts((previous) => {
      const next = new Map(previous);
      if (!previous.has(key)) next.delete(scope);
      if (changes) next.set(key, { ...read(previous), ...changes });
      else next.delete(key);
      return next;
    });
  }
  return { draft: read(drafts), update };
}
