# emacs: -*- mode: python; py-indent-offset: 4; tab-width: 4; indent-tabs-mode: nil -*-
# ex: set sts=4 ts=4 sw=4 et:
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##
#
#   See COPYING file distributed along with the datalad package for the
#   copyright and license terms.
#
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##
"""Decrypt the real dates recorded in commits"""

import logging
import os
from pathlib import Path

from datalad.distribution.dataset import (
    EnsureDataset,
    datasetmethod,
    require_dataset,
)
from datalad.interface.base import (
    Interface,
    build_doc,
    eval_results,
)
from datalad.interface.results import get_status_dict
from datalad.interface.utils import generic_result_renderer
from datalad.support import real_dates
from datalad.support.constraints import (
    EnsureNone,
    EnsureStr,
)
from datalad.support.param import Parameter

lgr = logging.getLogger('datalad.local.decrypt_dates')


@build_doc
class DecryptDates(Interface):
    """Show the real dates of commits made with encrypted dates

    Datasets created with ``--encrypt-dates`` record the real date of each
    commit, encrypted to a public key, in a "Real-Date" trailer of the commit
    message.  This command decrypts them with the matching private key, and
    reports them next to the (fake) commit date.

    Use ``--generate-key`` to create a key pair first: the private key is
    written to ``--key-file`` and the public key is reported, for use with
    ``create --encrypt-dates`` or the ``datalad.encrypted-dates.pubkey``
    configuration.  Keep the private key away from the dataset.

    **What this does and does not protect**

    Only the date written into the commit message is encrypted.  Combined
    with ``--fake-dates``, the commit timestamps themselves carry no real
    time, but other places still can:

    - the reflog of each clone, and file modification times in the working
      tree;
    - ``git-annex`` records: commits on the ``git-annex`` branch carry no
      ``Real-Date`` trailer, and annex metadata and logs may hold
      timestamps (``datalad check-dates`` reports dates newer than a
      reference date, which helps to find such leaks);
    - commits not made through DataLad (plain ``git commit``, or
      ``git annex`` itself), which carry no ``Real-Date`` trailer and,
      unless fake dates are applied, their real dates;
    - the hosting service, which sees when you push.

    Anyone who has the public key can add a ``Real-Date`` trailer, and
    nothing authenticates it as written by DataLad: do not treat decrypted
    dates as proof.  Each trailer records the id of the public key, so a key
    shared between datasets links them; the private key must never be stored
    in the dataset.

    Each trailer is encrypted with a fresh random value, so commits that
    would otherwise have identical hashes (as with fake dates) differ.  The
    trailer is part of the commit message, so removing or changing it
    rewrites history.  Changing the public key only affects later commits:
    the key id in each trailer tells which private key reads it.  Requires
    the optional ``pynacl`` package.
    """
    result_renderer = "tailored"

    @staticmethod
    def custom_result_renderer(res, **kwargs):
        from datalad.ui import ui
        if res["action"] == "generate_key":
            ui.message(res["pubkey"])
        elif res["status"] == "ok":
            ui.message("{commit} {fake_date} {real_date}".format(**res))
        else:
            generic_result_renderer(res)

    _params_ = dict(
        dataset=Parameter(
            args=("-d", "--dataset"),
            metavar="DATASET",
            doc="""Dataset to inspect. The one containing the current
            directory by default.""",
            constraints=EnsureDataset() | EnsureNone()),
        key_file=Parameter(
            args=("--key-file",),
            metavar="PATH",
            doc="""File with the base64 private key.""",
            constraints=EnsureStr() | EnsureNone()),
        revs=Parameter(
            args=("--rev",),
            dest="revs",
            action="append",
            metavar="REVISION",
            doc="""Report the commits reachable from [PY: these revisions
            PY][CMD: REVISION CMD], e.g. a commit, branch or tag. Nothing is
            checked out. Any revision specification supported by :command:`git
            log`, including flags like --branches, can be used. By default,
            all refs are searched.[CMD:  This option can be given multiple
            times. CMD]"""),
        no_walk=Parameter(
            args=("--no-walk",),
            action="store_true",
            doc="""Report only the given revisions themselves, not the commits
            in their history."""),
        generate_key=Parameter(
            args=("--generate-key",),
            action="store_true",
            doc="""Generate a key pair, write the private key to `key_file`
            and report the public key."""),
    )

    @staticmethod
    @datasetmethod(name='decrypt_dates')
    @eval_results
    def __call__(*, key_file=None, dataset=None, revs=None, no_walk=False, generate_key=False):
        if key_file is None:
            yield get_status_dict("decrypt_dates", status="error", message="--key-file is required")
            return
        key_file = Path(key_file)
        if generate_key:
            privkey, pubkey = real_dates.generate_keypair()
            # exclusive creation: never overwrite a key
            with open(os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                f.write(privkey + "\n")
            yield get_status_dict("generate_key", status="ok", path=str(key_file), pubkey=pubkey)
            return

        privkey = key_file.read_text().strip()
        repo = require_dataset(dataset, check_installed=True, purpose="decrypt dates").repo
        for line in repo.call_git_items_(["log", "--format=%H%x1f%aI%x1f%B%x1e"] + (["--no-walk"] if no_walk else [])
                                         + (revs or ["--all"]) + ["--"],
                                         sep="\x1e", read_only=True):
            if not line.strip():  # newline git adds after the last record
                continue
            commit, fake_date, msg = line.strip().split("\x1f", 2)
            try:
                real_date = real_dates.decrypt_trailer(msg, privkey)
            except ValueError as exc:
                yield get_status_dict("decrypt_dates", status="impossible", path=repo.path,
                                      commit=commit, message=str(exc))
                continue
            if real_date is not None:
                yield get_status_dict("decrypt_dates", status="ok", path=repo.path,
                                      commit=commit, fake_date=fake_date, real_date=real_date)
