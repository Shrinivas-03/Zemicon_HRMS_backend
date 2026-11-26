import type { LucideIcon } from "lucide-react";

type CardTone = "indigo" | "purple" | "magenta" | "teal";

type DashboardCardProps = {
  label: string;
  value: string;
  detail: string;
  icon: LucideIcon;
  tone?: CardTone;
};

const toneStyles: Record<CardTone, { icon: string; mark: string }> = {
  indigo: { icon: "bg-[#eeedff] text-brand-indigo", mark: "bg-brand-indigo" },
  purple: { icon: "bg-[#f4eafa] text-brand-purple", mark: "bg-brand-purple" },
  magenta: { icon: "bg-[#fff0f7] text-brand-magenta", mark: "bg-brand-magenta" },
  teal: { icon: "bg-[#e9f8f4] text-[#13866b]", mark: "bg-[#13866b]" },
};

export function DashboardCard({
  label,
  value,
  detail,
  icon: Icon,
  tone = "indigo",
}: DashboardCardProps) {
  const styles = toneStyles[tone];

  return (
    <article className="group relative min-w-0 overflow-hidden rounded-2xl border border-brand-border bg-white p-5 shadow-[0_4px_16px_-4px_rgba(48,37,169,0.06)] transition duration-200 hover:-translate-y-0.5 hover:shadow-[0_10px_28px_-10px_rgba(48,37,169,0.2)] sm:p-6">
      <div className={`absolute inset-x-0 top-0 h-1 ${styles.mark}`} />
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-sm font-medium text-brand-muted">{label}</p>
          <p className="mt-3 text-3xl font-semibold tracking-tight text-brand-ink sm:text-[2rem]">
            {value}
          </p>
        </div>
        <span className={`flex size-11 shrink-0 items-center justify-center rounded-xl ${styles.icon}`}>
          <Icon aria-hidden="true" size={21} strokeWidth={1.8} />
        </span>
      </div>
      <p className="mt-4 text-sm leading-5 text-brand-muted">{detail}</p>
    </article>
  );
}
