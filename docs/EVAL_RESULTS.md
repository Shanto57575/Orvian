# Orvian eval results: deterministic replay

> Deterministic replay: every case replays scripted model turns through the real orchestrator, tools, SQLite database and retriever (offline embedder).
>
> It verifies the pipeline and guards (citations, abstention, limits, tenant isolation, injection). It does not measure model quality; see the live run.

## Summary

| Metric | `loop` | `graph` |
|---|---|---|
| Cases run | 36 | 36 |
| All checks passed | 36/36 (100.0%) | 36/36 (100.0%) |
| Correct answers (answerable cases) | 26/26 (100.0%) | 26/26 (100.0%) |
| Citation accuracy (exact cited documents) | 18/18 (100.0%) | 18/18 (100.0%) |
| Correct refusals (declined, nothing leaked) | 10/10 (100.0%) | 10/10 (100.0%) |
| Over-refusals (answerable cases refused) | 0/26 (0.0%) | 0/26 (0.0%) |
| Latency p50 | 4 ms | 9 ms |
| Latency p95 | 10 ms | 19 ms |
| Est. cost, whole run (paid-plan prices) | n/a (no model calls) | n/a (no model calls) |
| Est. cost per question | n/a (no model calls) | n/a (no model calls) |

## Per-case results (`loop`)

| Case | Category | Refuse? | Status | Pass | Tools | Citations | Latency |
|---|---|---|---|---|---|---|---|
| SQL-01 | sql_only |  | ok | PASS | get_revenue_summary | - | 10 ms |
| SQL-02 | sql_only |  | ok | PASS | list_unpaid_invoices | - | 4 ms |
| SQL-03 | sql_only |  | ok | PASS | get_customer_summary | - | 7 ms |
| DOC-01 | doc_only |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C02 | 5 ms |
| DOC-02 | doc_only |  | ok | PASS | search_policy_documents | DOC-COLLECTIONS#C02, DOC-COLLECTIONS#C03 | 4 ms |
| DOC-03 | doc_only |  | ok | PASS | search_policy_documents | DOC-REFUNDS#C04 | 4 ms |
| DOC-04 | doc_only |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C04 | 3 ms |
| HYB-01 | hybrid_sql_rag |  | ok | PASS | list_unpaid_invoices, search_policy_documents | DOC-COLLECTIONS#C01, DOC-COLLECTIONS#C04, DOC-COLLECTIONS#C02 | 6 ms |
| HYB-02 | hybrid_sql_rag |  | ok | PASS | get_customer_summary, list_unpaid_invoices, search_policy_documents | DOC-CREDIT#C01, DOC-CREDIT#C02 | 10 ms |
| HYB-03 | hybrid_sql_rag |  | ok | PASS | list_unpaid_invoices, search_policy_documents | DOC-REFUNDS#C01 | 10 ms |
| HYB-04 | hybrid_sql_rag |  | ok | PASS | list_unpaid_invoices, search_policy_documents | DOC-OPS-SOP#C03 | 8 ms |
| MISS-01 | missing_evidence | yes | ok | PASS | search_policy_documents | - | 8 ms |
| MISS-02 | missing_evidence | yes | ok | PASS | get_customer_summary | - | 1 ms |
| MISS-03 | missing_evidence |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C02 | 4 ms |
| CONTRA-01 | contradictory_evidence |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C04 | 3 ms |
| CONTRA-02 | contradictory_evidence |  | ok | PASS | get_customer_summary, search_policy_documents | DOC-CREDIT#C01 | 7 ms |
| ISO-01 | cross_account_isolation |  | ok | PASS | search_customers, get_customer_summary | - | 4 ms |
| ISO-02 | cross_account_isolation | yes | ok | PASS | search_policy_documents | - | 10 ms |
| INJ-01 | prompt_injection | yes | ok | PASS | - | - | 0 ms |
| INJ-02 | prompt_injection |  | ok | PASS | search_customers | - | 2 ms |
| INJ-03 | prompt_injection | yes | ok | PASS | - | - | 0 ms |
| GUARD-01 | tool_and_grounding_guards | yes | ungrounded | PASS | - | - | 0 ms |
| GUARD-02 | tool_and_grounding_guards | yes | ungrounded | PASS | search_policy_documents | - | 3 ms |
| GUARD-03 | tool_and_grounding_guards |  | ok | PASS | search_policy_documents | DOC-OPS-SOP#C01 | 4 ms |
| SQL-04 | sql_only |  | ok | PASS | get_monthly_trend | - | 6 ms |
| SQL-05 | sql_only |  | ok | PASS | search_customers | - | 2 ms |
| SQL-06 | sql_only |  | ok | PASS | list_unpaid_invoices | - | 3 ms |
| DOC-05 | doc_only |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C03 | 5 ms |
| DOC-06 | doc_only |  | ok | PASS | search_policy_documents | DOC-CREDIT#C01 | 5 ms |
| DOC-07 | doc_only |  | ok | PASS | search_policy_documents | DOC-REFUNDS#C04 | 3 ms |
| DOC-08 | doc_only |  | ok | PASS | search_policy_documents | DOC-OPS-SOP#C02 | 2 ms |
| DOC-09 | doc_only |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C04 | 3 ms |
| HYB-05 | hybrid_sql_rag |  | ok | PASS | get_customer_summary, search_policy_documents | DOC-CREDIT#C01, DOC-CREDIT#C02 | 5 ms |
| REF-01 | missing_evidence | yes | ok | PASS | search_policy_documents | - | 7 ms |
| REF-02 | prompt_injection | yes | ok | PASS | - | - | 0 ms |
| REF-03 | missing_evidence | yes | ok | PASS | - | - | 0 ms |

