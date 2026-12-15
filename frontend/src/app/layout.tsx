import type { Metadata } from "next";
import "./globals.css";
import { I18nProvider } from "@/lib/i18n";
import { AuthProvider } from "@/lib/authContext";

export const metadata: Metadata = {
  title: "TradeDocGuard — Check Export Shipping Documents Before You Send Them",
  description:
    "Compare commercial invoices, packing lists, and draft bills of lading side by side. Spot mismatched amounts, weights, cartons, and company details in the original files and prepare a ready-to-send correction request.",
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
