# emacs: -*- mode: python; py-indent-offset: 4; tab-width: 4; indent-tabs-mode: nil; coding: utf-8 -*-
# ex: set sts=4 ts=4 sw=4 et:
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##
#
#   See COPYING file distributed along with the datalad package for the
#   copyright and license terms.
#
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##
"""test dataset diff

"""

__docformat__ = 'restructuredtext'

import logging
import os
import os.path as op
import subprocess
import sys
from unittest.mock import patch

import pytest

import datalad.utils as ut
from datalad.api import (
    create,
    diff,
    save,
)
from datalad.cmd import (
    GitWitlessRunner,
    StdOutCapture,
)
from datalad.consts import PRE_INIT_COMMIT_SHA
from datalad.distribution.dataset import Dataset
from datalad.support.exceptions import (
    CommandError,
    NoDatasetFound,
)
from datalad.tests.utils_pytest import (
    DEFAULT_BRANCH,
    FILESYSTEM_SUPPORTS_UTF8,
    OBSCURE_FILENAME,
    SkipTest,
    assert_in,
    assert_not_in,
    assert_raises,
    assert_repo_status,
    assert_result_count,
    assert_status,
    chpwd,
    create_tree,
    eq_,
    get_deeply_nested_structure,
    has_symlink_capability,
    known_failure_githubci_win,
    neq_,
    ok_,
    skip_if_adjusted_branch,
    skip_if_on_windows,
    swallow_logs,
    swallow_outputs,
    with_tempfile,
)
from datalad.utils import Path


def test_magic_number():
    # we hard code the magic SHA1 that represents the state of a Git repo
    # prior to the first commit -- used to diff from scratch to a specific
    # commit
    # given the level of dark magic, we better test whether this stays
    # constant across Git versions (it should!)
    out = GitWitlessRunner().run(
        'cd ./ | git hash-object --stdin -t tree',
        protocol=StdOutCapture)
    eq_(out['stdout'].strip(), PRE_INIT_COMMIT_SHA)


@with_tempfile(mkdir=True)
@with_tempfile(mkdir=True)
def test_repo_diff(path=None, norepo=None):
    ds = Dataset(path).create()
    assert_repo_status(ds.path)
    assert_raises(ValueError, ds.repo.diff, fr='WTF', to='MIKE')

    if ds.repo.is_managed_branch():
        fr_base = DEFAULT_BRANCH
        to = DEFAULT_BRANCH
    else:
        fr_base = "HEAD"
        to = None

    # no diff
    eq_(ds.repo.diff(fr_base, to), {})
    # bogus path makes no difference
    eq_(ds.repo.diff(fr_base, to, paths=['THIS']), {})
    # let's introduce a known change
    create_tree(ds.path, {'new': 'empty'})
    ds.save(to_git=True)
    assert_repo_status(ds.path)
    eq_(ds.repo.diff(fr=fr_base + '~1', to=fr_base),
        {ut.Path(ds.repo.pathobj / 'new'): {
            'state': 'added',
            'type': 'file',
            'bytesize': 5,
            'gitshasum': '7b4d68d70fcae134d5348f5e118f5e9c9d3f05f6'}})
    # modify known file
    create_tree(ds.path, {'new': 'notempty'})
    eq_(ds.repo.diff(fr='HEAD', to=None),
        {ut.Path(ds.repo.pathobj / 'new'): {
            'state': 'modified',
            'type': 'file',
            # the beast is modified, but no change in shasum -> not staged
            'gitshasum': '7b4d68d70fcae134d5348f5e118f5e9c9d3f05f6',
            'prev_gitshasum': '7b4d68d70fcae134d5348f5e118f5e9c9d3f05f6'}})
    # per path query gives the same result
    eq_(ds.repo.diff(fr=fr_base, to=to),
        ds.repo.diff(fr=fr_base, to=to, paths=['new']))
    # also given a directory as a constraint does the same
    eq_(ds.repo.diff(fr=fr_base, to=to),
        ds.repo.diff(fr=fr_base, to=to, paths=['.']))
    # but if we give another path, it doesn't show up
    eq_(ds.repo.diff(fr=fr_base, to=to, paths=['other']), {})

    # make clean
    ds.save()
    assert_repo_status(ds.path)

    # untracked stuff
    create_tree(ds.path, {'deep': {'down': 'untracked', 'down2': 'tobeadded'}})
    deep_untracked_files = {
        ut.Path(ds.repo.pathobj / 'deep' / 'down'): {
            'state': 'untracked',
            'type': 'file'},
        ut.Path(ds.repo.pathobj / 'deep' / 'down2'): {
            'state': 'untracked',
            'type': 'file'}}
    # default is to report all files
    eq_(ds.repo.diff(fr='HEAD', to=None), deep_untracked_files)
    # but can be made more compact
    eq_(ds.repo.diff(fr='HEAD', to=None, untracked='normal'),
        {
            ut.Path(ds.repo.pathobj / 'deep'): {
                'state': 'untracked',
                'type': 'directory'}})

    # again a unmatching path constrained will give an empty report
    eq_(ds.repo.diff(fr='HEAD', to=None, paths=['other']), {})
    # perfect match and anything underneath will do
    eq_(ds.repo.diff(fr='HEAD', to=None, paths=['deep']), deep_untracked_files)


