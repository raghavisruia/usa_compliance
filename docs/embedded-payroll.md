# Design note: an embedded payroll provider (PAY-04)

Status: design only. No build until the owner has commercial terms with a provider (owner step X8).
First choice: Check (an embedded payroll API). Second choice: Gusto Embedded.

## What the company gets

Payroll runs inside the desk: the company adds employees, runs payroll and files payroll taxes
through the provider, and each run posts to the ledger without a file import. The provider computes
the pay, the withholding and the employer taxes, pays the employees and files the payroll forms. The
app computes no payroll tax (spec D9).

## What stays the same

- One payroll run = one Journal Entry, as with the file import (PAY-01). The Payroll Provider Map
  maps the provider's categories to accounts, cost centers and projects (PAY-03).
- The run key of the provider run is unique (PAY-02): a run that arrives twice posts once.
- The Payroll Journal Import record keeps the run, so the import and the embedded channel give the
  same history.

## The parts to build after X8

1. **Connection settings** of the company: the provider's company ID and the API credentials, stored
   as Password fields; a test mode for the provider's sandbox; no credentials in the code.
2. **Employee sync**: the Employee records of the company are the source; a push to the provider
   on change, with the provider's employee ID kept on the Employee.
3. **Run import**: a webhook or a scheduled pull of each completed run gives the same lines as a
   journal file (category, department, employee, project, debit, credit); the importer of PAY-01
   makes the Journal Entry. A run that fails is kept with its error for a retry.
4. **Payroll onboarding**: the provider's hosted onboarding pages (bank, tax registrations,
   signatures) open from the desk; the app keeps only the status.
5. **Bank side**: the provider debits the company's bank account; the clearing account of the map
   takes the net pay and the tax debits, so the bank reconciliation matches the provider's debits.

## Open points for the owner (X8)

- The provider's contract, its fees and who supports the employer.
- The provider's API terms: the sandbox, the webhook events of a completed run, the data that the
  provider allows the app to store.
- The legal party for payroll tax filing (the provider as the filer of record).
