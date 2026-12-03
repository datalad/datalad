# -*- coding: utf-8 -*-
# ex: set sts=4 ts=4 sw=4 et:
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##
#
#   See COPYING file distributed along with the datalad package for the
#   copyright and license terms.
#
# ## ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ### ##
"""Test save command"""

import itertools
import logging
import os
import os.path as op

import pytest

import datalad.utils as ut
from datalad.api import (
    create,
    install,
    save,
)
from datalad.core.local.save import _parent_ds_path
from datalad.core.local.tests.test_run import (
    _assert_run_merge,
    _merge_ref,
)
from datalad.distribution.dataset import Dataset
from datalad.support.annexrepo import AnnexRepo
from datalad.support.exceptions import (
    CommandError,
    MissingExternalDependency,
)
from datalad.support.external_versions import external_versions
from datalad.tests.utils_pytest import (
    DEFAULT_BRANCH,
    OBSCURE_FILENAME,
    SkipTest,
    assert_false,
    assert_in,
    assert_in_results,
    assert_not_in,
    assert_raises,
    assert_repo_status,
    assert_result_count,
    assert_status,
    chpwd,
    create_tree,
    eq_,
    known_failure,
    maybe_adjust_repo,
    neq_,
    ok_,
    on_windows,
    patch,
    skip_if_adjusted_branch,
    skip_if_no_module,
    skip_if_no_psutil,
    skip_wo_symlink_capability,
    swallow_logs,
    swallow_outputs,
    with_tempfile,
    with_tree,
    xfail_if_no_annex_magicmime,
)
from datalad.utils import (
    Path,
    ensure_list,
    rmtree,
)

tree_arg = dict(tree={'test.txt': 'some',
                      'test_annex.txt': 'some annex',
                      'test1.dat': 'test file 1',
                      'test2.dat': 'test file 2',
                      OBSCURE_FILENAME: 'blobert',
                      'dir': {'testindir': 'someother',
                              OBSCURE_FILENAME: 'none'},
                      'dir2': {'testindir3': 'someother3'}})


@with_tempfile()
def test_save(path=None):

    ds = Dataset(path).create(annex=False)

    with open(op.join(path, "new_file.tst"), "w") as f:
        f.write("something")

    ds.repo.add("new_file.tst", git=True)
    ok_(ds.repo.dirty)

    ds.save(message="add a new file")
    assert_repo_status(path, annex=isinstance(ds.repo, AnnexRepo))

    with open(op.join(path, "new_file.tst"), "w") as f:
        f.write("modify")

    ok_(ds.repo.dirty)
    ds.save(message="modified new_file.tst")
    assert_repo_status(path, annex=isinstance(ds.repo, AnnexRepo))

    # save works without ds and files given in the PWD
    with open(op.join(path, "new_file.tst"), "w") as f:
        f.write("rapunzel")
    with chpwd(path):
        save(message="love rapunzel")
    assert_repo_status(path, annex=isinstance(ds.repo, AnnexRepo))

    # and also without `-a` when things are staged
    with open(op.join(path, "new_file.tst"), "w") as f:
        f.write("exotic")
    ds.repo.add("new_file.tst", git=True)
    with chpwd(path):
        save(message="love marsians")
    assert_repo_status(path, annex=isinstance(ds.repo, AnnexRepo))

    files = ['one.txt', 'two.txt']
    for fn in files:
        with open(op.join(path, fn), "w") as f:
            f.write(fn)

    ds.save([op.join(path, f) for f in files])
    # superfluous call to save (all saved it already), should not fail
    # but report that nothing was saved
    assert_status('notneeded', ds.save(message="set of new files"))
    assert_repo_status(path, annex=isinstance(ds.repo, AnnexRepo))

    # create subdataset
    subds = ds.create('subds')
    assert_repo_status(path, annex=isinstance(ds.repo, AnnexRepo))
    # modify subds
    with open(op.join(subds.path, "some_file.tst"), "w") as f:
        f.write("something")
    subds.save()
    assert_repo_status(subds.path, annex=isinstance(subds.repo, AnnexRepo))
    # ensure modified subds is committed
    ds.save()
    assert_repo_status(path, annex=isinstance(ds.repo, AnnexRepo))

    # now introduce a change downstairs
    subds.create('someotherds')
    assert_repo_status(subds.path, annex=isinstance(subds.repo, AnnexRepo))
    ok_(ds.repo.dirty)
    # and save via subdataset path
    ds.save('subds', version_tag='new_sub')
    assert_repo_status(path, annex=isinstance(ds.repo, AnnexRepo))
    tags = ds.repo.get_tags()
    ok_(len(tags) == 1)
    eq_(tags[0], dict(hexsha=ds.repo.get_hexsha(), name='new_sub'))
    # fails when retagged, like git does
    res = ds.save(version_tag='new_sub', on_failure='ignore')
    assert_status('error', res)
    assert_result_count(
        res, 1,
        action='save', type='dataset', path=ds.path,
        message=('cannot tag this version: %s',
                 "fatal: tag 'new_sub' already exists"))


@with_tempfile()
def test_save_message_file(path=None):
    ds = Dataset(path).create()
    with assert_raises(ValueError):
        ds.save("blah", message="me", message_file="and me")

    create_tree(path, {"foo": "x",
                       "msg": "add foo"})
    ds.repo.add("foo")
    ds.save(message_file=op.join(ds.path, "msg"))
    # ATTN: Consider corresponding branch so that this check works when we're
    # on an adjusted branch too (e.g., when this test is executed under
    # Windows).
    eq_(ds.repo.format_commit("%s", DEFAULT_BRANCH),
        "add foo")


@with_tempfile()
def check_renamed_file(recursive, annex, path):
    ds = Dataset(path).create(annex=annex)
    create_tree(path, {'old': ''})
    ds.repo.add('old')
    ds.repo.call_git(["mv"], files=["old", "new"])
    ds.save(recursive=recursive)
    assert_repo_status(path)

    # https://github.com/datalad/datalad/issues/6558
    new = (ds.pathobj / "new")
    new.unlink()
    new.mkdir()
    (new / "file").touch()
    ds.repo.call_git(["add"], files=[str(new / "file")])
    ds.save(recursive=recursive)
    assert_repo_status(path)


@pytest.mark.parametrize(
    "recursive,annex",
    itertools.product(
        (False, ),  #, True TODO when implemented
        (True, False),
    )
)
def test_renamed_file(recursive, annex):
    check_renamed_file(recursive, annex)