def _dirty_results(res):
    return [r for r in res if r.get('state', None) != 'clean']


# this is an extended variant of `test_repo_diff()` above
# that focuses on the high-level command API
@with_tempfile(mkdir=True)
@with_tempfile(mkdir=True)
def test_diff(path=None, norepo=None):
    with chpwd(norepo):
        assert_raises(NoDatasetFound, diff)
    ds = Dataset(path).create()
    assert_repo_status(ds.path)
    # reports stupid revision input
    assert_result_count(
        ds.diff(fr='WTF', on_failure='ignore', result_renderer='disabled'),
        1,
        status='impossible',
        message="Git reference 'WTF' invalid")
    # no diff
    assert_result_count(_dirty_results(ds.diff(result_renderer='disabled')), 0)
    assert_result_count(
        _dirty_results(ds.diff(fr='HEAD', result_renderer='disabled')), 0)
    # bogus path makes no difference
    assert_result_count(
        _dirty_results(ds.diff(path='THIS', fr='HEAD', result_renderer='disabled')),
        0)
    # let's introduce a known change
    create_tree(ds.path, {'new': 'empty'})
    ds.save(to_git=True)
    assert_repo_status(ds.path)

    if ds.repo.is_managed_branch():
        fr_base = DEFAULT_BRANCH
        to = DEFAULT_BRANCH
    else:
        fr_base = "HEAD"
        to = None

    res = _dirty_results(ds.diff(fr=fr_base + '~1', to=to, result_renderer='disabled'))
    assert_result_count(res, 1)
    assert_result_count(
        res, 1, action='diff', path=op.join(ds.path, 'new'), state='added')
    # we can also find the diff without going through the dataset explicitly
    with chpwd(ds.path):
        assert_result_count(
            _dirty_results(diff(fr=fr_base + '~1', to=to,
                                result_renderer='disabled')),
            1,
            action='diff', path=op.join(ds.path, 'new'), state='added')
    # no diff against HEAD
    assert_result_count(_dirty_results(ds.diff(result_renderer='disabled')), 0)
    # modify known file
    create_tree(ds.path, {'new': 'notempty'})
    res = _dirty_results(ds.diff(result_renderer='disabled'))
    assert_result_count(res, 1)
    assert_result_count(
        res, 1, action='diff', path=op.join(ds.path, 'new'),
        state='modified')
    # but if we give another path, it doesn't show up
    assert_result_count(ds.diff(path='otherpath', result_renderer='disabled'), 0)
    # giving the right path must work though
    assert_result_count(
        ds.diff(path='new', result_renderer='disabled'), 1,
        action='diff', path=op.join(ds.path, 'new'), state='modified')
    # stage changes
    ds.repo.add('.', git=True)
    # no change in diff, staged is not committed
    assert_result_count(_dirty_results(ds.diff(result_renderer='disabled')), 1)
    ds.save()
    assert_repo_status(ds.path)
    assert_result_count(_dirty_results(ds.diff(result_renderer='disabled')), 0)

    # untracked stuff
    create_tree(ds.path, {'deep': {'down': 'untracked', 'down2': 'tobeadded'}})
    # a plain diff should report the untracked file
    # but not directly, because the parent dir is already unknown
    res = _dirty_results(ds.diff(result_renderer='disabled'))
    assert_result_count(res, 1)
    assert_result_count(
        res, 1, state='untracked', type='directory',
        path=op.join(ds.path, 'deep'))
    # report of individual files is also possible
    assert_result_count(
        ds.diff(untracked='all', result_renderer='disabled'), 2, state='untracked',
        type='file')
    # an unmatching path will hide this result
    assert_result_count(ds.diff(path='somewhere', result_renderer='disabled'), 0)
    # perfect match and anything underneath will do
    assert_result_count(
        ds.diff(path='deep', result_renderer='disabled'), 1, state='untracked',
        path=op.join(ds.path, 'deep'),
        type='directory')
    assert_result_count(
        ds.diff(path='deep', result_renderer='disabled'), 1,
        state='untracked', path=op.join(ds.path, 'deep'))
    ds.repo.add(op.join('deep', 'down2'), git=True)
    # now the remaining file is the only untracked one
    assert_result_count(
        ds.diff(result_renderer='disabled'), 1, state='untracked',
        path=op.join(ds.path, 'deep', 'down'),
        type='file')


