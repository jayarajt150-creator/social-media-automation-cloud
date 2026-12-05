import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Social Ops | Automation Dashboard",
  description: "Monitor AI content generation, social publishing, and automation health.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
