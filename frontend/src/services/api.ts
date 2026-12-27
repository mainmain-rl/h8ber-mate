import axios from 'axios';
import type { AxiosError } from 'axios';
import type {
  LoginRequest,
  Token,
  DeploymentInfo,
  Schedule,
  ScheduleCreate,
  ScheduleUpdate,
  ApiError,
  User,
  UserCreate,
  UserUpdate,
  UserListResponse,
  ApiKey,
  ApiKeyCreate,
  ApiKeyCreated,
} from '../types';

declare module 'axios' {
  interface InternalAxiosRequestConfig {
    _retry?: boolean;
  }
}

// Create axios instance
const api = axios.create({
  baseURL: '/api',
  headers: {
    'Content-Type': 'application/json',
  },
});

export const getApiErrorMessage = (error: unknown, fallback: string): string => {
  if (axios.isAxiosError<ApiError>(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string' && detail) {
      return detail;
    }
    if (Array.isArray(detail) && detail[0]?.msg) {
      return detail[0].msg.replace('Value error, ', '');
    }
  }

  return fallback;
};

// Request interceptor to add auth token
api.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('access_token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => Promise.reject(error)
);

const clearSession = () => {
  localStorage.removeItem('access_token');
  localStorage.removeItem('refresh_token');
  localStorage.removeItem('user_email');
  localStorage.removeItem('user_role');
  window.location.href = '/login';
};

// A refresh token works only once: requests that fail together must share one refresh.
let refreshing: Promise<string> | null = null;

const refreshAccessToken = (refreshToken: string): Promise<string> => {
  refreshing ??= authAPI
    .refresh(refreshToken)
    .then((tokenData) => {
      localStorage.setItem('access_token', tokenData.access_token);
      localStorage.setItem('refresh_token', tokenData.refresh_token);
      return tokenData.access_token;
    })
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
};

// On these, a 401 is the answer itself, not an expired access token.
const NO_REFRESH_URLS = ['/auth/login', '/auth/refresh', '/auth/logout'];

// Response interceptor to handle errors and auto-refresh tokens
api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError<ApiError>) => {
    const originalRequest = error.config;

    if (error.response?.status !== 401 || !originalRequest || NO_REFRESH_URLS.includes(originalRequest.url ?? '')) {
      return Promise.reject(error);
    }

    const refreshToken = localStorage.getItem('refresh_token');
    if (originalRequest._retry || !refreshToken) {
      clearSession();
      return Promise.reject(error);
    }
    originalRequest._retry = true;

    try {
      await refreshAccessToken(refreshToken);
    } catch (refreshError) {
      // Only a refused token ends the session, not a network error or the rate limit
      if (axios.isAxiosError(refreshError) && refreshError.response?.status === 401) {
        clearSession();
      }
      return Promise.reject(refreshError);
    }

    // The request interceptor adds the new token
    return api(originalRequest);
  }
);

// Auth API - Simple admin password authentication
export const authAPI = {
  login: async (credentials: LoginRequest): Promise<Token> => {
    const response = await api.post<Token>('/auth/login', credentials);
    return response.data;
  },

  refresh: async (refreshToken: string): Promise<Token> => {
    const response = await api.post<Token>('/auth/refresh', {
      refresh_token: refreshToken,
    });
    return response.data;
  },

  logout: async (refreshToken: string): Promise<void> => {
    await api.post('/auth/logout', {
      refresh_token: refreshToken,
    });
  },

  changePassword: async (currentPassword: string, newPassword: string): Promise<{ message: string }> => {
    const response = await api.post<{ message: string }>('/auth/change-password', {
      current_password: currentPassword,
      new_password: newPassword,
    });
    return response.data;
  },
};

// Schedules API
export const schedulesAPI = {
  getAll: async (): Promise<Schedule[]> => {
    const response = await api.get<Schedule[]>('/schedules');
    return response.data;
  },

  create: async (schedule: ScheduleCreate): Promise<Schedule> => {
    const response = await api.post<Schedule>('/schedules', schedule);
    return response.data;
  },

  update: async (id: number, schedule: ScheduleUpdate): Promise<Schedule> => {
    const response = await api.patch<Schedule>(`/schedules/${id}`, schedule);
    return response.data;
  },

  delete: async (id: number): Promise<void> => {
    await api.delete(`/schedules/${id}`);
  },
};

// K8s API (Simplified - single cluster)
export const k8sAPI = {
  getNamespaces: async (): Promise<string[]> => {
    const response = await api.get<string[]>('/namespaces');
    return response.data;
  },

  getDeployments: async (namespace: string): Promise<DeploymentInfo[]> => {
    const response = await api.get<DeploymentInfo[]>(
      `/namespaces/${namespace}/deployments`
    );
    return response.data;
  },
};

// Users API
export const usersAPI = {
  getAll: async (skip = 0, limit = 100): Promise<UserListResponse> => {
    const response = await api.get<UserListResponse>('/users', {
      params: { skip, limit },
    });
    return response.data;
  },

  create: async (user: UserCreate): Promise<User> => {
    const response = await api.post<User>('/users', user);
    return response.data;
  },

  update: async (id: number, user: UserUpdate): Promise<User> => {
    const response = await api.patch<User>(`/users/${id}`, user);
    return response.data;
  },

  delete: async (id: number): Promise<void> => {
    await api.delete(`/users/${id}`);
  },
};

// API Keys API
export const apiKeysAPI = {
  getAll: async (): Promise<ApiKey[]> => {
    const response = await api.get<ApiKey[]>('/api-keys');
    return response.data;
  },

  create: async (apiKey: ApiKeyCreate): Promise<ApiKeyCreated> => {
    const response = await api.post<ApiKeyCreated>('/api-keys', apiKey);
    return response.data;
  },

  delete: async (id: number): Promise<void> => {
    await api.delete(`/api-keys/${id}`);
  },
};

export default api;