@with_tempfile(mkdir=True)
def test_diff_recursive(path=None):
    ds = Dataset(path).create()
    sub = ds.create('sub')
    # look at the last change, and confirm a dataset was added
    res = ds.diff(fr=DEFAULT_BRANCH + '~1', to=DEFAULT_BRANCH,
                  result_renderer='disabled')
    assert_result_count(
        res, 1, action='diff', state='added', path=sub.path, type='dataset')
    # now recursive
    res = ds.diff(recursive=True, fr=DEFAULT_BRANCH + '~1', to=DEFAULT_BRANCH,
                  result_renderer='disabled')
    # we also get the entire diff of the subdataset from scratch
    assert_status('ok', res)
    ok_(len(res) > 3)
    # one specific test
    assert_result_count(
        res, 1, action='diff', state='added',
        path=op.join(sub.path, '.datalad', 'config'))

    # now we add a file to just the parent
    create_tree(
        ds.path,
        {'onefile': 'tobeadded', 'sub': {'twofile': 'tobeadded'}})
    res = ds.diff(recursive=True, untracked='all', result_renderer='disabled')
    assert_result_count(_dirty_results(res), 3)
    assert_result_count(
        res, 1,
        action='diff', state='untracked', path=op.join(ds.path, 'onefile'),
        type='file')
    assert_result_count(
        res, 1,
        action='diff', state='modified', path=sub.path, type='dataset')
    assert_result_count(
        res, 1,
        action='diff', state='untracked', path=op.join(sub.path, 'twofile'),
        type='file')
    # intentional save in two steps to make check below easier
    ds.save('sub', recursive=True)
    ds.save()
    assert_repo_status(ds.path)

    head_ref = DEFAULT_BRANCH if ds.repo.is_managed_branch() else 'HEAD'

    # look at the last change, only one file was added
    res = ds.diff(fr=head_ref + '~1', to=head_ref, annex='basic',
                  result_renderer='disabled')
    assert_result_count(_dirty_results(res), 1)
    assert_result_count(
        res, 1,
        action='diff', state='added', path=op.join(ds.path, 'onefile'),
        type='file')

    # now the exact same thing with recursion, must not be different from the
    # call above
    res = ds.diff(recursive=True, fr=head_ref + '~1', to=head_ref,
                  annex='basic', result_renderer='disabled')
    assert_result_count(_dirty_results(res), 1)
    # last change in parent
    assert_result_count(
        res, 1, action='diff', state='added', path=op.join(ds.path, 'onefile'),
        type='file')

    if ds.repo.is_managed_branch():
        raise SkipTest(
            "Test assumption broken: https://github.com/datalad/datalad/issues/3818")
    # one further back brings in the modified subdataset, and the added file
    # within it
    res = ds.diff(recursive=True, fr=head_ref + '~2', to=head_ref,
                  annex='basic', result_renderer='disabled')
    assert_result_count(_dirty_results(res), 3)
    assert_result_count(
        res, 1,
        action='diff', state='added', path=op.join(ds.path, 'onefile'),
        type='file')
    assert_result_count(
        res, 1,
        action='diff', state='added', path=op.join(sub.path, 'twofile'),
        type='file')
    assert_result_count(
        res, 1,
        action='diff', state='modified', path=sub.path, type='dataset')


