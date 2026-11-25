import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Zemicon Workspace",
  description: "A shared employee workspace for the Zemicon team.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
