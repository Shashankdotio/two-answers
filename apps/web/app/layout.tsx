import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "TwoAnswers — SQL testing workspace",
  description: "Test SQL against explicit business rules with deterministic fixtures.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
