"use client";

import { useState } from "react";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { TaskManagementView } from "@/features/tasks/TaskManagementView";
import type { Role } from "@/types/roles";

export default function TasksPage() {
  const [role, setRole] = useState<Role>("admin");

  return (
    <DashboardLayout role={role} onRoleChange={setRole}>
      <TaskManagementView role={role} />
    </DashboardLayout>
  );
}

