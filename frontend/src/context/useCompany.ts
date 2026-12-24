import { useQuery } from '@tanstack/react-query'
import { companyApi } from '../api/company'
import { useAuth } from './useAuth'

/** Everything about the signed-in person's company is cached under this key. */
export const companyKey = (userId: string | undefined) => ['company', userId]

/** The signed-in person's company. The shared demo user has a fixed one, so none is loaded. */
export function useCompany() {
  const { user, isVerified, isDemo } = useAuth()
  const query = useQuery({
    queryKey: companyKey(user?.id),
    queryFn: companyApi.get,
    enabled: Boolean(user) && isVerified && !isDemo,
    gcTime: 0,
  })
  return { ...query, company: query.data?.company }
}
