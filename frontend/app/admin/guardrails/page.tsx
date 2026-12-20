import { GuardEventsScreen } from "@/features/admin/GuardEventsScreen";
import { RequireAdmin } from "@/lib/auth";

export default function Page() {
  return (
    <RequireAdmin>
      <GuardEventsScreen />
    </RequireAdmin>
  );
}
