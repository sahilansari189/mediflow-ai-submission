import type { Metadata } from "next";
import { GeistSans } from "geist/font/sans";
import "leaflet/dist/leaflet.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "MediFlow AI | Supply Intelligence",
  description: "Predictive supply intelligence for a simulated healthcare network.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en" className={GeistSans.variable} suppressHydrationWarning><body>{children}</body></html>;
}
