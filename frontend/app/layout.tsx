import type { Metadata } from "next";
import type { ReactNode } from "react";

import { Providers, Shell } from "@/components/Shell";
import "./globals.css";

export const metadata: Metadata = {
  title: "Harvionyx Marketing Assistant",
  description: "Find trends, plan posts, publish, measure and learn what works.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Providers>
          <Shell>{children}</Shell>
        </Providers>
      </body>
    </html>
  );
}
