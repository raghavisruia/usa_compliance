# Design note: the Frappe IRIS transmission service (INF-17)

Status: design, with the A2A transport built and tested in the app (`us_information_returns/iris_a2a.py`).
The service runs only after owner step X2: Frappe's IRIS TCC with the Software Developer and
Transmitter roles, an API Client ID, a JWK with an X.509 certificate from a trusted authority (Pub
5718: no self-signed certificate), a Software ID for each tax year and the ATS test.

## Why a service

A customer that files through Frappe needs no TCC of its own (spec D8): Frappe is the transmitter.
The customer site sends its returns to the service; the service transmits them to IRIS under
Frappe's TCC and API Client ID, and sends back the receipt, the status and the acknowledgement.

## Parts

1. **Customer API** (HTTPS, a key for each customer site, scoped to one company and one EIN):
   - `POST /transmissions`: one IRIS XML transmission of one tax year, with the signed IRIS Filing
     Authorization of the company (company, tax year, signer, time).
   - `GET /transmissions/<id>`: the state, the Receipt ID, the status and the acknowledgement.
   - `POST /transmissions/<id>/corrections`: a correction or a replacement (Pub 5718 section 6).
2. **Queue**: one job for each transmission; a retry with backoff after an HTTP 503 or a network
   error; no second send of a transmission that has a Receipt ID (the IRS refuses a duplicate UTID).
3. **A2A client**: the same transport as the app (Pub 5718 section 3): two RS256 JWTs (client and
   IRIS user) signed with the key of Frappe's JWK, the JWT bearer token request, the multipart
   intake (100 MB at most), the status and acknowledgement requests; ATS first, then production.
4. **Store**: for each issuer (EIN), the transmissions, the Receipt IDs, the Submission and Record
   IDs, the statuses and the acknowledgements, so that a correction can name the original record
   (`UniqueRecordId` = ReceiptID|SID|RID, Pub 5718 section 2).
5. **Audit log**: each request of a customer site, each call to IRIS and each change of state, with
   the user and the time; no TIN in the log.
6. **Security controls** (to confirm with the IRS rules for a transmitter when X2 is done): the key
   of the JWK in a hardware or cloud key store, not in the database; the JWK renewed before the
   certificate ends (Pub 5718 section 1.4); TINs encrypted at rest; TLS for each connection; access
   to the store for named staff only; the backups encrypted.

## The app side (built)

- USA Compliance Settings: IRIS Channel (CSV or A2A), IRIS Environment (ATS or Production), IRIS
  TCC, API Client ID, IRIS User ID, kid; the private key path in the site configuration.
- IRIS Filing Authorization: signed by an officer of the company for each tax year.
- IRIS Submission: "Send by A2A" checks the authorization, builds the XML (BLOCKED:X2, the schemas
  come from the IRS Secure Object Repository) and posts it.

## Open points for X2

- The schemas and business rules of the tax year (Secure Object Repository).
- The IRS security and suitability rules for a transmitter.
- The ATS test: one submission and one correction, with their Receipt IDs (spec acceptance of P12).
