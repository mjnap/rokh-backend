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
import jdatetime
from .models import Classroom, ClassMembership, AttendanceRecord, ClassPhoto
from .serializers import (
    ClassJoinSerializer, StudentClassroomSerializer, TeacherClassroomSerializer,
    ClassroomCreateSerializer, ClassMembershipSerializer, AttendanceRecordSerializer,
    StudentWithCoursesSerializer, TeacherDetailsSerializer, StudentDetailsSerializer,
    ClassParticipantSerializer, ClassParticipantsResponseSerializer, AddStudentToClassSerializer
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


# استاد: افزودن دانشجو به کلاس با استفاده از نام کاربری
class AddStudentToClassView(APIView):
    """
    API endpoint for teachers to add a student to a class by providing
    the classroom ID and student username.
    """
    permission_classes = [IsTeacher]

    @swagger_auto_schema(
        operation_description="Add a student to a class by username. Only accessible by the teacher of the class.",
        request_body=AddStudentToClassSerializer,
        manual_parameters=[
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
                description='Student added successfully',
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'message': openapi.Schema(type=openapi.TYPE_STRING),
                        'classroom_id': openapi.Schema(type=openapi.TYPE_INTEGER),
                        'classroom_name': openapi.Schema(type=openapi.TYPE_STRING),
                        'student_username': openapi.Schema(type=openapi.TYPE_STRING),
                        'student_name': openapi.Schema(type=openapi.TYPE_STRING)
                    }
                )
            ),
            400: openapi.Response(description='Bad request - invalid input or student already in class'),
            403: openapi.Response(description='Forbidden - user is not the teacher of this class'),
            404: openapi.Response(description='Classroom or student not found')
        },
        tags=['Classroom Management']
    )
    def post(self, request, classroom_id):
        """
        Add a student to a class.
        
        Request body:
        - username: Username of the student to add (required)
        """
        # Validate input
        serializer = AddStudentToClassSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        username = serializer.validated_data['username']
        
        # Verify classroom exists
        try:
            classroom = Classroom.objects.get(id=classroom_id)
        except Classroom.DoesNotExist:
            return Response(
                {'error': 'کلاس با این شناسه پیدا نشد'},
                status=status.HTTP_404_NOT_FOUND
            )
        
        # Verify user is the teacher of this class
        if classroom.teacher != request.user:
            return Response(
                {'error': 'شما اجازه افزودن دانشجو به این کلاس را ندارید'},
                status=status.HTTP_403_FORBIDDEN
            )
        
        # Find student by username
        try:
            student = CustomUser.objects.get(username=username, role=CustomUser.STUDENT)
        except CustomUser.DoesNotExist:
            return Response(
                {'error': f'دانشجویی با نام کاربری "{username}" پیدا نشد'},
                status=status.HTTP_404_NOT_FOUND
            )
        
        # Create or update membership (automatically approve since teacher is adding directly)
        membership, created = ClassMembership.objects.get_or_create(
            student=student,
            classroom=classroom,
            defaults={'is_approved': True}
        )
        
        if not created:
            # If membership already exists, update it to approved
            if not membership.is_approved:
                membership.is_approved = True
                membership.save()
                return Response({
                    'message': 'دانشجو با موفقیت به کلاس اضافه شد',
                    'classroom_id': classroom.id,
                    'classroom_name': classroom.name,
                    'student_username': student.username,
                    'student_name': student.name,
                    'note': 'درخواست قبلی این دانشجو تأیید شد'
                }, status=status.HTTP_200_OK)
            else:
                return Response({
                    'message': 'این دانشجو قبلاً در این کلاس عضو است',
                    'classroom_id': classroom.id,
                    'classroom_name': classroom.name,
                    'student_username': student.username,
                    'student_name': student.name
                }, status=status.HTTP_200_OK)
        
        return Response({
            'message': 'دانشجو با موفقیت به کلاس اضافه شد',
            'classroom_id': classroom.id,
            'classroom_name': classroom.name,
            'student_username': student.username,
            'student_name': student.name
        }, status=status.HTTP_200_OK)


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
            
            # Save the group photo
            try:
                from django.core.files import File
                with open(temp_file_path, 'rb') as f:
                    photo_file = File(f, name=f"class_{classroom_id}_{attendance_date}.jpg")
                    class_photo, created = ClassPhoto.objects.get_or_create(
                        classroom=classroom,
                        date=attendance_date,
                        defaults={'photo': photo_file}
                    )
                    if not created:
                        class_photo.photo = photo_file
                        class_photo.save()
            except Exception as e:
                # Log error but don't fail the request
                import logging
                logger = logging.getLogger(__name__)
                logger.error(f"Failed to save class photo: {str(e)}")
            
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