@with_tempfile(mkdir=True)
@with_tempfile()
def test_path_diff(_path=None, linkpath=None):
    # do the setup on the real path, not the symlink, to have its
    # bugs not affect this test of status()
    ds = get_deeply_nested_structure(str(_path))
    if has_symlink_capability():
        # make it more complicated by default
        ut.Path(linkpath).symlink_to(_path, target_is_directory=True)
        path = linkpath
    else:
        path = _path

    ds = Dataset(path)
    if has_symlink_capability():
        assert ds.pathobj != ds.repo.pathobj

    plain_recursive = ds.diff(recursive=True, annex='all', result_renderer='disabled')
    # check integrity of individual reports with a focus on how symlinks
    # are reported
    for res in plain_recursive:
        # anything that is an "intended" symlink should be reported
        # as such. In contrast, anything that is a symlink for mere
        # technical reasons (annex using it for something in some mode)
        # should be reported as the thing it is representing (i.e.
        # a file)
        if 'link2' in str(res['path']):
            assert res['type'] == 'symlink', res
        else:
            assert res['type'] != 'symlink', res
        # every item must report its parent dataset
        assert_in('parentds', res)

    # bunch of smoke tests
    # query of '.' is same as no path
    eq_(plain_recursive, ds.diff(path='.', recursive=True, annex='all',
                                 result_renderer='disabled'))
    # duplicate paths do not change things
    eq_(plain_recursive, ds.diff(path=['.', '.'], recursive=True, annex='all',
                                 result_renderer='disabled'))
    # neither do nested paths
    eq_(plain_recursive,
        ds.diff(path=['.', 'subds_modified'], recursive=True, annex='all',
                result_renderer='disabled'))
    # when invoked in a subdir of a dataset it still reports on the full thing
    # just like `git status`, as long as there are no paths specified
    with chpwd(op.join(path, 'directory_untracked')):
        plain_recursive = diff(recursive=True, annex='all',
                               result_renderer='disabled')
    # should be able to take absolute paths and yield the same
    # output
    eq_(plain_recursive, ds.diff(path=ds.path, recursive=True, annex='all',
                                 result_renderer='disabled'))

    # query for a deeply nested path from the top, should just work with a
    # variety of approaches
    rpath = op.join('subds_modified', 'subds_lvl1_modified',
                    u'{}_directory_untracked'.format(OBSCURE_FILENAME))
    apathobj = ds.pathobj / rpath
    apath = str(apathobj)
    for p in (rpath, apath, None):
        if p is None:
            # change into the realpath of the dataset and
            # query with an explicit path
            with chpwd(ds.path):
                res = ds.diff(
                    path=op.join('.', rpath),
                    recursive=True,
                    annex='all', result_renderer='disabled')
        else:
            res = ds.diff(
                path=p,
                recursive=True,
                annex='all', result_renderer='disabled')
        assert_result_count(
            res,
            1,
            state='untracked',
            type='directory',
            refds=ds.path,
            # path always comes out a full path inside the queried dataset
            path=apath,
        )

    assert_result_count(
        ds.diff(
            recursive=True, result_renderer='disabled'),
        1,
        path=apath)
    # limiting recursion will exclude this particular path
    assert_result_count(
        ds.diff(
            recursive=True,
            recursion_limit=1, result_renderer='disabled'),
        0,
        path=apath)
    # negative limit is unlimited limit
    eq_(
        ds.diff(recursive=True, recursion_limit=-1, result_renderer='disabled'),
        ds.diff(recursive=True, result_renderer='disabled')
    )


@with_tempfile(mkdir=True)
@with_tempfile(mkdir=True)
def test_diff_nods(path=None, otherpath=None):
    ds = Dataset(path).create()
    assert_result_count(
        ds.diff(path=otherpath, on_failure='ignore', result_renderer='disabled'),
        1,
        status='error',
        message='path not underneath this dataset')
    otherds = Dataset(otherpath).create()
    assert_result_count(
        ds.diff(path=otherpath, on_failure='ignore', result_renderer='disabled'),
        1,
        path=otherds.path,
        status='error',
        message=(
            'dataset containing given paths is not underneath the '
            'reference dataset %s: %s', ds, otherds.path)
    )


@with_tempfile(mkdir=True)
def test_diff_rsync_syntax(path=None):
    # three nested datasets
    ds = Dataset(path).create()
    subds = ds.create('sub')
    subsubds = subds.create(Path('subdir', 'deep'))
    justtop = ds.diff(fr=PRE_INIT_COMMIT_SHA, path='sub', result_renderer='disabled')
    # we only get a single result, the subdataset in question
    assert_result_count(justtop, 1)
    assert_result_count(justtop, 1, type='dataset', path=subds.path)
    # now with "peak inside the dataset" syntax
    inside = ds.diff(fr=PRE_INIT_COMMIT_SHA, path='sub' + os.sep,
                     result_renderer='disabled')
    # we get both subdatasets, but nothing else inside the nested one
    assert_result_count(inside, 2, type='dataset')
    assert_result_count(inside, 1, type='dataset', path=subds.path)
    assert_result_count(inside, 1, type='dataset', path=subsubds.path)
    assert_result_count(inside, 0, type='file', parentds=subsubds.path)
    # if we point to the subdir in 'sub' the reporting wrt the subsubds
    # doesn't change. It is merely a path constraint within the queried
    # subds, but because the subsubds is still underneath it, nothing changes
    inside_subdir = ds.diff(
        fr=PRE_INIT_COMMIT_SHA, path=op.join('sub', 'subdir'),
        result_renderer='disabled')
    assert_result_count(inside_subdir, 2, type='dataset')
    assert_result_count(inside_subdir, 1, type='dataset', path=subds.path)
    assert_result_count(inside_subdir, 1, type='dataset', path=subsubds.path)
    assert_result_count(inside_subdir, 0, type='file', parentds=subsubds.path)
    # but the rest is different (e.g. all the stuff in .datalad is gone)
    neq_(inside, inside_subdir)
    # just for completeness, we get more when going full recursive
    rec = ds.diff(fr=PRE_INIT_COMMIT_SHA, recursive=True, path='sub' + os.sep,
                  result_renderer='disabled')
    assert(len(inside) < len(rec))


