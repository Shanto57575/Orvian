import { Alert } from '../ui/Alert'

export function AiDataNotice() {
  return (
    <Alert tone="warning">
      To answer questions, Orvian sends customer names, invoice amounts and
      document text to outside AI providers. Only add data you are allowed to
      share with them.
    </Alert>
  )
}
