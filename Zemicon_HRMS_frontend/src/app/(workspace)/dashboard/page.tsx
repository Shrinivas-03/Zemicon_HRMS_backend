"use client";

import { useState } from "react";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { AdminDashboard } from "@/features/dashboard/admin/AdminDashboard";
import { EmployeeDashboard } from "@/features/dashboard/employee/EmployeeDashboard";
import { LeadDashboard } from "@/features/dashboard/lead/LeadDashboard";
import type { Role } from "@/types/roles";

export default function DashboardPage() {
  const [role, setRole] = useState<Role>("admin");

  return (
    <DashboardLayout role={role} onRoleChange={setRole}>
      {role === "admin" && <AdminDashboard />}
      {role === "lead" && <LeadDashboard />}
      {role === "employee" && <EmployeeDashboard />}
    </DashboardLayout>
  );
}
