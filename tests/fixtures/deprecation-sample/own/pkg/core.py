import warnings


@warnings.deprecated("use new_api")
def old_api() -> None: ...


def new_api() -> None: ...
