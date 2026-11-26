import type { ReactNode } from "react";

type PageHeaderProps = {
  eyebrow: string;
  title: string;
  description: string;
  action?: ReactNode;
};

export function PageHeader({ eyebrow, title, description, action }: PageHeaderProps) {
  return (
    <header className="flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-[0.16em] text-brand-purple">
          {eyebrow}
        </p>
        <h1 className="text-2xl font-semibold tracking-tight text-brand-ink sm:text-3xl">
          {title}
        </h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-brand-muted sm:text-base">
          {description}
        </p>
      </div>
      {action}
    </header>
  );
}
