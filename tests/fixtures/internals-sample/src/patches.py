import os
import requests.adapters
import yaml as y
from urllib3 import PoolManager
from mypkg import local
from . import sibling


def patch_all(session):
    requests.adapters.DEFAULT_RETRIES = 5
    requests.adapters.DEFAULT_POOLSIZE = 20
    setattr(requests, "get", None)
    PoolManager._new_pool = None
    os.environ = {}
    local.value = 1
    session.timeout = 3
    return urllib3_pool(PoolManager)


def peek(manager: PoolManager):
    return manager._pool, PoolManager.__name__, requests._internal_utils, local._hidden


import numpy.linalg as la


def aliased():
    la._cache = 1
