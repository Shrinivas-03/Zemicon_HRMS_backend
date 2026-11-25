"use client";

import { useState } from "react";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { TaskManagementView } from "@/features/tasks/TaskManagementView";

export default function LeadTasksPage() {
  const [role, setRole] = useState<"admin" | "lead" | "employee">("lead");

  return (
    <DashboardLayout role={role} onRoleChange={setRole}>
      <TaskManagementView role="lead" />
    </DashboardLayout>
  );
}

