from django.contrib.auth.models import AbstractUser
from django.db import models
import json

class CustomUser(AbstractUser):
    STUDENT = 'student'
    TEACHER = 'teacher'
    ROLE_CHOICES = [
        (STUDENT, 'Student'),
        (TEACHER, 'Teacher'),
    ]
    
    username = models.CharField(max_length=50, unique=True)  # شماره دانشجویی یا استادی
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    name = models.CharField(max_length=100)
    avatar = models.CharField(max_length=500, null=True, blank=True)  # URL or relative path to avatar image
    images = models.JSONField(default=list, blank=True)  # List of image paths
    
    REQUIRED_FIELDS = ['role', 'name']
    
    def __str__(self):
        return f"{self.username} - {self.role}"
