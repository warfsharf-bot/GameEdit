"""Owner-only Ed25519 License Key Generator for GameEdit PRO.

KEEP `owner_tools/ed25519_private.key` PRIVATE! Never ship or commit this folder.

Examples:
  python owner_tools/generate_license.py --plan lifetime
  python owner_tools/generate_license.py --plan monthly --days 30 --email buyer@gmail.com
  python owner_tools/generate_license.py --plan yearly --count 5
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from app.core.licensing import issue_license_key  # noqa: E402

PRIVATE_KEY_FILE = Path(__file__).resolve().parent / "ed25519_private.key"

PLAN_MAP = {
    "monthly": "pro_monthly",
    "yearly": "pro_yearly",
    "lifetime": "pro_lifetime",
    "pro_monthly": "pro_monthly",
    "pro_yearly": "pro_yearly",
    "pro_lifetime": "pro_lifetime",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GameEdit PRO Ed25519 License Key Generator (Owner Only)")
    parser.add_argument(
        "--plan",
        choices=["monthly", "yearly", "lifetime"],
        default="lifetime",
        help="Subscription tier (monthly=30d, yearly=365d, lifetime=never expires)",
    )
    parser.add_argument("--days", type=int, default=None, help="Custom validity duration in days")
    parser.add_argument(
        "--email",
        type=str,
        default="",
        help="Optional Google email to bind this key to (leave empty for universal key)",
    )
    parser.add_argument("--count", type=int, default=1, help="Number of keys to generate")
    args = parser.parse_args(argv)

    if not PRIVATE_KEY_FILE.exists():
        print(f"[ERROR] Private key not found: {PRIVATE_KEY_FILE}", file=sys.stderr)
        return 1

    seed = bytes.fromhex(PRIVATE_KEY_FILE.read_text(encoding="utf-8").strip())
    plan_id = PLAN_MAP[args.plan]

    print(f"\n=== GameEdit PRO Keys ({plan_id}) ===")
    if args.email:
        print(f"Bound email: {args.email.strip().lower()}")
    else:
        print("Bound email: Any Google account / Guest")
    print()

    for idx in range(max(1, args.count)):
        key = issue_license_key(seed, plan=plan_id, days=args.days, email=args.email)
        print(f"[{idx + 1}] {key}")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