@with_tempfile(mkdir=True)
def test_subdataset_save(path=None):
    parent = Dataset(path).create()
    sub = parent.create('sub')
    assert_repo_status(parent.path)
    create_tree(parent.path, {
        "untracked": 'ignore',
        'sub': {
            "new": "wanted"}})
    sub.save('new')
    # defined state: one untracked, modified (but clean in itself) subdataset
    assert_repo_status(sub.path)
    assert_repo_status(parent.path, untracked=['untracked'], modified=['sub'])

    # `save sub` does not save the parent!!
    with chpwd(parent.path):
        assert_status('notneeded', save(dataset=sub.path))
    assert_repo_status(parent.path, untracked=['untracked'], modified=['sub'])
    # `save -u .` saves the state change in the subdataset,
    # but leaves any untracked content alone
    with chpwd(parent.path):
        assert_status('ok', parent.save(updated=True))
    assert_repo_status(parent.path, untracked=['untracked'])

    # get back to the original modified state and check that -S behaves in
    # exactly the same way
    create_tree(parent.path, {
        'sub': {
            "new2": "wanted2"}})
    sub.save('new2')
    assert_repo_status(parent.path, untracked=['untracked'], modified=['sub'])

    # https://github.com/datalad/datalad/issues/6843
    # saving subds within super must not add 2nd copy of the submodule within .gitmodules
    with chpwd(sub.path):
        # op.sep is critical to trigger saving within (although should not
        # be relevant sice no changes within sub)
        res = save(dataset="^", path=sub.path + op.sep)
    assert_repo_status(parent.path, untracked=['untracked'])
    git_modules = (parent.pathobj / ".gitmodules")
    # there was nothing to do for .gitmodules
    # TODO: enable assert_result_count(res, 0, path=str(git_modules))
    # more thorough test that it also was not modified.
    # ensure that .gitmodules does not have duplicate entries
    submodules = [
        l.strip()
        for l in git_modules.read_text().splitlines()
        if l.strip().split(' ', 1)[0] == '[submodule'
    ]
    assert len(submodules) == 1


@pytest.mark.xfail(external_versions['cmd:git'] > '2.45.2',
                   reason="https://github.com/datalad/datalad/issues/7681")
@with_tempfile(mkdir=True)
def test_subsuperdataset_save(path=None):
    # Verify that when invoked without recursion save does not
    # cause querying of subdatasets of the subdataset
    # see https://github.com/datalad/datalad/issues/4523
    parent = Dataset(path).create()
    # Create 3 levels of subdatasets so later to check operation
    # with or without --dataset being specified
    sub1 = parent.create('sub1')
    sub2 = parent.create(sub1.pathobj / 'sub2')
    sub3 = parent.create(sub2.pathobj / 'sub3')
    assert_repo_status(path)
    # now we will lobotomize that sub3 so git would fail if any query is performed.
    (sub3.pathobj / '.git' / 'config').chmod(0o000)
    try:
        sub3.repo.call_git(['ls-files'], read_only=True)
        raise SkipTest
    except CommandError:
        # desired outcome
        pass
    # the call should proceed fine since neither should care about sub3
    # default is no recursion
    parent.save('sub1')
    sub1.save('sub2')
    assert_raises(CommandError, parent.save, 'sub1', recursive=True)
    # and should not fail in the top level superdataset
    with chpwd(parent.path):
        save('sub1')
    # or in a subdataset above the problematic one
    with chpwd(sub1.path):
        save('sub2')


@skip_wo_symlink_capability
@with_tempfile(mkdir=True)
def test_symlinked_relpath(path=None):
    # initially ran into on OSX https://github.com/datalad/datalad/issues/2406
    os.makedirs(op.join(path, "origin"))
    dspath = op.join(path, "linked")
    os.symlink('origin', dspath)
    ds = Dataset(dspath).create()
    create_tree(dspath, {
        "mike1": 'mike1',  # will be added from topdir
        "later": "later",  # later from within subdir
        "d": {
            "mike2": 'mike2', # to be added within subdir
        }
    })

    # in the root of ds
    with chpwd(dspath):
        ds.repo.add("mike1", git=True)
        ds.save(message="committing", path="./mike1")

    # Let's also do in subdirectory as CWD, check that relative path
    # given to a plain command (not dataset method) are treated as
    # relative to CWD
    with chpwd(op.join(dspath, 'd')):
        save(dataset=ds.path,
             message="committing",
             path="mike2")

        later = op.join(op.pardir, "later")
        ds.repo.add(later, git=True)
        save(dataset=ds.path, message="committing", path=later)

    assert_repo_status(dspath)


@skip_wo_symlink_capability
@with_tempfile(mkdir=True)
def test_bf1886(path=None):
    parent = Dataset(path).create()
    parent.create('sub')
    assert_repo_status(parent.path)
    # create a symlink pointing down to the subdataset, and add it
    os.symlink('sub', op.join(parent.path, 'down'))
    parent.save('down')
    assert_repo_status(parent.path)
    # now symlink pointing up
    os.makedirs(op.join(parent.path, 'subdir', 'subsubdir'))
    os.symlink(op.join(op.pardir, 'sub'), op.join(parent.path, 'subdir', 'up'))
    parent.save(op.join('subdir', 'up'))
    # 'all' to avoid the empty dir being listed
    assert_repo_status(parent.path, untracked_mode='all')
    # now symlink pointing 2xup, as in #1886
    os.symlink(
        op.join(op.pardir, op.pardir, 'sub'),
        op.join(parent.path, 'subdir', 'subsubdir', 'upup'))
    parent.save(op.join('subdir', 'subsubdir', 'upup'))
    assert_repo_status(parent.path)
    # simultaneously add a subds and a symlink pointing to it
    # create subds, but don't register it
    create(op.join(parent.path, 'sub2'))
    os.symlink(
        op.join(op.pardir, op.pardir, 'sub2'),
        op.join(parent.path, 'subdir', 'subsubdir', 'upup2'))
    parent.save(['sub2', op.join('subdir', 'subsubdir', 'upup2')])
    assert_repo_status(parent.path)
    # full replication of #1886: the above but be in subdir of symlink
    # with no reference dataset
    create(op.join(parent.path, 'sub3'))
    os.symlink(
        op.join(op.pardir, op.pardir, 'sub3'),
        op.join(parent.path, 'subdir', 'subsubdir', 'upup3'))
    # need to use absolute paths
    with chpwd(op.join(parent.path, 'subdir', 'subsubdir')):
        save([op.join(parent.path, 'sub3'),
              op.join(parent.path, 'subdir', 'subsubdir', 'upup3')])
    assert_repo_status(parent.path)


@with_tree({
    '1': '',
    '2': '',
    '3': ''})
def test_gh2043p1(path=None):
    # this tests documents the interim agreement on what should happen
    # in the case documented in gh-2043
    ds = Dataset(path).create(force=True)
    ds.save('1')
    assert_repo_status(ds.path, untracked=['2', '3'])
    ds.unlock('1')
    assert_repo_status(
        ds.path,
        # on windows we are in an unlocked branch by default, hence
        # we would see no change
        modified=[] if ds.repo.is_managed_branch() else ['1'],
        untracked=['2', '3'])
    # save(.) should recommit unlocked file, and not touch anything else
    # this tests the second issue in #2043
    with chpwd(path):
        # only save modified bits
        save(path='.', updated=True)
    # state of the file (unlocked/locked) is committed as well, and the
    # test doesn't lock the file again
    assert_repo_status(ds.path, untracked=['2', '3'])
    with chpwd(path):
        # but when a path is given, anything that matches this path
        # untracked or not is added/saved
        save(path='.')
    # state of the file (unlocked/locked) is committed as well, and the
    # test doesn't lock the file again
    assert_repo_status(ds.path)


@with_tree({
    'staged': 'staged',
    'untracked': 'untracked'})
def test_bf2043p2(path=None):
    ds = Dataset(path).create(force=True)
    ds.repo.add('staged')
    assert_repo_status(ds.path, added=['staged'], untracked=['untracked'])
    # save -u does not commit untracked content
    # this tests the second issue in #2043
    with chpwd(path):
        save(updated=True)
    assert_repo_status(ds.path, untracked=['untracked'])


