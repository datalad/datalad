# emacs: -*- mode: python; py-indent-offset: 4; tab-width: 4; indent-tabs-mode: nil -*-
# ex: set sts=4 ts=4 sw=4 et:
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##
#
#   See COPYING file distributed along with the datalad package for the
#   copyright and license terms.
#
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##
"""Store the real commit date, encrypted, in a commit message trailer

The date is sealed (libsodium ``SealedBox``) to a public key, so that anyone
can record it but only the holder of the private key can read it.  The trailer
is ``Real-Date: v1:<keyid>:<base64 ciphertext>``.  Keys are base64-encoded raw
32-byte X25519 keys.  Requires the optional ``pynacl`` dependency.
"""

import re
from base64 import (
    b64decode,
    b64encode,
)
from datetime import datetime
from hashlib import sha256
from typing import Optional

TRAILER_KEY = "Real-Date"
_TRAILER_RE = re.compile(rf"^{TRAILER_KEY}: v1:(?P<keyid>[0-9a-f]+):(?P<data>\S+)[ \t]*$", re.M)


def _nacl_public():
    try:
        from nacl import public
    except ImportError as exc:
        raise RuntimeError(
            "Encrypting dates requires the 'pynacl' package "
            "(pip install datalad[encrypted-dates])") from exc
    return public


def keyid(key: str) -> str:
    """Short identifier of a (public or private) key, to select it at decryption"""
    return sha256(b64decode(key)).hexdigest()[:8]


def generate_keypair() -> tuple[str, str]:
    """Return (private, public) keys, base64-encoded"""
    private = _nacl_public().PrivateKey.generate()
    return (b64encode(bytes(private)).decode(),
            b64encode(bytes(private.public_key)).decode())


def with_trailer(msg: str, pubkey: str, when: Optional[datetime] = None) -> str:
    """Return `msg` with a trailer holding the encrypted `when` (default: now)

    Any existing trailer is replaced, so this is idempotent.
    """
    public = _nacl_public()
    when = when or datetime.now().astimezone()
    sealed = public.SealedBox(public.PublicKey(b64decode(pubkey))).encrypt(
        when.isoformat(timespec="seconds").encode())
    msg = _TRAILER_RE.sub("", msg).rstrip("\n")
    return (f"{msg}\n\n{TRAILER_KEY}: v1:{keyid(pubkey)}:"
            f"{b64encode(sealed).decode()}\n")


def decrypt_trailer(msg: str, privkey: str) -> Optional[str]:
    """Return the ISO date from the trailer in `msg`, None if there is none

    Raises ValueError if the trailer was encrypted for another key.
    """
    match = _TRAILER_RE.search(msg)
    if match is None:
        return None
    public = _nacl_public()
    private = public.PrivateKey(b64decode(privkey))
    if match["keyid"] != keyid(b64encode(bytes(private.public_key)).decode()):
        raise ValueError(f"Real-Date was encrypted for key {match['keyid']}")
    return public.SealedBox(private).decrypt(b64decode(match["data"])).decode()
