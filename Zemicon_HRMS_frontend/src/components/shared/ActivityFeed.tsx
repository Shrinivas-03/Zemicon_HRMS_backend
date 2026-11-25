import { ArrowUpRight, Clock3 } from "lucide-react";

export type ActivityItem = {
  initials: string;
  name: string;
  description: string;
  time: string;
  tone?: "indigo" | "purple" | "magenta" | "teal";
};

type ActivityFeedProps = {
  title: string;
  description: string;
  items: ActivityItem[];
};

const avatarTones = {
  indigo: "bg-[#eeedff] text-brand-indigo",
  purple: "bg-[#f4eafa] text-brand-purple",
  magenta: "bg-[#fff0f7] text-brand-magenta",
  teal: "bg-[#e9f8f4] text-[#13866b]",
};

export function ActivityFeed({ title, description, items }: ActivityFeedProps) {
  return (
    <section className="rounded-2xl border border-brand-border bg-white p-5 shadow-[0_4px_16px_-4px_rgba(48,37,169,0.06)] sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold text-brand-ink">{title}</h2>
          <p className="mt-1 text-sm text-brand-muted">{description}</p>
        </div>
        <span className="rounded-lg bg-[#f7f5fc] p-2 text-brand-purple">
          <ArrowUpRight aria-hidden="true" size={18} />
        </span>
      </div>

      <ul className="mt-5 divide-y divide-brand-border">
        {items.map((item) => (
          <li className="flex gap-3 py-4 first:pt-0 last:pb-0" key={`${item.name}-${item.time}`}>
            <span
              className={`flex size-10 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${avatarTones[item.tone ?? "indigo"]}`}
              aria-hidden="true"
            >
              {item.initials}
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm leading-5 text-brand-ink">
                <span className="font-semibold">{item.name}</span> {item.description}
              </p>
              <p className="mt-1.5 flex items-center gap-1.5 text-xs text-brand-muted">
                <Clock3 aria-hidden="true" size={13} />
                {item.time}
              </p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
