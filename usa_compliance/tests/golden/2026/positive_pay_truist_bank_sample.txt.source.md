# Golden file: the sample issue file of the Truist specification (US-PP-01)

Source: SRC-BNK-11, Truist "File Specifications – Direct Transmission – Input, Positive Pay/Payee Positive Pay, Check Issues File" (Rev. 09/21), page 2, "Sample": the two lines

    C000012345678900000555510000098632030821John Doe Enterprises
    V000012345678900000555520000116575030821Jane Doe Enterprises

Method: copied from page 2. The page shows no trailing spaces; page 2 says "Alphanumeric fields must be left justified and space (blank) filled", so each line is space-filled to the 120 characters of the layout of page 1 (DEC-210). The test renders the Truist preset for the values that the sample holds (account 123456789, check 55551 $986.32 to John Doe Enterprises, check 55552 $1,165.75 to Jane Doe Enterprises as a void, date 03/08/21) and compares the output with this file. It checks the preset against the bank's own output, not only against the table.
