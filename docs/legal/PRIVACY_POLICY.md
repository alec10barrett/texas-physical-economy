# Privacy Policy — DRAFT FOR ATTORNEY REVIEW

> Draft. Not legal advice. Written from what the code actually collects
> (`src/visualization/usage.py`, `src/consent.py`), see
> `PRODUCT_FACTS.md` section 6. Hosting, retention and deletion practices
> are not yet decided; those parts are placeholders. [COUNSEL: is a policy
> required for us now, and does the Texas Data Privacy and Security Act
> apply at our size?]

_Last updated: [DATE]_ · Operator: [LEGAL NAME OF OPERATOR] · Contact:
[CONTACT EMAIL]

## What we collect

**Anonymous usage events.** When you use the Land check or Batch tool we
record: the date and time, a random session code (not tied to your name,
email or device; it lasts for your browser session), the event (for example
"site checked", "PDF downloaded", "plan selected"), the Texas county, and a
few details (type of search, whether it succeeded, which checks failed,
counts of green/yellow/red cards, which details tab you opened). We do not
record what you typed into search, street addresses, coordinates, asking
prices, acreage, your "Prepared by" text, logos, your IP address, or browser
details.

**Email address.** If email capture is on and you download a PDF, we ask
for your email and store it with the date and county. It is not linked to
your session code. We use it to follow up about the report. [COUNSEL:
marketing use? consent wording? CAN-SPAM?] You can ask us to delete it at
[CONTACT EMAIL]. [Retention period: placeholder.]

**Your acknowledgment.** If we ask you to acknowledge the notice before
using the tool, we store the date and time, the random session code, a
version code, and the exact words you agreed to. Nothing else.

**What we do not collect.** Names or mailing addresses of property owners.
The parcel records we query contain owner information; our software
reduces it to a type (for example "individual" or "business") and discards
the rest before showing results. [COUNSEL: transient receipt of owner names.]

## Who sees what you search

To produce a report our servers send requests to public government services.
Each is a separate service with its own policies; we don't control them.

- **U.S. Census Bureau geocoder** receives the address text you typed (and
  each address in a batch file) to find coordinates.
- **TxDOT's map service** may receive a city or town name you typed.
- **Public map and data services** (TxGIO parcels, FEMA, USDA soils,
  Railroad Commission, USGS, TxDOT, PUC, USFWS, USDA Forest Service) receive
  the coordinates, bounding box or outline of the tract being checked. They
  don't receive your name or email.

## Share links

The page address (URL) of a report can include the coordinates (to about 11
meters), a property address if you searched by address, the appraisal
parcel number, and your asking price, plus your plan and settings. If you
copy or share the link, others can see these. Don't share the link if you
don't want them seen. Links can also appear in your browser history and in
hosting-provider logs. [COUNSEL: address and parcel ID in URLs.]

## Where it is stored and who can see it

Usage events, emails and acknowledgments are kept in a file on our server
(SQLite). [Host, access controls, backups, retention: placeholders.] Our
hosting provider and its network infrastructure may log requests (including
IP addresses and page addresses) under their own policies. We do not sell
personal data and do not use advertising trackers. We have turned off
Streamlit's own usage statistics. [COUNSEL: confirm statements once a host
is chosen.]

## Your choices

Ask us to delete your email or tell you what we hold about you at
[CONTACT EMAIL]. We can look up an email in the emails table; we cannot
identify your usage events, because they hold no name or email. [Response
time: placeholder.]

## Children

The Service isn't directed to children under 13 [COUNSEL: confirm].

## Changes

We'll post changes here with a new date.
