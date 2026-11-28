"""Generate a password hash for config.json.

Usage:
    python -m app.hashpw                 # prompts for the password
    python -m app.hashpw 'my password'   # hashes the given argument

Copy the printed value into config.json as:

    "credentials": { "username": "you", "password_hash": "<printed value>" }

Then remove the plaintext "password" field. Plaintext still works for backward
compatibility, but a hash is recommended.
"""

import getpass
import sys

from werkzeug.security import generate_password_hash


def main() -> None:
    if len(sys.argv) > 1:
        pw = sys.argv[1]
    else:
        pw = getpass.getpass("Password: ")
    if not pw:
        print("No password provided.", file=sys.stderr)
        sys.exit(1)
    print(generate_password_hash(pw))


if __name__ == "__main__":
    main()
