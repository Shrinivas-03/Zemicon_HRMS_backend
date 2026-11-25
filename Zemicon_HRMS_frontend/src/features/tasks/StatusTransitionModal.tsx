"use client";

import { useState } from "react";
import { X, AlertCircle, CheckCircle2 } from "lucide-react";
import { Task, TaskStatus } from "@/types/task";

type StatusTransitionModalProps = {
  isOpen: boolean;
  onClose: () => void;
  task: Task | null;
  targetStatus: TaskStatus;
  onConfirm: (data: {
    status: TaskStatus;
    blocker_reason?: string;
    completion_note?: string;
    completion_result?: string;
  }) => Promise<void>;
};

export function StatusTransitionModal({
  isOpen,
  onClose,
  task,
  targetStatus,
  onConfirm,
}: StatusTransitionModalProps) {
  const [blockerReason, setBlockerReason] = useState("");
  const [completionNote, setCompletionNote] = useState("");
  const [completionResult, setCompletionResult] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (!isOpen || !task) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (targetStatus === "Blocked" && !blockerReason.trim()) {
      setError("Please describe the issue or blocker preventing progress.");
      return;
    }

    if (targetStatus === "Done") {
      if (!completionNote.trim()) {
        setError("Mandatory completion note is required (what was completed).");
        return;
      }
      if (!completionResult.trim()) {
        setError("Mandatory resulting outcome/deliverable description is required.");
        return;
      }
    }

    try {
      setSubmitting(true);
      await onConfirm({
        status: targetStatus,
        blocker_reason: targetStatus === "Blocked" ? blockerReason.trim() : undefined,
        completion_note: targetStatus === "Done" ? completionNote.trim() : undefined,
        completion_result: targetStatus === "Done" ? completionResult.trim() : undefined,
      });
      onClose();
    } catch (err: any) {
      setError(err?.message || "Failed to update status");
    } finally {
      setSubmitting(false);
    }
  };

  const isDone = targetStatus === "Done";
  const isBlocked = targetStatus === "Blocked";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-[#15102d]/50 backdrop-blur-sm">
      <div className="relative w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl border border-brand-border">
        <div className="flex items-center justify-between pb-3 border-b border-brand-border">
          <div className="flex items-center gap-2">
            {isDone ? (
              <CheckCircle2 className="text-emerald-600" size={20} />
            ) : isBlocked ? (
              <AlertCircle className="text-rose-600" size={20} />
            ) : null}
            <h3 className="text-base font-bold text-brand-ink">
              Change Status to &quot;{targetStatus}&quot;
            </h3>
          </div>
          <button
            onClick={onClose}
            className="p-1 text-brand-muted hover:text-brand-ink rounded-lg hover:bg-slate-100"
          >
            <X size={16} />
          </button>
        </div>

        <p className="mt-2 text-xs text-brand-muted">
          Updating status for: <strong className="text-brand-ink font-semibold">{task.title}</strong>
        </p>

        {error && (
          <div className="mt-3 p-3 bg-rose-50 border border-rose-200 text-rose-700 text-xs rounded-xl">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-4 space-y-4 text-xs">
          {isBlocked && (
            <div>
              <label className="block font-semibold text-rose-700 mb-1">
                Issue or Blocker Details <span className="text-rose-500">*</span>
              </label>
              <textarea
                rows={3}
                required
                value={blockerReason}
                onChange={(e) => setBlockerReason(e.target.value)}
                placeholder="Describe what is blocking this task (dependencies, waiting on approval, technical obstacle)..."
                className="w-full px-3 py-2 rounded-xl border border-rose-200 bg-rose-50/30 text-xs text-brand-ink focus:outline-none focus:border-rose-400"
              />
            </div>
          )}

          {isDone && (
            <>
              <div>
                <label className="block font-semibold text-emerald-800 mb-1">
                  Completion Note (What was completed) <span className="text-rose-500">*</span>
                </label>
                <textarea
                  rows={2}
                  required
                  value={completionNote}
                  onChange={(e) => setCompletionNote(e.target.value)}
                  placeholder="Summarize the work executed to complete this task..."
                  className="w-full px-3 py-2 rounded-xl border border-emerald-200 bg-emerald-50/30 text-xs text-brand-ink focus:outline-none focus:border-emerald-400"
                />
              </div>

              <div>
                <label className="block font-semibold text-emerald-800 mb-1">
                  Resulting Outcome & Impact <span className="text-rose-500">*</span>
                </label>
                <textarea
                  rows={2}
                  required
                  value={completionResult}
                  onChange={(e) => setCompletionResult(e.target.value)}
                  placeholder="e.g., Deployed to staging, PR merged, test coverage reached 90%..."
                  className="w-full px-3 py-2 rounded-xl border border-emerald-200 bg-emerald-50/30 text-xs text-brand-ink focus:outline-none focus:border-emerald-400"
                />
              </div>
            </>
          )}

          {!isDone && !isBlocked && (
            <p className="text-xs text-brand-ink">
              Are you sure you want to transition this task to <strong>{targetStatus}</strong>?
            </p>
          )}

          <div className="flex items-center justify-end gap-3 pt-3 border-t border-brand-border">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl border border-brand-border text-brand-ink font-semibold hover:bg-slate-50 transition"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className={`px-4 py-2 rounded-xl text-white font-semibold transition disabled:opacity-50 ${
                isDone
                  ? "bg-emerald-600 hover:bg-emerald-700 shadow-md shadow-emerald-500/20"
                  : isBlocked
                  ? "bg-rose-600 hover:bg-rose-700 shadow-md shadow-rose-500/20"
                  : "brand-gradient"
              }`}
            >
              {submitting ? "Updating..." : `Confirm ${targetStatus}`}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

