from django.db import models
from django.conf import settings

User = settings.AUTH_USER_MODEL


class Classroom(models.Model):
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, related_name='classrooms')
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=10, unique=True)  # آیدی یا کد کلاس برای دعوت دانشجویان
    image = models.CharField(max_length=100, null=True)
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.code})"


class ClassMembership(models.Model):
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='class_memberships')
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name='memberships')
    is_approved = models.BooleanField(default=False)
    requested_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('student', 'classroom')

    def __str__(self):
        return f"{self.student.username} -> {self.classroom.name}"


class AttendanceRecord(models.Model):
    membership = models.ForeignKey(ClassMembership, on_delete=models.CASCADE, related_name='attendances')
    date = models.DateField()
    is_present = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('membership', 'date')

    def __str__(self):
        return f"{self.membership.student.username} - {self.date} ({'حاضر' if self.is_present else 'غایب'})"


class ClassPhoto(models.Model):
    """Model to store group photos taken during attendance recording"""
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name='class_photos')
    date = models.DateField()
    photo = models.ImageField(upload_to='class_photos/%Y/%m/%d/')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('classroom', 'date')
        ordering = ['date']

    def __str__(self):
        return f"{self.classroom.name} - {self.date}"


# در آینده: ماژول تشخیص چهره
# class FaceRecognition(models.Model):
#     user = models.OneToOneField(User, on_delete=models.CASCADE)
#     face_embedding = models.JSONField()  # بعداً با numpy array از چهره پر می‌شود
#     updated_at = models.DateTimeField(auto_now=True)
