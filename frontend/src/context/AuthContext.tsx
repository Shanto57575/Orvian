import { useCallback, useMemo, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { authApi } from '../api/auth'
import type { User } from '../types/auth'
import { AuthContext } from './auth-context'

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()

  const {
    data: user,
    isLoading,
    refetch,
  } = useQuery<User | null>({
    queryKey: ['auth', 'me'],
    queryFn: async () => {
      try {
        return await authApi.getMe()
      } catch {
        return null
      }
    },
    staleTime: 5 * 60 * 1000,
    retry: false,
  })

  const loginMutation = useMutation({
    mutationFn: authApi.login,
    onSuccess: (data) => {
      queryClient.setQueryData(['auth', 'me'], data.user)
    },
  })

  const demoLoginMutation = useMutation({
    mutationFn: authApi.demoLogin,
    onSuccess: (data) => {
      queryClient.setQueryData(['auth', 'me'], data.user)
    },
  })

  const registerMutation = useMutation({
    mutationFn: authApi.register,
  })

  const verifyOtpMutation = useMutation({
    mutationFn: authApi.verifyOtp,
    onSuccess: (data) => {
      queryClient.setQueryData(['auth', 'me'], data.user)
    },
  })

  const logoutMutation = useMutation({
    mutationFn: authApi.logout,
    onSuccess: () => {
      queryClient.setQueryData(['auth', 'me'], null)
    },
  })

  const logoutAllMutation = useMutation({
    mutationFn: authApi.logoutAll,
    onSuccess: () => {
      queryClient.setQueryData(['auth', 'me'], null)
    },
  })

  // Any sign-in or sign-out in flight. Other auth controls disable themselves meanwhile, so
  // two flows can never race (e.g. demo login finishing after a password login).
  const isAuthBusy =
    loginMutation.isPending ||
    demoLoginMutation.isPending ||
    registerMutation.isPending ||
    verifyOtpMutation.isPending ||
    logoutMutation.isPending ||
    logoutAllMutation.isPending

  const login = useCallback(
    async (credentials: { email: string; password: string }) => {
      await loginMutation.mutateAsync(credentials)
    },
    [loginMutation],
  )

  const demoLogin = useCallback(async () => {
    await demoLoginMutation.mutateAsync()
  }, [demoLoginMutation])

  const register = useCallback(
    async (payload: {
      email: string
      password: string
      full_name?: string
    }) => {
      const response = await registerMutation.mutateAsync(payload)
      return response.message
    },
    [registerMutation],
  )

  const verifyOtp = useCallback(
    async (payload: { email: string; otp: string }) => {
      await verifyOtpMutation.mutateAsync(payload)
    },
    [verifyOtpMutation],
  )

  const { mutateAsync: logoutAsync } = logoutMutation
  const logout = useCallback(async () => {
    await logoutAsync()
  }, [logoutAsync])

  const { mutateAsync: logoutAllAsync } = logoutAllMutation
  const logoutAll = useCallback(async () => {
    await logoutAllAsync()
  }, [logoutAllAsync])

  const refetchUser = useCallback(async () => {
    await refetch()
  }, [refetch])

  const value = useMemo(
    () => ({
      user: user ?? null,
      isLoading,
      isAuthenticated: Boolean(user),
      isVerified: Boolean(user?.is_verified),
      isDemo: user?.role === 'demo',
      isAuthBusy,
      login,
      demoLogin,
      register,
      verifyOtp,
      logout,
      logoutAll,
      refetchUser,
    }),
    [
      user,
      isLoading,
      isAuthBusy,
      login,
      demoLogin,
      register,
      verifyOtp,
      logout,
      logoutAll,
      refetchUser,
    ],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
