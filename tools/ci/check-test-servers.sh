#!/bin/bash
#
# Verify that the servers of ours which the tests rely upon serve what the
# tests need.
#
# The tests themselves skip whenever such a server does not answer
# (`skip_if_no_network(url=...)`), so that an outage does not fail unrelated
# pull requests.  Keep the URLs below in sync with those.  The flip side is that an outage, or a misconfiguration, goes
# unnoticed: all test jobs stay green while the tests of cloning from `///`
# are skipped.  The scheduled run of test.yml therefore runs this script to
# turn red instead.
#
# Usage: check-test-servers.sh [URL ...]
#
# Without arguments checks the URLs below; with DATALAD_DATASETS_TOPURL set
# (as it is in test.yml) those are taken relative to it.
set -eu

topurl="${DATALAD_DATASETS_TOPURL:-https://datasets-tests.datalad.org}"
topurl="${topurl%/}"

if [ "$#" -eq 0 ]
then
    set -- \
        "$topurl/" \
        "$topurl/.git/config" \
        "$topurl/dicoms/dartmouth-phantoms/bids_test6-PD+T2w/.git/config" \
        "$topurl/crcns/.git/config" \
        "http://store.datalad.org/"
fi

body=$(mktemp)
trap 'rm -f "$body"' EXIT

failed=0
for url in "$@"
do
    # -f: without it --retry does not kick in while writing the body out.
    # --retry: on transient failures only (timeouts, 429, 5xx), so that
    # "403" is reported right away; 000 stands for no HTTP response at all.
    rc=0
    code=$(curl -sfL --retry 3 --retry-connrefused \
                --connect-timeout 20 --max-time 60 \
                -o "$body" -w '%{http_code}' "$url") || rc=$?
    problem=
    if [ "$rc" != 0 ] || [ "$code" != 200 ]
    then
        problem="HTTP ${code:-000} (curl exit code $rc)"
    else
        case "$url" in
            # git-annex needs .git/config of a repository as a plain file
            # to learn annex.uuid; smart HTTP answering `git clone` is not
            # enough, and neither is some other page served with 200.
            */.git/config)
                grep -q '^\[core\]' "$body" \
                    || problem="got no git config in the response" ;;
        esac
    fi
    if [ -z "$problem" ]
    then
        echo "ok: $url"
    else
        failed=$((failed + 1))
        echo "FAILED: $url: $problem"
        # so it is visible in the summary of the run on GitHub
        if [ -n "${GITHUB_ACTIONS:-}" ]
        then echo "::error::Test server does not serve $url: $problem"
        fi
    fi
done

if [ "$failed" -gt 0 ]
then
    echo "$failed out of $# URL(s) could not be retrieved." \
         "The tests depending on them are being skipped."
    exit 1
fi
