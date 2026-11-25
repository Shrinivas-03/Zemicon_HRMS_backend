"use client";

import { useState } from "react";
import { X, UserPlus, ShieldAlert, Check } from "lucide-react";
import { UserProfile } from "@/types/task";
import type { Role } from "@/types/roles";

type AddUserModalProps = {
  isOpen: boolean;
  onClose: () => void;
  onAddUser: (userData: {
    name: string;
    email: string;
    role: "admin" | "lead" | "employee";
    department: string;
  }) => Promise<void>;
  currentRole: Role;
};

export function AddUserModal({
  isOpen,
  onClose,
  onAddUser,
  currentRole,
}: AddUserModalProps) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [selectedRole, setSelectedRole] = useState<"admin" | "lead" | "employee">("employee");
  const [department, setDepartment] = useState("Engineering");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!isOpen) return null;

  // Rule enforcement (Section 2.1 in spec):
  // Admins can add Admin, Lead, or Employee.
  // Leads can ONLY invite/add Employee.
  const isLead = currentRole === "lead";

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setError("Full name is required.");
      return;
    }
    if (!email.trim() || !email.includes("@")) {
      setError("Please enter a valid email address.");
      return;
    }

    try {
      setSubmitting(true);
      setError(null);
      await onAddUser({
        name: name.trim(),
        email: email.trim().toLowerCase(),
        role: isLead ? "employee" : selectedRole,
        department,
      });
      onClose();
      setName("");
      setEmail("");
    } catch (err: any) {
      setError(err?.message || "Failed to add user.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-[#15102d]/50 backdrop-blur-sm">
      <div className="relative w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl border border-brand-border">
        <div className="flex items-center justify-between pb-3 border-b border-brand-border">
          <div className="flex items-center gap-2">
            <span className="flex size-9 items-center justify-center rounded-xl bg-purple-50 text-brand-purple">
              <UserPlus size={18} />
            </span>
            <div>
              <h3 className="text-base font-bold text-brand-ink">
                {isLead ? "Invite Team Member (Employee)" : "Add Workspace Member / Assign Role"}
              </h3>
              <p className="text-[11px] text-brand-muted">
                {isLead
                  ? "As a Lead, you can invite new employees to your team."
                  : "As an Admin, you can invite members and configure Lead or Admin roles."}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 text-brand-muted hover:text-brand-ink rounded-lg hover:bg-slate-100"
          >
            <X size={16} />
          </button>
        </div>

        {error && (
          <div className="mt-3 p-3 bg-rose-50 border border-rose-200 text-rose-700 text-xs rounded-xl flex items-center gap-2">
            <ShieldAlert size={14} className="shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-4 space-y-4 text-xs">
          <div>
            <label className="block font-semibold text-brand-ink mb-1">
              Full Name <span className="text-rose-500">*</span>
            </label>
            <input
              type="text"
              required
              placeholder="e.g., Sarah Connor"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-brand-border text-xs text-brand-ink focus:outline-none focus:border-brand-indigo"
            />
          </div>

          <div>
            <label className="block font-semibold text-brand-ink mb-1">
              Work Email Address <span className="text-rose-500">*</span>
            </label>
            <input
              type="email"
              required
              placeholder="e.g., sarah.c@zemicon.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-brand-border text-xs text-brand-ink focus:outline-none focus:border-brand-indigo"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block font-semibold text-brand-ink mb-1">
                Role Assignment <span className="text-rose-500">*</span>
              </label>
              {isLead ? (
                <div className="px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 text-slate-700 font-semibold text-xs flex items-center justify-between">
                  <span>Employee</span>
                  <span className="text-[10px] text-brand-muted font-normal">Lead permission</span>
                </div>
              ) : (
                <select
                  value={selectedRole}
                  onChange={(e) => setSelectedRole(e.target.value as any)}
                  className="w-full px-3 py-2 rounded-xl border border-brand-border bg-white text-xs font-semibold text-brand-ink focus:outline-none focus:border-brand-indigo"
                >
                  <option value="employee">Employee</option>
                  <option value="lead">Lead (Team Manager)</option>
                  <option value="admin">Admin (System Access)</option>
                </select>
              )}
            </div>

            <div>
              <label className="block font-semibold text-brand-ink mb-1">Department</label>
              <select
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-brand-border bg-white text-xs font-medium text-brand-ink focus:outline-none focus:border-brand-indigo"
              >
                <option value="Engineering">Engineering</option>
                <option value="Frontend Engineering">Frontend Engineering</option>
                <option value="Backend Services">Backend Services</option>
                <option value="Design">Product & Design</option>
                <option value="QA & Testing">QA & Testing</option>
                <option value="Human Resources">Human Resources</option>
                <option value="Leadership">Leadership</option>
              </select>
            </div>
          </div>

          {isLead && (
            <p className="text-[11px] text-amber-700 bg-amber-50 p-2.5 rounded-xl border border-amber-200/80 leading-relaxed">
              <strong>Notice:</strong> Only system Admins can create or assign Lead and Admin roles. As a Lead, you are authorized to invite Employees to your assigned teams.
            </p>
          )}

          <div className="flex items-center justify-end gap-3 pt-3 border-t border-brand-border">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl border border-brand-border text-brand-ink font-semibold hover:bg-slate-50 transition"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="brand-gradient px-4 py-2 rounded-xl text-white font-semibold shadow-md shadow-brand-indigo/20 hover:opacity-95 transition disabled:opacity-50 flex items-center gap-1.5"
            >
              <Check size={14} />
              {submitting ? "Inviting..." : isLead ? "Send Employee Invite" : "Add Member"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

