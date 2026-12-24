import { useQueryClient } from '@tanstack/react-query'
import { Building2 } from 'lucide-react'
import { useAuth } from '../../context/useAuth'
import { companyKey } from '../../context/useCompany'
import { plural } from '../../lib/format'
import type { Company } from '../../types/company'
import { Modal, ModalHeader } from '../ui/Modal'
import { AiDataNotice } from './AiDataNotice'
import { DeleteCompany } from './DeleteCompany'
import { ImportForm } from './ImportForm'

const TITLE_ID = 'company-title'

/** The person's own company: import its records, or delete it. */
export function CompanyDialog({
  company,
  onClose,
  onDeleted,
}: {
  company: Company
  onClose: () => void
  onDeleted: () => void
}) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: companyKey(user?.id) })

  return (
    <Modal open onClose={onClose} labelledBy={TITLE_ID} className="max-w-xl">
      <ModalHeader
        id={TITLE_ID}
        title={company.name}
        icon={<Building2 aria-hidden />}
        description={`${company.currency} · ${plural(company.customers, 'customer')} · ${plural(company.invoices, 'invoice')} · ${plural(company.payments, 'payment')}`}
      />
      <div className="space-y-5">
        <AiDataNotice />
        <ImportForm onImported={refresh} />
        <div className="border-t border-line pt-4">
          <DeleteCompany
            name={company.name}
            onDeleted={async () => {
              onDeleted()
              await refresh()
            }}
          />
        </div>
      </div>
    </Modal>
  )
}
