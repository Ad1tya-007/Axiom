import { Suspense } from "react";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { LoginForm } from "@/features/auth/LoginForm";

export default function Page() {
  return (
    <Suspense
      fallback={
        <div className="auth-guard-screen">
          <LoadingSkeleton label="Loading sign in" />
        </div>
      }
    >
      <LoginForm />
    </Suspense>
  );
}
