# Golden file: Positive Pay issue file, First Horizon preset (US-PP-01)

Source: SRC-BNK-11, First Horizon "TreasuryConnect Check Positive Pay", page 25, "Check Issue/Void Import File Format", Fixed-width Format: Bank Code 1-8, ABA 9-17, Account Number 18-51 (Char), Issue/Void Indicator 52 ("V" for void / "I" for issue), Check Amount 53-63 (zero filled, right justified, implied decimal point), Issue/Void Date 64-71 (MMDDYYYY), Check Number 72-81 (zero filled, right justified), Issue Payee Name 82-161 (Char).

Method: written by hand from the table: three checks of 2026-03-02 (5001 $1,250.50 "_Test PP Payee One", 5002 $300.00 "_Test PP Payee Two", 5003 $75.25 "_Test PP Payee Three") on account 000123456789, routing 123456780 (fictitious). Bank Code is blank (the template has none); Char fields are left-justified and space-filled (DEC-073). Each line is 161 characters.
