"""OFAC SDN data specification: the CSV files and their columns -> data/ofac_sdn_format.json."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, read_text, require, write

SOURCE = "SRC-BNK-12"
BASE = "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/"


def main():
	text = read_text(SOURCE, "dat_spec.txt")
	require(text, 'Null values for all four formats consist of "-0-"', SOURCE)
	require(text, "Comma delimited: SDN.CSV, ADD.CSV, ALT.CSV, SDN COMMENTS.CSV", SOURCE)
	require(text, "Main table, text file name SDN.CSV", SOURCE)
	require(text, "Alternate identity table, text file name ALT.CSV", SOURCE)
	write(
		os.path.join("data", "ofac_sdn_format.json"),
		{
			**header(SOURCE),
			"rows": [
				{
					"file": "SDN.CSV",
					"url": BASE + "SDN.CSV",
					"columns": [
						"ent_num",
						"SDN_Name",
						"SDN_Type",
						"Program",
						"Title",
						"Call_Sign",
						"Vess_type",
						"Tonnage",
						"GRT",
						"Vess_flag",
						"Vess_owner",
						"Remarks",
					],
					"source": f"{SOURCE} dat_spec.txt FORMAT SDN CSV, main table",
				},
				{
					"file": "ALT.CSV",
					"url": BASE + "ALT.CSV",
					"columns": ["ent_num", "alt_num", "alt_type", "alt_name", "alt_remarks"],
					"source": f"{SOURCE} dat_spec.txt FORMAT SDN CSV, alternate identity table",
				},
			],
			"tables": {"null": [{"value": "-0-", "source": f"{SOURCE} dat_spec.txt null values"}]},
		},
	)


if __name__ == "__main__":
	main()