@with_tempfile(mkdir=True)
def test_diff_nonexistent_ref_unicode(path=None):
    if not FILESYSTEM_SUPPORTS_UTF8:
        pytest.skip("requires UTF-8 filesystem encoding for unicode ref args")
    ds = Dataset(path).create()
    assert_result_count(
        ds.diff(fr="HEAD", to=u"β", on_failure="ignore", result_renderer='disabled'),
        1,
        path=ds.path,
        status="impossible")


# https://github.com/datalad/datalad/issues/3997
@with_tempfile(mkdir=True)
def test_no_worktree_impact_false_deletions(path=None):
    ds = Dataset(path).create()
    # create a branch that has no new content
    ds.repo.call_git(['checkout', '-b', 'test'])
    # place two successive commits with file additions into the default branch
    ds.repo.call_git(['checkout', DEFAULT_BRANCH])
    (ds.pathobj / 'identical').write_text('should be')
    ds.save()
    (ds.pathobj / 'new').write_text('yes')
    ds.save()
    # now perform a diff for the last commit, there is one file that remained
    # identifical
    ds.repo.call_git(['checkout', 'test'])
    res = ds.diff(fr=DEFAULT_BRANCH + '~1', to=DEFAULT_BRANCH,
                  result_renderer='disabled')
    # under no circumstances can there be any reports on deleted files
    # because we never deleted anything
    assert_result_count(res, 0, state='deleted')
    # the identical file must be reported clean
    assert_result_count(
        res,
        1,
        state='clean',
        path=str(ds.pathobj / 'identical'),
    )


@with_tempfile(mkdir=True)
def test_diff_fr_none_one_get_content_annexinfo_call(path=None):
    from datalad.support.annexrepo import AnnexRepo
    ds = Dataset(path).create()
    (ds.pathobj / "foo").write_text("foo")
    ds.save()
    # get_content_annexinfo() is expensive.  If fr=None, we should
    # only need to call it once.
    with patch.object(AnnexRepo, "get_content_annexinfo") as gca:
        res = ds.diff(fr=None, to="HEAD", annex="all", result_renderer='disabled')
        eq_(gca.call_count, 1)


