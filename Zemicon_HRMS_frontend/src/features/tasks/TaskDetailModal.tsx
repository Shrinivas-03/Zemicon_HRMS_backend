"use client";

import { useState } from "react";
import { X, Send, Link as LinkIcon, MessageSquare, Shield, Clock } from "lucide-react";
import { Task, TaskStatus } from "@/types/task";
import { PriorityBadge, StatusBadge, HiddenBadge } from "./TaskBadges";

type TaskDetailModalProps = {
  isOpen: boolean;
  onClose: () => void;
  task: Task | null;
  onStatusClick: (status: TaskStatus) => void;
  onAddComment: (comment: string) => Promise<void>;
  currentUserId?: string;
  currentRole: string;
};

export function TaskDetailModal({
  isOpen,
  onClose,
  task,
  onStatusClick,
  onAddComment,
  currentRole,
}: TaskDetailModalProps) {
  const [commentText, setCommentText] = useState("");
  const [submitting, setSubmitting] = useState(false);

  if (!isOpen || !task) return null;

  const handlePostComment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!commentText.trim()) return;
    try {
      setSubmitting(true);
      await onAddComment(commentText.trim());
      setCommentText("");
    } finally {
      setSubmitting(false);
    }
  };

  const statusOptions: TaskStatus[] = ["New", "In Progress", "Blocked", "Done"];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-[#15102d]/50 backdrop-blur-sm overflow-y-auto">
      <div className="relative w-full max-w-3xl rounded-2xl bg-white p-6 shadow-2xl border border-brand-border my-6">
        {/* Header */}
        <div className="flex items-start justify-between pb-4 border-b border-brand-border">
          <div className="space-y-1">
            <div className="flex items-center gap-2 flex-wrap">
              <PriorityBadge priority={task.priority} />
              <StatusBadge status={task.status} />
              {task.is_hidden && <HiddenBadge />}
            </div>
            <h2 className="text-xl font-bold text-brand-ink mt-2">{task.title}</h2>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 text-brand-muted hover:text-brand-ink rounded-lg hover:bg-slate-100"
          >
            <X size={18} />
          </button>
        </div>

        {/* Content Body */}
        <div className="mt-5 grid grid-cols-1 md:grid-cols-3 gap-6 text-xs">
          {/* Main Info */}
          <div className="md:col-span-2 space-y-5">
            {/* Description */}
            <div>
              <h4 className="font-semibold text-brand-ink mb-1 uppercase tracking-wider text-[11px] text-brand-muted">
                Task Description
              </h4>
              <p className="text-brand-ink text-xs whitespace-pre-wrap leading-relaxed bg-slate-50/70 p-3.5 rounded-xl border border-slate-200/60">
                {task.description || "No specific details provided."}
              </p>
            </div>

            {/* Blocker alert if blocked */}
            {task.status === "Blocked" && task.blocker_reason && (
              <div className="p-3.5 bg-rose-50 border border-rose-200 rounded-xl">
                <p className="font-semibold text-rose-800 flex items-center gap-1.5">
                  <Shield size={14} /> Active Blocker:
                </p>
                <p className="text-rose-700 mt-1">{task.blocker_reason}</p>
              </div>
            )}

            {/* Completion Result if Done */}
            {task.status === "Done" && (
              <div className="p-3.5 bg-emerald-50 border border-emerald-200 rounded-xl space-y-2">
                <p className="font-semibold text-emerald-900">Task Completion Record</p>
                <div>
                  <span className="font-medium text-emerald-800">Completion Note: </span>
                  <span className="text-emerald-950">{task.completion_note || "N/A"}</span>
                </div>
                <div>
                  <span className="font-medium text-emerald-800">Result / Outcome: </span>
                  <span className="text-emerald-950">{task.completion_result || "N/A"}</span>
                </div>
              </div>
            )}

            {/* Evidence Links */}
            {task.links && task.links.length > 0 && (
              <div>
                <h4 className="font-semibold text-brand-ink mb-2 uppercase tracking-wider text-[11px] text-brand-muted flex items-center gap-1.5">
                  <LinkIcon size={13} className="text-brand-indigo" />
                  Evidence & References
                </h4>
                <div className="space-y-1.5">
                  {task.links.map((link) => (
                    <a
                      key={link.id}
                      href={link.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center gap-2 p-2.5 rounded-xl border border-brand-border bg-slate-50/50 hover:bg-white hover:border-brand-indigo text-brand-indigo font-medium transition"
                    >
                      <LinkIcon size={13} />
                      <span className="truncate">{link.title}</span>
                    </a>
                  ))}
                </div>
              </div>
            )}

            {/* Progress / Activity Stream */}
            <div className="border-t border-brand-border pt-4">
              <h4 className="font-semibold text-brand-ink mb-3 uppercase tracking-wider text-[11px] text-brand-muted flex items-center gap-1.5">
                <MessageSquare size={13} /> Activity & Updates
              </h4>
              <div className="space-y-3 max-h-56 overflow-y-auto pr-1">
                {task.updates && task.updates.length > 0 ? (
                  task.updates.map((up) => (
                    <div key={up.id} className="p-2.5 rounded-xl bg-slate-50 border border-slate-200/80">
                      <div className="flex items-center justify-between text-[11px] text-brand-muted mb-1">
                        <span className="font-semibold text-brand-ink">{up.user_name}</span>
                        <span>{new Date(up.created_at).toLocaleString()}</span>
                      </div>
                      <p className="text-brand-ink text-xs">{up.comment}</p>
                    </div>
                  ))
                ) : (
                  <p className="text-brand-muted italic">No progress updates logged yet.</p>
                )}
              </div>

              {/* Add Comment Form */}
              <form onSubmit={handlePostComment} className="mt-3 flex gap-2">
                <input
                  type="text"
                  placeholder="Post progress update or note..."
                  value={commentText}
                  onChange={(e) => setCommentText(e.target.value)}
                  className="flex-1 px-3 py-2 rounded-xl border border-brand-border text-xs focus:outline-none focus:border-brand-indigo"
                />
                <button
                  type="submit"
                  disabled={submitting || !commentText.trim()}
                  className="brand-gradient px-4 py-2 rounded-xl text-white font-semibold flex items-center gap-1.5 disabled:opacity-50"
                >
                  <Send size={13} /> Post
                </button>
              </form>
            </div>
          </div>

          {/* Sidebar / Meta Details */}
          <div className="space-y-4 border-l border-brand-border pl-6">
            <div>
              <p className="text-[11px] text-brand-muted uppercase font-semibold">Change Status</p>
              <div className="grid grid-cols-2 gap-1.5 mt-2">
                {statusOptions.map((opt) => (
                  <button
                    key={opt}
                    onClick={() => onStatusClick(opt)}
                    className={`px-2 py-1.5 rounded-lg text-xs font-semibold border transition ${
                      task.status === opt
                        ? "bg-brand-indigo text-white border-brand-indigo"
                        : "bg-white text-slate-700 border-brand-border hover:bg-slate-50"
                    }`}
                  >
                    {opt}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-3 pt-3 border-t border-brand-border">
              <div>
                <p className="text-[11px] text-brand-muted uppercase font-semibold">Assigned To</p>
                <p className="font-semibold text-brand-ink mt-0.5">{task.assigned_to_name}</p>
              </div>

              <div>
                <p className="text-[11px] text-brand-muted uppercase font-semibold">Assigned By</p>
                <p className="font-semibold text-brand-ink mt-0.5">{task.assigned_by_name}</p>
              </div>

              <div>
                <p className="text-[11px] text-brand-muted uppercase font-semibold">Start Date</p>
                <p className="text-brand-ink mt-0.5">{task.start_date || "Not set"}</p>
              </div>

              <div>
                <p className="text-[11px] text-brand-muted uppercase font-semibold">Due Date</p>
                <p className="text-brand-ink mt-0.5 font-semibold text-rose-600">
                  {task.due_date || "Not set"}
                </p>
              </div>

              <div>
                <p className="text-[11px] text-brand-muted uppercase font-semibold">Visibility</p>
                <p className="text-brand-ink mt-0.5">
                  {task.is_hidden ? "Restricted (Hidden)" : "Public (Workspace)"}
                </p>
              </div>

              <div className="pt-2 text-[10px] text-brand-muted flex items-center gap-1">
                <Clock size={11} /> Created: {new Date(task.created_at).toLocaleDateString()}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

