# Golden file: Positive Pay issue file, Synovus preset (US-PP-01)

Source: SRC-BNK-11, Synovus "Positive Pay File Mapping Requirements" (6/1/24), pages 4 to 7: delimited formats preferred; First Row Contains Column Names; required fields Check Number, Amount, Issued Date; optional Account Number and Issued Payee; Record Type with the client's Issued Item Code and Void Item Code; dates with separators need no Special Date Type.

Method: written by hand: the three checks of `positive_pay_first_horizon.txt`, comma-delimited, a first row of column names, date MM/DD/YYYY, amount with a decimal point, item codes I and V. Synovus lets the client map the file: the column order and the codes are the app's mapping (DEC-073), which the client enters once in the Synovus mapping screen.
