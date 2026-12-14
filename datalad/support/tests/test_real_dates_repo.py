# emacs: -*- mode: python; py-indent-offset: 4; tab-width: 4; indent-tabs-mode: nil -*-
# ex: set sts=4 ts=4 sw=4 et:
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##
#
#   See COPYING file distributed along with the datalad package for the
#   copyright and license terms.
#
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##
"""Encrypted real dates in commits made via datalad"""

import os.path as op

from datalad.api import (
    Dataset,
    rerun,
    run,
)
from datalad.tests.utils_pytest import (
    assert_in,
    eq_,
    skip_if_no_module,
    with_tempfile,
)

skip_if_no_module("nacl")

from datalad.support.real_dates import (  # noqa: E402
    decrypt_trailer,
    generate_keypair,
)


def _tip(ds):
    """The branch holding the dataset's own commits

    On a managed (adjusted) branch, as always on crippled filesystems such as
    on Windows, HEAD is a commit made by git-annex, without a trailer.
    """
    return ds.repo.get_corresponding_branch() or ds.repo.get_active_branch()


def _msg(ds, rev=None):
    return ds.repo.format_commit("%B", rev or _tip(ds))


@with_tempfile(mkdir=True)
def test_commits_get_trailer(path=None):
    priv, pub = generate_keypair()
    ds = Dataset(path).create(fake_dates=True)
    ds.repo.config.set("datalad.encrypted-dates.pubkey", pub, scope="local")
    (ds.pathobj / "f").write_text("1")
    ds.save(message="plain save")
    assert decrypt_trailer(_msg(ds), priv)
    eq_(_msg(ds).count("Real-Date:"), 1)

    # amending without a message keeps the message, and replaces the trailer
    before = _msg(ds)
    (ds.pathobj / "g").write_text("2")
    ds.save(message=None, amend=True)
    assert_in("plain save", _msg(ds))
    eq_(_msg(ds).count("Real-Date:"), 1)
    assert before != _msg(ds)

    # run (including its merge commit) and rerun
    ds.run("echo x >> h", result_renderer="disabled")
    assert decrypt_trailer(_msg(ds), priv)
    ds.rerun(result_renderer="disabled")
    assert decrypt_trailer(_msg(ds), priv)
    eq_(_msg(ds).count("Real-Date:"), 1)


@with_tempfile(mkdir=True)
def test_no_key_no_trailer(path=None):
    ds = Dataset(path).create(fake_dates=True)
    (ds.pathobj / "f").write_text("1")
    ds.save(message="plain save")
    assert "Real-Date" not in _msg(ds)


@with_tempfile(mkdir=True)
def test_create_flag(path=None):
    priv, pub = generate_keypair()
    ds = Dataset(path).create(fake_dates=True, encrypt_dates=pub)
    eq_(ds.config.get("datalad.encrypted-dates.pubkey"), pub)
    # even the initial commit has it
    assert decrypt_trailer(_msg(ds), priv)


@with_tempfile(mkdir=True)
def test_decrypt_dates(tmp=None):
    from datalad.api import decrypt_dates
    key_file, path = op.join(tmp, "key"), op.join(tmp, "ds")
    res = decrypt_dates(key_file=key_file, generate_key=True, result_renderer="disabled", return_type="item-or-list")
    pub = res["pubkey"]
    ds = Dataset(path).create(fake_dates=True, encrypt_dates=pub)
    (ds.pathobj / "f").write_text("1")
    ds.save(message="plain save")
    res = ds.decrypt_dates(key_file=key_file, result_renderer="disabled")
    eq_(len(res), 2)  # new dataset + save
    assert all(r["status"] == "ok" and r["real_date"] > "2020" and r["fake_date"] < "2010" for r in res)
    # a single revision, without touching the checkout
    head, tip = ds.repo.get_hexsha(), _tip(ds)
    res = ds.decrypt_dates(key_file=key_file, revs=[tip + "~1"], result_renderer="disabled")
    eq_([r["commit"] for r in res], [ds.repo.get_hexsha(tip + "~1")])
    eq_(ds.repo.get_hexsha(), head)
    # only that revision, not its history
    res = ds.decrypt_dates(key_file=key_file, revs=[tip], no_walk=True, result_renderer="disabled")
    eq_([r["commit"] for r in res], [ds.repo.get_hexsha(tip)])
    # a key for another dataset: reported, not fatal
    other = key_file + ".other"
    decrypt_dates(key_file=other, generate_key=True, result_renderer="disabled")
    res = ds.decrypt_dates(key_file=other, result_renderer="disabled", on_failure="ignore")
    eq_({r["status"] for r in res}, {"impossible"})
    # a missing key file is an error result, not a crash
    res = decrypt_dates(key_file=None, dataset=ds, result_renderer="disabled", on_failure="ignore")
    eq_([r["status"] for r in res], ["error"])
    # never overwrite a key
    import pytest
    with pytest.raises(FileExistsError):
        decrypt_dates(key_file=other, generate_key=True, result_renderer="disabled")