@with_tree({
    OBSCURE_FILENAME + u'_staged': 'staged',
    OBSCURE_FILENAME + u'_untracked': 'untracked'})
def test_encoding(path=None):
    staged = OBSCURE_FILENAME + u'_staged'
    untracked = OBSCURE_FILENAME + u'_untracked'
    ds = Dataset(path).create(force=True)
    ds.repo.add(staged)
    assert_repo_status(ds.path, added=[staged], untracked=[untracked])
    ds.save(updated=True)
    assert_repo_status(ds.path, untracked=[untracked])


@with_tree(**tree_arg)
def test_add_files(path=None):
    ds = Dataset(path).create(force=True)

    test_list_1 = ['test_annex.txt']
    test_list_2 = ['test.txt']
    test_list_3 = ['test1.dat', 'test2.dat']
    test_list_4 = [op.join('dir', 'testindir'),
                   op.join('dir', OBSCURE_FILENAME)]

    for arg in [(test_list_1[0], False),
                (test_list_2[0], True),
                (test_list_3, False),
                (test_list_4, False)]:
        # special case 4: give the dir:
        if arg[0] == test_list_4:
            result = ds.save('dir', to_git=arg[1])
            status = ds.repo.get_content_annexinfo(['dir'])
        else:
            result = ds.save(arg[0], to_git=arg[1])
            for a in ensure_list(arg[0]):
                assert_result_count(result, 1, path=str(ds.pathobj / a))
            status = ds.repo.get_content_annexinfo(
                ut.Path(p) for p in ensure_list(arg[0]))
        for f, p in status.items():
            if arg[1]:
                assert p.get('key', None) is None, f
            else:
                assert p.get('key', None) is not None, f


@with_tree(**tree_arg)
@with_tempfile(mkdir=True)
def test_add_subdataset(path=None, other=None):
    subds = create(op.join(path, 'dir'), force=True)
    ds = create(path, force=True)
    ok_(subds.repo.dirty)
    ok_(ds.repo.dirty)
    assert_not_in('dir', ds.subdatasets(result_xfm='relpaths'))
    # "add everything in subds to subds"
    save(dataset=subds.path)
    assert_repo_status(subds.path)
    assert_not_in('dir', ds.subdatasets(result_xfm='relpaths'))
    # but with a base directory we add the dataset subds as a subdataset
    # to ds
    res = ds.save(subds.path)
    assert_in_results(res, action="add", path=subds.path, refds=ds.path)
    res = ds.subdatasets()
    assert_result_count(res, 1)
    assert_result_count(
        res, 1,
        # essentials
        path=op.join(ds.path, 'dir'),
        gitmodule_url='./dir',
        gitmodule_name='dir',
    )
    #  create another one
    other = create(other)
    # install into superdataset, but don't add
    other_clone = install(source=other.path, path=op.join(ds.path, 'other'))
    # little dance to get the revolution-type dataset
    other_clone = Dataset(other_clone.path)
    ok_(other_clone.is_installed)
    assert_not_in('other', ds.subdatasets(result_xfm='relpaths'))
    # now add, it should pick up the source URL
    ds.save('other')
    # and that is why, we can reobtain it from origin
    ds.drop('other', what='all', reckless='kill', recursive=True)
    ok_(not other_clone.is_installed())
    ds.get('other')
    ok_(other_clone.is_installed())


# mimetype= in annex.largefiles needs a git-annex built against libmagic;
# git-annex's macOS wheel is not, and rejects the gitattributes outright.
@xfail_if_no_annex_magicmime
# On Windows it is built against libmagic and says so, and mimeencoding=
# matching works there (cfg_text2git passes) -- but this mimetype= glob does
# not match, and `some text` ends up annexed.  See datalad#7937.
#
# This replaces a @known_failure_windows dating from AppVeyor, where the
# symptom was a CommandError from `annex add` rather than a wrong answer.
# That marker *skipped* the test (datalad.tests.knownfailures.skip defaults to
# True), which is why the change of symptom went unnoticed for so long.
@pytest.mark.xfail(
    on_windows,
    reason="git-annex on Windows does not match annex.largefiles "
           "mimetype= (datalad#7937)",
)
@with_tree(tree={
    'file.txt': 'some text',
    'empty': '',
    'file2.txt': 'some text to go to annex',
    '.gitattributes': '* annex.largefiles=(not(mimetype=text/*))'}
)
def test_add_mimetypes(path=None):
    ds = Dataset(path).create(force=True)
    ds.repo.add('.gitattributes')
    ds.repo.commit('added attributes to git explicitly')
    # now test that those files will go into git/annex correspondingly
    # WINDOWS FAILURE NEXT
    __not_tested__ = ds.save(['file.txt', 'empty'])
    assert_repo_status(path, untracked=['file2.txt'])
    # But we should be able to force adding file to annex when desired
    ds.save('file2.txt', to_git=False)
    # check annex file status
    annexinfo = ds.repo.get_content_annexinfo()
    for path, in_annex in (
           # Empty one considered to be  application/octet-stream
           # i.e. non-text
           ('empty', True),
           ('file.txt', False),
           ('file2.txt', True)):
        # low-level API report -> repo path reference, no ds path
        p = ds.repo.pathobj / path
        assert_in(p, annexinfo)
        if in_annex:
            assert_in('key', annexinfo[p], p)
        else:
            assert_not_in('key', annexinfo[p], p)


@with_tempfile(mkdir=True)
def test_gh1597(path=None):
    ds = Dataset(path).create()
    sub = ds.create('sub')
    res = ds.subdatasets()
    assert_result_count(res, 1, path=sub.path)
    # now modify .gitmodules with another command
    ds.subdatasets(contains=sub.path, set_property=[('this', 'that')])
    # now modify low-level
    with open(op.join(ds.path, '.gitmodules'), 'a') as f:
        f.write('\n')
    assert_repo_status(ds.path, modified=['.gitmodules'])
    ds.save('.gitmodules')
    # must not come under annex management
    assert_not_in(
        'key',
        ds.repo.get_content_annexinfo(paths=['.gitmodules']).popitem()[1])


@with_tempfile(mkdir=True)
def test_gh1597_simpler(path=None):
    ds = Dataset(path).create()
    # same goes for .gitattributes
    with open(op.join(ds.path, '.gitignore'), 'a') as f:
        f.write('*.swp\n')
    ds.save('.gitignore')
    assert_repo_status(ds.path)
    # put .gitattributes in some subdir and add all, should also go into Git
    attrfile = op.join ('subdir', '.gitattributes')
    ds.repo.set_gitattributes(
        [('*', dict(mycustomthing='this'))],
        attrfile)
    assert_repo_status(ds.path, untracked=[attrfile], untracked_mode='all')
    ds.save()
    assert_repo_status(ds.path)
    # no annex key, not in annex
    assert_not_in(
        'key',
        ds.repo.get_content_annexinfo([ut.Path(attrfile)]).popitem()[1])


