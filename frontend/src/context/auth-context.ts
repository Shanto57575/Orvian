import { createContext } from 'react'
import type { User } from '../types/auth'

export interface AuthContextType {
  user: User | null
  isLoading: boolean
  isAuthenticated: boolean
  isVerified: boolean
  isDemo: boolean
  /** A sign-in, sign-up, verification or sign-out request is in flight. */
  isAuthBusy: boolean
  login: (credentials: { email: string; password: string }) => Promise<void>
  register: (payload: {
    email: string
    password: string
    full_name?: string
  }) => Promise<string>
  verifyOtp: (payload: { email: string; otp: string }) => Promise<void>
  demoLogin: () => Promise<void>
  logout: () => Promise<void>
  logoutAll: () => Promise<void>
  refetchUser: () => Promise<void>
}

export const AuthContext = createContext<AuthContextType | undefined>(undefined)
