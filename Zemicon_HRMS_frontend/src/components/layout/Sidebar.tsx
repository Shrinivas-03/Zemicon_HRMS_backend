"use client";

import Link from "next/link";
import { X, Zap } from "lucide-react";
import { navigationByRole } from "@/config/navigation";
import { roleLabels, type Role } from "@/types/roles";

type SidebarProps = {
  role: Role;
  open: boolean;
  onClose: () => void;
};

export function Sidebar({ role, open, onClose }: SidebarProps) {
  const items = navigationByRole[role];

  return (
    <>
      {open && (
        <button
          aria-label="Close navigation menu"
          className="fixed inset-0 z-40 bg-[#15102d]/45 backdrop-blur-[2px] lg:hidden"
          onClick={onClose}
          type="button"
        />
      )}
      <aside
        aria-label="Workspace navigation"
        className={`fixed inset-y-0 left-0 z-50 flex w-[260px] flex-col bg-[#211875] text-white shadow-2xl transition-transform duration-300 lg:translate-x-0 ${open ? "translate-x-0" : "-translate-x-full"}`}
      >
        <div className="flex h-[76px] items-center justify-between border-b border-white/10 px-5">
          <Link className="flex items-center gap-3" href="/dashboard" onClick={onClose}>
            <span className="brand-gradient flex size-10 items-center justify-center rounded-xl shadow-lg shadow-[#de4498]/20">
              <Zap aria-hidden="true" fill="currentColor" size={19} />
            </span>
            <span>
              <span className="block text-sm font-semibold tracking-wide">Zemicon</span>
              <span className="block text-[11px] text-white/55">WORKSPACE</span>
            </span>
          </Link>
          <button
            aria-label="Close navigation menu"
            className="rounded-lg p-2 text-white/70 transition hover:bg-white/10 hover:text-white lg:hidden"
            onClick={onClose}
            type="button"
          >
            <X aria-hidden="true" size={18} />
          </button>
        </div>

        <div className="px-4 pb-3 pt-6">
          <p className="px-3 text-[10px] font-semibold uppercase tracking-[0.18em] text-white/40">
            Workspace
          </p>
          <nav className="mt-3 space-y-1" aria-label="Main navigation">
            {items.map(({ label, icon: Icon }) => {
              const isDashboard = label === "Dashboard";
              const itemClass = `flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-[13px] font-medium transition ${isDashboard ? "bg-white/14 text-white shadow-inner shadow-white/5" : "text-white/65 hover:bg-white/[0.07] hover:text-white"}`;

              return isDashboard ? (
                <Link
                  aria-current="page"
                  className={itemClass}
                  href="/dashboard"
                  key={label}
                  onClick={onClose}
                >
                  <Icon aria-hidden="true" size={18} strokeWidth={1.8} />
                  <span className="flex-1">{label}</span>
                  <span className="h-1.5 w-1.5 rounded-full bg-[#f28bc4]" />
                </Link>
              ) : label === "Employees" ? (
                <Link
                  className={itemClass}
                  href="/employees"
                  key={label}
                  onClick={onClose}
                >
                  <Icon aria-hidden="true" size={18} strokeWidth={1.8} />
                  <span className="flex-1">{label}</span>
                </Link>
              ) : label === "Task Management" ? (
                <Link
                  className={itemClass}
                  href="/tasks"
                  key={label}
                  onClick={onClose}
                >
                  <Icon aria-hidden="true" size={18} strokeWidth={1.8} />
                  <span className="flex-1">{label}</span>
                </Link>
              ) : (
                <div
                  aria-disabled="true"
                  className={itemClass}
                  key={label}
                  title="Available in a future phase"
                >
                  <Icon aria-hidden="true" size={18} strokeWidth={1.8} />
                  <span>{label}</span>
                </div>
              );
            })}
          </nav>
        </div>

        <div className="mt-auto p-4">
          <div className="rounded-2xl border border-white/10 bg-white/[0.07] p-4">
            <p className="text-[10px] font-semibold uppercase tracking-[0.15em] text-white/45">
              Development preview
            </p>
            <p className="mt-2 text-sm font-semibold">{roleLabels[role]} view</p>
            <p className="mt-1 text-xs leading-5 text-white/55">
              Static sample information for layout review.
            </p>
          </div>
          <div className="mt-4 flex items-center gap-3 border-t border-white/10 px-1 pt-4">
            <span className="flex size-9 items-center justify-center rounded-full bg-white/15 text-xs font-semibold">
              AM
            </span>
            <div className="min-w-0">
              <p className="truncate text-xs font-semibold">Alex Morgan</p>
              <p className="mt-0.5 text-[11px] text-white/50">Workspace preview</p>
            </div>
          </div>
        </div>
      </aside>
    </>
  );
}
