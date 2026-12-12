import hashlib
import base64
import os
from getpass import getpass


if __name__ == "__main__":
    password = getpass("Password: ")
    iterations = 1000000

    # Generate a random salt
    salt = base64.b64encode(os.urandom(16)).decode('utf-8').rstrip('=')

    # Generate the hash
    hash_bytes = hashlib.pbkdf2_hmac(
        'sha256',
        password.encode('utf-8'),
        salt.encode('utf-8'),
        iterations
    )
    hash_b64 = base64.b64encode(hash_bytes).decode('utf-8')

    # Format it like Django
    django_hash = f"pbkdf2_sha256${iterations}${salt}${hash_b64}"
    print(django_hash)