@with_tempfile(mkdir=True)
def test_update_known_submodule(path=None):
    def get_baseline(p):
        ds = Dataset(p).create()
        sub = create(str(ds.pathobj / 'sub'))
        assert_repo_status(ds.path, untracked=['sub'])
        return ds
    # attempt one
    ds = get_baseline(op.join(path, 'wo_ref'))
    with chpwd(ds.path):
        save(recursive=True)
    assert_repo_status(ds.path)

    # attempt two, same as above but call add via reference dataset
    ds = get_baseline(op.join(path, 'w_ref'))
    ds.save(recursive=True)
    assert_repo_status(ds.path)


@with_tempfile(mkdir=True)
def test_add_recursive(path=None):
    # make simple hierarchy
    parent = Dataset(path).create()
    assert_repo_status(parent.path)
    sub1 = parent.create(op.join('down', 'sub1'))
    assert_repo_status(parent.path)
    sub2 = parent.create('sub2')
    # next one make the parent dirty
    subsub = sub2.create('subsub')
    assert_repo_status(parent.path, modified=['sub2'])
    res = parent.save()
    assert_repo_status(parent.path)

    # now add content deep in the hierarchy
    create_tree(subsub.path, {'new': 'empty'})
    assert_repo_status(parent.path, modified=['sub2'])

    # recursive add should not even touch sub1, because
    # it knows that it is clean
    res = parent.save(recursive=True, jobs=5)
    # the key action is done
    assert_result_count(
        res, 1, path=op.join(subsub.path, 'new'), action='add', status='ok')
    # saved all the way up
    assert_result_count(res, 3, action='save', status='ok')
    assert_repo_status(parent.path)


@with_tree(**tree_arg)
def test_relpath_add(path=None):
    ds = Dataset(path).create(force=True)
    with chpwd(op.join(path, 'dir')):
        eq_(save('testindir')[0]['path'],
            op.join(ds.path, 'dir', 'testindir'))
        # and now add all
        save('..')
    # auto-save enabled
    assert_repo_status(ds.path)


@skip_wo_symlink_capability
@with_tempfile()
def test_bf2541(path=None):
    ds = create(path)
    subds = ds.create('sub')
    assert_repo_status(ds.path)
    os.symlink('sub', op.join(ds.path, 'symlink'))
    with chpwd(ds.path):
        res = save(recursive=True)
    assert_repo_status(ds.path)


@with_tempfile()
def test_remove_subds(path=None):
    ds = create(path)
    ds.create('sub')
    ds.create(op.join('sub', 'subsub'))
    assert_repo_status(ds.path)
    assert_result_count(
        ds.subdatasets(), 1,
        path=op.join(ds.path, 'sub'))
    # all good at this point, subdataset known, dataset clean
    # now have some external force wipe out the subdatasets
    rmtree(op.join(ds.path, 'sub'))
    assert_result_count(
        ds.status(), 1,
        path=op.join(ds.path, 'sub'),
        state='deleted')
    # a single call to save() must fix up the mess
    assert_status('ok', ds.save())
    assert_repo_status(ds.path)


@with_tempfile()
def test_partial_unlocked(path=None):
    # https://github.com/datalad/datalad/issues/1651
    ds = create(path)
    (ds.pathobj / 'normal.txt').write_text(u'123')
    ds.save()
    assert_repo_status(ds.path)
    ds.unlock('normal.txt')
    ds.save()
    # mixed git and git-annex'ed files
    (ds.pathobj / 'ingit.txt').write_text(u'234')
    ds.save(to_git=True)
    (ds.pathobj / 'culprit.txt').write_text(u'345')
    (ds.pathobj / 'ingit.txt').write_text(u'modified')
    ds.save()
    assert_repo_status(ds.path)
    # but now a change in the attributes
    if '10.20220127' <= ds.repo.git_annex_version < '10.20220322':
        raise SkipTest("annex bug https://git-annex.branchable.com/bugs/Change_to_annex.largefiles_leaves_repo_modified/")
    ds.unlock('culprit.txt')
    ds.repo.set_gitattributes([
        ('*', {'annex.largefiles': 'nothing'})])
    ds.save()
    assert_repo_status(ds.path)


@with_tree({'.gitattributes': "* annex.largefiles=(largerthan=4b)",
            "foo": "in annex"})
def test_save_partial_commit_shrinking_annex(path=None):
    # This is a variation on the test above. The main difference is that there
    # are other staged changes in addition to the unlocked filed.
    ds = create(path, force=True)
    ds.save()
    assert_repo_status(ds.path)
    ds.unlock(path="foo")
    create_tree(ds.path, tree={"foo": "a", "staged": ""},
                remove_existing=True)
    # Even without this staged change, a plain 'git commit -- foo' would fail
    # with git-annex's partial index error, but save (or more specifically
    # GitRepo.save_) drops the pathspec if there are no staged changes.
    ds.repo.add("staged", git=True)
    ds.save(path="foo")
    assert_repo_status(ds.path, added=["staged"])


@with_tempfile()
def test_path_arg_call(path=None):
    ds = create(path)
    for testfile in (
            ds.pathobj / 'abs.txt',
            ds.pathobj / 'rel.txt'):
        testfile.write_text(u'123')
        # we used to resolve relative paths against a dataset just given by
        # a path, but we no longer do that
        #save(dataset=ds.path, path=[testfile.name], to_git=True)
        save(dataset=ds, path=[testfile.name], to_git=True)


# one can't create these file names on FAT/NTFS systems
@skip_if_adjusted_branch
@with_tempfile
def test_windows_incompatible_names(path=None):
    ds = Dataset(path).create()
    create_tree(path, {
        'imgood': 'Look what a nice name I have',
        'illegal:character.txt': 'strange choice of name',
        'spaceending ': 'who does these things?',
        'lookmumadot.': 'why would you do this?',
        'COM1.txt': 'I am a serial port',
        'dirs with spaces': {
            'seriously?': 'you are stupid',
            'why somuch?wrongstuff.': "I gave up"
        },
    })
    ds.repo.config.set('datalad.save.windows-compat-warning', 'error')
    ds.save('.datalad/config')
    res = ds.save(on_failure='ignore')
    # check that none of the 6 problematic files was saved, but the good one was
    assert_result_count(res, 6, status='impossible', action='save')
    assert_result_count(res, 1, status='ok', action='save')

    # check that the warning is emitted
    ds.repo.config.set('datalad.save.windows-compat-warning', 'warning')
    ds.save('.datalad/config')
    with swallow_logs(new_level=logging.WARN) as cml:
        ds.save()
        cml.assert_logged(
            "Some elements of your dataset are not compatible with Windows "
            "systems. Disable this check by changing "
            "datalad.save.windows-compat-warning or consider renaming the "
            "following elements:")
        assert_in("Elements using a reserved filename:", cml.out)
        assert_in("Elements with illegal characters:", cml.out)
        assert_in("Elements ending with a dot:", cml.out)
        assert_in("Elements ending with a space:", cml.out)

    # check that a setting of 'none' really does nothing
    ds.repo.config.set('datalad.save.windows-compat-warning', 'none')
    ds.save('.datalad/config')
    create_tree(path, {
        'more illegal:characters?.py': 'My arch nemesis uses Windows and I will'
                                       'destroy them! Muahahaha'
    })
    with swallow_logs(new_level=logging.WARN) as cml:
        res = ds.save()
        # we shouldn't see warnings
        assert_not_in(
            "Some elements of your dataset are not compatible with Windows "
            "systems. Disable this check by changing "
            "datalad.save.windows-compat-warning or consider renaming the "
            "following elements:", cml.out)
        # make sure the file is saved successfully
        assert_result_count(res, 1, status='ok', action='save')


