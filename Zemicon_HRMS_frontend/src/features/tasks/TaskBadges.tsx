import { TaskPriority, TaskStatus } from "@/types/task";
import { AlertCircle, CheckCircle2, Clock, EyeOff, ShieldAlert } from "lucide-react";

export function PriorityBadge({ priority }: { priority: TaskPriority }) {
  const styles: Record<TaskPriority, string> = {
    Low: "bg-slate-100 text-slate-700 border-slate-200",
    Medium: "bg-blue-50 text-blue-700 border-blue-200",
    High: "bg-amber-50 text-amber-700 border-amber-200",
    Urgent: "bg-rose-50 text-rose-700 border-rose-200 font-semibold",
  };

  return (
    <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${styles[priority]}`}>
      {priority === "Urgent" && <ShieldAlert size={12} className="text-rose-600" />}
      {priority}
    </span>
  );
}

export function StatusBadge({ status }: { status: TaskStatus }) {
  const styles: Record<TaskStatus, { bg: string; icon: any }> = {
    New: { bg: "bg-indigo-50 text-indigo-700 border-indigo-200", icon: Clock },
    "In Progress": { bg: "bg-sky-50 text-sky-700 border-sky-200", icon: Clock },
    Blocked: { bg: "bg-rose-50 text-rose-700 border-rose-200", icon: AlertCircle },
    Done: { bg: "bg-emerald-50 text-emerald-700 border-emerald-200", icon: CheckCircle2 },
  };

  const config = styles[status] || styles.New;
  const Icon = config.icon;

  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${config.bg}`}>
      <Icon size={12} />
      {status}
    </span>
  );
}

export function HiddenBadge() {
  return (
    <span
      title="Restricted visibility: visible only to creator, assignee, leads, and admins"
      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-medium bg-purple-50 text-purple-700 border border-purple-200"
    >
      <EyeOff size={11} />
      Hidden
    </span>
  );
}

