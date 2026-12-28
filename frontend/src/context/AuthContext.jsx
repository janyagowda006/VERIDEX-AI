import React, { createContext, useState, useEffect, useCallback } from 'react';
import {
  login as apiLogin,
  getMe as apiGetMe,
  logout as apiLogout,
  getAuthToken,
  subscribeAuthChange
} from '../api/client.js';

export const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  // Cached identity is never sufficient to enter the authenticated workspace.
  const [currentUser, setCurrentUserState] = useState(null);
  const [token, setTokenState] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [authError, setAuthError] = useState(null);

  useEffect(() => {
    const unsubscribe = subscribeAuthChange((user, newToken) => {
      // Notifications may invalidate a session, but only login/getMe can admit one.
      if (!user || !newToken) {
        setCurrentUserState(null);
        setTokenState(null);
      }
    });
    return unsubscribe;
  }, []);

  useEffect(() => {
    const controller = new AbortController();

    const handleUnauthorizedEvent = () => {
      setCurrentUserState(null);
      setTokenState(null);
      setAuthError('Your session has expired. Please sign in again.');
    };
    window.addEventListener('veridex:unauthorized', handleUnauthorizedEvent);

    async function initializeAuth() {
      try {
        const user = await apiGetMe(false, undefined, controller.signal);
        if (!controller.signal.aborted && user && getAuthToken()) {
          setCurrentUserState(user);
          setTokenState(getAuthToken());
        }
      } catch {
        // getMe invalidates the current session on verification failure.
        if (!controller.signal.aborted) {
          setCurrentUserState(null);
          setTokenState(null);
          setAuthError('Unable to verify your session. Please sign in again.');
        }
      } finally {
        if (!controller.signal.aborted) setIsLoading(false);
      }
    }

    initializeAuth();
    return () => {
      controller.abort();
      window.removeEventListener('veridex:unauthorized', handleUnauthorizedEvent);
    };
  }, []);

  const login = useCallback(async (email, password, useMock = false) => {
    setAuthError(null);
    try {
      const response = await apiLogin(email, password, useMock);
      if (getAuthToken() !== response.access_token) {
        throw new Error('Authentication session changed. Please sign in again.');
      }
      setCurrentUserState(response.user);
      setTokenState(response.access_token);
      return response;
    } catch (err) {
      setAuthError(err.detail || err.message || 'Authentication failed. Please verify your credentials.');
      throw err;
    }
  }, []);

  const logout = useCallback(() => {
    apiLogout();
    setCurrentUserState(null);
    setTokenState(null);
    setAuthError(null);
  }, []);

  const refreshUser = useCallback(async () => {
    const existingToken = getAuthToken();
    try {
      const user = await apiGetMe(false);
      if (user && existingToken && getAuthToken() === existingToken) {
        setCurrentUserState(user);
        setTokenState(existingToken);
        return user;
      }
      return null;
    } catch {
      // A failed verification cannot restore a cached identity.
      return null;
    }
  }, []);

  const value = {
    currentUser,
    token,
    isAuthenticated: Boolean(token && currentUser),
    isLoading,
    authError,
    setAuthError,
    login,
    logout,
    refreshUser,
    role: currentUser?.role || null
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export { useAuth } from './useAuth.js';
