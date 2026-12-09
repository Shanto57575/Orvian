---
doc_key: DOC-OPS-SOP
title: Accounts Receivable Ledger, Tax & Cash Application Operating Procedures
category: operating_procedures
version: v1.4
effective_date: 2026-02-15
---

<!-- page: 1 -->
## Section 1: Invoice Issuance, Numbering & Tax Calculation
Procedure owner: Controller. These procedures keep the accounts receivable ledger accurate.

- **Numbering:** invoices are numbered in sequence (for example INV-000123), and a number is never reused, even after a void.
- **Amounts:** subtotal, tax and total are recorded in whole cents, and the total always equals the subtotal plus tax.
- **Sales tax:** unless the customer has a valid tax-exemption certificate on file, supply invoices carry **8.0% sales tax** on the subtotal.
- **Invoice status:** every invoice is in one of three states:
  - **Open:** issued and not yet paid in full; an unpaid balance remains.
  - **Paid:** paid in full.
  - **Void:** cancelled before any payment; excluded from invoiced revenue and open receivables.
- **Disputes** do not change the status. A disputed invoice stays open, is flagged with the dispute date and reason, and is handled under the dispute policy (DOC-REFUNDS).

<!-- page: 2 -->
## Section 2: Cash Application & Remittance Posting SLAs
Each incoming payment must be matched to a specific invoice number and posted to the ledger within these service levels:

- **ACH and bank transfers:** within **24 hours (1 business day)** of bank settlement.
- **Card payments:** within **24 hours** of the card processor's batch capture.
- **Paper checks:** within **3 business days** of lockbox receipt.
- **Partial payments** reduce the invoice's unpaid balance, but the invoice stays open and keeps aging from its original due date until the balance reaches 0.00 USD.

## Section 3: Invoice Voiding Rules & Month-End Close Cutoff
- **When an invoice may be voided:** only if all three conditions are met:
  1. no payment has been applied to it;
  2. it is no more than **30 calendar days** past its issue date; and
  3. the Controller approves the reason, such as a duplicate invoice or an order cancelled before shipment.
- **Older or partly paid invoices** cannot be voided. They must be corrected with a credit memo under the refunds policy (DOC-REFUNDS).
- **Month-end close:** the accounts receivable subledger closes at 17:00 UTC on the **3rd business day of the following calendar month**.
