import type { Metadata } from "next";
import "./globals.css";
import { I18nProvider } from "@/lib/i18n";
import { AuthProvider } from "@/lib/authContext";

export const metadata: Metadata = {
  title: "TradeDocGuard — Deterministic Export Trade Document Cross-Check",
  description:
    "Pre-check Commercial Invoices, Packing Lists, Draft B/Ls, and L/Cs against 30 deterministic Decimal rules before B/L release or bank presentation.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <I18nProvider>
          <AuthProvider>{children}</AuthProvider>
        </I18nProvider>
      </body>
    </html>
  );
}
