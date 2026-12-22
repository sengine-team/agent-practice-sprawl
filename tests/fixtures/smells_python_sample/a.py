def swallow():
    try:
        risky()
    except Exception:
        pass


# x = compute(1, 2)
# TODO: fix this
def documented(a, b):
    """Do it.

    Args:
        a: first
    """
    return a + b


def tangled(x):
    r = 0
    for i in x:
        if i:
            for j in i:
                if j:
                    for k in j:
                        if k:
                            while k:
                                if k > 1 and k < 5 or k == 9:
                                    r += 1
                                else:
                                    r -= 1
                                k -= 1
    return r
