import axios from "axios";

const API_BASE = process.env.REACT_APP_API_BASE || "http://localhost:8000";

// -----------------------
// Token helpers
// -----------------------
const ACCESS_KEY = "mentalchat_token";
const REFRESH_KEY = "mentalchat_refresh";

function getAccessToken() {
  return sessionStorage.getItem(ACCESS_KEY);
}

function getRefreshToken() {
  return sessionStorage.getItem(REFRESH_KEY);
}

function setTokens(access, refresh) {
  if (access) sessionStorage.setItem(ACCESS_KEY, access);
  if (refresh) sessionStorage.setItem(REFRESH_KEY, refresh);
}

function clearTokens() {
  sessionStorage.removeItem(ACCESS_KEY);
  sessionStorage.removeItem(REFRESH_KEY);
  window.dispatchEvent(new Event("lamira:auth-expired"));
}

let refreshPromise = null;

function refreshAccessToken() {
  if (!refreshPromise) {
    const refreshToken = getRefreshToken();
    if (!refreshToken) {
      return Promise.reject(new Error("No refresh token is available"));
    }

    refreshPromise = axios
      .post(
        `${API_BASE}/api/auth/refresh`,
        { refresh_token: refreshToken },
        { timeout: 20000 }
      )
      .then((response) => {
        const { access_token, refresh_token } = response.data;
        if (!access_token || !refresh_token) {
          throw new Error("The refresh response did not contain a token pair");
        }
        setTokens(access_token, refresh_token);
        return access_token;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }

  return refreshPromise;
}

const api = axios.create({
  baseURL: API_BASE,
  timeout: 20000,
});

// Attach access token
api.interceptors.request.use((config) => {
  const t = getAccessToken();
  if (t) config.headers.Authorization = `Bearer ${t}`;
  return config;
});

// -----------------------
// Response Interceptor
// -----------------------
api.interceptors.response.use(
  (res) => res,
  async (err) => {
    const originalReq = err.config;

    // 2FA required
    if (
      err.response?.status === 403 &&
      err.response?.data?.detail === "two_factor_required"
    ) {
      return Promise.reject({ twoFactorRequired: true });
    }

    const requestUrl = originalReq?.url || "";
    const isLoginRequest = requestUrl.includes("/api/auth/login");
    const isRefreshRequest = requestUrl.includes("/api/auth/refresh");
    if (
      err.response?.status === 401 &&
      originalReq &&
      !originalReq._retry &&
      !isLoginRequest &&
      !isRefreshRequest
    ) {
      originalReq._retry = true;
      try {
        const accessToken = await refreshAccessToken();
        originalReq.headers = originalReq.headers || {};
        originalReq.headers.Authorization = `Bearer ${accessToken}`;
        return api(originalReq);
      } catch (refreshErr) {
        clearTokens();
        return Promise.reject(refreshErr);
      }
    }

    return Promise.reject(err);
  }
);

// -----------------------
// AUTH API
// -----------------------
export const signup = (payload) =>
  api.post("/api/auth/signup", payload);

export const login = (username, password) => {
  const params = new URLSearchParams();
  params.append("username", username);
  params.append("password", password);
  return api.post("/api/auth/login", params);
};

export const verifyEmail = (token, uid) =>
  api.get(`/api/auth/verify-email?token=${token}&uid=${uid}`);

export const resendVerification = (email) =>
  api.post("/api/auth/resend-verification", null, { params: { email } });


export const requestPasswordReset = (email) =>
  api.post("/api/auth/password-reset/request", { email });

export const confirmPasswordReset = (token, new_password) =>
  api.post("/api/auth/password-reset/confirm", { token, new_password });

// 2FA
export const request2FASetup = () => api.post("/api/auth/2fa/setup");
export const cancel2FASetup = () => api.delete("/api/auth/2fa/setup");

export function confirm2FAVerify({ username, otp_code, otp_code_secret }) {
  return api.post("/api/auth/2fa/verify", {
    username,
    otp_code,
    otp_code_secret,
  });
}



export const disable2FA = (otpCode) =>
  api.post("/api/auth/2fa/disable", { otp_code: otpCode });

export const getCurrentAccount = () => api.get("/api/auth/me");

// -----------------------
// Chat API
// -----------------------
export const postChat = (payload) =>
  api.post("/api/chat", payload, { timeout: 180_000 });

// -----------------------
// History / Analysis
// -----------------------
export const fetchHistory = (uid, limit = 50) =>
  api.get(`/api/history?user_id=${uid}&limit=${limit}`);

export const fetchMood = (uid) =>
  api.get(`/api/mood?user_id=${uid}`);

export const fetchResponseAnalysis = (uid) =>
  api.get(`/api/response-analysis?user_id=${uid}`);

export default api;
