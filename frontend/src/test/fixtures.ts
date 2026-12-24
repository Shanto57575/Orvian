import type { CompanyStatus } from '../types/company'

/** A member of the public demo company, whose records nobody can change. */
export const demoCompany: CompanyStatus = {
  company: {
    name: 'Orvian Demo Co',
    currency: 'USD',
    is_demo: true,
    can_manage: false,
    customers: 40,
    invoices: 300,
    payments: 200,
  },
  currencies: ['EUR', 'USD'],
}
