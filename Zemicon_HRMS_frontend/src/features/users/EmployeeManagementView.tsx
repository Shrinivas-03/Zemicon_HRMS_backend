"use client";

import { useState, useEffect } from "react";
import { UserPlus, Users, ShieldCheck, Mail, Building, CheckCircle } from "lucide-react";
import { UserProfile } from "@/types/task";
import type { Role } from "@/types/roles";
import { fetchUsers, createUser } from "@/features/tasks/api";
import { AddUserModal } from "./AddUserModal";

type EmployeeManagementViewProps = {
  currentRole: Role;
};

export function EmployeeManagementView({ currentRole }: EmployeeManagementViewProps) {
  const [users, setUsers] = useState<UserProfile[]>([]);
  const [loading, setLoading] = useState(true);
  const [isAddOpen, setIsAddOpen] = useState(false);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const loadUsers = async () => {
    try {
      setLoading(true);
      const data = await fetchUsers();
      setUsers(data);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadUsers();
  }, []);

  const handleAddUser = async (data: any) => {
    const newUser = await createUser(data, currentRole);
    setSuccessMsg(`Successfully invited ${newUser.name} as ${newUser.role.toUpperCase()}!`);
    setTimeout(() => setSuccessMsg(null), 4000);
    await loadUsers();
  };

  const leads = users.filter((u) => u.role === "lead");
  const employees = users.filter((u) => u.role === "employee");
  const admins = users.filter((u) => u.role === "admin");

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold uppercase tracking-[0.16em] text-brand-purple">
              Team Directory & Access
            </span>
            <span className="rounded-md bg-purple-100 text-purple-800 px-2 py-0.5 text-[10px] font-bold uppercase">
              {currentRole} Access
            </span>
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-brand-ink mt-1">
            Employees & Team Leads
          </h1>
          <p className="text-xs text-brand-muted mt-0.5">
            {currentRole === "admin"
              ? "System-wide user directory: create and invite Leads and Employees, and assign roles."
              : "Lead team management: invite new Employees to project squads."}
          </p>
        </div>

        {/* Can invite button (Leads and Admins) */}
        {currentRole !== "employee" && (
          <button
            onClick={() => setIsAddOpen(true)}
            className="brand-gradient inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-white text-xs font-semibold shadow-lg shadow-brand-indigo/20 hover:opacity-95 transition"
          >
            <UserPlus size={16} />
            {currentRole === "admin" ? "Add Lead or Employee" : "Invite Employee"}
          </button>
        )}
      </div>

      {successMsg && (
        <div className="p-3 bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs rounded-xl flex items-center gap-2 font-medium">
          <CheckCircle size={15} className="text-emerald-600 shrink-0" />
          <span>{successMsg}</span>
        </div>
      )}

      {/* Metric Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="rounded-2xl border border-brand-border bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <p className="text-xs font-semibold text-brand-muted uppercase">Total Members</p>
            <Users size={18} className="text-brand-indigo" />
          </div>
          <p className="text-2xl font-bold text-brand-ink mt-2">{users.length}</p>
          <p className="text-[11px] text-brand-muted mt-0.5">Active across all departments</p>
        </div>

        <div className="rounded-2xl border border-teal-100 bg-teal-50/40 p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <p className="text-xs font-semibold text-teal-800 uppercase">Team Leads</p>
            <ShieldCheck size={18} className="text-teal-600" />
          </div>
          <p className="text-2xl font-bold text-teal-950 mt-2">{leads.length}</p>
          <p className="text-[11px] text-teal-700 mt-0.5">Can approve leaves & invite employees</p>
        </div>

        <div className="rounded-2xl border border-indigo-100 bg-indigo-50/40 p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <p className="text-xs font-semibold text-indigo-800 uppercase">Employees</p>
            <Users size={18} className="text-brand-indigo" />
          </div>
          <p className="text-2xl font-bold text-indigo-950 mt-2">{employees.length}</p>
          <p className="text-[11px] text-indigo-700 mt-0.5">Active contributors</p>
        </div>
      </div>

      {/* Directory Table */}
      <div className="rounded-2xl border border-brand-border bg-white shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-brand-border bg-slate-50/60 flex items-center justify-between">
          <h3 className="font-semibold text-sm text-brand-ink">Members Roster</h3>
          <span className="text-xs text-brand-muted font-medium">{users.length} registered</span>
        </div>

        {loading ? (
          <div className="p-12 text-center text-xs text-brand-muted">Loading directory...</div>
        ) : (
          <div className="divide-y divide-brand-border">
            {users.map((user) => (
              <div key={user.id} className="p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-slate-50/60 transition">
                <div className="flex items-center gap-3">
                  <div className="size-10 rounded-full bg-[#f4eafa] text-brand-purple font-bold flex items-center justify-center text-xs shrink-0">
                    {user.name.split(" ").map((n) => n[0]).join("")}
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <h4 className="font-bold text-sm text-brand-ink">{user.name}</h4>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wider border ${
                          user.role === "admin"
                            ? "bg-purple-50 text-purple-700 border-purple-200"
                            : user.role === "lead"
                            ? "bg-teal-50 text-teal-700 border-teal-200"
                            : "bg-slate-100 text-slate-700 border-slate-200"
                        }`}
                      >
                        {user.role}
                      </span>
                    </div>
                    <div className="flex items-center gap-3 text-xs text-brand-muted mt-1 flex-wrap">
                      <span className="flex items-center gap-1">
                        <Mail size={12} /> {user.email}
                      </span>
                      <span>•</span>
                      <span className="flex items-center gap-1">
                        <Building size={12} /> {user.department || "General"}
                      </span>
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2 text-xs">
                  <span className="px-2.5 py-1 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                    Active Account
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <AddUserModal
        isOpen={isAddOpen}
        onClose={() => setIsAddOpen(false)}
        onAddUser={handleAddUser}
        currentRole={currentRole}
      />
    </div>
  );
}

