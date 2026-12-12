"""Per-lab, role-based access: viewer < member < manager < admin."""

from __future__ import annotations

from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import SAFE_METHODS, BasePermission

from .models import Lab, Membership

RANK = {"viewer": 0, "member": 1, "manager": 2, "admin": 3}


def role_in(user, lab: Lab) -> str | None:
    if not getattr(user, "is_authenticated", False):
        return None
    if user.is_superuser:
        return "admin"
    return Membership.objects.filter(user=user, lab=lab).values_list("role", flat=True).first()


def has_role(user, lab: Lab, minimum: str) -> bool:
    role = role_in(user, lab)
    return role is not None and RANK[role] >= RANK[str(minimum)]


def resolve_lab(request, minimum: str) -> Lab:
    """The lab a request acts on: ?lab=<id> or "lab" in the body, else the user's only lab."""
    user = request.user
    labs = Lab.objects.all() if user.is_superuser else Lab.objects.filter(memberships__user=user)
    lab_id = request.query_params.get("lab") or (request.data.get("lab") if hasattr(request.data, "get") else None)
    if lab_id is not None and not str(lab_id).isdigit():
        raise ValidationError({"lab": "lab must be a numeric id"})
    if lab_id:
        lab = labs.filter(pk=lab_id).first()
    else:
        lab = labs.first() if labs.count() == 1 else None
    if lab is None:
        raise ValidationError({"lab": "pass ?lab=<id> for a lab you belong to"})
    if not has_role(user, lab, minimum):
        raise PermissionDenied(f"this needs the {minimum} role in {lab}")
    return lab


class LabRole(BasePermission):
    """Object level: any member of the object's lab can read; writes need view.write_role.

    A view whose objects can be shared between workspaces (a freezer serving both the mouse and
    the rat workspace) defines ``labs_of``; then a member of any of those workspaces may read it,
    while writing it still needs the role in the workspace that owns it.
    """

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            labs = view.labs_of(obj) if hasattr(view, "labs_of") else [view.lab_of(obj)]
            return any(has_role(request.user, lab, "viewer") for lab in labs)
        return has_role(request.user, view.lab_of(obj), getattr(view, "write_role", "member"))
