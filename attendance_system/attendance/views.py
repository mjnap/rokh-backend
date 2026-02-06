import random, string
import base64
import json
from datetime import date
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.conf import settings
from pathlib import Path
import tempfile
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
from attendance_model.face_recognition import recognize_students_from_group_photo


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


# Group photo attendance API: Take group photo and record attendance
class GroupPhotoAttendanceView(APIView):
    """
    API endpoint to take a group photo and record attendance for students in a class.
    Only accessible by the teacher of the class.
    
    Supports two input methods:
    1. Multipart form data: photo file upload
    2. JSON: base64-encoded image in 'image' or 'photo' field
    """
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def _process_image_input(self, request):
        """
        Process image input from either file upload or base64 JSON.
        Returns the path to a temporary file containing the image.
        """
        temp_file_path = None
        
        # Method 1: Check for file upload (multipart form data)
        if 'photo' in request.FILES:
            photo = request.FILES['photo']
            with tempfile.NamedTemporaryFile(delete=False, suffix='.jpg') as temp_file:
                for chunk in photo.chunks():
                    temp_file.write(chunk)
                temp_file_path = temp_file.name
            return temp_file_path
        
        # Method 2: Check for base64-encoded image in JSON
        # Parse JSON manually if content-type is application/json
        json_data = None
        if request.content_type and 'application/json' in request.content_type:
            try:
                json_data = json.loads(request.body.decode('utf-8'))
            except (json.JSONDecodeError, UnicodeDecodeError):
                pass
        
        # Try 'image' field first (common for base64), then 'photo'
        # Check both request.data (form data) and json_data (JSON)
        image_data = None
        if json_data:
            image_data = json_data.get('image') or json_data.get('photo')
        if not image_data:
            image_data = request.data.get('image') or request.data.get('photo')
        
        if image_data:
            try:
                # Handle base64 string (with or without data URL prefix)
                if isinstance(image_data, str):
                    # Remove data URL prefix if present (e.g., "data:image/jpeg;base64,...")
                    if ',' in image_data:
                        image_data = image_data.split(',')[1]
                    
                    # Decode base64
                    image_bytes = base64.b64decode(image_data)
                    
                    # Save to temporary file
                    with tempfile.NamedTemporaryFile(delete=False, suffix='.jpg') as temp_file:
                        temp_file.write(image_bytes)
                        temp_file_path = temp_file.name
                    return temp_file_path
                else:
                    return Response(
                        {'error': 'فرمت تصویر نامعتبر است. باید رشته base64 باشد'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
            except Exception as e:
                return Response(
                    {'error': f'خطا در پردازش تصویر base64: {str(e)}'},
                    status=status.HTTP_400_BAD_REQUEST
                )
        
        # No image found
        return None

    @swagger_auto_schema(
        operation_description="Upload a group photo and automatically record attendance for recognized students in the class. Supports both file upload (multipart/form-data) and base64-encoded image (JSON).",
        manual_parameters=[
            openapi.Parameter(
                'photo',
                openapi.IN_FORM,
                description='Group photo image file (required for multipart/form-data upload)',
                type=openapi.TYPE_FILE,
                required=True
            ),
            openapi.Parameter(
                'date',
                openapi.IN_FORM,
                description='Attendance date in YYYY-MM-DD format (optional, defaults to today)',
                type=openapi.TYPE_STRING,
                required=False
            ),
            openapi.Parameter(
                'classroom_id',
                openapi.IN_PATH,
                description='ID of the classroom',
                type=openapi.TYPE_INTEGER,
                required=True
            )
        ],
        responses={
            200: openapi.Response(
                description='Attendance recorded successfully',
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'message': openapi.Schema(type=openapi.TYPE_STRING),
                        'classroom_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                        'classroom_name': openapi.Schema(type=openapi.TYPE_STRING),
                        'date': openapi.Schema(type=openapi.TYPE_STRING),
                        'total_students': openapi.Schema(type=openapi.TYPE_INTEGER),
                        'recognized_students': openapi.Schema(type=openapi.TYPE_INTEGER),
                        'not_recognized_students': openapi.Schema(type=openapi.TYPE_INTEGER),
                        'recognized_usernames': openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Schema(type=openapi.TYPE_STRING)
                        )
                    }
                )
            ),
            400: openapi.Response(description='Bad request - missing image or invalid date format'),
            403: openapi.Response(description='Forbidden - user is not the teacher of this class'),
            404: openapi.Response(description='Classroom not found'),
            500: openapi.Response(description='Internal server error - image processing failed')
        },
        tags=['Attendance']
    )
    def post(self, request, classroom_id):
        """
        Process group photo and record attendance.
        
        Input methods:
        1. Multipart form data:
           - photo: Image file (required)
           - date: Optional date string (YYYY-MM-DD), defaults to today
        
        2. JSON:
           - image or photo: Base64-encoded image string (required)
           - date: Optional date string (YYYY-MM-DD), defaults to today
        """
        # Validate classroom exists and user is the teacher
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
        
        # Process image input (file upload or base64)
        image_result = self._process_image_input(request)
        
        # Check if image_result is an error response
        if isinstance(image_result, Response):
            return image_result
        
        # Check if no image was provided
        if image_result is None:
            return Response(
                {'error': 'عکس گروهی ارسال نشده است. لطفاً فایل تصویر یا رشته base64 ارسال کنید'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        temp_file_path = image_result
        
        # Get attendance date (default to today)
        # Check both JSON data and form data
        json_data = None
        if request.content_type and 'application/json' in request.content_type:
            try:
                json_data = json.loads(request.body.decode('utf-8'))
            except (json.JSONDecodeError, UnicodeDecodeError):
                pass
        
        attendance_date_str = None
        if json_data:
            attendance_date_str = json_data.get('date')
        if not attendance_date_str:
            attendance_date_str = request.data.get('date')
        if attendance_date_str:
            try:
                attendance_date = date.fromisoformat(attendance_date_str)
            except ValueError:
                # Clean up temp file before returning error
                try:
                    Path(temp_file_path).unlink()
                except Exception:
                    pass
                return Response(
                    {'error': 'فرمت تاریخ نامعتبر است. از فرمت YYYY-MM-DD استفاده کنید'},
                    status=status.HTTP_400_BAD_REQUEST
                )
        else:
            attendance_date = date.today()
        
        # Get all approved students in this class
        memberships = ClassMembership.objects.filter(
            classroom=classroom,
            is_approved=True
        ).select_related('student')
        
        if not memberships.exists():
            # Clean up temp file before returning error
            try:
                Path(temp_file_path).unlink()
            except Exception:
                pass
            return Response(
                {'error': 'هیچ دانشجویی در این کلاس تأیید نشده است'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Get list of student usernames
        student_usernames = [membership.student.username for membership in memberships]
        
        try:
            # Recognize students from group photo
            recognized_usernames = recognize_students_from_group_photo(
                group_image=temp_file_path,
                student_usernames=student_usernames,
                media_root=str(settings.MEDIA_ROOT),
                model_name="ArcFace"
            )
            
            # Record attendance for recognized students
            recognized_count = 0
            not_recognized_count = 0
            
            for membership in memberships:
                student_username = membership.student.username
                is_present = student_username in recognized_usernames
                
                # Get or create attendance record
                attendance_record, created = AttendanceRecord.objects.get_or_create(
                    membership=membership,
                    date=attendance_date,
                    defaults={'is_present': is_present}
                )
                
                # Update if record already exists
                if not created:
                    attendance_record.is_present = is_present
                    attendance_record.save()
                
                if is_present:
                    recognized_count += 1
                else:
                    not_recognized_count += 1
            
            # Prepare response
            response_data = {
                'message': 'حضور و غیاب با موفقیت ثبت شد',
                'classroom_id': classroom_id,
                'classroom_name': classroom.name,
                'date': str(attendance_date),
                'total_students': len(student_usernames),
                'recognized_students': recognized_count,
                'not_recognized_students': not_recognized_count,
                'recognized_usernames': recognized_usernames
            }
            
            return Response(response_data, status=status.HTTP_200_OK)
            
        except Exception as e:
            return Response(
                {'error': f'خطا در پردازش عکس: {str(e)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
        finally:
            # Clean up temporary file
            try:
                Path(temp_file_path).unlink()
            except Exception:
                pass
