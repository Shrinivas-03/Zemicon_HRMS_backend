"use client";

import { useState } from "react";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { EmployeeManagementView } from "@/features/users/EmployeeManagementView";
import type { Role } from "@/types/roles";

export default function EmployeesPage() {
  const [role, setRole] = useState<Role>("admin");

  return (
    <DashboardLayout role={role} onRoleChange={setRole}>
      <EmployeeManagementView currentRole={role} />
    </DashboardLayout>
  );
}

