from rest_framework import serializers
from .models import Classroom, ClassMembership, AttendanceRecord
from users.models import CustomUser


class TeacherClassroomSerializer(serializers.ModelSerializer):
    class Meta:
        model = Classroom
        fields = ['id', 'name', 'code', 'image', 'description', 'created_at']

class StudentClassroomSerializer(serializers.ModelSerializer):
    teacher_name = serializers.SerializerMethodField()
    absence_count = serializers.SerializerMethodField()

    class Meta:
        model = Classroom
        fields = [
            'id',
            'name',
            'code',
            'description',
            'created_at',
            'teacher_name',
            'absence_count',
        ]

    def get_teacher_name(self, obj):
        return f"{obj.teacher.name}".strip()

    def get_absence_count(self, obj):
        return getattr(obj, "absence_count", None)


class ClassroomCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Classroom
        fields = ['name', 'description']


class ClassMembershipSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source='student.get_full_name', read_only=True)

    class Meta:
        model = ClassMembership
        fields = ['id', 'student', 'student_name', 'is_approved', 'requested_at']


class ClassJoinSerializer(serializers.Serializer):
    code = serializers.CharField(required=True)


class AttendanceRecordSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source='membership.student.get_full_name', read_only=True)

    class Meta:
        model = AttendanceRecord
        fields = ['id', 'date', 'is_present', 'student_name']


class CourseAttendanceSerializer(serializers.Serializer):
    """Serializer for course attendance data in instructor API"""
    name = serializers.CharField()
    absence = serializers.IntegerField()
    presence = serializers.IntegerField()


class StudentWithCoursesSerializer(serializers.Serializer):
    """Serializer for student data with courses in instructor API"""
    id = serializers.CharField()
    name = serializers.CharField()
    avatar = serializers.CharField(allow_null=True)
    courses = CourseAttendanceSerializer(many=True)


class TeacherDetailsSerializer(serializers.Serializer):
    """Serializer for teacher details response"""
    username = serializers.CharField()
    name = serializers.CharField()
    studentCount = serializers.IntegerField()
    classCount = serializers.IntegerField()
    avatar = serializers.CharField(allow_null=True)


class StudentDetailsSerializer(serializers.Serializer):
    """Serializer for student details response"""
    username = serializers.CharField()
    name = serializers.CharField()
    classCount = serializers.IntegerField()
    totalAbsenceCount = serializers.IntegerField()
    avatar = serializers.CharField(allow_null=True)


class ClassParticipantSerializer(serializers.Serializer):
    """Serializer for class participant information"""
    avatar = serializers.CharField(allow_null=True)
    name = serializers.CharField()
    absences = serializers.IntegerField()


class ClassParticipantsResponseSerializer(serializers.Serializer):
    """Serializer for class participants API response"""
    participants = ClassParticipantSerializer(many=True)
    total_participants = serializers.IntegerField()


class AddStudentToClassSerializer(serializers.Serializer):
    """Serializer for adding a student to a class by username"""
    username = serializers.CharField(required=True, help_text="Username of the student to add")