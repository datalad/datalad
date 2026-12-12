#!/bin/sh
# External diff driver that `datalad diff --patch` sets (diff.external) for
# the `git diff` call that reports on the annexed files of a dataset.
#
# Usage: annex-diffdriver.sh PREFIX COLOR \
#           PATH OLD-FILE OLD-HEX OLD-MODE NEW-FILE NEW-HEX NEW-MODE
#
# PREFIX is the path of the dataset relative to the reference dataset, with a
# trailing slash (or an empty string). COLOR is always|never|auto. The
# remaining seven arguments are what Git gives any external diff driver, see
# GIT_EXTERNAL_DIFF in git(1).
#
# Git calls this script with OLD-FILE and NEW-FILE being (copies of) the
# symlinks or pointer files. Unless content is obviously not present, the
# script then lets `git annex diffdriver` call it again with these replaced
# by the paths of the annex objects, to compare them with diff(1).

prefix=$1 color=$2 path=$3 old=$4 oldmode=$6 new=$7 newmode=$9

# Print the path of the annex object, if file $1 with mode $2 is a symlink
# to one. This allows for sparing a git-annex startup per file in the common
# case of a dataset without (all) content.
object () {
    [ "$2" = 120000 ] || return 1
    # the link target has no trailing newline, hence `read` "fails"
    IFS= read -r target < "$1" || :
    case "$target" in
        *.git/annex/objects/*)
            printf '%s\n' "$(git rev-parse --git-path annex/objects)/${target##*.git/annex/objects/}";;
        *) return 1;;
    esac
}

if [ -z "${DATALAD_DIFF_ANNEXED:-}" ]; then
    oldobj=$(object "$old" "$oldmode") || oldobj=$old
    newobj=$(object "$new" "$newmode") || newobj=$new
    if [ -e "$oldobj" ] && [ -e "$newobj" ]; then
        export DATALAD_DIFF_ANNEXED=1
        shift 2
        exec git annex diffdriver -- sh "$0" "$prefix" "$color" -- "$@"
    fi
    old=$oldobj new=$newobj
fi

if [ -e "$old" ] && [ -e "$new" ]; then
    # no content change, e.g. when a file merely got unlocked
    ! cmp -s -- "$old" "$new" || exit 0
fi
if [ "$color" = auto ]; then
    # like Git would
    { [ -t 1 ] || [ "${GIT_PAGER_IN_USE:-}" = true ]; } && tty=true || tty=false
    [ "$(git config --get-colorbool color.diff $tty)" = true ] \
        && color=always || color=never
fi
# not every diff(1) knows about --color
[ "$color" = always ] && color=--color=always || color=
a="a/$prefix$path" b="b/$prefix$path"
printf '%s\n' "diff --git $a $b"
[ "$old" != /dev/null ] || a=$old
[ "$new" != /dev/null ] || b=$new
if [ -e "$old" ] && [ -e "$new" ]; then
    diff -u $color --label "$a" --label "$b" -- "$old" "$new"
else
    # all there is to tell are the annex keys
    printf '%s\n' "--- $a" "+++ $b" "@@ annexed content is not available @@"
    case "$old" in */annex/objects/*) printf '%s\n' "-${old##*/}";; esac
    case "$new" in */annex/objects/*) printf '%s\n' "+${new##*/}";; esac
fi
exit 0