@with_tree(tree={
    'file.txt': 'some text',
    'd1': {
        'subrepo': {
            'subfile': 'more repo text',
        },
    },
    'd2': {
        'subds': {
            'subfile': 'more ds text',
        },
    },
})
def test_surprise_subds(path=None):
    # https://github.com/datalad/datalad/issues/3139
    ds = create(path, force=True)
    # a lonely repo without any commit
    somerepo = AnnexRepo(path=op.join(path, 'd1', 'subrepo'), create=True)
    # a proper subdataset
    subds = create(op.join(path, 'd2', 'subds'), force=True)

    # If subrepo is an adjusted branch, it would have a commit, making most of
    # this test irrelevant because it is about the unborn branch edge case.
    adjusted = somerepo.is_managed_branch()
    # save non-recursive
    res = ds.save(recursive=False, on_failure='ignore')
    if not adjusted:
        # We get an appropriate error about no commit being checked out.
        assert_in_results(res, action='add_submodule', status='error')

    # the content of both subds and subrepo are not added to their
    # respective parent as no --recursive was given
    assert_repo_status(subds.path, untracked=['subfile'])
    assert_repo_status(somerepo.path, untracked=['subfile'])

    if adjusted:
        # adjusted branch: #datalad/3178 (that would have a commit)
        modified = [subds.repo.pathobj, somerepo.pathobj]
        untracked = []
    else:
        # Newer Git versions refuse to add a sub-repository with no commits
        # checked out.
        modified = [subds.repo.pathobj]
        untracked = ['d1']
        assert_repo_status(ds.path, modified=modified, untracked=untracked)
        assert_not_in(ds.repo.pathobj / 'd1' / 'subrepo' / 'subfile',
                      ds.repo.get_content_info())


@with_tree({"foo": ""})
def test_bf3285(path=None):
    ds = Dataset(path).create(force=True)
    # Note: Using repo.pathobj matters in the "TMPDIR=/var/tmp/sym\ link" case
    # because assert_repo_status is based off of {Annex,Git}Repo.path, which is
    # the realpath'd path (from the processing in _flyweight_id_from_args).
    subds = create(ds.repo.pathobj.joinpath("subds"))
    # Explicitly saving a path does not save an untracked, unspecified
    # subdataset.
    ds.save("foo")
    assert_repo_status(ds.path, untracked=[subds.path])


@with_tree({"outside": "",
            "ds": {"within": ""}})
def test_on_failure_continue(path=None):
    ds = Dataset(op.join(path, "ds")).create(force=True)
    # save() calls status() in a way that respects on_failure.
    assert_in_results(
        ds.save(path=[op.join(path, "outside"),
                      op.join(path, "ds", "within")],
                on_failure="ignore"),
        action="status",
        status="error")
    # save() continued despite the failure and saved ds/within.
    assert_repo_status(ds.path)


@with_tree(tree={OBSCURE_FILENAME: "abc"})
def test_save_obscure_name(path=None):
    ds = Dataset(path).create(force=True)
    fname = OBSCURE_FILENAME
    # Just check that we don't fail with a unicode error.
    with swallow_outputs():
        ds.save(path=fname, result_renderer="default")


@with_tree(tree={
    ".dot": "ab", "nodot": "cd",
    "nodot-subdir": {".dot": "ef", "nodot": "gh"},
    ".dot-subdir": {".dot": "ij", "nodot": "kl"}})
def check_save_dotfiles(to_git, save_path, path):
    # Note: Take relpath to work with Travis "TMPDIR=/var/tmp/sym\ link" run.
    paths = [Path(op.relpath(op.join(root, fname), path))
             for root, _, fnames in os.walk(op.join(path, save_path or ""))
             for fname in fnames]
    ok_(paths)
    ds = Dataset(path).create(force=True)
    ds.save(save_path, to_git=to_git)
    if save_path is None:
        assert_repo_status(ds.path)
    repo = ds.repo
    annexinfo = repo.get_content_annexinfo()

    def _check(fn, p):
        fn("key", annexinfo[repo.pathobj / p], p)

    if to_git:
        def check(p):
            _check(assert_not_in, p)
    else:
        def check(p):
            _check(assert_in, p)

    for path in paths:
        check(path)


@pytest.mark.parametrize(
    "git,save_path",
    itertools.product(
        [True, False, None],
        [None, "nodot-subdir"],
    )
)
def test_save_dotfiles(git, save_path):
    check_save_dotfiles(git, save_path)


@with_tempfile
def test_save_nested_subs_explicit_paths(path=None):
    ds = Dataset(path).create()
    spaths = [Path("s1"), Path("s1", "s2"), Path("s1", "s2", "s3")]
    for spath in spaths:
        Dataset(ds.pathobj / spath).create()
    ds.save(path=spaths)
    eq_(set(ds.subdatasets(recursive=True, result_xfm="relpaths")),
        set(map(str, spaths)))


@with_tempfile
def test_save_gitrepo_annex_subds_adjusted(path=None):
    ds = Dataset(path).create(annex=False)
    subds = ds.create("sub")
    maybe_adjust_repo(subds.repo)
    (subds.pathobj / "foo").write_text("foo")
    subds.save()
    ds.save()
    assert_repo_status(ds.path)


@known_failure
@with_tempfile
def test_save_adjusted_partial(path=None):
    ds = Dataset(path).create()
    subds = ds.create("sub")
    maybe_adjust_repo(subds.repo)
    (subds.pathobj / "foo").write_text("foo")
    subds.save()
    (ds.pathobj / "other").write_text("staged, not for committing")
    ds.repo.call_git(["add", "other"])
    ds.save(path=["sub"])
    assert_repo_status(ds.path, added=["other"])


@with_tempfile
@with_tempfile
def test_save_subds_in_worktree(path=None, worktree_path=None):
    # https://github.com/datalad/datalad/issues/7921
    ds = Dataset(path).create(annex=False)
    ds.repo.call_git(['worktree', 'add', '-b', 'wt', worktree_path])
    wt = Dataset(worktree_path)
    ok_((wt.pathobj / '.git').is_file())
    with chpwd(worktree_path):
        # no explicit `dataset=`, so that `save()` below is what registers the
        # new subdataset -- as in the reported CLI use case
        subds = create('sub', annex=False)
        res = save(message="register sub")
    assert_status('ok', res)
    assert_in_results(res, action='add', path=subds.path)
    assert_repo_status(wt.path)
    eq_(wt.subdatasets(result_xfm='relpaths'), ['sub'])


@with_tempfile
def test_save_diff_ignore_submodules_config(path=None):
    ds = Dataset(path).create()
    subds = ds.create("sub")
    (subds.pathobj / "foo").write_text("foo")
    subds.save()
    ds.repo.config.set("diff.ignoreSubmodules", "all",
                       scope="local", reload=True)
    # Saving a subdataset doesn't fail when diff.ignoreSubmodules=all.
    ds.save()
    assert_repo_status(ds.path)


