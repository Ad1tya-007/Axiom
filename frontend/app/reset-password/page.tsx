import { Suspense } from "react";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { ResetPasswordForm } from "@/features/auth/ResetPasswordForm";

export default function Page() {
  return (
    <Suspense
      fallback={
        <div className="auth-guard-screen">
          <LoadingSkeleton label="Loading password reset" />
        </div>
      }
    >
      <ResetPasswordForm />
    </Suspense>
  );
}
