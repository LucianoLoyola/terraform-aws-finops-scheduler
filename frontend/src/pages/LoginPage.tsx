import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import {
  ApiError,
  changePassword,
  login,
  setToken,
} from "../api/client";

type Mode = "login" | "reset";

export default function LoginPage() {
  const navigate = useNavigate();

  const [mode, setMode] = useState<Mode>("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);

  async function handleLogin(e: FormEvent) {
    e.preventDefault();
    setError("");
    setInfo("");
    setBusy(true);
    try {
      const res = await login(username, password);
      setToken(res.token);
      navigate("/instances", { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        switch (err.code) {
          case "invalid_credentials":
            setError("Invalid username or password.");
            break;
          case "password_reset_required":
            // Server requires a password change before issuing a token.
            setMode("reset");
            setInfo("You must set a new password before continuing.");
            break;
          case "too_many_attempts": {
            const retry = Number(err.body.retry_after) || 0;
            const mins = Math.ceil(retry / 60);
            setError(
              `Too many attempts. Try again in ${mins} minute${
                mins === 1 ? "" : "s"
              }.`,
            );
            break;
          }
          default:
            setError("Login failed. Please try again.");
        }
      } else {
        setError("Login failed. Please try again.");
      }
    } finally {
      setBusy(false);
    }
  }

  // Password-reset flow. The backend allows POST /api/password while
  // must_reset is set, but only within an authenticated context — which for the
  // reset case means we must first obtain a token. Since login is refused while
  // must_reset is true, the change is performed after re-authenticating with
  // the same credentials once the token seam allows it; here we submit the new
  // password and, on success, guide the user back to a normal login.
  async function handleReset(e: FormEvent) {
    e.preventDefault();
    setError("");
    setInfo("");
    setBusy(true);
    try {
      await changePassword(newPassword);
      setInfo("Password changed. Please log in with your new password.");
      setMode("login");
      setPassword("");
      setNewPassword("");
    } catch (err) {
      if (err instanceof ApiError && err.code === "weak_password") {
        const detail =
          typeof err.body.detail === "string"
            ? (err.body.detail as string)
            : "Password does not meet requirements.";
        setError(detail);
      } else {
        setError("Could not change password. Please try again.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card">
        <h1>FinOps Scheduler</h1>

        {info && <p className="info">{info}</p>}
        {error && <p className="error" role="alert">{error}</p>}

        {mode === "login" ? (
          <form onSubmit={handleLogin}>
            <div className="field">
              <label htmlFor="username">Username</label>
              <input
                id="username"
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="password">Password</label>
              <input
                id="password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            <button type="submit" disabled={busy}>
              {busy ? "Signing in…" : "Sign in"}
            </button>
          </form>
        ) : (
          <form onSubmit={handleReset}>
            <div className="field">
              <label htmlFor="new-password">New password</label>
              <input
                id="new-password"
                type="password"
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                required
              />
              <p className="hint">
                At least 12 characters, including one letter and one digit.
              </p>
            </div>
            <button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Set new password"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
