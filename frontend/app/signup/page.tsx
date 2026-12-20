import { Suspense } from "react";
import { LoadingSkeleton } from "@/components/ui/LoadingSkeleton";
import { SignupForm } from "@/features/auth/SignupForm";

export default function Page() {
  return (
    <Suspense
      fallback={
        <div className="auth-guard-screen">
          <LoadingSkeleton label="Loading sign up" />
        </div>
      }
    >
      <SignupForm />
    </Suspense>
  );
}