@with_tree({"subdir": {"foo": "foocontent"}})
def test_save_git_mv_fixup(path=None):
    ds = Dataset(path).create(force=True)
    ds.save()
    assert_repo_status(ds.path)
    ds.repo.call_git(["mv", op.join("subdir", "foo"), "foo"])
    ds.save()
    # Was link adjusted properly?  (gh-3686)
    assert (ds.pathobj / 'foo').read_text() == "foocontent"
    # all clean
    assert_repo_status(ds.path)

    # After a staged move, a second rename can leave a missing intermediate
    # path in the index. Check moves both within and between directories.
    (ds.pathobj / "subdir").mkdir(exist_ok=True)
    source = Path("foo")
    for target_dir in (Path("."), Path("subdir")):
        staged = target_dir / "intermediate"
        final = target_dir / "final"
        ds.repo.call_git(["mv", str(source), str(staged)])
        (ds.pathobj / staged).rename(ds.pathobj / final)

        assert_status("ok", ds.save())
        assert (ds.pathobj / final).read_text() == "foocontent"
        assert_repo_status(ds.path)
        source = final


@with_tree(tree={'somefile': 'file content',
                 'subds': {'file_in_sub': 'other'}})
def test_save_amend(dspath=None):

    dspath = Path(dspath)
    file_in_super = dspath / 'somefile'
    file_in_sub = dspath / 'subds' / 'file_in_sub'

    # test on a hierarchy including a plain git repo:
    ds = Dataset(dspath).create(force=True, annex=False)
    subds = ds.create('subds', force=True)
    ds.save(recursive=True)
    assert_repo_status(ds.repo)

    # recursive and amend are mutually exclusive:
    for d in (ds, subds):
        assert_raises(ValueError, d.save, recursive=True, amend=True)

    # in an annex repo the branch we are interested in might not be the active
    # branch (adjusted):
    sub_branch = subds.repo.get_corresponding_branch()

    # amend in subdataset w/ new message; otherwise empty amendment:
    last_sha = subds.repo.get_hexsha(sub_branch)
    subds.save(message="new message in sub", amend=True)
    # we did in fact commit something:
    neq_(last_sha, subds.repo.get_hexsha(sub_branch))
    # repo is clean:
    assert_repo_status(subds.repo)
    # message is correct:
    eq_(subds.repo.format_commit("%B", sub_branch).strip(),
        "new message in sub")
    # actually replaced the previous commit:
    assert_not_in(last_sha, subds.repo.get_branch_commits_(sub_branch))

    # amend modifications in subdataset w/o new message
    if not subds.repo.is_managed_branch():
        subds.unlock('file_in_sub')
    file_in_sub.write_text("modified again")
    last_sha = subds.repo.get_hexsha(sub_branch)
    subds.save(amend=True)
    neq_(last_sha, subds.repo.get_hexsha(sub_branch))
    assert_repo_status(subds.repo)
    # message unchanged:
    eq_(subds.repo.format_commit("%B", sub_branch).strip(),
        "new message in sub")
    # actually replaced the previous commit:
    assert_not_in(last_sha, subds.repo.get_branch_commits_(sub_branch))

    # save --amend with nothing to amend with:
    res = subds.save(amend=True)
    assert_result_count(res, 1)
    assert_result_count(res, 1, status='notneeded', action='save')

    # amend in superdataset w/ new message; otherwise empty amendment:
    last_sha = ds.repo.get_hexsha()
    ds.save(message="new message in super", amend=True)
    neq_(last_sha, ds.repo.get_hexsha())
    assert_repo_status(subds.repo)
    eq_(ds.repo.format_commit("%B").strip(), "new message in super")
    assert_not_in(last_sha, ds.repo.get_branch_commits_())

    # amend modifications in superdataset w/o new message
    file_in_super.write_text("changed content")
    if not subds.repo.is_managed_branch():
        subds.unlock('file_in_sub')
    file_in_sub.write_text("modified once again")
    last_sha = ds.repo.get_hexsha()
    last_sha_sub = subds.repo.get_hexsha(sub_branch)
    ds.save(amend=True)
    neq_(last_sha, ds.repo.get_hexsha())
    eq_(ds.repo.format_commit("%B").strip(), "new message in super")
    assert_not_in(last_sha, ds.repo.get_branch_commits_())
    # we didn't mess with the subds:
    assert_repo_status(ds.repo, modified=["subds"])
    eq_(last_sha_sub, subds.repo.get_hexsha(sub_branch))
    eq_(subds.repo.format_commit("%B", sub_branch).strip(),
        "new message in sub")

    # save --amend with nothing to amend with:
    last_sha = ds.repo.get_hexsha()
    res = ds.save(amend=True)
    assert_result_count(res, 1)
    assert_result_count(res, 1, status='notneeded', action='save')
    eq_(last_sha, ds.repo.get_hexsha())
    # we didn't mess with the subds:
    assert_repo_status(ds.repo, modified=["subds"])
    eq_(last_sha_sub, subds.repo.get_hexsha(sub_branch))
    eq_(subds.repo.format_commit("%B", sub_branch).strip(),
        "new message in sub")

    # amend with different identity:
    orig_author = ds.repo.format_commit("%an")
    orig_email = ds.repo.format_commit("%ae")
    orig_date = ds.repo.format_commit("%ad")
    orig_committer = ds.repo.format_commit("%cn")
    orig_committer_mail = ds.repo.format_commit("%ce")
    eq_(orig_author, orig_committer)
    eq_(orig_email, orig_committer_mail)
    with patch.dict('os.environ',
                    {'GIT_COMMITTER_NAME': 'Hopefully Different',
                     'GIT_COMMITTER_EMAIL': 'hope.diff@example.com'}):

        ds.config.reload(force=True)
        ds.save(amend=True, message="amend with hope")
    # author was kept:
    eq_(orig_author, ds.repo.format_commit("%an"))
    eq_(orig_email, ds.repo.format_commit("%ae"))
    eq_(orig_date, ds.repo.format_commit("%ad"))
    # committer changed:
    eq_(ds.repo.format_commit("%cn"), "Hopefully Different")
    eq_(ds.repo.format_commit("%ce"), "hope.diff@example.com")

    # corner case: amend empty commit with no parent:
    rmtree(str(dspath))
    # When adjusted branch is enforced by git-annex detecting a crippled FS,
    # git-annex produces an empty commit before switching to adjusted branch:
    # "commit before entering adjusted branch"
    # The commit by `create` would be the second one already.
    # Therefore go with plain annex repo and create an (empty) commit only when
    # not on adjusted branch:
    repo = AnnexRepo(dspath, create=True)
    if not repo.is_managed_branch():
        repo.commit(msg="initial", options=['--allow-empty'])
    ds = Dataset(dspath)
    branch = ds.repo.get_corresponding_branch() or ds.repo.get_active_branch()
    # test pointless if we start with more than one commit
    eq_(len(list(ds.repo.get_branch_commits_(branch))),
        1,
        msg="More than on commit '{}': {}".format(
            branch, ds.repo.call_git(['log', branch]))
        )
    last_sha = ds.repo.get_hexsha(branch)

    ds.save(message="new initial commit", amend=True)
    assert_repo_status(ds.repo)
    eq_(len(list(ds.repo.get_branch_commits_(branch))),
        1,
        msg="More than on commit '{}': {}".format(
            branch, ds.repo.call_git(['log', branch]))
        )
    assert_not_in(last_sha, ds.repo.get_branch_commits_(branch))
    eq_(ds.repo.format_commit("%B", branch).strip(), "new initial commit")


