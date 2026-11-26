"use client";

import { useState, type ReactNode } from "react";
import { Navbar } from "@/components/layout/Navbar";
import { Sidebar } from "@/components/layout/Sidebar";
import type { Role } from "@/types/roles";

type DashboardLayoutProps = {
  role: Role;
  onRoleChange: (role: Role) => void;
  children: ReactNode;
};

export function DashboardLayout({ role, onRoleChange, children }: DashboardLayoutProps) {
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <div className="min-h-screen bg-brand-canvas lg:pl-[260px]">
      <Sidebar role={role} open={menuOpen} onClose={() => setMenuOpen(false)} />
      <div className="min-h-screen min-w-0">
        <Navbar
          role={role}
          onRoleChange={onRoleChange}
          onMenuClick={() => setMenuOpen(true)}
        />
        <main className="mx-auto w-full max-w-[1600px] px-4 py-7 sm:px-7 sm:py-9 lg:px-9 lg:py-10">
          {children}
          <footer className="mt-10 border-t border-brand-border/80 py-5 text-center text-xs text-brand-muted">
            Zemicon Workspace <span className="mx-1.5 text-brand-border">•</span> Dashboard preview
          </footer>
        </main>
      </div>
    </div>
  );
}
