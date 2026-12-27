# emacs: -*- mode: python; py-indent-offset: 4; tab-width: 4; indent-tabs-mode: nil -*-
# ex: set sts=4 ts=4 sw=4 et:
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##
#
#   See COPYING file distributed along with the datalad package for the
#   copyright and license terms.
#
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##

from datetime import (
    datetime,
    timezone,
)

import pytest

from datalad.tests.utils_pytest import skip_if_no_module

skip_if_no_module("nacl")

from datalad.support.real_dates import (  # noqa: E402
    decrypt_trailer,
    generate_keypair,
    keyid,
    with_trailer,
)

WHEN = datetime(2020, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def test_roundtrip():
    priv, pub = generate_keypair()
    msg = with_trailer("subject\n\nbody\n", pub, WHEN)
    assert msg.startswith("subject\n\nbody\n\nReal-Date: v1:" + keyid(pub))
    assert decrypt_trailer(msg, priv) == "2020-01-02T03:04:05+00:00"


def test_no_trailer():
    priv, _ = generate_keypair()
    assert decrypt_trailer("just a message\n", priv) is None


def test_idempotent_and_replaced():
    priv, pub = generate_keypair()
    once = with_trailer("msg", pub, WHEN)
    twice = with_trailer(once, pub, datetime(2021, 1, 1, tzinfo=timezone.utc))
    assert twice.count("Real-Date:") == 1
    assert decrypt_trailer(twice, priv) == "2021-01-01T00:00:00+00:00"


def test_not_deterministic():
    _, pub = generate_keypair()
    assert with_trailer("m", pub, WHEN) != with_trailer("m", pub, WHEN)


def test_wrong_key():
    _, pub = generate_keypair()
    other, _ = generate_keypair()
    with pytest.raises(ValueError):
        decrypt_trailer(with_trailer("m", pub), other)
