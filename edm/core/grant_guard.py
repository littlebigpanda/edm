"""Serialize grant administration with account changes and commit its audit atomically."""
from contextlib import contextmanager

from django.contrib.auth.models import User
from django.db import transaction
from django.utils.crypto import constant_time_compare

from .administration import change_guard
from .services import Forbidden, require


def current_actor(user, *, lock=False):
    query = User.objects.select_related('profile')
    if lock:
        # Password self-service locks the user row without the global admin lock.
        # Lock only User: a missing profile must deny access, not cause an outer
        # join lock error. Organization/role maintenance already shares the guard.
        query = query.select_for_update(of=('self',))
    actor = query.get(pk=user.pk)
    if not actor.is_active or not constant_time_compare(actor.password, user.password):
        raise Forbidden()
    if not hasattr(actor, 'profile') or actor.profile.must_change_password:
        raise Forbidden()
    require(actor, 'manage')
    return actor


@contextmanager
def grant_actor(user):
    with transaction.atomic():
        change_guard(user)
        actor = current_actor(user, lock=True)
        yield actor
        # Also reject in-transaction hooks or future code which changes the actor
        # while constructing the result. Failed audit/validation rolls back both.
        current_actor(user)
