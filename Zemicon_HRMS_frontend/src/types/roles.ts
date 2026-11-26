export const roles = ["admin", "lead", "employee"] as const;

export type Role = (typeof roles)[number];

export const roleLabels: Record<Role, string> = {
  admin: "Admin",
  lead: "Lead",
  employee: "Employee",
};
