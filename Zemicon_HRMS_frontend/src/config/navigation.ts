import {
  Bell,
  CalendarCheck2,
  ClipboardList,
  LayoutDashboard,
  Settings2,
  Users,
  WalletCards,
  type LucideIcon,
} from "lucide-react";
import type { Role } from "@/types/roles";

export type NavigationItem = {
  label: string;
  icon: LucideIcon;
};

const dashboard: NavigationItem = { label: "Dashboard", icon: LayoutDashboard };
const employees: NavigationItem = { label: "Employees", icon: Users };
const attendance: NavigationItem = { label: "Attendance", icon: CalendarCheck2 };
const leave: NavigationItem = { label: "Leave Management", icon: WalletCards };
const tasks: NavigationItem = { label: "Task Management", icon: ClipboardList };
const meetings: NavigationItem = { label: "Minutes of Meeting", icon: ClipboardList };
const notifications: NavigationItem = { label: "Notifications", icon: Bell };
const reports: NavigationItem = { label: "Reports", icon: ClipboardList };
const settings: NavigationItem = { label: "Settings", icon: Settings2 };

export const navigationByRole: Record<Role, NavigationItem[]> = {
  admin: [dashboard, employees, attendance, leave, tasks, meetings, notifications, reports, settings],
  lead: [dashboard, employees, attendance, leave, tasks, meetings, notifications, reports],
  employee: [dashboard, attendance, leave, tasks, meetings, notifications],
};