# API to get list of registered days for a class
class ClassRegisteredDaysView(APIView):
    """
    API endpoint to get a list of registered days for a class.
    Returns date in solar calendar format, session number, absentee list, and raw photo.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _convert_to_persian_date(self, date_obj):
        """Convert Gregorian date to Persian solar calendar format"""
        try:
            jalali_date = jdatetime.date.fromgregorian(date=date_obj)
            # Persian day names
            day_names = ['شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنج‌شنبه', 'جمعه']
            day_name = day_names[jalali_date.weekday()]
            # Persian month names
            month_names = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور',
                          'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند']
            month_name = month_names[jalali_date.month - 1]
            return f"{day_name} {jalali_date.day} {month_name}"
        except Exception:
            return str(date_obj)

    def _get_session_number(self, date_obj, all_dates):
        """Get session number based on date order (1-indexed)"""
        sorted_dates = sorted(all_dates)
        try:
            return sorted_dates.index(date_obj) + 1
        except ValueError:
            return 0

    @swagger_auto_schema(
        operation_description="Get list of registered days for a class with attendance information",
        manual_parameters=[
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
                description='List of registered days',
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'registered_days': openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Schema(
                                type=openapi.TYPE_OBJECT,
                                properties={
                                    'date': openapi.Schema(type=openapi.TYPE_STRING, description='Date in solar calendar format'),
                                    'session_number': openapi.Schema(type=openapi.TYPE_STRING, description='Session number in Persian'),
                                    'absentees': openapi.Schema(
                                        type=openapi.TYPE_ARRAY,
                                        items=openapi.Schema(
                                            type=openapi.TYPE_OBJECT,
                                            properties={
                                                'first_name': openapi.Schema(type=openapi.TYPE_STRING),
                                                'last_name': openapi.Schema(type=openapi.TYPE_STRING),
                                                'avatar': openapi.Schema(type=openapi.TYPE_STRING, description='Avatar URL')
                                            }
                                        )
                                    ),
                                    'photo': openapi.Schema(type=openapi.TYPE_STRING, description='Raw photo URL')
                                }
                            )
                        )
                    }
                )
            ),
            404: openapi.Response(description='Classroom not found'),
            403: openapi.Response(description='Forbidden - user is not authorized')
        },
        tags=['Attendance']
    )
    def get(self, request, classroom_id):
        """
        Get list of registered days for a class.
        
        Returns:
        - date: Date in solar calendar format (e.g., "شنبه 7 مهر")
        - session_number: Session number in Persian (e.g., "جلسه اول")
        - absentees: List of absent students with first name, last name, and avatar
        - photo: URL to the raw photo of the class recorded on that day
        """
        try:
            classroom = Classroom.objects.get(id=classroom_id)
        except Classroom.DoesNotExist:
            return Response(
                {'error': 'کلاس با این شناسه پیدا نشد'},
                status=status.HTTP_404_NOT_FOUND
            )
        
        # Check if user is authorized (teacher or student in the class)
        is_teacher = classroom.teacher == request.user
        is_student = ClassMembership.objects.filter(
            classroom=classroom,
            student=request.user,
            is_approved=True
        ).exists()
        
        if not (is_teacher or is_student):
            return Response(
                {'error': 'شما اجازه دسترسی به این کلاس را ندارید'},
                status=status.HTTP_403_FORBIDDEN
            )
        
        # Get all unique dates where attendance was recorded for this class
        attendance_dates = AttendanceRecord.objects.filter(
            membership__classroom=classroom
        ).values_list('date', flat=True).distinct().order_by('date')
        
        # Persian ordinal numbers
        ordinal_numbers = ['اول', 'دوم', 'سوم', 'چهارم', 'پنجم', 'ششم', 'هفتم', 'هشتم', 
                          'نهم', 'دهم', 'یازدهم', 'دوازدهم', 'سیزدهم', 'چهاردهم', 'پانزدهم',
                          'شانزدهم', 'هفدهم', 'هجدهم', 'نوزدهم', 'بیستم']
        
        registered_days = []
        all_dates = list(attendance_dates)
        
        for attendance_date in all_dates:
            # Convert to Persian date
            persian_date = self._convert_to_persian_date(attendance_date)
            
            # Get session number
            session_index = self._get_session_number(attendance_date, all_dates) - 1
            if session_index < len(ordinal_numbers):
                session_number = f"جلسه {ordinal_numbers[session_index]}"
            else:
                session_number = f"جلسه {session_index + 1}"
            
            # Get absentees (students who were not present on this date)
            absent_records = AttendanceRecord.objects.filter(
                membership__classroom=classroom,
                date=attendance_date,
                is_present=False
            ).select_related('membership__student')
            
            absentees = []
            for record in absent_records:
                student = record.membership.student
                # Split name into first and last name (assuming name is "FirstName LastName")
                name_parts = student.name.split(' ', 1)
                first_name = name_parts[0] if name_parts else student.name
                last_name = name_parts[1] if len(name_parts) > 1 else ''
                
                absentees.append({
                    'first_name': first_name,
                    'last_name': last_name,
                    'avatar': student.get_avatar_url(request=request)
                })
            
            # Get photo URL if exists
            photo_url = None
            try:
                class_photo = ClassPhoto.objects.get(classroom=classroom, date=attendance_date)
                if class_photo.photo:
                    photo_url = class_photo.photo.url
                    # Make it absolute URL if request is available
                    if request:
                        photo_url = request.build_absolute_uri(photo_url)
            except ClassPhoto.DoesNotExist:
                pass
            
            registered_days.append({
                'date': persian_date,
                'session_number': session_number,
                'absentees': absentees,
                'photo': photo_url
            })
        
        return Response({
            'registered_days': registered_days
        }, status=status.HTTP_200_OK)
