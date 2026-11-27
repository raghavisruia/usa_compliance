"""USPS Addresses 3.0 API -> data/usps_addresses.json (LOC-09).

Source SRC-STL-03: the Postman collection of the USPS GitHub repository USPS/api-examples (stored):
the OAuth client credentials token request (POST https://apis.usps.com/oauth2/v3/token with a JSON
body of client_id, client_secret and grant_type client_credentials) and the address request (GET
https://apis.usps.com/addresses/v3/address with the query parameters streetAddress,
secondaryAddress, city and state, and the headers accept and authorization).
"""

import json
import os
import sys
from urllib.parse import parse_qsl, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, read_text, write

SOURCE, NAME = "SRC-STL-03", "usps_postman_collection.json"


def request(collection: dict, group: str, name: str) -> dict:
	for folder in collection["item"]:
		if folder["name"] == group:
			for item in folder["item"]:
				if item["name"] == name:
					return item["request"]
	raise SystemExit(f"{SOURCE}: no request {group} / {name} in the collection")


def main():
	collection = json.loads(read_text(SOURCE, NAME))
	token = request(collection, "OAuth", "3.0 OAuth Client Credentials Token")
	body = json.loads(token["body"]["raw"])
	if body.get("grant_type") != "client_credentials" or not {"client_id", "client_secret"} <= set(body):
		raise SystemExit(f"{SOURCE}: the client credentials request changed")
	address = request(collection, "Addresses", "3.0 get-address")
	url = urlsplit(address["url"]["raw"])
	params = [key for key, _value in parse_qsl(url.query)]
	# The query list of the request also has the optional parameters (disabled in the example)
	optional = [q["key"] for q in address["url"].get("query", []) if q.get("disabled")]
	headers = [h["key"].lower() for h in address.get("header", [])]
	if "authorization" not in headers or "streetAddress" not in params:
		raise SystemExit(f"{SOURCE}: the address request changed")
	write(
		os.path.join("data", "usps_addresses.json"),
		{
			**header(SOURCE),
			"rows": [
				{
					"token_url": token["url"]["raw"],
					"token_method": token["method"],
					"token_body": sorted(body),
					"grant_type": body["grant_type"],
					"address_url": f"{url.scheme}://{url.netloc}{url.path}",
					"address_method": address["method"],
					"address_params": params + [key for key in optional if key not in params],
					"optional_params": optional,
					"source": f"{SOURCE} {NAME}: OAuth / 3.0 OAuth Client Credentials Token; Addresses / 3.0 get-address",
				}
			],
		},
	)


if __name__ == "__main__":
	main()
