import type { Metadata } from "next";
import "./globals.css";
import "./support.css";

export const metadata: Metadata = {
  title: "FlowDesk AI",
  description: "Customer support operations and workspace status for FlowDesk.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
