import { CalendarDays, CheckSquare2, Clock3, WalletCards } from "lucide-react";
import { ActivityFeed, type ActivityItem } from "@/components/shared/ActivityFeed";
import { DashboardCard } from "@/components/shared/DashboardCard";
import { PageHeader } from "@/components/shared/PageHeader";

const metrics = [
  {
    label: "Today’s attendance",
    value: "Present",
    detail: "Clocked in at 9:06 AM",
    icon: Clock3,
    tone: "teal" as const,
  },
  {
    label: "My open tasks",
    value: "3",
    detail: "1 task due this week",
    icon: CheckSquare2,
    tone: "indigo" as const,
  },
  {
    label: "Leave balance",
    value: "—",
    detail: "Not configured",
    icon: WalletCards,
    tone: "purple" as const,
  },
  {
    label: "Upcoming meetings",
    value: "2",
    detail: "Next: Product sync · 10:30 AM",
    icon: CalendarDays,
    tone: "magenta" as const,
  },
];

const myActivities: ActivityItem[] = [
  {
    initials: "AM",
    name: "You",
    description: "checked in for today.",
    time: "9:06 AM",
    tone: "teal",
  },
  {
    initials: "AM",
    name: "You",
    description: "updated the Q4 planning task.",
    time: "Yesterday",
    tone: "indigo",
  },
  {
    initials: "AM",
    name: "You",
    description: "added notes to the product sync.",
    time: "Monday",
    tone: "purple",
  },
];

export function EmployeeDashboard() {
  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Employee dashboard"
        title="Welcome back, Alex"
        description="A quick look at your day, your tasks, and what’s coming up."
      />

      <section aria-label="Personal metrics" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {metrics.map((metric) => (
          <DashboardCard key={metric.label} {...metric} />
        ))}
      </section>

      <section className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.55fr)_minmax(320px,1fr)]">
        <div className="rounded-2xl border border-brand-border bg-white p-6 shadow-[0_4px_16px_-4px_rgba(48,37,169,0.06)] sm:p-8">
          <div className="flex items-start justify-between gap-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-brand-purple">
                Today
              </p>
              <h2 className="mt-2 text-xl font-semibold tracking-tight text-brand-ink">
                A few things on your calendar.
              </h2>
              <p className="mt-2 text-sm leading-6 text-brand-muted">
                Your personal workspace summary uses sample preview information.
              </p>
            </div>
            <div className="hidden size-14 shrink-0 items-center justify-center rounded-2xl bg-[#fff0f7] text-brand-magenta sm:flex">
              <CalendarDays aria-hidden="true" size={25} strokeWidth={1.7} />
            </div>
          </div>
          <div className="mt-7 space-y-3">
            <div className="flex items-center gap-4 rounded-xl bg-[#f8f7fc] p-4">
              <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-white text-brand-indigo shadow-sm">
                <Clock3 aria-hidden="true" size={18} />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-brand-ink">Product sync</p>
                <p className="mt-1 text-xs text-brand-muted">10:30 AM · Design room</p>
              </div>
              <span className="rounded-full bg-[#eeedff] px-2.5 py-1 text-[11px] font-semibold text-brand-indigo">
                Soon
              </span>
            </div>
            <div className="flex items-center gap-4 rounded-xl bg-[#f8f7fc] p-4">
              <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-white text-brand-purple shadow-sm">
                <CalendarDays aria-hidden="true" size={18} />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-brand-ink">Design review</p>
                <p className="mt-1 text-xs text-brand-muted">2:00 PM · Online</p>
              </div>
              <span className="rounded-full bg-[#f4eafa] px-2.5 py-1 text-[11px] font-semibold text-brand-purple">
                Today
              </span>
            </div>
          </div>
        </div>
        <ActivityFeed
          title="My activities"
          description="A short timeline of your recent updates."
          items={myActivities}
        />
      </section>
    </div>
  );
}