@with_tempfile
def test_save_sub_trailing_sep_bf6547(path=None):
    ds = Dataset(path).create()
    # create not-yet-subdataset inside
    subds = Dataset(ds.pathobj / 'sub').create()
    ds.save(path='sub' + os.path.sep)
    assert_in_results(
        ds.subdatasets(result_renderer='disabled'),
        path=subds.path,
    )
    # make sure it has the .gitmodules record
    assert 'sub' in (ds.pathobj / '.gitmodules').read_text()


# -- Tests for save --since (since= parameter) -----------------------------


@with_tempfile(mkdir=True)
@pytest.mark.ai_generated
def test_save_since_basic(path=None):
    """save(since=<commit>) wraps intermediate commits as a merge."""
    ds = Dataset(path).create(annex=False)
    # Create baseline: commit A
    (ds.pathobj / "a.txt").write_text("a")
    ds.save(message="commit A")
    commit_a = ds.repo.get_hexsha()

    # Create intermediate commits B, C directly via git
    (ds.pathobj / "b.txt").write_text("b")
    ds.repo.call_git(["add", "b.txt"])
    ds.repo.call_git(["commit", "-m", "commit B"])

    (ds.pathobj / "c.txt").write_text("c")
    ds.repo.call_git(["add", "c.txt"])
    ds.repo.call_git(["commit", "-m", "commit C"])
    commit_c = ds.repo.get_hexsha()

    # save(since=A) should wrap B+C as a merge
    res = ds.save(since=commit_a, message="wrap B+C")
    assert_status('ok', res)
    assert_repo_status(ds.path)

    # HEAD should be a merge commit
    # On adjusted branches, the merge is at HEAD~1 (HEAD is the adjustment)
    merge_ref = _merge_ref(ds.repo)
    ok_(ds.repo.commit_exists(merge_ref + "^2"))
    # first-parent = commit A (linear history)
    eq_(ds.repo.get_hexsha(merge_ref + "^1"), commit_a)
    # second-parent = commit C (the work)
    eq_(ds.repo.get_hexsha(merge_ref + "^2"), commit_c)
    # tree matches commit C (all files present)
    ok_((ds.pathobj / "a.txt").exists())
    ok_((ds.pathobj / "b.txt").exists())
    ok_((ds.pathobj / "c.txt").exists())

    # save(since=HEAD) with no changes → notneeded
    res = ds.save(since=ds.repo.get_hexsha(), on_failure='ignore')
    assert_status('notneeded', res)


@with_tempfile(mkdir=True)
@pytest.mark.ai_generated
def test_save_since_no_inner_commits(path=None):
    """save(since=HEAD) with only working-tree changes → plain save, no merge."""
    ds = Dataset(path).create(annex=False)
    (ds.pathobj / "tracked.txt").write_text("initial")
    ds.save(message="initial")
    baseline = ds.repo.get_hexsha()

    # Only working-tree changes, no intermediate commits
    (ds.pathobj / "new.txt").write_text("new content")

    res = ds.save(since=baseline, message="just working-tree changes")
    assert_status('ok', res)
    assert_repo_status(ds.path)
    ok_((ds.pathobj / "new.txt").exists())

    # No merge commit — since == pre-save HEAD so no inner commits detected
    assert_false(ds.repo.commit_exists("HEAD^2"))


@with_tempfile(mkdir=True)
@pytest.mark.ai_generated
def test_save_since_with_path_filter(path=None):
    """save(since=..., path=...) only saves specified paths."""
    ds = Dataset(path).create(annex=False)
    (ds.pathobj / "tracked.txt").write_text("initial")
    ds.save(message="initial")
    baseline = ds.repo.get_hexsha()

    # Create intermediate commit + working-tree changes
    (ds.pathobj / "committed.txt").write_text("committed")
    ds.repo.call_git(["add", "committed.txt"])
    ds.repo.call_git(["commit", "-m", "inner"])

    (ds.pathobj / "included.txt").write_text("include me")
    (ds.pathobj / "excluded.txt").write_text("leave me out")

    # save only 'included.txt' — 'excluded.txt' should stay uncommitted
    res = ds.save(
        path=["included.txt"], since=baseline, message="selective save",
        on_failure='ignore')
    assert_status('ok', res)
    ok_((ds.pathobj / "included.txt").exists())
    ok_((ds.pathobj / "excluded.txt").exists())
    # excluded.txt should still be untracked
    assert_repo_status(ds.path, untracked=["excluded.txt"])

    # The inner commit forces a merge commit even with a path filter —
    # the merge's tree carries committed.txt (from the inner commit) and
    # included.txt; excluded.txt remains untracked.
    merge_ref = _merge_ref(ds.repo)
    ok_(ds.repo.commit_exists(merge_ref + "^2"))
    eq_(ds.repo.get_hexsha(merge_ref + "^1"), baseline)
    merge_tree_files = ds.repo.call_git(
        ["ls-tree", "-r", "--name-only", merge_ref]).splitlines()
    assert_in("committed.txt", merge_tree_files)
    assert_in("included.txt", merge_tree_files)


@with_tempfile(mkdir=True)
@pytest.mark.ai_generated
def test_save_since_recursive(path=None):
    """save(since=..., recursive=True) creates merges across subdataset hierarchy."""
    ds = Dataset(path).create(annex=False)
    sub = ds.create("sub", annex=False)
    assert_repo_status(ds.path)
    baseline = ds.repo.get_hexsha()

    # Create inner commits in both super and sub
    (ds.pathobj / "top.txt").write_text("top")
    ds.repo.call_git(["add", "top.txt"])
    ds.repo.call_git(["commit", "-m", "top inner"])

    (sub.pathobj / "sub.txt").write_text("sub")
    sub.repo.call_git(["add", "sub.txt"])
    sub.repo.call_git(["commit", "-m", "sub inner"])
    sub_pre_save = sub.repo.get_hexsha()

    res = ds.save(since=baseline, recursive=True, message="wrap all")
    assert_status('ok', res)
    assert_repo_status(ds.path)

    # Both should have merge commits
    # On adjusted branches, the merge is at HEAD~1 (HEAD is the adjustment)
    ds_merge = _merge_ref(ds.repo)
    sub_merge = _merge_ref(sub.repo)
    ok_(ds.repo.commit_exists(ds_merge + "^2"))
    ok_(sub.repo.commit_exists(sub_merge + "^2"))

    # sub's merge: first-parent should be the baseline sub pointer,
    # second-parent should be the sub inner commit
    sub_parent2 = sub.repo.get_hexsha(sub_merge + "^2")
    # The inner commit is an ancestor of the second parent
    eq_(sub_parent2, sub_pre_save)

    # All files present
    ok_((ds.pathobj / "top.txt").exists())
    ok_((sub.pathobj / "sub.txt").exists())

    # -- recursion_limit=0: reuse same hierarchy, add new inner commits --
    baseline2 = ds.repo.get_hexsha()
    (ds.pathobj / "top2.txt").write_text("top2")
    ds.repo.call_git(["add", "top2.txt"])
    ds.repo.call_git(["commit", "-m", "top inner 2"])
    (sub.pathobj / "sub2.txt").write_text("sub2")
    sub.repo.call_git(["add", "sub2.txt"])
    sub.repo.call_git(["commit", "-m", "sub inner 2"])
    sub_head_before = sub.repo.get_hexsha()

    # With recursion_limit=0, only top-level should be processed
    ds.save(since=baseline2, recursive=True, recursion_limit=0,
            message="limited save")
    top_merge = _merge_ref(ds.repo)
    ok_(ds.repo.commit_exists(top_merge + "^2"))
    # First-parent is the pre-command baseline (linear history)
    eq_(ds.repo.get_hexsha(top_merge + "^1"), baseline2)
    # Sub should NOT have been touched
    eq_(sub.repo.get_hexsha(), sub_head_before)


