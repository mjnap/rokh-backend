import random, string
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from .models import Classroom, ClassMembership, AttendanceRecord
from .serializers import (
    ClassJoinSerializer, StudentClassroomSerializer, TeacherClassroomSerializer,
    ClassroomCreateSerializer, ClassMembershipSerializer, AttendanceRecordSerializer,
    StudentWithCoursesSerializer, TeacherDetailsSerializer, StudentDetailsSerializer,
    ClassParticipantSerializer, ClassParticipantsResponseSerializer
)
from .services import InstructorStudentService
from .permissions import IsTeacher, IsStudent
from users.models import CustomUser


# استاد: ایجاد کلاس
class ClassroomCreateView(generics.CreateAPIView):
    serializer_class = ClassroomCreateSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
        serializer.save(teacher=self.request.user, code=code)


# استاد: دیدن همه کلاس‌های خودش
class TeacherMyClassroomsView(generics.ListAPIView):
    serializer_class = TeacherClassroomSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Classroom.objects.filter(teacher=self.request.user)


class StudentMyClassroomsView(generics.ListAPIView):
    serializer_class = StudentClassroomSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        memberships = ClassMembership.objects.filter(
            student=self.request.user,
            is_approved=True
        )

        classroom_ids = memberships.values_list("classroom_id", flat=True)
        queryset = Classroom.objects.filter(id__in=classroom_ids)

        for classroom in queryset:
            membership = memberships.get(classroom=classroom)

            absences = AttendanceRecord.objects.filter(
                membership=membership,
                is_present=False
            ).count()

            classroom.absence_count = absences

        return queryset


# دانشجو: درخواست عضویت با 
# کد کلاس
class JoinClassRequestView(generics.CreateAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = ClassJoinSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        code = serializer.validated_data['code']

        try:
            classroom = Classroom.objects.get(code=code)
        except Classroom.DoesNotExist:
            return Response({'error': 'کلاسی با این کد پیدا نشد'}, status=404)

        membership, created = ClassMembership.objects.get_or_create(
            student=request.user,
            classroom=classroom
        )

        if not created:
            return Response({'message': 'درخواست شما قبلاً ثبت شده است.'})

        return Response({'message': 'درخواست عضویت با موفقیت ثبت شد و منتظر تأیید استاد است.'})


# استاد: تأیید درخواست عضویت دانشجو
class ApproveMembershipView(generics.UpdateAPIView):
    queryset = ClassMembership.objects.all()
    serializer_class = ClassMembershipSerializer
    permission_classes = [permissions.IsAuthenticated]

    def update(self, request, *args, **kwargs):
        membership = self.get_object()
        if membership.classroom.teacher != request.user:
            return Response({'error': 'شما اجازه تأیید این عضو را ندارید'}, status=403)
        membership.is_approved = True
        membership.save()
        return Response({'message': 'دانشجو با موفقیت تأیید شد'})


# استاد یا دانشجو: لیست حضور و غیاب کلاس در یک روز
class AttendanceListView(generics.ListAPIView):
    serializer_class = AttendanceRecordSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        classroom_id = self.kwargs['classroom_id']
        date = self.request.query_params.get('date')
        if date:
            return AttendanceRecord.objects.filter(membership__classroom_id=classroom_id, date=date)
        return AttendanceRecord.objects.filter(membership__classroom_id=classroom_id)


# Instructor-only API: Get students with shared courses and attendance data
class InstructorStudentsView(APIView):
    """
    API endpoint accessible only by instructors/teachers.
    Returns list of students who share at least one course with the instructor,
    including attendance data for each shared course.
    """
    permission_classes = [IsTeacher]

    def get(self, request):
        # Get students with shared courses and attendance data
        students_data = InstructorStudentService.get_students_with_shared_courses(request.user)
        
        # Format response according to specification
        response_data = []
        for data in students_data:
            student = data['student']
            courses = data['courses']
            
            response_data.append({
                'id': str(student.id),
                'name': student.name,
                'avatar': student.get_avatar_url(request=request),
                'courses': courses
            })
        
        return Response(response_data)


# Teacher details API: Get teacher's profile information
class TeacherDetailsView(APIView):
    """
    API endpoint to get teacher's details including student count and class count.
    Accessible by authenticated teachers.
    """
    permission_classes = [IsTeacher]

    def get(self, request):
        teacher = request.user
        
        # Get all classrooms taught by this teacher
        classrooms = Classroom.objects.filter(teacher=teacher)
        class_count = classrooms.count()
        
        # Get all unique approved students across all classrooms
        # Count distinct students who are approved members of the teacher's classrooms
        student_count = ClassMembership.objects.filter(
            classroom__in=classrooms,
            is_approved=True,
            student__role=CustomUser.STUDENT
        ).values('student').distinct().count()
        
        response_data = {
            'username': teacher.username,
            'name': teacher.name,
            'studentCount': student_count,
            'classCount': class_count,
            'avatar': teacher.get_avatar_url(request=request)
        }
        
        serializer = TeacherDetailsSerializer(data=response_data)
        serializer.is_valid()  # Validate structure
        
        return Response(serializer.validated_data)


# Student details API: Get student's profile information
class StudentDetailsView(APIView):
    """
    API endpoint to get student's details including class count and total absence count.
    Accessible by authenticated students.
    """
    permission_classes = [IsStudent]

    def get(self, request):
        student = request.user
        
        # Get all approved classroom memberships for this student
        memberships = ClassMembership.objects.filter(
            student=student,
            is_approved=True
        )
        class_count = memberships.count()
        
        # Get total absence count across all approved memberships
        total_absence_count = AttendanceRecord.objects.filter(
            membership__in=memberships,
            is_present=False
        ).count()
        
        response_data = {
            'username': student.username,
            'name': student.name,
            'classCount': class_count,
            'totalAbsenceCount': total_absence_count,
            'avatar': student.get_avatar_url(request=request)
        }
        
        serializer = StudentDetailsSerializer(data=response_data)
        serializer.is_valid()  # Validate structure
        
        return Response(serializer.validated_data)


# Class participants API: Get participants information for a specific class
class ClassParticipantsView(APIView):
    """
    API endpoint to get participants information for a specific class.
    Returns student avatar, name, and absence count for each participant.
    Only accessible by the teacher of the class.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, classroom_id):
        try:
            classroom = Classroom.objects.get(id=classroom_id)
        except Classroom.DoesNotExist:
            return Response(
                {'error': 'کلاس با این شناسه پیدا نشد'},
                status=status.HTTP_404_NOT_FOUND
            )
        
        # Check if the user is the teacher of this class
        if classroom.teacher != request.user:
            return Response(
                {'error': 'شما اجازه دسترسی به این کلاس را ندارید'},
                status=status.HTTP_403_FORBIDDEN
            )
        
        # Get all approved memberships for this classroom
        memberships = ClassMembership.objects.filter(
            classroom=classroom,
            is_approved=True
        ).select_related('student')
        
        # Build participants list with absence counts
        participants = []
        for membership in memberships:
            student = membership.student
            
            # Count absences for this student in this class
            absence_count = AttendanceRecord.objects.filter(
                membership=membership,
                is_present=False
            ).count()
            
            participants.append({
                'avatar': student.get_avatar_url(request=request),
                'name': student.name,
                'absences': absence_count
            })
        
        # Prepare response data
        response_data = {
            'participants': participants,
            'total_participants': len(participants)
        }
        
        # Validate response structure
        serializer = ClassParticipantsResponseSerializer(data=response_data)
        serializer.is_valid(raise_exception=True)
        
        return Response(serializer.validated_data)
