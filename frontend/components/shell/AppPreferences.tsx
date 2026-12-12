"use client";

import type { ReactNode } from "react";
import { Preferences } from "@ui-sdk/react/preferences";
import { sidebarPreference, themePreference } from "@/lib/preferences";

export function AppPreferences({ children }: { children: ReactNode }) {
  return (
    <Preferences preferences={[themePreference, sidebarPreference]}>
      {children}
    </Preferences>
  );
}
