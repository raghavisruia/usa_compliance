# Golden file: IRIS CSV of Form 1099-NEC, tax year 2026 (US-INF-05)

Source: SRC-IRS-90, "1099-NEC Template Formatting Guidelines TY2025.pdf" in ty2025-template-formatting-guidelines.zip (SHA-256 86842d0ea9302d6d624ae5ebc43f2de952dc35ae0a696522be3a9f1334e8c22e); the boxes of SRC-IRS-01 (Form 1099-NEC, Rev. 12-2026).

Method: the expected rows are written by hand in `test_golden_iris` (one value for each template column) for 3 fictitious payees (DEC-031 test TINs) with fixed record IDs, and the payer address of the test company. The test checks the file against those rows and against the template column order, then compares the output of `filing.csv_text` with the file, and checks that no required column is empty.

PROVISIONAL: the IRS has not posted the template of tax year 2026, so the columns are those of tax year 2025 (box 1a of 2026 goes in "Box 1"). Rebuild from the TY2026 template when it is posted.

Step: X12
