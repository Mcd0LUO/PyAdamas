# Regression anchor: cross-module exported-interface type convergence.
# lib.py is built as a non-entry module with static contract checking (contract_mode on):
# exported function params/return types must be complete or the build fails.
#  1) Variables first assigned in conditional branches take part in merge/return inference
#     (hoist pre-scan unknown placeholders must not poison the merge);
#  2) Unannotated-param functions are rechecked after call-site backfill, and generator
#     expression element types must not stay Generator[unknown].
# Baseline 8d32edfc: first_token/tag_all returned unknown -> contract error.


def first_token(text: str):
    for i in range(0, len(text)):
        if text[i] == ' ':
            token = text[0:i]
            break
    else:
        raise ValueError('no space')
    return token


def pick(xs):
    return xs


def tag_all(words):
    out = []
    out.extend(w + '!' for w in pick(words))
    return out


def use():
    # Internal call site: backfills tag_all's unannotated param to list[str], forcing a recheck.
    return tag_all(['a'])