@with_tree(**tree_arg)
@pytest.mark.ai_generated
def test_save_since_relpath(path=None):
    """save(since=..., path=...) from a subdirectory resolves paths against CWD."""
    ds = Dataset(path).create(force=True, annex=False)
    ds.save(message="initial")
    assert_repo_status(ds.path)
    baseline = ds.repo.get_hexsha()

    # Create an inner commit + new file in subdir
    (ds.pathobj / "dir" / "newfile").write_text("new")
    ds.repo.call_git(["add", "dir/newfile"])
    ds.repo.call_git(["commit", "-m", "inner"])

    (ds.pathobj / "dir" / "wt_change").write_text("working tree")

    # From inside dir/, save 'wt_change' using a relative path
    with chpwd(op.join(path, 'dir')):
        res = save(path=['wt_change'], since=baseline,
                   message="from subdir",
                   on_failure='ignore',
                   result_renderer='disabled')
    assert_status('ok', res)
    ok_((ds.pathobj / "dir" / "wt_change").exists())

    # The merge should exist because there was an inner commit
    ok_(ds.repo.commit_exists(_merge_ref(ds.repo) + "^2"))


# -- Tests for datalad.save.skip-openfiles ----------------------------------


def _mock_open_for_writing(open_file_abspath):
    """Return a mock for get_files_open_for_writing that reports *open_file_abspath*."""
    def _fake(paths):
        result = {}
        for p in paths:
            if str(Path(p).resolve()) == str(Path(open_file_abspath).resolve()):
                result[str(p)] = [{'pid': 99999, 'fd': 3}]
        return result
    return _fake


@pytest.mark.ai_generated
@with_tempfile
def test_save_skip_openfiles(path=None):
    ds = Dataset(path).create(annex=False)

    # -- 'none' (default): no check, file saved regardless --
    f_none = ds.pathobj / 'none.txt'
    f_none.write_text('content')
    res = ds.save(on_failure='ignore')
    assert_in_results(res, path=str(f_none), status='ok', action='add')

    # -- 'error': open file yields impossible, closed file saved --
    f_open = ds.pathobj / 'open.txt'
    f_closed = ds.pathobj / 'closed.txt'
    f_open.write_text('content1')
    f_closed.write_text('content2')
    ds.repo.config.set('datalad.save.skip-openfiles', 'error')
    # without psutil open files cannot be detected: save must fail
    # without saving anything (also the config modification)
    hexsha = ds.repo.get_hexsha()
    with patch.dict(external_versions._versions, {'psutil': None}):
        with assert_raises(MissingExternalDependency) as cme:
            ds.save(on_failure='ignore')
    assert_in('datalad.save.skip-openfiles', str(cme.value))
    eq_(ds.repo.get_hexsha(), hexsha)
    assert_repo_status(ds.path, modified=['.datalad/config'],
                       untracked=[f_open, f_closed])
    # remaining checks need psutil
    skip_if_no_module('psutil')
    ds.save('.datalad/config')
    with patch(
        'datalad.support.gitrepo.get_files_open_for_writing',
        side_effect=_mock_open_for_writing(str(f_open)),
    ):
        res = ds.save(on_failure='ignore')
    assert_in_results(res, path=str(f_open), status='impossible',
                      action='save')
    assert_in_results(res, path=str(f_closed), status='ok', action='add')

    # -- 'skip': open file silently skipped, closed file saved --
    # f_open is still untracked from previous step
    f_closed2 = ds.pathobj / 'closed2.txt'
    f_closed2.write_text('content3')
    ds.repo.config.set('datalad.save.skip-openfiles', 'skip')
    ds.save('.datalad/config')
    with patch(
        'datalad.support.gitrepo.get_files_open_for_writing',
        side_effect=_mock_open_for_writing(str(f_open)),
    ):
        res = ds.save(on_failure='ignore')
    assert_result_count(res, 0, path=str(f_open), status='impossible')
    assert_in_results(res, path=str(f_closed2), status='ok', action='add')

    # -- 'warning': open file saved with warning --
    # f_open is still untracked
    ds.repo.config.set('datalad.save.skip-openfiles', 'warning')
    ds.save('.datalad/config')
    with patch(
        'datalad.support.gitrepo.get_files_open_for_writing',
        side_effect=_mock_open_for_writing(str(f_open)),
    ):
        with swallow_logs(new_level=logging.WARN) as cml:
            res = ds.save(on_failure='ignore')
            cml.assert_logged('.*open for writing by other processes')
    assert_in_results(res, path=str(f_open), status='ok', action='add')


@skip_if_no_psutil
@pytest.mark.ai_generated
def test_check_for_openfiles_invalid_config(tmp_path):
    """_check_for_openfiles raises ValueError on invalid config."""
    ds = Dataset(str(tmp_path)).create(annex=False)
    f = ds.pathobj / 'dummy.txt'
    f.write_text('content')
    with patch(
        'datalad.support.gitrepo.get_files_open_for_writing',
        side_effect=_mock_open_for_writing(str(f)),
    ):
        with assert_raises(ValueError):
            ds.repo._check_for_openfiles({'dummy.txt': {}}, 'bogus')


@pytest.mark.ai_generated
def test_parent_ds_path(tmp_path):
    """_parent_ds_path finds the nearest dataset ancestor, and stays inside ds"""
    root = Dataset(str(tmp_path / 'root')).create()
    # `plaindir` is an ordinary directory, not a dataset
    mid = root.create(op.join('plaindir', 'mid'))
    leaf = mid.create('leaf')
    stray = Dataset(str(tmp_path / 'stray')).create()

    # the plain directory in between is skipped, not mistaken for a dataset
    eq_(_parent_ds_path(mid.path, root.path), root.path)
    # a dataset ancestor below the reference dataset is honored
    eq_(_parent_ds_path(leaf.path, root.path), mid.path)
    # the reference dataset itself terminates the walk
    eq_(_parent_ds_path(str(root.pathobj / 'plaindir'), root.path), root.path)

    # a path that is not underneath the reference dataset yields None
    eq_(_parent_ds_path(str(tmp_path / 'nowhere' / 'leaf'), root.path), None)
    # ... including when it sits inside some *other* dataset, which must not
    # send the walk climbing an unrelated hierarchy
    eq_(_parent_ds_path(str(stray.pathobj / 'plaindir' / 'leaf'), root.path),
        None)
