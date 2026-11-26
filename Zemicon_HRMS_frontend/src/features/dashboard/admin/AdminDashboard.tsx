import { Activity, ClipboardCheck, Clock4, Users } from "lucide-react";
import { ActivityFeed, type ActivityItem } from "@/components/shared/ActivityFeed";
import { DashboardCard } from "@/components/shared/DashboardCard";
import { PageHeader } from "@/components/shared/PageHeader";

const metrics = [
  {
    label: "Total employees",
    value: "248",
    detail: "Across 8 departments",
    icon: Users,
    tone: "indigo" as const,
  },
  {
    label: "Present today",
    value: "221",
    detail: "89% of the workforce",
    icon: Clock4,
    tone: "teal" as const,
  },
  {
    label: "Pending leave requests",
    value: "12",
    detail: "Awaiting review",
    icon: ClipboardCheck,
    tone: "purple" as const,
  },
  {
    label: "Overdue tasks",
    value: "8",
    detail: "Across active teams",
    icon: Activity,
    tone: "magenta" as const,
  },
];

const recentActivity: ActivityItem[] = [
  {
    initials: "JR",
    name: "Jordan Reyes",
    description: "submitted a leave request for next week.",
    time: "12 minutes ago",
    tone: "purple",
  },
  {
    initials: "MC",
    name: "Maya Chen",
    description: "completed the onboarding checklist.",
    time: "48 minutes ago",
    tone: "teal",
  },
  {
    initials: "AL",
    name: "Avery Lewis",
    description: "updated a project task status.",
    time: "1 hour ago",
    tone: "magenta",
  },
  {
    initials: "SK",
    name: "Sam Kim",
    description: "joined the Product Design team.",
    time: "3 hours ago",
    tone: "indigo",
  },
];

export function AdminDashboard() {
  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Admin dashboard"
        title="Good morning, Alex"
        description="Here’s a snapshot of your organization’s people and activity."
      />

      <section aria-label="Organization metrics" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {metrics.map((metric) => (
          <DashboardCard key={metric.label} {...metric} />
        ))}
      </section>

      <section className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.55fr)_minmax(320px,1fr)]">
        <div className="relative overflow-hidden rounded-2xl bg-[#211875] p-6 text-white shadow-[0_16px_40px_-22px_rgba(48,37,169,0.7)] sm:p-8">
          <div className="pointer-events-none absolute -right-14 -top-20 size-64 rounded-full bg-[#de4498]/25 blur-3xl" />
          <div className="relative">
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-white/60">
              Organization snapshot
            </p>
            <h2 className="mt-3 max-w-xl text-xl font-semibold tracking-tight sm:text-2xl">
              A clear view of the day, all in one place.
            </h2>
            <p className="mt-2 max-w-lg text-sm leading-6 text-white/65">
              Review attendance, requests, and team activity from your workspace overview.
            </p>
            <div className="mt-7 grid grid-cols-2 gap-3 sm:max-w-md">
              <div className="rounded-xl border border-white/10 bg-white/[0.08] p-4">
                <p className="text-2xl font-semibold">89%</p>
                <p className="mt-1 text-xs text-white/60">Present today</p>
              </div>
              <div className="rounded-xl border border-white/10 bg-white/[0.08] p-4">
                <p className="text-2xl font-semibold">8</p>
                <p className="mt-1 text-xs text-white/60">Teams represented</p>
              </div>
            </div>
          </div>
        </div>
        <ActivityFeed
          title="Recent activity"
          description="The latest updates from your organization."
          items={recentActivity}
        />
      </section>
    </div>
  );
}
