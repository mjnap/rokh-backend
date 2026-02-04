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
    
    def get_avatar_path(self):
        """
        Returns the avatar path, ensuring it points to the avatar folder.
        If avatar is not set or points to wrong location, tries to find it in avatar folder.
        """
        if self.avatar and f"images/{self.username}/avatar/" in self.avatar:
            return self.avatar
        
        # Try to find avatar in avatar folder
        from pathlib import Path
        from django.conf import settings
        avatar_dir = Path(settings.MEDIA_ROOT) / 'images' / self.username / 'avatar'
        if avatar_dir.exists():
            # Look for avatar file
            avatar_files = list(avatar_dir.glob('avatar.*'))
            if avatar_files:
                return f"images/{self.username}/avatar/{avatar_files[0].name}"
        
        return self.avatar  # Return original if nothing found
    
    def get_avatar_url(self, request=None, base_url=None):
        """
        Returns the full URL for the avatar image.
        
        Args:
            request: Django request object (optional, used to build absolute URL)
            base_url: Base URL string (optional, used if request is not provided)
        
        Returns:
            Full URL string or None if no avatar found
        """
        avatar_path = self.get_avatar_path()
        if not avatar_path:
            return None
        
        from django.conf import settings
        
        if request:
            base_url = request.build_absolute_uri('/').rstrip('/')
        elif base_url:
            base_url = base_url.rstrip('/')
        else:
            # Fallback: construct URL from settings (may not be fully qualified)
            base_url = ''
        
        return f"{base_url}{settings.MEDIA_URL}{avatar_path}"
    
    def __str__(self):
        return f"{self.username} - {self.role}"