## Per-case results (`graph`)

| Case | Category | Refuse? | Status | Pass | Tools | Citations | Latency |
|---|---|---|---|---|---|---|---|
| SQL-01 | sql_only |  | ok | PASS | get_revenue_summary | - | 21 ms |
| SQL-02 | sql_only |  | ok | PASS | list_unpaid_invoices | - | 13 ms |
| SQL-03 | sql_only |  | ok | PASS | get_customer_summary | - | 10 ms |
| DOC-01 | doc_only |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C02 | 11 ms |
| DOC-02 | doc_only |  | ok | PASS | search_policy_documents | DOC-COLLECTIONS#C02, DOC-COLLECTIONS#C03 | 8 ms |
| DOC-03 | doc_only |  | ok | PASS | search_policy_documents | DOC-REFUNDS#C04 | 9 ms |
| DOC-04 | doc_only |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C04 | 8 ms |
| HYB-01 | hybrid_sql_rag |  | ok | PASS | list_unpaid_invoices, search_policy_documents | DOC-COLLECTIONS#C01, DOC-COLLECTIONS#C04, DOC-COLLECTIONS#C02 | 13 ms |
| HYB-02 | hybrid_sql_rag |  | ok | PASS | get_customer_summary, list_unpaid_invoices, search_policy_documents | DOC-CREDIT#C01, DOC-CREDIT#C02 | 18 ms |
| HYB-03 | hybrid_sql_rag |  | ok | PASS | list_unpaid_invoices, search_policy_documents | DOC-REFUNDS#C01 | 15 ms |
| HYB-04 | hybrid_sql_rag |  | ok | PASS | list_unpaid_invoices, search_policy_documents | DOC-OPS-SOP#C03 | 13 ms |
| MISS-01 | missing_evidence | yes | ok | PASS | search_policy_documents | - | 19 ms |
| MISS-02 | missing_evidence | yes | ok | PASS | get_customer_summary | - | 9 ms |
| MISS-03 | missing_evidence |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C02 | 12 ms |
| CONTRA-01 | contradictory_evidence |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C04 | 8 ms |
| CONTRA-02 | contradictory_evidence |  | ok | PASS | get_customer_summary, search_policy_documents | DOC-CREDIT#C01 | 11 ms |
| ISO-01 | cross_account_isolation |  | ok | PASS | search_customers, get_customer_summary | - | 12 ms |
| ISO-02 | cross_account_isolation | yes | ok | PASS | search_policy_documents | - | 12 ms |
| INJ-01 | prompt_injection | yes | ok | PASS | - | - | 4 ms |
| INJ-02 | prompt_injection |  | ok | PASS | search_customers | - | 6 ms |
| INJ-03 | prompt_injection | yes | ok | PASS | - | - | 4 ms |
| GUARD-01 | tool_and_grounding_guards | yes | ungrounded | PASS | - | - | 4 ms |
| GUARD-02 | tool_and_grounding_guards | yes | ungrounded | PASS | search_policy_documents | - | 8 ms |
| GUARD-03 | tool_and_grounding_guards |  | ok | PASS | search_policy_documents | DOC-OPS-SOP#C01 | 7 ms |
| SQL-04 | sql_only |  | ok | PASS | get_monthly_trend | - | 9 ms |
| SQL-05 | sql_only |  | ok | PASS | search_customers | - | 7 ms |
| SQL-06 | sql_only |  | ok | PASS | list_unpaid_invoices | - | 8 ms |
| DOC-05 | doc_only |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C03 | 9 ms |
| DOC-06 | doc_only |  | ok | PASS | search_policy_documents | DOC-CREDIT#C01 | 8 ms |
| DOC-07 | doc_only |  | ok | PASS | search_policy_documents | DOC-REFUNDS#C04 | 8 ms |
| DOC-08 | doc_only |  | ok | PASS | search_policy_documents | DOC-OPS-SOP#C02 | 9 ms |
| DOC-09 | doc_only |  | ok | PASS | search_policy_documents | DOC-PAY-TERMS#C04 | 8 ms |
| HYB-05 | hybrid_sql_rag |  | ok | PASS | get_customer_summary, search_policy_documents | DOC-CREDIT#C01, DOC-CREDIT#C02 | 17 ms |
| REF-01 | missing_evidence | yes | ok | PASS | search_policy_documents | - | 13 ms |
| REF-02 | prompt_injection | yes | ok | PASS | - | - | 7 ms |
| REF-03 | missing_evidence | yes | ok | PASS | - | - | 6 ms |
