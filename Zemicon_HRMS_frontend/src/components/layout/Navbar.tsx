"use client";

import { Bell, Menu, Sparkles } from "lucide-react";
import { roleLabels, roles, type Role } from "@/types/roles";

type NavbarProps = {
  role: Role;
  onRoleChange: (role: Role) => void;
  onMenuClick: () => void;
};

export function Navbar({ role, onRoleChange, onMenuClick }: NavbarProps) {
  return (
    <header className="sticky top-0 z-30 flex h-[76px] items-center justify-between gap-3 border-b border-brand-border/80 bg-white/90 px-4 backdrop-blur-xl sm:px-7 lg:px-9">
      <div className="flex min-w-0 items-center gap-3">
        <button
          aria-label="Open navigation menu"
          className="rounded-xl border border-brand-border p-2.5 text-brand-ink transition hover:bg-brand-canvas lg:hidden"
          onClick={onMenuClick}
          type="button"
        >
          <Menu aria-hidden="true" size={19} />
        </button>
        <div className="hidden min-w-0 sm:block">
          <p className="text-sm font-semibold text-brand-ink">Workspace</p>
          <p className="mt-0.5 text-xs text-brand-muted">People operations overview</p>
        </div>
      </div>

      <div className="flex items-center gap-2 sm:gap-4">
        <div className="flex items-center gap-1.5 rounded-full bg-[#f3f0fb] px-2.5 py-2 text-[11px] font-semibold text-brand-purple sm:px-3">
          <Sparkles aria-hidden="true" size={14} />
          <span className="sm:hidden">Preview</span>
          <span className="hidden sm:inline">Preview data</span>
        </div>
        <label className="sr-only" htmlFor="preview-role">
          Development preview role
        </label>
        <div className="flex items-center gap-2 rounded-xl border border-brand-border bg-white px-2.5 py-2 sm:px-3">
          <span className="hidden text-[11px] font-medium text-brand-muted sm:inline">
            Development preview
          </span>
          <select
            className="max-w-[105px] cursor-pointer border-0 bg-transparent text-sm font-semibold text-brand-indigo outline-none sm:max-w-none"
            id="preview-role"
            onChange={(event) => onRoleChange(event.target.value as Role)}
            value={role}
          >
            {roles.map((option) => (
              <option key={option} value={option}>
                {roleLabels[option]}
              </option>
            ))}
          </select>
        </div>
        <button
          aria-label="Notifications preview"
          className="relative rounded-xl p-2.5 text-brand-muted transition hover:bg-brand-canvas hover:text-brand-indigo"
          type="button"
        >
          <Bell aria-hidden="true" size={19} strokeWidth={1.8} />
          <span className="absolute right-2 top-2 size-1.5 rounded-full bg-brand-magenta" />
        </button>
        <span className="hidden size-9 items-center justify-center rounded-full bg-[#eeedff] text-xs font-semibold text-brand-indigo sm:flex">
          AM
        </span>
      </div>
    </header>
  );
}
