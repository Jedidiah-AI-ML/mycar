"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { isSignedIn, refresh, subscribe } from "./api";

type AuthState = { ready: boolean; signedIn: boolean; waking: boolean };
const AuthContext = createContext<AuthState>({ ready: false, signedIn: false, waking: false });

/** On first load, trade the httpOnly refresh cookie for an access token (if there is one). */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ ready: false, signedIn: false, waking: false });
  useEffect(() => {
    const off = subscribe((s) => setState((prev) => ({ ...prev, ...s })));
    let live = true;
    (isSignedIn() ? Promise.resolve(true) : refresh()).then((ok) => {
      if (live) setState((prev) => ({ ...prev, ready: true, signedIn: ok }));
    });
    return () => {
      live = false;
      off();
    };
  }, []);
  return <AuthContext.Provider value={state}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
