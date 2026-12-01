import argparse
from dotenv import load_dotenv

from src.ingestion.tdlr import fetch_tdlr
from src.ingestion.twdb_wells import fetch_twdb_wells
from src.profiling.tdlr_profile import profile_tdlr

load_dotenv()


def main():
    parser = argparse.ArgumentParser(description="Texas Physical Economy Observatory")
    sub = parser.add_subparsers(dest="command", required=True)

    p_profile = sub.add_parser("profile-tdlr", help="Download and profile a TDLR sample")
    p_profile.add_argument("--limit", type=int, default=5000)

    p_fetch = sub.add_parser("fetch-tdlr", help="Save a raw TDLR sample")
    p_fetch.add_argument("--limit", type=int, default=5000)
    p_fetch.add_argument("--offset", type=int, default=0)

    p_twdb = sub.add_parser("fetch-twdb-wells", help="Fetch TWDB submitted well-report records")
    p_twdb.add_argument("--max-records", type=int, default=5000)
    p_twdb.add_argument("--page-size", type=int, default=2000)

    p_inspect = sub.add_parser("inspect-tdlr", help="Profile an existing TDLR JSON snapshot")
    p_inspect.add_argument("--file", required=True)

    args = parser.parse_args()

    if args.command == "profile-tdlr":
        path = fetch_tdlr(limit=args.limit)
        print(f"Saved raw snapshot: {path}")
        profile_tdlr(path)
    elif args.command == "fetch-tdlr":
        print(fetch_tdlr(limit=args.limit, offset=args.offset))
    elif args.command == "fetch-twdb-wells":
        paths = fetch_twdb_wells(max_records=args.max_records, page_size=args.page_size)
        for path in paths:
            print(path)
        print(f"Saved {len(paths)} page(s).")
    elif args.command == "inspect-tdlr":
        profile_tdlr(args.file)


if __name__ == "__main__":
    main()