# the driver for annexed content needs a POSIX shell and diff(1)
@skip_if_on_windows
# hexshas and typechanges get in the way of the assertions
@skip_if_adjusted_branch
@with_tempfile(mkdir=True)
def test_diff_patch(path=None):
    _rr = dict(result_renderer='disabled')
    ds = Dataset(path).create()
    sub = ds.create('sub', **_rr)
    plain = ds.create('plain', annex=False, **_rr)
    sub.repo.set_gitattributes([('ingit.txt', {'annex.largefiles': 'nothing'})])
    create_tree(path, {
        'sub': {
            'annexed.dat': 'a1\na2\n',
            'gone.dat': 'g1\n',
            'ingit.txt': 'i1\n',
            'binary.dat': 'b\0001',
            'renamed.dat': 'r1\n',
        },
        'plain': {'p.txt': 'p1\n'},
    })
    ds.save(recursive=True)
    fr = ds.repo.get_hexsha()
    sub.unlock(**_rr)
    sub.repo.call_git(['mv', 'renamed.dat', 'moved.dat'])
    create_tree(path, {
        'sub': {
            'annexed.dat': 'a1\na2 changed\n',
            'gone.dat': 'g1 changed\n',
            'ingit.txt': 'i1\ni2\n',
            'binary.dat': 'b\0002',
            'added.dat': 'new\n',
        },
        'plain': {'p.txt': 'p1\np2\n'},
    })
    ds.save(recursive=True)
    sub.drop('gone.dat', reckless='kill', **_rr)
    # unsaved modification
    sub.unlock('annexed.dat', **_rr)
    create_tree(path, {'sub': {'annexed.dat': 'a1\na2 changed\na3\n',
                               'untracked': ''}})

    def get_patch(**kwargs):
        with swallow_outputs() as cmo:
            ds.diff(recursive=True, result_renderer='tailored', **kwargs)
            return cmo.out

    # by default there is no content diff, and no additional records
    res = ds.diff(recursive=True, **_rr)
    assert not any('patch_cmds' in r for r in res)
    assert_not_in('diff --git', get_patch())

    # not rendered: one record per dataset with changes
    res = ds.diff(fr=fr, to='HEAD', recursive=True, patch=True,
                  **_rr)
    assert_status('ok', res)
    eq_([r['path'] for r in res if 'patch_cmds' in r],
        [ds.path, plain.path, sub.path])

    # saved changes; one patch with all paths relative to the superdataset
    out = get_patch(fr=fr, to='HEAD', patch=True)
    assert_in('+Subproject commit ' + sub.repo.get_hexsha(), out)
    # plain Git repository
    assert_in('--- a/plain/p.txt\n+++ b/plain/p.txt\n@@ -1 +1,2 @@\n p1\n+p2',
              out)
    # file in Git in a repository with an annex is left to Git entirely
    assert_in('diff --git a/sub/ingit.txt b/sub/ingit.txt\nindex ', out)
    assert_in('+++ b/sub/ingit.txt\n@@ -1 +1,2 @@\n i1\n+i2', out)
    # content of annexed files
    assert_in(
        'diff --git a/sub/annexed.dat b/sub/annexed.dat\n'
        '--- a/sub/annexed.dat\n+++ b/sub/annexed.dat\n'
        '@@ -1,2 +1,2 @@\n a1\n-a2\n+a2 changed\n',
        out)
    assert_in('--- /dev/null\n+++ b/sub/added.dat\n@@ -0,0 +1 @@\n+new', out)
    assert_in('Binary files a/sub/binary.dat and b/sub/binary.dat differ', out)
    # no content, all we can show are the keys
    assert_in('+++ b/sub/gone.dat\n@@ annexed content is not available @@\n'
              '-', out)
    assert_not_in('+g1 changed', out)
    # a rename is reported as a removal and an addition
    assert_in('+++ b/sub/moved.dat\n@@ -0,0 +1 @@\n+r1', out)
    # nothing was reported twice
    eq_(out.count('diff --git '), 10)

    # unsaved changes, and untracked files are still reported
    out = get_patch(patch=True)
    assert_in('--- a/sub/annexed.dat\n+++ b/sub/annexed.dat\n'
              '@@ -1,2 +1,3 @@\n a1\n a2 changed\n+a3\n', out)
    assert_in('untracked', out)
    # and nothing else, in particular nothing on `sub` being modified
    eq_(out.count('diff --git '), 1)

    # git-diff options and path constraints
    out = get_patch(fr=fr, to='HEAD', patch='-U0 --no-ext-diff',
                    path=op.join(path, 'sub', 'annexed.dat'))
    eq_(out.count('diff --git '), 1)
    assert_in('annex/objects', out)
    assert_not_in('a2 changed', out)
    out = get_patch(fr=fr, to='HEAD', patch=['--stat'])
    assert_in('p.txt', out)
    assert_not_in('diff --git', out)
    # one summary per dataset with changes, annexed files included
    eq_(out.count(' changed, '), 3)
    assert_in('annexed.dat', out)
    # with a patch asked for too, annexed content is in it
    out = get_patch(fr=fr, to='HEAD', patch=['--stat', '-p'])
    assert_in(' changed, ', out)
    assert_in('a2 changed', out)
    # a sole --patch on the command line can swallow a path
    assert_raises(ValueError, ds.diff, patch='plain', **_rr)
    with patch('datalad.get_apimode', return_value='cmdline'):
        out = get_patch(fr=fr, to='HEAD',
                        patch=op.join(path, 'plain', 'p.txt'))
    eq_(out.count('diff --git '), 1)
    assert_in('+p2', out)
    eq_(ds.diff(patch=False, **_rr), ds.diff(**_rr))

    # an external diff tool configured by a user stays in charge
    with patch.dict(os.environ, {'GIT_EXTERNAL_DIFF': 'echo CUSTOM'}):
        out = get_patch(fr=fr, to='HEAD', patch=True)
    assert_in('CUSTOM annexed.dat', out)
    assert_in('CUSTOM p.txt', out)
    assert_not_in('a2 changed', out)
    # including one that employs `git annex diffdriver` itself, be it set up
    # via the environment or the configuration. It sees annexed content, and
    # does not get in the way in a dataset without an annex
    tool = "git annex diffdriver -- " \
           "sh -c 'echo MINE $0; cat \"$4\" 2>/dev/null; :' --"
    for env, cfg in (({'GIT_EXTERNAL_DIFF': tool}, {}),
                     ({}, {'diff.external': tool})):
        with patch.dict(os.environ, env), \
                patch.dict(os.environ, {
                    'GIT_CONFIG_COUNT': str(len(cfg)),
                    **{f'GIT_CONFIG_KEY_{i}': k for i, k in enumerate(cfg)},
                    **{f'GIT_CONFIG_VALUE_{i}': cfg[k]
                       for i, k in enumerate(cfg)}}):
            out = get_patch(fr=fr, to='HEAD', patch=True)
        assert_in('MINE annexed.dat\na1\na2 changed\n', out)
        assert_in('MINE ingit.txt\ni1\ni2\n', out)
        assert_not_in('+a2 changed', out)
        assert_in('+++ b/plain/p.txt\n@@ -1 +1,2 @@\n p1\n+p2', out)
    # a diff driver assigned via gitattributes takes precedence, as with Git,
    # and gets to see the annexed content
    sub.repo.set_gitattributes([('annexed.dat', {'diff': 'custom'})])
    for driver in (
            # (un)aware of git-annex
            "sh -c 'cat \"$4\"'",
            "git annex diffdriver -- sh -c 'cat \"$4\"' --",
            # the setup from git-annex-diffdriver(1)
            "git annex diffdriver --text"):
        sub.config.set('diff.custom.command', driver, scope='local')
        out = get_patch(patch=True)
        assert_in('\n a1\n a2 changed\n+a3\n' if '--text' in driver
                  else '\na1\na2 changed\na3\n', out)
        eq_(out.count('a3'), 1)
    # but not one that merely comes with a dataset
    sub.config.unset('diff.custom.command', scope='local')
    sub.config.set('diff.custom.command', "sh -c 'cat \"$4\"'",
                   scope='branch')
    assert_in('+a3', get_patch(patch=True))


