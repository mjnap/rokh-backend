from rest_framework import permissions
from users.models import CustomUser


class IsTeacher(permissions.BasePermission):
    """
    Permission class to allow access only to users with teacher role.
    """
    def has_permission(self, request, view):
        return (
            request.user and
            request.user.is_authenticated and
            request.user.role == CustomUser.TEACHER
        )


class IsStudent(permissions.BasePermission):
    """
    Permission class to allow access only to users with student role.
    """
    def has_permission(self, request, view):
        return (
            request.user and
            request.user.is_authenticated and
            request.user.role == CustomUser.STUDENT
        )

