# Golden file: Positive Pay issue file, Huntington preset (US-PP-01)

Source: SRC-BNK-11, Huntington "Check Positive Pay, Business Online upload issue file formats", page 2, "Delimited Issue File Upload SAMPLE Definitions": field 1 Account Number, 2 Check Amount ($$$$$$$.CC), 3 Serial Number (up to 10 digits), 4 Issue Date (MMDDYY), 5 Payee, 6 Additional Data, 7 Issue Type (IS = Issued Check, CN = Void / Cancel); page 1: no trailer or total records.

Method: written by hand: the three checks of `positive_pay_first_horizon.txt`, comma-delimited, no header row, Additional Data empty (DEC-073).
