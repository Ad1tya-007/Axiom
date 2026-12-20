import { EvaluationsScreen } from "@/features/evaluations/EvaluationsScreen";
import { RequireAdmin } from "@/lib/auth";

export default function Page() {
  return (
    <RequireAdmin>
      <EvaluationsScreen />
    </RequireAdmin>
  );
}
