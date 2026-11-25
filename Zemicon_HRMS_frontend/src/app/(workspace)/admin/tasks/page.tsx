"use client";

import { useState } from "react";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { TaskManagementView } from "@/features/tasks/TaskManagementView";

export default function AdminTasksPage() {
  const [role, setRole] = useState<"admin" | "lead" | "employee">("admin");

  return (
    <DashboardLayout role={role} onRoleChange={setRole}>
      <TaskManagementView role="admin" />
    </DashboardLayout>
  );
}

