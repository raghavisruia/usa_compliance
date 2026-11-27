# The cash method and US income tax

This page tells how the app shows the federal income tax facts of a US company on the accrual method
or the cash method, and where each rule comes from. The amounts that change each year come from the
data of the app (US Tax Year Value); this page names the key of each one.

## Who can use the cash method

The core of ERPNext keeps the **Accounting Method** of a company (Accrual or Cash). The app changes it
only when a migration app gives the reporting basis of the books it brings in (for example from
QuickBooks). It shows two facts that help you decide:

- **Section 448(c) gross receipts test.** A C corporation, or a partnership that has a C corporation
  as a partner, can use the cash method only when its average annual gross receipts for the 3 tax
  years before the year are not more than the amount of the year. The button
  **US Tax > Gross receipts test (448(c))** on the Company form shows the average and the amount, for
  information. The amount is the US Tax Year Value
  `gross_receipts_test_448c`. Source: Rev. Proc. 2025-32, section 3.30 (SRC-IRS-25), for taxable
  years that begin in 2026.
- **Inventory as materials and supplies (section 471(c)).** This needs the cash basis inventory of the
  core. Until the core has it, the field stays hidden.

## Tax lines

Each account of the company can map to a line of the federal return of its tax classification:
Form 1120 (C corporation), Form 1120-S (S corporation), Form 1065 (partnership) or Schedule C
(Form 1040) (sole proprietorship), with Form 1125-A for the cost of goods sold of the entity
returns. The lines and their captions come from the IRS forms (SRC-ITR-01 to SRC-ITR-05).

- **Map the accounts.** On the Company form, **US Tax > Map accounts to tax lines** sets the line of
  each account of the US chart that has no line. You can change any line on the Account form, or
  in the **Unmapped accounts** tab of the **Tax lines** page.
- **Tax lines page.** It adds the balances of the accounts of each line for a period, on the accrual
  basis or the cash basis. Income statement lines take the movement of the period; Schedule L lines
  take the balance at the end. On the cash basis, the balance of an account is its ledger balance plus
  the cash adjustments of the core, and the **Exceptions** tab lists the vouchers that the core
  keeps on the accrual basis. **Export CSV** gives one row for each account.

## Book-tax differences

The **Book-Tax Worksheet** report makes the Schedule M-1 and Schedule M-2 worksheets of Form 1120
(SRC-ITR-01, page 6) from the books (accrual basis):

- Tag an account with a line of Schedule M-1 (for example "M-1 5c Travel and entertainment") and the
  part of its amount that is not deductible (for example 50 for meals).
- Enter a difference that no account carries (for example tax depreciation above book depreciation,
  line 8a) as a **US Book Tax Adjustment**.
- Tag a distributions account with a line 5 of Schedule M-2.

## Changing to the cash method (Form 3115)

The **Accounting Method Change** report is the worksheet of Form 3115:

- **Section 481(a) adjustment.** The income that the accrual method counted before the year of change
  and the cash method did not, by account, from the cash basis calculation of the core up to the day
  before the year of change. For example, an unpaid sale gives a negative adjustment and an unpaid
  bill gives a positive one.
- **Spread.** A negative adjustment is taken in the year of change. A positive adjustment is spread
  over the year of change and the next {{ rule("method_change_rules", "positive_years") - 1 }} tax years. You can elect to take a positive adjustment of
  less than {{ money(rule("method_change_rules", "one_year_election_below")) }} in one year. Source: Instructions for Form 3115 (Rev. December 2022), Part IV,
  lines 25 and 28 (SRC-ITR-07).

The report is information for the return. It does not file Form 3115 and does not change the
accounting method of the company.

## Financial statements

A US company uses the **US Profit and Loss** template (Gross Profit, Net Operating Income, Other
Income and Expense) and the **US Balance Sheet** template (current, fixed and other assets; current
and long-term liabilities; equity) unless you choose another template. **Compare To** adds the
amounts of the prior period or of the same period last year, with the change in dollars and in
percent.
