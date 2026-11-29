# Golden file: MICR line of a business check (US-CHK-05)

Source: SRC-BNK-16, ASC X9 TR 100-2013 (free; it gives the definitions of the paid ANSI X9.100-160-1): page 21 "character space (MICR): A 0.125 inch space in the MICR print band within which one MICR character may appear"; page 24 "amount field: Positions 1-12 of the MICR line"; page 46 "routing field: Positions 33 through 43 of the MICR line"; page 33 the EPC field, "An optional single digit field located to the left of the routing field" (position 44); page 25 the auxiliary On-Us field, "located to the left of the routing field"; page 41 the On-Us field, "between the closing amount symbol and the opening transit symbol". SRC-BNK-17, Payments Canada Standard 006 (free): page 21, section 4.4 "Whenever adjacent fields are printed at different times or using different printing techniques, there must be a minimum of one blank space between those fields".

Method: written by hand for a fictitious test account (routing number 123456780, on-us field 1234567890, check 004517), one character for each position, from the leftmost character to position 14:
- positions 1 to 12 (amount) are not printed: the bank encodes them after the check is written, so position 13 stays blank (Standard 006 4.4) and the on-us field "1234567890⑈" ends at position 14 (positions 14 to 24);
- positions 25 to 32 are blank (the rest of the on-us field);
- the routing field "⑆123456780⑆" fills positions 33 to 43;
- position 44 (EPC) is blank;
- the auxiliary on-us field "⑈004517⑈" with the check number fills positions 45 to 52.
Stated in the sources: the 0.125 inch character space, the amount field 1-12, the routing field 33-43, the EPC and auxiliary on-us fields to the left of the routing field, the on-us field between the amount and routing fields, measurement from the right edge, and one blank space between fields printed at different times. Derived (not source text): the EPC at position 44 (the single digit next to the routing field), the auxiliary on-us field ending at 45, and position 13 blank with the on-us field ending at 14. The closing on-us symbol at position 14 is US practice: Standard 006 4.4.2 (Canada) says its on-us field has no closing symbol, and TR 100 does not say either way.

The line is 39 positions (30 printed characters and 9 blanks). The E-13B symbols are the Unicode characters ⑈ (on-us, U+2448) and ⑆ (transit, U+2446). DEC-212.

The internal arrangement of the on-us field is set by the bank ("Arrangement of the On-Us field is variable specified by the financial institution", TR 100 page 41): the app prints the MICR On-Us Field of the bank account as the bank gives it.
