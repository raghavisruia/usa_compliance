"""Publication 1281: the B-notice and backup withholding dates -> data/b_notice_rules.json."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE = "SRC-IRS-22"


def main():
	page_9 = pdf_page(SOURCE, "p1281.pdf", 9)
	require(page_9, 'When do I send a "B" Notice to a payee?', SOURCE)
	require(page_9, "You have 15 business days from the date of the CP2100A or CP2100 Notice", SOURCE)
	require(
		page_9,
		"You must begin backup withholding on all reportable payments to the payee no later than 30 business days after you have received the CP2100 or CP2100A Notice.",
		SOURCE,
	)
	require(
		page_9,
		"You must stop backup withholding on payments within 30 calendar days after you have received the required certification (Form W-9) from the payee or TIN validation from the SSA or the IRS, if it was a second notification.",
		SOURCE,
	)
	write(
		os.path.join("data", "b_notice_rules.json"),
		{
			**header(SOURCE),
			"rows": [
				{
					"rule": "send_b_notice",
					"days": 15,
					"kind": "business",
					"from": "receipt of the CP2100 or CP2100A",
					"source": f"{SOURCE} p1281.pdf page 9 question 15",
				},
				{
					"rule": "begin_backup_withholding",
					"days": 30,
					"kind": "business",
					"from": "receipt of the CP2100 or CP2100A",
					"source": f"{SOURCE} p1281.pdf page 9 question 19",
				},
				{
					"rule": "stop_backup_withholding",
					"days": 30,
					"kind": "calendar",
					"from": "receipt of the Form W-9",
					"source": f"{SOURCE} p1281.pdf page 9 question 19",
				},
				{
					"rule": "stop_after_second_notice",
					"days": 30,
					"kind": "calendar",
					"from": "receipt of a TIN validation from the SSA or the IRS",
					"source": f"{SOURCE} p1281.pdf page 9 question 19",
				},
			],
		},
	)


if __name__ == "__main__":
	main()