@skip_if_on_windows
@with_tempfile(mkdir=True)
def test_diff_patch_pager(path=None):
    # on a terminal the command line interface pipes the output of all `git
    # diff` calls, and its own, through a single pager
    import pty
    ds = Dataset(path).create()
    sub = ds.create('sub', annex=False, result_renderer='disabled')
    create_tree(path, {'f.txt': 'f1\n', 'sub': {'s.txt': 's1\n'}})
    ds.save(recursive=True)
    # do not write through the symlink
    os.unlink(op.join(path, 'f.txt'))
    create_tree(path, {'f.txt': 'f2\n', 'untracked': '',
                       'sub': {'s.txt': 's2\n'}})
    script = op.join(path, '.git', 'pager.sh')
    with open(script, 'w') as f:
        f.write('echo PAGER-START; sed -e "s/^/| /"; echo PAGER-END\n')
    master, slave = pty.openpty()
    try:
        proc = subprocess.Popen(
            ['datalad', 'diff', '-r', '-p'], cwd=path, stdout=slave,
            stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
            env=dict(os.environ, GIT_PAGER='sh ' + script, TERM='xterm',
                     **{'GIT_CONFIG_COUNT': '1',
                        'GIT_CONFIG_KEY_0': 'color.diff',
                        'GIT_CONFIG_VALUE_0': 'auto'}))
        # Read while the command runs, and keep our end of the terminal open
        # until we have everything: some systems (macOS) discard output
        # which was not read by the time the last writer is gone
        import select
        out = b''
        done = False
        while True:
            if select.select([master], [], [], 0 if done else 0.1)[0]:
                out += os.read(master, 65536)
            elif done:
                break
            else:
                done = proc.poll() is not None
        stderr = proc.communicate()[1]
    finally:
        os.close(slave)
        os.close(master)
    out = out.decode().replace('\r\n', '\n')
    eq_(proc.returncode, 0, msg=stderr)
    # one pager for it all
    eq_(out.count('PAGER-START'), 1)
    ok_(out.startswith('PAGER-START\n| '))
    ok_(out.endswith('PAGER-END\n'))
    # Git colors, because it knows about the pager
    assert_in('\x1b[32m+', out)
    for line in ('+++ b/f.txt', '+f2', '+++ b/sub/s.txt', 's2'):
        assert_in(line, out)
    # (macOS' diff resets the color only after the end of the line before)
    assert_in('| untracked: untracked (file)', out.replace('\x1b[m', ''))


