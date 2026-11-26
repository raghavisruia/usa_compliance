# Golden file: Positive Pay void record in the next file (US-PP-01, PP-03)

Source: SRC-BNK-11, First Horizon "TreasuryConnect Check Positive Pay", page 25, Fixed-width Format (as for `positive_pay_first_horizon.txt`), Issue/Void Indicator "V"; page 19: the date of a record is "Date of the issue or void".

Method: written by hand: check 5002 ($300.00, "_Test PP Payee Two") was in the first file and is voided after it; the next file holds only its void record. The check was issued on 2026-03-02 and voided on 2026-03-05 (the test freezes the time of the void), so the Issue/Void Date is 03052026 (DEC-074, DEC-085).
