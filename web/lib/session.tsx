"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, forgetSession, getMe, isSignedIn, logout, UNAUTHORIZED_EVENT } from "./api";
import { setPeopleNames } from "./people";
import type { AuthMe, CompanyRef } from "./types";

interface SessionCtx {
  me: AuthMe;
  companies: CompanyRef[];
  /** Glob match against the user's permissions, e.g. can("agents.run"). */
  can: (permission: string) => boolean;
  userKey: string;
  signOut: () => void;
}

const Ctx = createContext<SessionCtx | null>(null);

function globToRegex(glob: string): RegExp {
  const esc = glob.replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*");
  return new RegExp(`^${esc}$`);
}

/** Pay data: only "*" or a pattern that names read:pay reaches it, as on the server. */
const PRIVATE_READS = "read:pay.";

export function permits(permissions: string[], wanted: string): boolean {
  if (wanted.startsWith(PRIVATE_READS)) return permissions.some((p) => p === "*" || (p.startsWith("read:pay") && globToRegex(p).test(wanted)));
  return permissions.some((p) => p === "*" || globToRegex(p).test(wanted));
}

export function SessionProvider({ children, fallback, failed }: { children: ReactNode; fallback: ReactNode; failed: (e: ApiError, retry: () => void) => ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [me, setMe] = useState<AuthMe | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [attempt, setAttempt] = useState(0);

  /** Back to sign-in, returning here afterwards. The home page has nothing to return to. A full page
      load, so nothing the last person saw stays in memory for the next one. */
  const toLogin = useCallback(() => {
    const here = pathname ? `${pathname}${window.location.search}` : "/";
    window.location.replace(here === "/" ? "/login" : `/login?next=${encodeURIComponent(here)}`);
  }, [pathname]);

  useEffect(() => {
    if (!isSignedIn()) {
      // Nobody signed in: the home page shows what Helmos is, any other page asks to sign in.
      if (pathname === "/") router.replace("/welcome");
      else toLogin();
      return;
    }
    let alive = true;
    setError(null);
    getMe()
      .then((m) => {
        if (!alive) return;
        setPeopleNames(m.people);
        setMe(m);
      })
      .catch((e: unknown) => {
        if (!alive) return;
        if (e instanceof ApiError && e.status === 401) return; // handled by the event below
        setError(e instanceof ApiError ? e : new ApiError(0, { error: "client", message: String(e) }));
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt]);

  useEffect(() => {
    const on = () => {
      setMe(null);
      toLogin();
    };
    window.addEventListener(UNAUTHORIZED_EVENT, on);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, on);
  }, [toLogin]);

  const signOut = useCallback(() => {
    void logout()
      .catch(() => undefined) // already ended, or no connection: this browser forgets it either way
      .finally(() => {
        forgetSession();
        window.location.replace("/login");
      });
  }, []);

  const value = useMemo<SessionCtx | null>(
    () =>
      me
        ? {
            me,
            companies: me.companies,
            can: (p: string) => permits(me.permissions, p),
            userKey: `user:${me.user.id}`,
            signOut,
          }
        : null,
    [me, signOut],
  );

  if (error) return <>{failed(error, () => setAttempt((a) => a + 1))}</>;
  if (!value) return <>{fallback}</>;
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useSession(): SessionCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useSession outside SessionProvider");
  return c;
}
