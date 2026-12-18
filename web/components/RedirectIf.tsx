"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";

/** Send signed-in visitors away from the landing/auth pages, or guests away from app pages. */
export function RedirectIf({ signedIn, to }: { signedIn: boolean; to: string }) {
  const { ready, signedIn: s } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (ready && s === signedIn) router.replace(to);
  }, [ready, s, signedIn, to, router]);
  return null;
}
