import React, { useEffect, useState } from "react";
import * as QRCode from "qrcode";
import {
  FiAlertCircle,
  FiCheckCircle,
  FiCopy,
  FiKey,
  FiLock,
  FiLogOut,
  FiMail,
  FiShield,
  FiUser,
} from "react-icons/fi";
import { useAuth } from "../hooks/useAuth";
import {
  confirm2FAVerify,
  cancel2FASetup,
  disable2FA,
  getCurrentAccount,
  request2FASetup,
  resendVerification,
} from "../api/apiClient";
import "./AccountSettings.css";

function errorMessage(error, fallback) {
  const detail = error?.response?.data?.detail;
  return typeof detail === "string" ? detail : fallback;
}

export default function AccountSettings() {
  const { user, logout } = useAuth();
  const [account, setAccount] = useState(user || null);
  const [loadingAccount, setLoadingAccount] = useState(true);
  const [accountLoadError, setAccountLoadError] = useState(false);
  const [accountReload, setAccountReload] = useState(0);
  const [operation, setOperation] = useState("");
  const [notice, setNotice] = useState(null);
  const [setup, setSetup] = useState(null);
  const [qrImage, setQrImage] = useState("");
  const [setupCode, setSetupCode] = useState("");
  const [disableCode, setDisableCode] = useState("");
  const [showDisableForm, setShowDisableForm] = useState(false);

  useEffect(() => {
    let active = true;

    if (!user?.username) {
      setLoadingAccount(false);
      setAccountLoadError(false);
      return () => {
        active = false;
      };
    }

    setLoadingAccount(true);
    getCurrentAccount()
      .then(({ data }) => {
        if (active) {
          setAccount(data);
          setAccountLoadError(false);
        }
      })
      .catch((error) => {
        if (active) {
          setAccount(user);
          setAccountLoadError(true);
          setNotice({
            type: "error",
            text: errorMessage(error, "Couldn't load your account details."),
          });
        }
      })
      .finally(() => {
        if (active) setLoadingAccount(false);
      });

    return () => {
      active = false;
    };
  }, [user, accountReload]);

  const twoFAEnabled = Boolean(account?.two_fa_enabled);
  const initials = (account?.username || "U").slice(0, 2).toUpperCase();
  const accountStatus = loadingAccount
    ? "Checking"
    : accountLoadError
      ? "Unavailable"
      : account?.is_email_verified
        ? "Verified"
        : "Unverified";

  async function beginSetup() {
    setOperation("setup");
    setNotice(null);
    setShowDisableForm(false);
    try {
      const { data } = await request2FASetup();
      const image = await QRCode.toDataURL(data.otp_auth_url, {
        width: 220,
        margin: 2,
      });
      setSetup(data);
      setQrImage(image);
      setSetupCode("");
    } catch (error) {
      setNotice({
        type: "error",
        text: errorMessage(error, "Couldn't start two-factor setup. Try again."),
      });
    } finally {
      setOperation("");
    }
  }

  async function cancelSetup() {
    setOperation("cancel");
    setNotice(null);
    try {
      await cancel2FASetup();
      setSetup(null);
      setQrImage("");
      setSetupCode("");
    } catch (error) {
      setNotice({
        type: "error",
        text: errorMessage(error, "Couldn't cancel setup. Please try again."),
      });
    } finally {
      setOperation("");
    }
  }

  async function verifySetup(event) {
    event.preventDefault();
    if (!setup || !/^\d{6}$/.test(setupCode)) {
      setNotice({ type: "error", text: "Enter the 6-digit code from your authenticator app." });
      return;
    }

    setOperation("verify");
    setNotice(null);
    try {
      await confirm2FAVerify({
        username: account.username,
        otp_code: setupCode,
        otp_code_secret: setup.secret,
      });
      setAccount((current) => ({ ...current, two_fa_enabled: true }));
      setSetup(null);
      setQrImage("");
      setSetupCode("");
      setNotice({ type: "success", text: "Two-factor authentication is enabled." });
    } catch (error) {
      setNotice({
        type: "error",
        text: errorMessage(error, "That code wasn't accepted. Check it and try again."),
      });
    } finally {
      setOperation("");
    }
  }

  async function turnOffTwoFA(event) {
    event.preventDefault();
    if (!/^\d{6}$/.test(disableCode)) {
      setNotice({ type: "error", text: "Enter the 6-digit code from your authenticator app." });
      return;
    }

    setOperation("disable");
    setNotice(null);
    try {
      await disable2FA(disableCode);
      setAccount((current) => ({ ...current, two_fa_enabled: false }));
      setDisableCode("");
      setShowDisableForm(false);
      setNotice({ type: "success", text: "Two-factor authentication has been turned off." });
    } catch (error) {
      setNotice({
        type: "error",
        text: errorMessage(error, "Couldn't turn off two-factor authentication."),
      });
    } finally {
      setOperation("");
    }
  }

  async function sendVerificationEmail() {
    setOperation("email");
    setNotice(null);
    try {
      await resendVerification(account.email);
      setNotice({ type: "success", text: "A new verification email has been sent." });
    } catch (error) {
      setNotice({
        type: "error",
        text: errorMessage(error, "Couldn't send the verification email. Try again."),
      });
    } finally {
      setOperation("");
    }
  }

  async function copySetupSecret() {
    try {
      await navigator.clipboard.writeText(setup.secret);
      setNotice({ type: "success", text: "Setup key copied to clipboard." });
    } catch {
      setNotice({ type: "error", text: "Couldn't copy the setup key. Select and copy it manually." });
    }
  }

  return (
    <div className="settings-page">
      <header className="settings-page-header">
        <div>
          <p className="settings-eyebrow">YOUR ACCOUNT</p>
          <h1>Settings</h1>
          <p className="settings-intro">Manage your profile and keep your account secure.</p>
        </div>
        <div className="settings-user-badge" aria-hidden="true">{initials}</div>
      </header>

      {notice && (
        <div
          className={`settings-notice ${notice.type}`}
          role={notice.type === "error" ? "alert" : "status"}
          aria-live="polite"
        >
          {notice.type === "error" ? <FiAlertCircle /> : <FiCheckCircle />}
          <span>{notice.text}</span>
          {accountLoadError && (
            <button
              className="settings-button secondary"
              type="button"
              onClick={() => setAccountReload((value) => value + 1)}
              disabled={loadingAccount}
            >
              {loadingAccount ? "Retrying…" : "Retry"}
            </button>
          )}
        </div>
      )}

      <section className="settings-panel account-panel" aria-labelledby="account-title">
        <div className="settings-panel-heading">
          <div className="settings-icon"><FiUser /></div>
          <div>
            <h2 id="account-title">Account</h2>
            <p>Your profile and email address</p>
          </div>
        </div>

        <div className="account-details">
          <div className="account-avatar" aria-hidden="true">{initials}</div>
          <div className="account-identity">
            <strong>{account?.username || user?.username || "Account"}</strong>
            <span>{account?.email || "Email unavailable"}</span>
          </div>
          <span className={`settings-status ${accountLoadError ? "neutral" : account?.is_email_verified ? "verified" : "pending"}`}>
            {account?.is_email_verified ? <FiCheckCircle /> : <FiAlertCircle />}
            {accountStatus}
          </span>
        </div>

        {!accountLoadError && !account?.is_email_verified && account?.email && (
          <div className="settings-inline-action">
            <div className="settings-action-copy">
              <FiMail />
              <span>Verify your email to help protect your account.</span>
            </div>
            <button
              className="settings-button secondary"
              type="button"
              onClick={sendVerificationEmail}
              disabled={Boolean(operation) || loadingAccount}
            >
              {operation === "email" ? "Sending…" : "Resend email"}
            </button>
          </div>
        )}
      </section>

      <section className="settings-panel security-panel" aria-labelledby="security-title">
        <div className="settings-panel-heading">
          <div className="settings-icon"><FiShield /></div>
          <div>
            <h2 id="security-title">Security</h2>
            <p>Add an extra layer of protection when you sign in.</p>
          </div>
        </div>

        <div className="security-status-row">
          <div className="security-status-copy">
            <div className="security-status-icon"><FiLock /></div>
            <div>
              <strong>Authenticator app</strong>
              <span>
                {twoFAEnabled
                  ? "A verification code is required when you sign in."
                  : "Use a one-time code from an authenticator app."}
              </span>
            </div>
          </div>
          <span className={`settings-status ${twoFAEnabled ? "verified" : "neutral"}`}>
            {loadingAccount ? "Checking" : accountLoadError ? "Unavailable" : twoFAEnabled ? "On" : "Off"}
          </span>
        </div>

        {setup ? (
          <form className="twofa-setup" onSubmit={verifySetup}>
            <div className="twofa-setup-heading">
              <div className="settings-icon small"><FiKey /></div>
              <div>
                <h3>Connect your authenticator</h3>
                <p>Scan the QR code, then enter the 6-digit code it generates.</p>
              </div>
            </div>
            {qrImage && <img className="twofa-qr" src={qrImage} alt="Authenticator setup QR code" />}
            <div className="setup-secret">
              <span>Can’t scan? Enter this setup key manually:</span>
              <div className="setup-secret-value">
                <code>{setup.secret}</code>
                <button type="button" onClick={copySetupSecret} aria-label="Copy setup key">
                  <FiCopy />
                </button>
              </div>
            </div>
            <label className="settings-field">
              <span>Verification code</span>
              <input
                autoComplete="one-time-code"
                inputMode="numeric"
                pattern="[0-9]{6}"
                maxLength={6}
                value={setupCode}
                onChange={(event) => setSetupCode(event.target.value.replace(/\D/g, "").slice(0, 6))}
                placeholder="000000"
                aria-label="6-digit authenticator code"
              />
            </label>
            <div className="settings-form-actions">
              <button
                className="settings-button secondary"
                type="button"
                onClick={cancelSetup}
                disabled={Boolean(operation)}
              >
                {operation === "cancel" ? "Cancelling…" : "Cancel"}
              </button>
              <button className="settings-button primary" type="submit" disabled={Boolean(operation)}>
                {operation === "verify" ? "Verifying…" : "Verify and enable"}
              </button>
            </div>
          </form>
        ) : showDisableForm ? (
          <form className="twofa-disable" onSubmit={turnOffTwoFA}>
            <p>Confirm it’s you by entering a code from your authenticator app.</p>
            <label className="settings-field">
              <span>Authenticator code</span>
              <input
                autoComplete="one-time-code"
                inputMode="numeric"
                pattern="[0-9]{6}"
                maxLength={6}
                value={disableCode}
                onChange={(event) => setDisableCode(event.target.value.replace(/\D/g, "").slice(0, 6))}
                placeholder="000000"
                aria-label="6-digit authenticator code to turn off two-factor authentication"
              />
            </label>
            <div className="settings-form-actions">
              <button
                className="settings-button secondary"
                type="button"
                onClick={() => {
                  setShowDisableForm(false);
                  setDisableCode("");
                }}
                disabled={Boolean(operation)}
              >
                Cancel
              </button>
              <button className="settings-button danger" type="submit" disabled={Boolean(operation)}>
                {operation === "disable" ? "Turning off…" : "Turn off 2FA"}
              </button>
            </div>
          </form>
        ) : (
          <div className="settings-security-actions">
            <p>
              {twoFAEnabled
                ? "You can turn this off after confirming with a current code."
                : "Setup takes about a minute and works with most authenticator apps."}
            </p>
            <button
              className={`settings-button ${twoFAEnabled ? "secondary" : "primary"}`}
              type="button"
              onClick={twoFAEnabled ? () => setShowDisableForm(true) : beginSetup}
              disabled={Boolean(operation) || loadingAccount || accountLoadError || !account?.username}
            >
              {operation === "setup" ? "Preparing setup…" : twoFAEnabled ? "Turn off 2FA" : "Set up 2FA"}
            </button>
          </div>
        )}
      </section>

      <footer className="settings-footer">
        <span>Changes to your security settings take effect immediately.</span>
        <button className="settings-button logout" type="button" onClick={logout}>
          <FiLogOut /> Sign out
        </button>
      </footer>
    </div>
  );
}
