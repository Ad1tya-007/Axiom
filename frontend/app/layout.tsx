import type { Metadata } from "next";
import { Suspense, type ReactNode } from "react";
import { Geist, Geist_Mono, Newsreader } from "next/font/google";
import { AppPreferences } from "@/components/shell/AppPreferences";
import { AppShell } from "@/components/shell/AppShell";
import { AuthProvider } from "@/lib/auth";
import { ToastProvider } from "@/lib/toast";
import { WorkspaceProvider } from "@/lib/workspace";
import "./globals.css";

const newsreader = Newsreader({
  variable: "--font-newsreader",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  display: "swap",
});

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  metadataBase: new URL("https://use-axiom.vercel.app"),
  title: "Axiom",
  description: "Durable research engine. Research that survives failure.",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html
      lang="en"
      suppressHydrationWarning
      className={`${newsreader.variable} ${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body>
        <AppPreferences>
          <Suspense fallback={<div className="shell" aria-busy="true" />}>
            <AuthProvider>
              <ToastProvider>
                <WorkspaceProvider>
                  <AppShell>{children}</AppShell>
                </WorkspaceProvider>
              </ToastProvider>
            </AuthProvider>
          </Suspense>
        </AppPreferences>
      </body>
    </html>
  );
}
