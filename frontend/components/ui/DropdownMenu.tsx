"use client";

import type { ReactNode } from "react";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@ui-sdk/react/menu";
import { MoreHorizontal } from "lucide-react";

export type MenuEntry = {
  value: string;
  label: string;
  disabled?: boolean;
};

export function DropdownMenu({
  label = "More actions",
  items,
  onAction,
}: {
  label?: string;
  items: MenuEntry[];
  onAction: (value: string) => void;
}) {
  return (
    <Menu onAction={(value) => onAction(String(value))}>
      <MenuTrigger className="menu-trigger" aria-label={label}>
        <MoreHorizontal aria-hidden="true" />
      </MenuTrigger>
      <MenuContent align="end" side="bottom" sideOffset={6}>
        {items.map((item) => (
          <MenuItem key={item.value} value={item.value} disabled={item.disabled}>
            {item.label}
          </MenuItem>
        ))}
      </MenuContent>
    </Menu>
  );
}

export function MenuLabel({ children }: { children: ReactNode }) {
  return <span className="meta">{children}</span>;
}
