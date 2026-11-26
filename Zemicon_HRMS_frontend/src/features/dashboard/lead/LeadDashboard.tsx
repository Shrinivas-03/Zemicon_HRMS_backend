import { BellRing, CheckSquare2, ClipboardCheck, UsersRound } from "lucide-react";
import { ActivityFeed, type ActivityItem } from "@/components/shared/ActivityFeed";
import { DashboardCard } from "@/components/shared/DashboardCard";
import { PageHeader } from "@/components/shared/PageHeader";

const metrics = [
  {
    label: "Total team members",
    value: "18",
    detail: "Across 3 project groups",
    icon: UsersRound,
    tone: "indigo" as const,
  },
  {
    label: "Pending leave approvals",
    value: "4",
    detail: "Needs your review",
    icon: ClipboardCheck,
    tone: "purple" as const,
  },
  {
    label: "Active team tasks",
    value: "12",
    detail: "3 due this week",
    icon: CheckSquare2,
    tone: "teal" as const,
  },
  {
    label: "Attendance alerts",
    value: "2",
    detail: "For today’s shift",
    icon: BellRing,
    tone: "magenta" as const,
  },
];

const teamActivities: ActivityItem[] = [
  {
    initials: "NT",
    name: "Noah Turner",
    description: "marked the research brief as complete.",
    time: "20 minutes ago",
    tone: "teal",
  },
  {
    initials: "SP",
    name: "Sofia Patel",
    description: "requested leave for December 4–5.",
    time: "55 minutes ago",
    tone: "purple",
  },
  {
    initials: "LB",
    name: "Liam Brooks",
    description: "checked in later than scheduled.",
    time: "1 hour ago",
    tone: "magenta",
  },
  {
    initials: "EP",
    name: "Emma Park",
    description: "shared notes from the weekly planning meeting.",
    time: "2 hours ago",
    tone: "indigo",
  },
];

export function LeadDashboard() {
  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Lead dashboard"
        title="Your team at a glance"
        description="Keep track of team requests, attendance notices, and active work."
      />

      <section aria-label="Team metrics" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {metrics.map((metric) => (
          <DashboardCard key={metric.label} {...metric} />
        ))}
      </section>

      <section className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.55fr)_minmax(320px,1fr)]">
        <div className="rounded-2xl border border-brand-border bg-white p-6 shadow-[0_4px_16px_-4px_rgba(48,37,169,0.06)] sm:p-8">
          <div className="flex items-start justify-between gap-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-brand-purple">
                Team pulse
              </p>
              <h2 className="mt-2 text-xl font-semibold tracking-tight text-brand-ink">
                Good work moves forward together.
              </h2>
              <p className="mt-2 max-w-lg text-sm leading-6 text-brand-muted">
                Your team has 12 active tasks and 4 requests waiting for review.
              </p>
            </div>
            <div className="hidden size-14 shrink-0 items-center justify-center rounded-2xl bg-[#f4eafa] text-brand-purple sm:flex">
              <UsersRound aria-hidden="true" size={25} strokeWidth={1.7} />
            </div>
          </div>
          <div className="mt-7 grid grid-cols-2 gap-3 sm:grid-cols-3">
            <div className="rounded-xl bg-[#f8f7fc] p-4">
              <p className="text-2xl font-semibold text-brand-ink">15</p>
              <p className="mt-1 text-xs leading-5 text-brand-muted">Members present</p>
            </div>
            <div className="rounded-xl bg-[#f8f7fc] p-4">
              <p className="text-2xl font-semibold text-brand-ink">3</p>
              <p className="mt-1 text-xs leading-5 text-brand-muted">Tasks due this week</p>
            </div>
            <div className="col-span-2 rounded-xl bg-[#f8f7fc] p-4 sm:col-span-1">
              <p className="text-2xl font-semibold text-brand-ink">84%</p>
              <p className="mt-1 text-xs leading-5 text-brand-muted">Weekly task progress</p>
            </div>
          </div>
        </div>
        <ActivityFeed
          title="Team activities"
          description="Recent updates from your team."
          items={teamActivities}
        />
      </section>
    </div>
  );
}
