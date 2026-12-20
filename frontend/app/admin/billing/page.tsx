import { BillingAuditScreen } from "@/features/admin/BillingAuditScreen";
import { RequireAdmin } from "@/lib/auth";

export default function Page() {
  return (
    <RequireAdmin>
      <BillingAuditScreen />
    </RequireAdmin>
  );
}