@with_tempfile(mkdir=True)
def test_diff_patch_render(path=None):
    # the pieces of the patch renderer that need a terminal, without one
    from unittest.mock import Mock

    from datalad.core.local import diff as mod

    def cmd(name, fail=False):
        # a "git diff" that leaves a trace, and optionally fails
        return ['git', 'config', '--file', op.join(path, name)] \
            + (['--get', 'not.there'] if fail else ['was.run', 'yes'])

    def was_run(name):
        return op.exists(op.join(path, name))

    stdout = Mock(**{'fileno.return_value': 1, 'isatty.return_value': True})
    registered = []
    # a pager which any shell can start: swallows it all
    devnull = '"%s" -c "import sys; sys.stdin.buffer.read()"' % sys.executable
    with patch.object(mod, '_pager', None), \
            patch.object(mod.sys, 'stdout', stdout), \
            patch.object(mod.os, 'dup2') as dup2, \
            patch.object(mod.atexit, 'register', registered.append), \
            patch.object(mod.datalad, 'get_apimode',
                         return_value='cmdline'), \
            patch.dict(os.environ, {'GIT_PAGER': devnull}):
        os.environ.pop('GIT_PAGER_IN_USE', None)
        os.environ.pop('LESS', None)
        mod._render_patch(path, cmd('first'))
        ok_(was_run('first'))
        # a pager was started with Git's defaults, and took over stdout
        pager = mod._pager
        eq_(pager.args, devnull)
        dup2.assert_called_once_with(pager.stdin.fileno(), 1)
        eq_(os.environ['GIT_PAGER_IN_USE'], 'true')
        ok_(stdout.flush.called)
        # there is only one
        mod._render_patch(path, cmd('second'))
        ok_(was_run('second'))
        ok_(mod._pager is pager)
        eq_(dup2.call_count, 1)
        # a failure is a failure
        assert_raises(CommandError, mod._render_patch, path,
                      cmd('failed', fail=True))
        # at exit we wait for the pager, whatever happened to stdout
        eq_(len(registered), 1)
        stdout.flush.side_effect = BrokenPipeError
        ok_(pager.poll() is None)
        # do not close the real thing (only here: subprocess needs os.close)
        with patch.object(mod.os, 'close') as close:
            registered[0]()
        close.assert_called_once_with(1)
        eq_(pager.poll(), 0)
        stdout.flush.side_effect = None
        # no pager anymore (e.g., the user quit it): nothing is run
        mod._render_patch(path, cmd('third'))
        ok_(not was_run('third'))
        # pager quit while a diff was running: its failure is not reported
        mod._pager = Mock(**{'poll.side_effect': [None, 0]})
        mod._render_patch(path, cmd('failed', fail=True))
        # still running: it is
        mod._pager = Mock(**{'poll.return_value': None})
        assert_raises(CommandError, mod._render_patch, path,
                      cmd('failed', fail=True))

    # no pager wanted, or needed
    for env, apimode, isatty in (
            ({'GIT_PAGER': 'cat'}, 'cmdline', True),
            ({'GIT_PAGER': 'false'}, 'python', True),
            ({'GIT_PAGER': 'false'}, 'cmdline', False)):
        stdout = Mock(**{'fileno.return_value': 1,
                         'isatty.return_value': isatty})
        with patch.object(mod, '_pager', None), \
                patch.object(mod.sys, 'stdout', stdout), \
                patch.object(mod.os, 'dup2') as dup2, \
                patch.object(mod.datalad, 'get_apimode',
                             return_value=apimode), \
                patch.dict(os.environ, env):
            mod._render_patch(path, cmd('nopager' + apimode + str(isatty)))
            ok_(was_run('nopager' + apimode + str(isatty)))
            ok_(not mod._pager)
            ok_(not dup2.called)

    # stdout is not the process' stdout, or not a file at all: relay
    show = ['git', 'config', '--file', op.join(path, 'first'), 'was.run']
    with patch.object(mod, '_pager', None), swallow_outputs() as cmo:
        # swallow_outputs() comes with a file of its own
        mod._render_patch(path, show)
        eq_(cmo.out, 'yes\n')
    with patch.object(mod, '_pager', None), swallow_outputs() as cmo:
        stdout = Mock(**{'fileno.side_effect': ValueError})
        with patch.object(mod.sys, 'stdout', stdout):
            mod._render_patch(path, show)
        ok_(stdout.write.called or cmo.out == 'yes\n')


@skip_if_on_windows
@with_tempfile(mkdir=True)
def test_diff_patch_many_annexed(path=None):
    from datalad.core.local import diff as mod
    ds = Dataset(path).create()
    create_tree(path, {'a.dat': 'a1\n', 'ingit.txt': 'i1\n'})
    ds.repo.set_gitattributes([('ingit.txt', {'annex.largefiles': 'nothing'})])
    ds.save()
    ds.unlock('a.dat', result_renderer='disabled')
    # change the size too: on a filesystem with coarse timestamps (VFAT)
    # a same-size rewrite right after the save can go unnoticed by git
    create_tree(path, {'a.dat': 'a22\n', 'ingit.txt': 'i22\n'})
    kwargs = dict(patch=True, result_renderer='disabled')
    eq_([len(r['patch_cmds']) for r in ds.diff(**kwargs)
         if 'patch_cmds' in r], [2])
    # more than fits on a command line: do not look into annexed content
    with patch.object(mod, 'CMD_MAX_ARG', 10), \
            swallow_logs(new_level=logging.WARNING) as cml:
        res = [r for r in ds.diff(**kwargs) if 'patch_cmds' in r]
        assert_in('Too many changed annexed files (1)', cml.out)
    eq_(len(res), 1)
    eq_(res[0]['patch_cmds'],
        [['git', '--no-pager', 'diff', '--submodule=short',
          '--src-prefix=a/', '--dst-prefix=b/', 'HEAD', '--']])
