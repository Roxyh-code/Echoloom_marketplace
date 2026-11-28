"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useState } from "react";
import { api } from "./api";
import styles from "./account-shell.module.css";

export type AccountState = {
  authenticated: boolean;
  setup_required: boolean;
  username: string | null;
};

/** The same narrow, white Bazar canvas and wordmark used by Marketplace. */
function AccountPageFrame({ children }: { children: React.ReactNode }) {
  return (
    <main className={styles.canvas}>
      <header className={styles.topbar}>
        <Link href="/marketplace" className={styles.brand} aria-label="Echoloom marketplace home">
          <img src="/echoloom-gothic-mark.svg" alt="" aria-hidden="true" className="el-brand-icon" />
          <span>Echoloom<span className={styles.brandDot}>.</span></span>
        </Link>
        <Link href="/marketplace" className={styles.exploreLink}>
          Explore <span aria-hidden="true">→</span>
        </Link>
      </header>
      <div className={styles.content}>{children}</div>
      <footer className={styles.footer}>
        <span>ECHOLOOM · CHARACTER STORIES</span>
        <span>LOCAL PREVIEW</span>
      </footer>
    </main>
  );
}

export function AccountForm({
  setup,
  onDone,
  compact = false,
}: {
  compact?: boolean;
  setup: boolean;
  onDone: () => void;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const id = useId();

  return (
    <section aria-labelledby={`${id}-title`} className={styles.authSection}>
      <div className={styles.intro}>
        <span className={styles.eyebrow}>YOUR STORY STUDIO</span>
        <h1 id={`${id}-title`} className={styles.heading}>
          {setup ? "Make it yours." : "Welcome back."}
        </h1>
        {!compact && (
          <p className={styles.description}>
            {setup
              ? "Save your characters and stories."
              : "Pick up where you left off."}
          </p>
        )}
      </div>

      <form
        className={styles.form}
        onSubmit={async (event) => {
          event.preventDefault();
          if (busy) return;
          setBusy(true);
          setError("");
          try {
            await api(`/account/${setup ? "register" : "login"}`, {
              username,
              password,
            });
            window.dispatchEvent(new Event("echoloom-account-change"));
            // The caller reloads the same URL, including ?character=... .
            onDone();
          } catch (cause) {
            setError(cause instanceof Error ? cause.message : "Please try again.");
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className={styles.formHeading}>
          <h2>{setup ? "Create account" : "Sign in"}</h2>
          <span>{setup ? "01 / START HERE" : "YOUR ACCOUNT"}</span>
        </div>

        <label className={styles.field} htmlFor={`${id}-username`}>
          <span>Username</span>
          <input
            id={`${id}-username`}
            required
            minLength={3}
            maxLength={80}
            pattern="[a-zA-Z0-9_.-]+"
            title="3–80 characters: letters, numbers, underscore, period, or hyphen"
            autoComplete="username"
            spellCheck={false}
            placeholder="Your username"
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            disabled={busy}
          />
        </label>

        <div className={styles.field}>
          <label htmlFor={`${id}-password`} className={styles.fieldLabel}>Password</label>
          <span className={styles.passwordRow}>
            <input
              id={`${id}-password`}
              required
              type={showPassword ? "text" : "password"}
              minLength={10}
              maxLength={128}
              autoComplete={setup ? "new-password" : "current-password"}
              placeholder={setup ? "At least 10 characters" : "Enter your password"}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              disabled={busy}
            />
            <button
              className={styles.passwordToggle}
              type="button"
              onClick={() => setShowPassword((value) => !value)}
              aria-label={showPassword ? "Hide password" : "Show password"}
              aria-pressed={showPassword}
              disabled={busy}
            >
              {showPassword ? "Hide" : "Show"}
            </button>
          </span>
        </div>

        {error && (
          <p role="alert" className={styles.error}>{error}</p>
        )}

        <button className={styles.primaryButton} type="submit" disabled={busy}>
          {busy ? "Please wait…" : setup ? "Create account" : "Sign in"}
          {!busy && <span aria-hidden="true">→</span>}
        </button>
      </form>

      <p className={styles.note}>
        Local demo account: no password recovery. Use a unique password and keep this installation private.
      </p>
    </section>
  );
}

/** Public Marketplace routes stay browsable without a local account. */
function isPrivateRoute(pathname: string | null): boolean {
  if (pathname === null) return true;
  // Private Character detail is under the Marketplace URL hierarchy for a
  // consistent Discover UX, but still requires owner authentication.
  if (pathname.startsWith("/marketplace/private/")) return true;
  return !(
    pathname === "/account" ||
    pathname === "/" ||
    pathname === "/marketplace" ||
    pathname.startsWith("/marketplace/")
  );
}

export function AccountShell({
  children,
  hideStatus = false,
}: {
  children: React.ReactNode;
  hideStatus?: boolean;
}) {
  const pathname = usePathname();
  const privateRoute = isPrivateRoute(pathname);
  // Local bootstrap supports creating/rehearsing characters before the first
  // account exists (as the API already does). Publishing is different: it
  // always requires an authenticated owner, even on a fresh installation.
  const publishingRoute =
    pathname === "/characters/publish" ||
    pathname?.startsWith("/characters/publish/") === true;
  const [account, setAccount] = useState<AccountState | null>(null);
  const [statusError, setStatusError] = useState(false);

  useEffect(() => {
    let active = true;
    const refresh = () => {
      void api<AccountState>("/account/session")
        .then((next) => {
          if (!active) return;
          setAccount(next);
          setStatusError(false);
        })
        .catch(() => {
          if (active) setStatusError(true);
        });
    };
    refresh();
    window.addEventListener("echoloom-account-change", refresh);
    window.addEventListener("echoloom-auth-required", refresh);
    return () => {
      active = false;
      window.removeEventListener("echoloom-account-change", refresh);
      window.removeEventListener("echoloom-auth-required", refresh);
    };
  }, []);

  if (privateRoute && !account) {
    return (
      <AccountPageFrame>
        <section className={styles.statusSection} role="status">
          <span className={styles.eyebrow}>YOUR STORY STUDIO</span>
          <h1 className={styles.heading}>
            {statusError ? "Connection unavailable." : "Opening your library…"}
          </h1>
          <p className={styles.description}>
            {statusError
              ? "We couldn't check your local account. Make sure FastAPI is running."
              : "Checking your Echoloom account."}
          </p>
          {statusError && (
            <button className={styles.primaryButton} type="button" onClick={() => window.location.reload()}>
              Retry <span aria-hidden="true">→</span>
            </button>
          )}
        </section>
      </AccountPageFrame>
    );
  }

  if (
    privateRoute &&
    account &&
    !account.authenticated &&
    (!account.setup_required || publishingRoute)
  ) {
    return (
      <AccountPageFrame>
        <AccountForm setup={account.setup_required} onDone={() => window.location.reload()} />
      </AccountPageFrame>
    );
  }

  return (
    <>
      {account?.authenticated && !hideStatus && (
        <div className="account-status">
          <span>Local account: {account.username}</span>
          <button
            type="button"
            onClick={async () => {
              await api("/account/logout", {});
              window.location.reload();
            }}
          >
            Sign out
          </button>
        </div>
      )}
      {children}
    </>
  );
}

/** Public account hub: the server remains responsible for registration and session permissions. */
export function AccountManagement() {
  const [account, setAccount] = useState<AccountState | null>(null);
  const [wallet, setWallet] = useState<string | null>(null);
  const [walletStatus, setWalletStatus] = useState("Loading payout wallet…");
  const [mode, setMode] = useState<"login" | "register">("login");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    let active = true;
    api<AccountState>("/account/session").then(async next => {
      if (!active) return;
      setAccount(next);
      if (next.authenticated) {
        try {
          const earnings = await api<{ payout_wallet: string | null }>("/payments/creator/earnings");
          if (active) { setWallet(earnings.payout_wallet); setWalletStatus("Not configured"); }
        } catch {
          if (active) setWalletStatus("Wallet status unavailable");
        }
      }
    }).catch(cause => { if (active) setError(cause instanceof Error ? cause.message : "Connection unavailable."); });
    return () => { active = false; };
  }, [reload]);

  async function signOut() {
    setBusy(true);
    setError("");
    try {
      await api("/account/logout", {});
      window.location.assign("/account");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Sign out failed.");
      setBusy(false);
    }
  }

  return <AccountPageFrame>
    {!account ? <section className={styles.statusSection}>
      <h1 className={styles.heading}>{error ? "Connection unavailable." : "Opening your account…"}</h1>
      {error && <><p role="alert" className={styles.error}>{error}</p><button className={styles.primaryButton} onClick={() => { setError(""); setReload(n => n + 1); }}>Retry</button></>}
    </section> : account.authenticated ? <section className={styles.authSection}>
      <div className={styles.intro}>
        <span className={styles.eyebrow}>MY ACCOUNT</span>
        <h1 className={styles.heading}>{account.username}</h1>
        <p className={styles.description}>Signed in to Echoloom</p>
      </div>
      <div className={styles.managePanel}>
        <h2>Creator payout wallet</h2>
        <p className={styles.walletAddress}>{wallet || walletStatus}</p>
        <Link className={styles.manageLink} href="/characters/publish">Manage payout wallet <span aria-hidden="true">→</span></Link>
        <Link className={styles.manageLink} href="/characters/earnings">Creator earnings <span aria-hidden="true">→</span></Link>
        <Link className={styles.manageLink} href="/characters">My characters <span aria-hidden="true">→</span></Link>
        <Link className={styles.manageLink} href="/rehearsal">My stories <span aria-hidden="true">→</span></Link>
      </div>
      {error && <p role="alert" className={styles.error}>{error}</p>}
      <button className={styles.primaryButton} type="button" disabled={busy} onClick={() => void signOut()}>{busy ? "Signing out…" : "Sign out"}</button>
      <p className={styles.note}>Sign out to switch accounts. Your characters, stories and verified payout wallet remain saved. Switch the active wallet separately in Phantom.</p>
    </section> : <>
      <AccountForm key={mode} setup={account.setup_required || mode === "register"} onDone={() => window.location.assign("/account")} />
      {!account.setup_required && <button type="button" className={styles.switchMode} onClick={() => setMode(m => m === "login" ? "register" : "login")}>{mode === "login" ? "New to Echoloom? Create account" : "Already have an account? Sign in"}</button>}
    </>}
  </AccountPageFrame>;
}
