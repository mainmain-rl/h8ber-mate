import React, { useState, useEffect, ReactNode } from 'react';
import { authAPI } from '../services/api';
import type { LoginRequest } from '../types';
import { AuthContext } from './auth-context';

interface AuthProviderProps {
  children: ReactNode;
}

export const AuthProvider: React.FC<AuthProviderProps> = ({ children }) => {
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [loading, setLoading] = useState(true);
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [userRole, setUserRole] = useState<string | null>(null);

  // Check if token exists on mount
  useEffect(() => {
    const token = localStorage.getItem('access_token');
    const refreshToken = localStorage.getItem('refresh_token');
    const email = localStorage.getItem('user_email');
    const role = localStorage.getItem('user_role');

    if (token && refreshToken && email && role) {
      setIsAuthenticated(true);
      setUserEmail(email);
      setUserRole(role);
    }
    setLoading(false);
  }, []);

  const login = async (credentials: LoginRequest) => {
    const tokenData = await authAPI.login(credentials);
    localStorage.setItem('access_token', tokenData.access_token);
    localStorage.setItem('refresh_token', tokenData.refresh_token);
    localStorage.setItem('user_email', tokenData.email);
    localStorage.setItem('user_role', tokenData.role);
    setIsAuthenticated(true);
    setUserEmail(tokenData.email);
    setUserRole(tokenData.role);
  };

  const logout = async () => {
    const refreshToken = localStorage.getItem('refresh_token');

    // Call backend to revoke refresh token
    if (refreshToken) {
      try {
        await authAPI.logout(refreshToken);
      } catch (error) {
        console.error('Logout error:', error);
        // Continue with local logout even if backend call fails
      }
    }

    // Clear local storage
    localStorage.removeItem('access_token');
    localStorage.removeItem('refresh_token');
    localStorage.removeItem('user_email');
    localStorage.removeItem('user_role');
    setIsAuthenticated(false);
    setUserEmail(null);
    setUserRole(null);
  };

  const value = {
    loading,
    login,
    logout,
    isAuthenticated,
    userEmail,
    userRole,
    isAdmin: userRole === 'admin',
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};
